#!/usr/bin/env python3
"""Build wheels for the API, renglo-lib, every extension, and white-label packs.

Those packages are not on public PyPI. Third-party libraries are
downloaded from PyPI here, as Linux wheels, and unpacked into
.python_packages. Packages that publish only a source distribution, such
as Flask-Cognito, are built into pure-Python wheels here. The Functions
tool is not asked to download or compile any of them.

Blueprint JSON stays in each extension's blueprints/ folder. This script
copies it into a temporary tree so the wheel contains it, and leaves the
checkouts unchanged. Optional extras such as arbitium-lab's
large-dependencies are not installed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from email.parser import Parser
from pathlib import Path

_SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "build",
        "dist",
        ".pytest_cache",
        "tests",
        "test",
    }
)


def workspace_root(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / "dev" / "renglo-api").is_dir() and (candidate / "extensions").is_dir():
            return candidate
    raise SystemExit(
        "Could not find the workspace root (dev/renglo-api and extensions/)."
    )


def _is_python_package(path: Path) -> bool:
    return path.is_dir() and (
        (path / "pyproject.toml").is_file() or (path / "setup.py").is_file()
    )


def _dev_sort_key(path: Path) -> tuple[int, str]:
    name = path.name
    if name == "renglo-lib":
        return (0, name)
    if name == "renglo-api":
        return (1, name)
    return (2, name)


# ultrahost is a private package. The Functions local build looks it up on
# public PyPI and fails when the wheel is not there.
_SKIP_EXTENSIONS = frozenset({"ultrahost"})


def find_packages(root: Path, *, include_private: bool = False) -> list[tuple[Path, Path | None]]:
    """Return (package directory, extension root or None)."""
    found: list[tuple[Path, Path | None]] = []
    dev = root / "dev"
    dev_packages = [path for path in dev.iterdir() if _is_python_package(path)]
    for path in sorted(dev_packages, key=_dev_sort_key):
        found.append((path, None))

    skip = set() if include_private else _SKIP_EXTENSIONS
    extensions = root / "extensions"
    if extensions.is_dir():
        for child in sorted(extensions.iterdir(), key=lambda path: path.name):
            if child.name in skip:
                continue
            package = child / "package"
            if _is_python_package(package):
                found.append((package, child))
    return found


def project_name(package_dir: Path) -> str:
    text = (package_dir / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'(?m)^name\s*=\s*["\']([^"\']+)["\']', text)
    if match is None:
        raise SystemExit(f"{package_dir} has no project name")
    return match.group(1)


def select_packages(root: Path, dist_names: set[str]) -> list[tuple[Path, Path | None]]:
    """renglo-lib plus the named distributions, including private extensions."""
    wanted = {_normalize(name) for name in dist_names}
    wanted.add("renglo-lib")
    selected = []
    for package, extension in find_packages(root, include_private=True):
        if _normalize(project_name(package)) in wanted:
            selected.append((package, extension))
    found = {_normalize(project_name(package)) for package, _extension in selected}
    missing = sorted(wanted - found)
    if missing:
        raise SystemExit("Missing local packages: " + ", ".join(missing))
    return selected


def _ignore_checkout(_directory: str, names: list[str]) -> set[str]:
    ignored = set()
    for name in names:
        if name in _SKIP_DIR_NAMES or name.endswith(".egg-info") or name == ".DS_Store":
            ignored.add(name)
    return ignored


def _import_package(package_dir: Path) -> Path | None:
    candidates = []
    for child in sorted(package_dir.iterdir(), key=lambda path: path.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in _SKIP_DIR_NAMES or child.name.endswith(".egg-info"):
            continue
        if (child / "__init__.py").is_file():
            candidates.append(child)
    if not candidates:
        return None
    return candidates[0]


def _stage_blueprints(extension_root: Path, package_dir: Path) -> None:
    source = extension_root / "blueprints"
    files = sorted(source.glob("*.json")) if source.is_dir() else []
    if not files:
        return
    import_package = _import_package(package_dir)
    if import_package is None:
        raise SystemExit(f"No import package under {package_dir}")
    destination = import_package / "blueprints"
    destination.mkdir(parents=True, exist_ok=True)
    for path in files:
        shutil.copy2(path, destination / path.name)


def _copy_package(package: Path, extension_root: Path | None, destination: Path) -> Path:
    if extension_root is None:
        copied = destination / package.name
        shutil.copytree(package, copied, ignore=_ignore_checkout)
        return copied

    copied_root = destination / extension_root.name
    copied_package = copied_root / "package"
    shutil.copytree(package, copied_package, ignore=_ignore_checkout)
    for name in ("blueprints", "installer", "ontologies"):
        source = extension_root / name
        if source.is_dir():
            shutil.copytree(source, copied_root / name, ignore=_ignore_checkout)
    _stage_blueprints(copied_root, copied_package)
    return copied_package


def _new_wheels(directory: Path, previous: set[Path]) -> list[Path]:
    return sorted(path for path in directory.glob("*.whl") if path not in previous)


_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_EXTRA = re.compile(r"""extra\s*==\s*['"][^'"]+['"]""")


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _read_metadata(path: Path):
    with zipfile.ZipFile(path) as archive:
        metadata_name = next(
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        )
        return Parser().parsestr(archive.read(metadata_name).decode("utf-8"))


def _wheel_identity(path: Path) -> tuple[str, str]:
    metadata = _read_metadata(path)
    name = (metadata.get("Name") or "").strip()
    version = (metadata.get("Version") or "").strip()
    if not name or not version:
        raise SystemExit(f"{path.name} has no name or version in METADATA")
    return name, version


def _public_requires(path: Path, local_names: set[str]) -> list[str]:
    """Third-party Requires-Dist entries. Local packages and extras are omitted."""
    requires = _read_metadata(path).get_all("Requires-Dist") or []
    public = []
    for raw in requires:
        spec = raw.strip()
        if not spec or _EXTRA.search(spec):
            continue
        match = _REQ_NAME.match(spec)
        if match is None or _normalize(match.group(1)) in local_names:
            continue
        public.append(spec)
    return public


def _contains_blueprint(path: Path) -> bool:
    with zipfile.ZipFile(path) as archive:
        return any("/blueprints/" in name and name.endswith(".json") for name in archive.namelist())


def _host_requirements(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-e ") or line.startswith("--"):
            continue
        lines.append(line)
    return lines


def build_wheels(root: Path, wheels: Path, packages: list[tuple[Path, Path | None]] | None = None) -> list[Path]:
    if packages is None:
        packages = find_packages(root)
    if not packages:
        raise SystemExit(f"No Python packages under {root}/dev or {root}/extensions")

    if wheels.exists():
        shutil.rmtree(wheels)
    wheels.mkdir(parents=True)

    built_wheels: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="renglo-function-") as temporary:
        staging = Path(temporary)
        for package, extension_root in packages:
            label = package.relative_to(root).as_posix()
            print(f"Building {label}")
            copied = _copy_package(package, extension_root, staging)
            before = set(wheels.glob("*.whl"))
            # --isolated ignores a machine pip.conf left by CodeArtifact login.
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "wheel",
                    "--isolated",
                    "--no-deps",
                    "--no-cache-dir",
                    "-w",
                    str(wheels),
                    str(copied),
                ],
                check=True,
            )
            built = _new_wheels(wheels, before)
            if len(built) != 1:
                names = ", ".join(path.name for path in built) or "(none)"
                raise SystemExit(f"{label} produced {len(built)} wheels: {names}")
            wheel = built[0]
            if extension_root is not None and any((extension_root / "blueprints").glob("*.json")):
                if not _contains_blueprint(wheel):
                    raise SystemExit(f"{wheel.name} does not contain blueprint JSON")
            built_wheels.append(wheel)
    return built_wheels


# Flex Consumption runs Linux x86_64, Python 3.12. A Mac pip install would
# fetch arm64 wheels, which the worker cannot load.
_LINUX_PLATFORMS = (
    "manylinux2014_x86_64",
    "manylinux_2_28_x86_64",
    "manylinux_2_34_x86_64",
)


def _pip(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pip", "--isolated", *args],
        check=check,
    )


def _is_pure_wheel(path: Path) -> bool:
    return path.name.endswith("none-any.whl")


def _resolve_public(requirements: Path) -> list[tuple[str, str]]:
    with tempfile.TemporaryDirectory(prefix="renglo-report-") as temporary:
        report = Path(temporary) / "report.json"
        _pip(
            [
                "install",
                "--dry-run",
                "--ignore-installed",
                "--report",
                str(report),
                "-r",
                str(requirements),
            ]
        )
        payload = json.loads(report.read_text(encoding="utf-8"))
    resolved = []
    for item in payload.get("install") or []:
        metadata = item.get("metadata") or {}
        name = str(metadata.get("name") or "").strip()
        version = str(metadata.get("version") or "").strip()
        if name and version:
            resolved.append((name, version))
    if not resolved:
        raise SystemExit(f"No public dependencies resolved from {requirements}")
    return resolved


def _download_linux_wheel(name: str, version: str, destination: Path) -> Path | None:
    spec = f"{name}=={version}"
    for platform in _LINUX_PLATFORMS:
        before = set(destination.glob("*.whl"))
        result = _pip(
            [
                "download",
                "--no-deps",
                "--only-binary",
                ":all:",
                "--platform",
                platform,
                "--python-version",
                "312",
                "--implementation",
                "cp",
                "--abi",
                "cp312",
                "--no-cache-dir",
                "-d",
                str(destination),
                spec,
            ],
            check=False,
        )
        downloaded = [path for path in destination.glob("*.whl") if path not in before]
        if result.returncode == 0 and downloaded:
            return downloaded[-1]
        for path in downloaded:
            path.unlink()
    return None


def _build_pure_wheel(name: str, version: str, destination: Path) -> Path:
    spec = f"{name}=={version}"
    before = set(destination.glob("*.whl"))
    _pip(["wheel", "--no-deps", "--no-cache-dir", "-w", str(destination), spec])
    built = [path for path in destination.glob("*.whl") if path not in before]
    if len(built) != 1:
        names = ", ".join(path.name for path in built) or "(none)"
        raise SystemExit(f"{spec} produced {len(built)} wheels: {names}")
    wheel = built[0]
    if not _is_pure_wheel(wheel):
        raise SystemExit(
            f"{wheel.name} has no Linux wheel and cannot be built on this machine."
        )
    return wheel


def _public_wheels(requirements: Path, destination: Path) -> list[Path]:
    wheels = []
    for name, version in _resolve_public(requirements):
        print(f"Fetching {name}=={version}")
        wheel = _download_linux_wheel(name, version, destination)
        if wheel is None:
            print(f"  no Linux wheel; building a pure-Python wheel for {name}=={version}")
            wheel = _build_pure_wheel(name, version, destination)
        wheels.append(wheel)
    return wheels


def extract_wheels(wheels: list[Path], site: Path) -> None:
    """Unpack wheels into the directory the Functions worker adds to sys.path."""
    packages = site.parent.parent
    if packages.exists():
        shutil.rmtree(packages)
    site.mkdir(parents=True)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(site)


def write_requirements(path: Path, host_requirements: Path, wheels: list[Path]) -> list[str]:
    """Public dependencies only. The Functions build resolves these from PyPI."""
    local_names = {_normalize(name) for name, _version in (_wheel_identity(wheel) for wheel in wheels)}
    chosen: dict[str, str] = {}
    for spec in _host_requirements(host_requirements):
        match = _REQ_NAME.match(spec)
        if match is not None:
            chosen.setdefault(_normalize(match.group(1)), spec)
    for wheel in wheels:
        for spec in _public_requires(wheel, local_names):
            match = _REQ_NAME.match(spec)
            if match is None:
                continue
            key = _normalize(match.group(1))
            current = chosen.get(key)
            pinned = "==" in spec.split(";", 1)[0]
            if current is None or (pinned and "==" not in current.split(";", 1)[0]):
                chosen[key] = spec
    lines = [chosen[key] for key in sorted(chosen)]
    path.write_text("\n".join([*lines, ""]), encoding="utf-8")
    return lines


def main() -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=None)
    parser.add_argument("--wheels-dir", type=Path, default=here / "wheels")
    parser.add_argument("--requirements", type=Path, default=here / "requirements.deploy.txt")
    parser.add_argument("--host-requirements", type=Path, default=here / "requirements.txt")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    root = (args.workspace or workspace_root(here)).resolve()
    packages = find_packages(root)
    if args.dry_run:
        for package, _extension in packages:
            print(package.relative_to(root).as_posix())
        return 0

    wheels_dir = args.wheels_dir.resolve()
    built = build_wheels(root, wheels_dir)
    requirements = args.requirements.resolve()
    public = write_requirements(requirements, args.host_requirements.resolve(), built)
    print(f"Wrote {requirements} ({len(public)} public dependencies)")
    with tempfile.TemporaryDirectory(prefix="renglo-public-wheels-") as temporary:
        public_wheels = _public_wheels(requirements, Path(temporary))
        site = here / ".python_packages" / "lib" / "site-packages"
        extract_wheels([*public_wheels, *built], site)
    print(f"Unpacked {len(public_wheels)} public and {len(built)} local wheels into {site}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
