"""Staging puts an extension's policies_config.json inside its import package."""

from __future__ import annotations

import filecmp
import json
import sys
import tempfile
import unittest
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]
RELEASE = OPS / "lib" / "renglo_ops" / "release"
sys.path.insert(0, str(RELEASE))

from stage_extension_blueprints import (  # noqa: E402
    has_policies,
    stage_extension_blueprints,
    stage_extension_policies,
)

MANIFEST = {"policy_templates": {"staff": {"statements": []}}}


def make_extension(root: Path, *, manifest=True, blueprints=True) -> Path:
    package = root / "package"
    (package / "schd").mkdir(parents=True)
    (package / "schd" / "__init__.py").write_text("")
    if manifest:
        (package / "policies_config.json").write_text(json.dumps(MANIFEST))
    if blueprints:
        (root / "blueprints").mkdir()
        (root / "blueprints" / "schd_jobs.json").write_text("{}")
    return root


class StagePoliciesTests(unittest.TestCase):
    def test_the_manifest_lands_in_the_import_package(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_extension(Path(raw).resolve())
            staged = stage_extension_policies(extension_root=root)
            self.assertEqual(staged, root / "package" / "schd" / "policies_config.json")
            self.assertEqual(json.loads(staged.read_text()), MANIFEST)

    def test_staging_blueprints_stages_the_manifest_too(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_extension(Path(raw).resolve())
            dest = stage_extension_blueprints(extension_root=root)
            self.assertEqual(dest, root / "package" / "schd" / "blueprints")
            self.assertTrue((root / "package" / "schd" / "policies_config.json").is_file())

    def test_an_extension_with_policies_and_no_blueprints_is_still_staged(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_extension(Path(raw).resolve(), blueprints=False)
            self.assertTrue(has_policies(root))
            self.assertIsNone(stage_extension_blueprints(extension_root=root))
            self.assertTrue((root / "package" / "schd" / "policies_config.json").is_file())

    def test_no_manifest_means_nothing_is_staged(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_extension(Path(raw).resolve(), manifest=False)
            self.assertFalse(has_policies(root))
            self.assertIsNone(stage_extension_policies(extension_root=root))
            self.assertFalse((root / "package" / "schd" / "policies_config.json").exists())

    def test_a_changed_manifest_is_copied_again(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = make_extension(Path(raw).resolve())
            stage_extension_policies(extension_root=root)
            (root / "package" / "policies_config.json").write_text(json.dumps({"policy_templates": {}}))
            staged = stage_extension_policies(extension_root=root)
            self.assertEqual(json.loads(staged.read_text()), {"policy_templates": {}})

    def test_a_manifest_with_no_import_package_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "package").mkdir()
            (root / "package" / "policies_config.json").write_text("{}")
            with self.assertRaises(FileNotFoundError):
                stage_extension_policies(extension_root=root)


class CopiesStayInStepTests(unittest.TestCase):
    NAMES = ("stage_extension_blueprints.py", "install_backend_packages.py")

    def test_the_three_copies_are_identical(self) -> None:
        places = [OPS / "image", OPS / "lib" / "renglo_ops" / "image_data", RELEASE]
        for name in self.NAMES:
            for other in places[1:]:
                self.assertTrue(
                    filecmp.cmp(places[0] / name, other / name, shallow=False),
                    f"{other / name} differs from {places[0] / name}",
                )


if __name__ == "__main__":
    unittest.main()
