"""Hub deployment. Peers are not created here."""

from __future__ import annotations

import json
import time
from pathlib import Path

from renglo_ops.azure.azcli import AzError, account, deployment_outputs, run_az
from renglo_ops.azure.naming import subscription_suffix
from renglo_ops.model.errors import RengloOpsError

_PROVIDERS = (
    "Microsoft.CognitiveServices",
    "Microsoft.DocumentDB",
    "Microsoft.Storage",
    "Microsoft.Web",
    "Microsoft.Insights",
)


def bicep_dir() -> Path:
    return Path(__file__).resolve().parent / "bicep"


def deployment_name(env_name: str) -> str:
    return f"renglo-{env_name}"


def hub_parameter_pairs(
    *,
    env_name: str,
    location: str,
    principal_id: str,
    display_name: str,
) -> list[str]:
    """Inline parameters. Peers stay empty so this deployment is the hub only."""
    peers = json.dumps([])
    return [
        f"envName={env_name}",
        f"location={location}",
        f"localPrincipalId={principal_id}",
        f"customerDisplayName={display_name or env_name}",
        f"peers={peers}",
    ]


def _principal_not_found(text: str) -> bool:
    lowered = text.lower()
    return (
        "was not found in the aad tenant" in lowered
        or "principalnotfound" in lowered
        or "does not exist in the directory" in lowered
    )


def register_providers(*, runner=None) -> None:
    for namespace in _PROVIDERS:
        state = run_az(
            [
                "provider",
                "show",
                "--namespace",
                namespace,
                "--query",
                "registrationState",
                "-o",
                "tsv",
            ],
            runner=runner,
            check=False,
        )
        current = (state.stdout or "").strip()
        if current == "Registered":
            continue
        run_az(
            ["provider", "register", "--namespace", namespace, "--wait"],
            runner=runner,
        )


def deploy_subscription(
    *,
    env_name: str,
    location: str,
    parameters: list[str],
    runner=None,
    template: Path | None = None,
    sleep=time.sleep,
) -> None:
    template_file = template or (bicep_dir() / "main.bicep")
    command = [
        "deployment",
        "sub",
        "create",
        "--name",
        deployment_name(env_name),
        "--location",
        location,
        "--template-file",
        str(template_file),
        "--parameters",
        *parameters,
    ]
    try:
        run_az(command, runner=runner)
    except AzError as exc:
        if not _principal_not_found(exc.stderr):
            raise
        sleep(90)
        run_az(command, runner=runner)


def deploy_models(*, env_name: str, display_name: str, runner=None) -> list[str]:
    """Deploy each Foundry model on its own. A rejection is recorded and skipped."""
    outputs = deployment_outputs(deployment_name(env_name), runner=runner)
    specs = outputs.get("aiDeployments") or []
    account_name = str(outputs.get("aiAccountName") or "")
    group = str(outputs.get("resourceGroupName") or "")
    if not account_name or not isinstance(specs, list):
        return []
    ready: list[str] = []
    template = bicep_dir() / "modules" / "foundry-model.bicep"
    for row in specs:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        if not name:
            continue
        safe = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in name)
        try:
            run_az(
                [
                    "deployment",
                    "group",
                    "create",
                    "--resource-group",
                    group,
                    "--name",
                    f"model-{safe}",
                    "--template-file",
                    str(template),
                    "--parameters",
                    f"accountName={account_name}",
                    f"deploymentName={name}",
                    f"format={row.get('format') or ''}",
                    f"modelName={row.get('modelName') or ''}",
                    f"version={row.get('version') or ''}",
                    f"capacity={row.get('capacity') or ''}",
                    f"organizationName={display_name or env_name}",
                    f"countryCode={outputs.get('aiCountryCode') or ''}",
                    f"industry={outputs.get('aiIndustry') or 'technology'}",
                ],
                runner=runner,
            )
        except AzError:
            continue
        ready.append(name)
    return ready


def provision_customer_directory(*, env_name: str, runner=None) -> None:
    outputs = deployment_outputs(deployment_name(env_name), runner=runner)
    tenant_id = str(outputs.get("customerTenantId") or "")
    subdomain = str(outputs.get("customerSubdomain") or "")
    domain = str(outputs.get("customerTenantDomain") or "")
    if not tenant_id or not subdomain or not domain:
        raise RengloOpsError("The customer directory was deployed without a tenant id.")
    from renglo_ops.azure.external_app import provision

    provision("az", tenant_id, subdomain, domain, env_name)


def console_login_url(*, env_name: str, suffix: str, runner=None) -> str:
    """Public console sign-in URL. Empty when the Static Web App does not exist yet."""
    name = f"cnsl-{env_name}-{suffix}"
    group = f"rg-{env_name}"
    shown = run_az(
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
        check=False,
    )
    host = (shown.stdout or "").strip()
    if shown.returncode != 0 or not host:
        return ""
    return f"https://{host}/login"


def ensure_static_web_app(*, env_name: str, location: str, suffix: str, runner=None) -> str:
    """Create the console host when it is missing. Content upload is release_console."""
    name = f"cnsl-{env_name}-{suffix}"
    group = f"rg-{env_name}"
    shown = run_az(
        ["staticwebapp", "show", "--name", name, "--resource-group", group],
        runner=runner,
        check=False,
    )
    if shown.returncode != 0:
        run_az(
            [
                "staticwebapp",
                "create",
                "--name",
                name,
                "--resource-group",
                group,
                "--location",
                location,
                "--sku",
                "Free",
            ],
            runner=runner,
        )
    return name


def signed_in_principal(runner=None) -> str:
    completed = run_az(
        ["ad", "signed-in-user", "show", "--query", "id", "-o", "tsv"],
        runner=runner,
    )
    principal = (completed.stdout or "").strip()
    if not principal:
        raise RengloOpsError("Could not read the signed-in account's object id.")
    return principal


def deploy_hub(
    *,
    env_name: str,
    location: str,
    display_name: str = "",
    dry_run: bool = False,
    runner=None,
) -> dict:
    """Create the resource group, data plane, hub Function App, Foundry, and directory."""
    parameters = hub_parameter_pairs(
        env_name=env_name,
        location=location,
        principal_id="${LOCAL_PRINCIPAL}",
        display_name=display_name,
    )
    if dry_run:
        return {
            "dry_run": True,
            "peers": [],
            "parameters": parameters,
            "template": str(bicep_dir() / "main.bicep"),
        }
    info = account(runner=runner)
    suffix = subscription_suffix(str(info["id"]))
    principal = signed_in_principal(runner=runner)
    parameters = hub_parameter_pairs(
        env_name=env_name,
        location=location,
        principal_id=principal,
        display_name=display_name,
    )
    register_providers(runner=runner)
    deploy_subscription(
        env_name=env_name,
        location=location,
        parameters=parameters,
        runner=runner,
        sleep=lambda _seconds=0: None,
    )
    provision_customer_directory(env_name=env_name, runner=runner)
    deploy_models(env_name=env_name, display_name=display_name or env_name, runner=runner)
    ensure_static_web_app(env_name=env_name, location=location, suffix=suffix, runner=runner)
    outputs = deployment_outputs(deployment_name(env_name), runner=runner)
    return {"dry_run": False, "peers": [], "outputs": outputs, "suffix": suffix}


def require_location(location: str) -> str:
    chosen = (location or "").strip()
    if not chosen:
        raise RengloOpsError("region is required")
    return chosen
