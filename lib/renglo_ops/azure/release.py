"""Publish hub, console, and peer code onto Azure. Direct write, not the registry train."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from renglo_ops.azure.azcli import deployment_outputs, run_az
from renglo_ops.azure.host import package_root
from renglo_ops.azure.hub import deployment_name
from renglo_ops.model.errors import RengloOpsError


def _outputs(env_name: str, runner=None) -> dict:
    return deployment_outputs(deployment_name(env_name), runner=runner)


def _copy_host(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination / source.name)


def release_hub(
    *,
    env_name: str,
    workspace: Path,
    dry_run: bool = False,
    runner=None,
) -> dict:
    outputs = {} if dry_run else _outputs(env_name, runner=runner)
    app_name = str(outputs.get("functionAppName") or f"{env_name}-function")
    group = str(outputs.get("resourceGroupName") or f"rg-{env_name}")
    build = workspace / ".renglo" / "azure" / "hub"
    if dry_run:
        return {"dry_run": True, "function": app_name, "build": str(build)}
    host = package_root()
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    shutil.copy2(host / "function_app.py", build / "function_app.py")
    shutil.copy2(host / "host.json", build / "host.json")
    shutil.copy2(host / "requirements.txt", build / "requirements.txt")
    from renglo_ops.azure.build_functions import (
        build_wheels,
        extract_wheels,
        find_packages,
        write_requirements,
        _public_wheels,
    )

    packages = find_packages(workspace)
    wheels = build_wheels(workspace, build / "wheels", packages)
    requirements = build / "requirements.deploy.txt"
    write_requirements(requirements, host / "requirements.txt", wheels)
    with tempfile.TemporaryDirectory(prefix="renglo-public-wheels-") as temporary:
        public = _public_wheels(requirements, Path(temporary))
        extract_wheels([*public, *wheels], build / ".python_packages" / "lib" / "site-packages")
    settings = _hub_settings(env_name, outputs)
    run_az(
        [
            "functionapp",
            "config",
            "appsettings",
            "set",
            "--resource-group",
            group,
            "--name",
            app_name,
            "--settings",
            *settings,
        ],
        runner=runner,
    )
    publish = ["func", "azure", "functionapp", "publish", app_name, "--python", "--no-build"]
    completed = subprocess.run(publish, cwd=build, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RengloOpsError((completed.stderr or completed.stdout or "func publish failed").strip())
    return {"dry_run": False, "function": app_name, "build": str(build)}


def _hub_settings(env_name: str, outputs: dict) -> list[str]:
    host = str(outputs.get("functionAppHostName") or "")
    settings = [
        "CLOUD=azure",
        "ALLOW_DEV_ORIGINS=true",
        f"WL_NAME={env_name}",
        f"BASE_URL=https://{host}",
        f"ENTRA_TENANT_ID={outputs.get('customerTenantId') or ''}",
        f"ENTRA_TENANT_DOMAIN={outputs.get('customerTenantDomain') or ''}",
        f"AZURE_CLIENT_ID={outputs.get('azureManagedIdentityClientId') or ''}",
        f"AZURE_COSMOS_ACCOUNT_ENDPOINT={outputs.get('cosmosEndpoint') or ''}",
        f"AZURE_COSMOS_DATABASE_NAME={outputs.get('databaseName') or ''}",
        f"AZURE_STORAGE_ACCOUNT={outputs.get('storageAccountName') or ''}",
        f"AZURE_STORAGE_BLOB_ENDPOINT={outputs.get('blobEndpoint') or ''}",
        "FILES_BUCKET=data",
    ]
    if outputs.get("aiEndpoint") and outputs.get("aiModels"):
        settings.extend(
            [
                f"AZURE_AI_ENDPOINT={outputs.get('aiEndpoint')}",
                f"AZURE_AI_MODELS={outputs.get('aiModels')}",
                f"AZURE_AI_LOCATION={outputs.get('aiLocation') or ''}",
            ]
        )
    return settings


def release_console(
    *,
    env_name: str,
    workspace: Path,
    suffix: str,
    dry_run: bool = False,
    runner=None,
) -> dict:
    name = f"cnsl-{env_name}-{suffix}"
    group = f"rg-{env_name}"
    console = workspace / "console"
    if dry_run:
        return {"dry_run": True, "static_web_app": name, "console": str(console)}
    if not (console / "package.json").is_file():
        raise RengloOpsError(f"{console} has no package.json")
    built = subprocess.run(["npm", "run", "build"], cwd=console)
    if built.returncode != 0:
        raise RengloOpsError("npm run build failed")
    config = console / "dist" / "staticwebapp.config.json"
    config.write_text(
        json.dumps(
            {
                "navigationFallback": {"rewrite": "/index.html"},
                "globalHeaders": {"X-Content-Type-Options": "nosniff"},
            }
        ),
        encoding="utf-8",
    )
    token = run_az(
        [
            "staticwebapp",
            "secrets",
            "list",
            "--name",
            name,
            "--resource-group",
            group,
            "--query",
            "properties.apiKey",
            "-o",
            "tsv",
        ],
        runner=runner,
    )
    uploaded = subprocess.run(
        ["swa", "deploy", str(console / "dist"), "--deployment-token", (token.stdout or "").strip(), "--env", "production"],
        cwd=console,
    )
    if uploaded.returncode != 0:
        raise RengloOpsError("swa deploy failed")
    host = run_az(
        [
            "staticwebapp",
            "show",
            "--name",
            name,
            "--resource-group",
            group,
            "--query",
            "defaultHostname",
            "-o",
            "tsv",
        ],
        runner=runner,
    )
    origin = "https://" + (host.stdout or "").strip()
    outputs = _outputs(env_name, runner=runner)
    app_name = str(outputs.get("functionAppName") or "")
    if app_name:
        run_az(
            [
                "functionapp",
                "config",
                "appsettings",
                "set",
                "--resource-group",
                group,
                "--name",
                app_name,
                "--settings",
                f"FE_BASE_URL={origin}",
                f"APP_FE_BASE_URL={origin}",
                f"INVITE_FE_BASE_URL={origin}",
            ],
            runner=runner,
        )
    return {"dry_run": False, "static_web_app": name, "origin": origin}


def release_peer(
    *,
    env_name: str,
    workspace: Path,
    peer_id: str,
    placement: dict,
    suffix: str,
    dry_run: bool = False,
    runner=None,
) -> dict:
    from renglo_ops.azure.peers import plan_peers

    rows = plan_peers(env_name, suffix, placement, peer_id)
    row = rows[0]
    build = workspace / ".renglo" / "azure" / "peers" / row["id"]
    if dry_run:
        return {"dry_run": True, "function": row["functionAppName"], "build": str(build)}
    host = package_root()
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    shutil.copy2(host / "peer_function_app.py", build / "function_app.py")
    shutil.copy2(host / "peer_host.json", build / "host.json")
    shutil.copy2(host / "handlers_router.py", build / "handlers_router.py")
    from renglo_ops.azure.build_functions import (
        _public_wheels,
        build_wheels,
        extract_wheels,
        select_packages,
        write_requirements,
    )

    spec = placement.get(row["id"]) if isinstance(placement.get(row["id"]), dict) else {}
    names = spec.get("python") or []
    if isinstance(names, str):
        dist = {part.strip() for part in names.split(",") if part.strip()}
    else:
        dist = {str(item).strip() for item in names if str(item).strip()}
    packages = select_packages(workspace, dist) if dist else []
    wheels = build_wheels(workspace, build / "wheels", packages or None)
    requirements = build / "requirements.deploy.txt"
    write_requirements(requirements, host / "requirements.txt", wheels)
    with tempfile.TemporaryDirectory(prefix="renglo-peer-wheels-") as temporary:
        public = _public_wheels(requirements, Path(temporary))
        extract_wheels([*public, *wheels], build / ".python_packages" / "lib" / "site-packages")
    _merge_handlers(packages, build, host / "handlers_router.py")
    completed = subprocess.run(
        ["func", "azure", "functionapp", "publish", row["functionAppName"], "--python", "--no-build"],
        cwd=build,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise RengloOpsError((completed.stderr or completed.stdout or "func publish failed").strip())
    _write_route(env_name, row, runner=runner)
    return {"dry_run": False, "function": row["functionAppName"]}


def _merge_handlers(packages: list, destination: Path, fallback_router: Path) -> None:
    handlers: dict[str, str] = {}
    router = None
    for package, _extension in packages:
        candidate = package / "handlers_router.py"
        config = package / "handlers_config.json"
        if router is None and candidate.is_file():
            router = candidate
        if config.is_file():
            payload = json.loads(config.read_text(encoding="utf-8"))
            handlers.update(payload.get("handlers") or {})
    shutil.copy2(router or fallback_router, destination / "handlers_router.py")
    if handlers:
        (destination / "handlers_config.json").write_text(
            json.dumps({"handlers": handlers}, indent=2) + "\n",
            encoding="utf-8",
        )


def _write_route(env_name: str, row: dict, *, runner=None) -> None:
    outputs = _outputs(env_name, runner=runner)
    group = str(outputs.get("resourceGroupName") or f"rg-{env_name}")
    account_name = str(outputs.get("storageAccountName") or "")
    document = {
        "peer": row["id"],
        "functionAppName": row["functionAppName"],
        "dispatch": f"https://{row['functionAppName']}.azurewebsites.net/api/dispatch",
    }
    blob = f"bootstrap/peer-routes/{row['id']}.json"
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(document, handle)
        path = handle.name
    run_az(
        [
            "storage",
            "blob",
            "upload",
            "--account-name",
            account_name,
            "--container-name",
            "data",
            "--name",
            blob,
            "--file",
            path,
            "--auth-mode",
            "login",
            "--overwrite",
        ],
        runner=runner,
    )
