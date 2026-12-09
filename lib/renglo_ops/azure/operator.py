"""Azure operator. Selected when CLOUD=azure. Does not import the AWS CDK."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from renglo_ops.azure.azcli import account, deployment_outputs
from renglo_ops.azure.hub import console_login_url, deploy_hub, deployment_name, require_location
from renglo_ops.azure.local_files import render_local_files, status_text
from renglo_ops.azure.naming import subscription_suffix
from renglo_ops.model.errors import RengloOpsError
from renglo_ops.model.placement import wl_npm_package
from renglo_ops.model.tenant import (
    Account,
    Tenant,
    dump_tenant,
    load_tenant,
    tenant_from_dict,
    tenant_to_dict,
)
from renglo_ops.target_role import require_env_name


def _unsupported(name: str):
    raise NotImplementedError(f"No {name} for cloud 'azure'")


class AzureOperator:
    cloud = "azure"

    def __init__(self, workspace: Path, credentials: dict | None = None, session: Any | None = None):
        self.workspace = Path(workspace).expanduser().resolve()
        self.credentials = credentials or {}
        self.session = session

    def tenant_path(self) -> Path:
        direct = self.workspace / "renglo.yaml"
        if direct.is_file():
            return direct
        nested = self.workspace / "bom" / "renglo.yaml"
        return nested

    def _tenant(self) -> Tenant:
        return load_tenant(self.tenant_path())

    def show(self) -> dict[str, Any]:
        return tenant_to_dict(self._tenant())

    def init(
        self,
        *,
        env_name: str,
        account_id: str,
        profile: str,
        region: str,
        email_from: str,
        github_repo: str,
        role: str = "staging",
        email_identity: str = "email",
        namespace: str = "",
        both: bool = False,
        force: bool = False,
    ) -> str:
        """Write renglo.yaml. account_id is the Azure subscription id."""
        del profile, namespace, both
        name = require_env_name(env_name)
        subscription = str(account_id or "").strip()
        if not subscription:
            raise RengloOpsError("subscription id is required")
        location = require_location(region)
        which = str(role or "staging").strip() or "staging"
        path = self.tenant_path()
        if path.is_file() and not force:
            current = load_tenant(path)
            if current.name != name:
                raise RengloOpsError(f"{path} already names {current.name}")
        accounts = {
            "staging": Account(id=subscription, region=location, enabled=which != "production"),
            "production": Account(
                id=subscription if which == "production" else "",
                region=location,
                enabled=which == "production",
            ),
        }
        tenant = Tenant(
            name=name,
            github_repo=str(github_repo).strip(),
            email_from=str(email_from).strip(),
            email_identity=str(email_identity or "email").strip() or "email",
            accounts=accounts,
            cloud="azure",
            path=path,
        )
        tenant_from_dict(tenant_to_dict(tenant))
        path.parent.mkdir(parents=True, exist_ok=True)
        text = dump_tenant(tenant)
        path.write_text(text, encoding="utf-8")
        return text

    def _location(self, region: str) -> str:
        if region.strip():
            return region.strip()
        try:
            return self._tenant().primary_account().region
        except RengloOpsError:
            return ""

    def deploy_hub(self, *, region: str = "", dry_run: bool = False, display_name: str = "", **_ignored) -> int:
        tenant = self._tenant()
        result = deploy_hub(
            env_name=tenant.name,
            location=require_location(self._location(region)),
            display_name=display_name or tenant.name,
            dry_run=dry_run,
        )
        if dry_run:
            print(f"az deployment sub create peers={result['peers']} template={result['template']}")
        return 0

    def deploy(self, *, region: str = "", dry_run: bool = False, **_ignored) -> dict[str, Any]:
        """rops deploy. Hub only. Peers are deploy_peer."""
        tenant = self._tenant()
        try:
            result = deploy_hub(
                env_name=tenant.name,
                location=require_location(self._location(region)),
                display_name=tenant.name,
                dry_run=dry_run,
            )
        except RengloOpsError as exc:
            return {"dry_run": dry_run, "returncode": 2, "stdout": "", "stderr": str(exc)}
        return {"dry_run": dry_run, "returncode": 0, "stdout": str(result), "stderr": ""}

    def deploy_peer(self, *, peer_id: str = "", region: str = "", dry_run: bool = False, **_ignored) -> int:
        from renglo_ops.azure.peers import deploy_peer

        tenant = self._tenant()
        location = require_location(self._location(region))
        info = {"id": "dry-run-subscription"} if dry_run else account()
        suffix = "dryrun00" if dry_run else subscription_suffix(str(info["id"]))
        result = deploy_peer(
            env_name=tenant.name,
            location=location,
            suffix=suffix,
            placement=tenant.placement_peers,
            peer_id=peer_id,
            dry_run=dry_run,
        )
        print("peers: " + ", ".join(result["peers"]))
        return 0

    def bootstrap(self, *, region: str = "", dry_run: bool = False, **_ignored) -> dict[str, Any]:
        from renglo_ops.azure.hub import register_providers

        if dry_run:
            return {"dry_run": True, "command": ["az", "provider", "register"], "returncode": 0}
        register_providers()
        return {"dry_run": False, "returncode": 0, "stdout": "providers registered", "stderr": ""}

    def bootstrap_account(self, *, region: str = "", dry_run: bool = False, **kwargs) -> int:
        result = self.bootstrap(region=region, dry_run=dry_run, **kwargs)
        print(result.get("stdout") or "az provider register")
        return int(result.get("returncode") or 0)

    def destroy_hub(self, *, dry_run: bool = False, yes: bool = False, **_ignored) -> int:
        from renglo_ops.azure.azcli import run_az

        if not yes and not dry_run:
            raise RengloOpsError("pass --yes to destroy a stack")
        tenant = self._tenant()
        group = f"rg-{tenant.name}"
        if dry_run:
            print(f"delete {group}")
            return 0
        run_az(["group", "delete", "--name", group, "--yes"])
        print(f"deleted {group}")
        return 0

    def destroy_peer(self, *, peer_id: str, dry_run: bool = False, yes: bool = False, **_ignored) -> int:
        from renglo_ops.azure.peers import destroy_peer

        if not yes and not dry_run:
            raise RengloOpsError("pass --yes to destroy a peer")
        tenant = self._tenant()
        if dry_run:
            print(f"delete peer {peer_id}")
            return 0
        info = account()
        name = destroy_peer(
            env_name=tenant.name,
            suffix=subscription_suffix(str(info["id"])),
            placement=tenant.placement_peers,
            peer_id=peer_id,
        )
        print(f"deleted {name}")
        return 0

    def status(self, *, live: bool = False, **_ignored) -> str:
        del live
        tenant = self._tenant()
        info = account()
        outputs = deployment_outputs(deployment_name(tenant.name))
        subscription_id = str(info.get("id") or "")
        return status_text(
            env_name=tenant.name,
            location=self._location(str(info.get("location") or tenant.primary_account().region)),
            subscription_id=subscription_id,
            outputs=outputs,
            console_url=console_login_url(
                env_name=tenant.name,
                suffix=subscription_suffix(subscription_id),
            ),
        )

    def stack_metrics(self, *, region: str = "", ultrahost_role: str = "production", **_ignored) -> dict[str, Any]:
        del ultrahost_role
        tenant = self._tenant()
        outputs = deployment_outputs(deployment_name(tenant.name))
        host = str(outputs.get("functionAppHostName") or "")
        return {
            "env_name": tenant.name,
            "stacks": {deployment_name(tenant.name): {"status": "CREATE_COMPLETE" if host else "ABSENT"}},
            "stack_status": "live" if host else "provisioning",
            "api_url": f"https://{host}/" if host else "",
            "user_pool": "",
            "client_id": str(outputs.get("entraClientId") or ""),
            "sender": tenant.email_from,
            "region": region,
        }

    def local_config(self, *, region: str = "", **_ignored) -> dict[str, str]:
        """Return the three preview files. rops reads the text, it does not copy them."""
        tenant = self._tenant()
        outputs = deployment_outputs(deployment_name(tenant.name))
        files = render_local_files(
            env_name=tenant.name,
            location=require_location(self._location(region)),
            outputs=outputs,
            wl_npm=wl_npm_package(tenant.packages),
        )
        preview = self.workspace / ".renglo" / "local-dev"
        preview.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (preview / name).write_text(text, encoding="utf-8")
        return files

    def status_report(self, *, tenant=None, profile: str = "", region: str = "", live: bool = False) -> str:
        del profile, live
        if tenant is not None:
            location = region or tenant.primary_account().region
            info_id = tenant.primary_account().id
            console = ""
            outputs: dict = {}
            try:
                from renglo_ops.azure.azcli import account as az_account
                from renglo_ops.azure.azcli import deployment_outputs as outputs_for

                info = az_account()
                info_id = str(info.get("id") or info_id)
                outputs = outputs_for(deployment_name(tenant.name))
            except Exception:
                outputs = {}
            else:
                console = console_login_url(
                    env_name=tenant.name,
                    suffix=subscription_suffix(info_id),
                )
            return status_text(
                env_name=tenant.name,
                location=location or "eastus",
                subscription_id=info_id,
                outputs=outputs,
                console_url=console,
            )
        return self.status()

    def local_config_files(self, *, region: str, profile: str = "", apply: bool = False, dry_run: bool = False, tenant=None) -> dict[str, str]:
        del profile
        current = tenant or self._tenant()
        outputs = {} if dry_run else deployment_outputs(deployment_name(current.name))
        files = render_local_files(
            env_name=current.name,
            location=require_location(region or self._location(region) or "eastus"),
            outputs=outputs,
            wl_npm=wl_npm_package(current.packages),
        )
        preview = self.workspace / ".renglo" / "local-dev"
        written = {"preview": str(preview)}
        if dry_run:
            return written
        preview.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (preview / name).write_text(text, encoding="utf-8")
        if apply:
            api = self.workspace / "dev" / "renglo-api"
            console = self.workspace / "console"
            api.mkdir(parents=True, exist_ok=True)
            console.mkdir(parents=True, exist_ok=True)
            for name in ("env_config.py", "run.sh"):
                dest = api / name
                dest.write_text(files[name], encoding="utf-8")
                written[name] = str(dest)
            env_file = console / ".env.development"
            env_file.write_text(files[".env.development"], encoding="utf-8")
            written[".env.development"] = str(env_file)
        return written

    def hub_status(self, **_ignored) -> str:
        return self.status()

    def peer_status(self, *, peer_id: str = "", **_ignored) -> str:
        tenant = self._tenant()
        peers = tenant.placement_peers
        if peer_id:
            if peer_id not in peers:
                raise RengloOpsError(f"no peer {peer_id} in placement.peers")
            return f"{peer_id}: function app\n"
        if not peers:
            return "no peers\n"
        return "".join(f"{name}: function app\n" for name in sorted(peers))

    def grant_developer(self, principal: str) -> str:
        from renglo_ops.azure.azcli import run_az

        tenant = self._tenant()
        info = account()
        subscription = str(info["id"])
        suffix = subscription_suffix(subscription)
        group = f"rg-{tenant.name}"
        compact = tenant.name.replace("-", "").lower()
        cosmos = f"{tenant.name}-{suffix}"
        storage = f"{compact[:16]}{suffix}"
        foundry = f"{compact[:16]}-ai-{suffix}"
        scope = f"/subscriptions/{subscription}/resourceGroups/{group}"
        run_az(
            [
                "role",
                "assignment",
                "create",
                "--assignee-object-id",
                principal,
                "--assignee-principal-type",
                "User",
                "--role",
                "Reader",
                "--scope",
                scope,
            ]
        )
        run_az(
            [
                "cosmosdb",
                "sql",
                "role",
                "assignment",
                "create",
                "--account-name",
                cosmos,
                "--resource-group",
                group,
                "--scope",
                "/",
                "--principal-id",
                principal,
                "--role-definition-name",
                "Cosmos DB Built-in Data Contributor",
            ]
        )
        blob = f"{scope}/providers/Microsoft.Storage/storageAccounts/{storage}"
        run_az(
            [
                "role",
                "assignment",
                "create",
                "--assignee-object-id",
                principal,
                "--assignee-principal-type",
                "User",
                "--role",
                "Storage Blob Data Contributor",
                "--scope",
                blob,
            ]
        )
        ai_scope = f"{scope}/providers/Microsoft.CognitiveServices/accounts/{foundry}"
        run_az(
            [
                "role",
                "assignment",
                "create",
                "--assignee-object-id",
                principal,
                "--assignee-principal-type",
                "User",
                "--role",
                "Cognitive Services User",
                "--scope",
                ai_scope,
            ],
            check=False,
        )
        return (
            f"Granted {principal} Reader on {group}, Cosmos DB Built-in Data Contributor on {cosmos}, "
            f"Storage Blob Data Contributor on {storage}."
        )

    def apply_auth(self, *, tenant_id: str, google_client_id: str = "", google_client_secret: str = "", okta_issuer: str = "", okta_client_id: str = "", okta_client_secret: str = "") -> int:
        import sys

        from renglo_ops.azure import external_idp

        argv = [
            "external_idp",
            "--az",
            "az",
            "--tenant-id",
            tenant_id,
            "--env-name",
            self._tenant().name,
        ]
        if google_client_id:
            argv.extend(["--google-client-id", google_client_id, "--google-client-secret", google_client_secret])
        if okta_issuer:
            argv.extend(
                [
                    "--okta-issuer",
                    okta_issuer,
                    "--okta-client-id",
                    okta_client_id,
                    "--okta-client-secret",
                    okta_client_secret,
                ]
            )
        previous = sys.argv
        sys.argv = argv
        try:
            external_idp.main()
        finally:
            sys.argv = previous
        return 0

    def release_hub(self, *, dry_run: bool = False, **_ignored) -> int:
        from renglo_ops.azure.release import release_hub

        release_hub(env_name=self._tenant().name, workspace=self.workspace, dry_run=dry_run)
        return 0

    def release_console(self, *, dry_run: bool = False, **_ignored) -> int:
        from renglo_ops.azure.release import release_console

        tenant = self._tenant()
        info = {"id": "0" * 32} if dry_run else account()
        release_console(
            env_name=tenant.name,
            workspace=self.workspace,
            suffix=subscription_suffix(str(info["id"])),
            dry_run=dry_run,
        )
        return 0

    def release_peer(self, *, peer_id: str, dry_run: bool = False, **_ignored) -> int:
        from renglo_ops.azure.release import release_peer

        tenant = self._tenant()
        info = {"id": "0" * 32} if dry_run else account()
        release_peer(
            env_name=tenant.name,
            workspace=self.workspace,
            peer_id=peer_id,
            placement=tenant.placement_peers,
            suffix=subscription_suffix(str(info["id"])),
            dry_run=dry_run,
        )
        return 0

    def registry_deploy(self, *, registry=None, registry_path=None, dry_run: bool = False, **_ignored) -> int:
        from renglo_ops.azure.registry import deploy_feed
        from renglo_ops.model.registry import load_registry

        chosen = registry or load_registry(registry_path)
        result = deploy_feed(chosen, dry_run=dry_run)
        print(result)
        return 0

    def registry_show(self, *, registry, **_ignored) -> str:
        from renglo_ops.azure.registry import feed_endpoints

        endpoints = feed_endpoints(registry)
        return f"python: {endpoints['python']}\nnpm: {endpoints['npm']}\n"

    def registry_check(self, **_ignored):
        raise NotImplementedError("No registry check for cloud 'azure'")

    def email_sender(self, **_ignored) -> str:
        _unsupported("email")

    def email_verify(self, **_ignored) -> str:
        _unsupported("email")

    def email_allow(self, **_ignored) -> str:
        _unsupported("email")

    def email_allow_status(self, **_ignored) -> str:
        _unsupported("email")

    def admin_create(self, **_ignored) -> str:
        _unsupported("admin")

    def admin_show(self, **_ignored) -> str:
        _unsupported("admin")

    def webhook_status(self, **_ignored) -> str:
        _unsupported("webhook")

    def webhook_stage(self, **_ignored) -> str:
        _unsupported("webhook")

    def webhook_unstage(self, **_ignored) -> str:
        _unsupported("webhook")

    def state_live(self, **_ignored) -> str:
        _unsupported("state live")

    def invite(self, **_ignored) -> str:
        _unsupported("user invite")

    def check_account(self, account_id: str) -> None:
        account = str(account_id or "").strip()
        if not account:
            return
        compact = account.replace("-", "")
        if len(compact) != 32 or any(char not in "0123456789abcdefABCDEF" for char in compact):
            raise RengloOpsError("azure subscription id must be a guid (--account)")

    def tooling(self) -> list[tuple[str, bool, str]]:
        import shutil

        az = shutil.which("az")
        bicep = shutil.which("bicep")
        return [
            ("Azure CLI", bool(az), az or "not on PATH"),
            ("Bicep CLI", bool(bicep), bicep or "not on PATH"),
        ]
