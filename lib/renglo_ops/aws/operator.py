"""AWS operator. OperatorSession remains the ultrahost session. CLI verbs call commands."""

from __future__ import annotations

from renglo_ops.aws import commands
from renglo_ops.session import OperatorSession


class AwsOperator(OperatorSession):
    cloud = "aws"

    def deploy_hub(self, **kwargs) -> int:
        return commands.deploy_hub(**kwargs)

    def deploy_peer(self, **kwargs) -> int:
        return commands.deploy_peer(**kwargs)

    def registry_deploy(self, **kwargs) -> int:
        return commands.registry_deploy(**kwargs)

    def registry_show(self, **kwargs) -> str:
        return commands.registry_show(**kwargs)

    def registry_check(self, **kwargs) -> tuple[str, bool]:
        return commands.registry_check(**kwargs)

    def hub_status(self, **kwargs) -> str:
        return commands.hub_status(**kwargs)

    def destroy_hub(self, **kwargs) -> int:
        return commands.destroy_hub(**kwargs)

    def bootstrap_account(self, **kwargs) -> int:
        return commands.bootstrap_account(**kwargs)

    def peer_status(self, **kwargs) -> str:
        return commands.peer_status(**kwargs)

    def destroy_peer(self, **kwargs) -> int:
        return commands.destroy_peer(**kwargs)

    def state_live(self, **kwargs) -> str:
        return commands.state_live(**kwargs)

    def status_report(self, **kwargs) -> str:
        return commands.status_report(**kwargs)

    def email_sender(self, **kwargs) -> str:
        return commands.email_sender(**kwargs)

    def email_verify(self, **kwargs) -> str:
        return commands.email_verify(**kwargs)

    def email_allow(self, **kwargs) -> str:
        return commands.email_allow(**kwargs)

    def email_allow_status(self, **kwargs) -> str:
        return commands.email_allow_status(**kwargs)

    def admin_create(self, **kwargs) -> str:
        return commands.admin_create(**kwargs)

    def admin_show(self, **kwargs) -> str:
        return commands.admin_show(**kwargs)

    def webhook_status(self, **kwargs) -> str:
        return commands.webhook_status(**kwargs)

    def webhook_stage(self, **kwargs) -> str:
        return commands.webhook_stage(**kwargs)

    def webhook_unstage(self, **kwargs) -> str:
        return commands.webhook_unstage(**kwargs)

    def invite(self, **kwargs) -> str:
        return commands.invite_user(**kwargs)

    def local_config_files(self, *, tenant, profile: str, region: str, apply: bool, dry_run: bool) -> dict[str, str]:
        from renglo.state import local_config

        return local_config(tenant, profile=profile, region=region, apply=apply, dry_run=dry_run)

    def cloudformation(self, profile: str, region: str):
        return commands.cloudformation(profile, region)

    def ssm(self, profile: str, region: str):
        return commands.ssm(profile, region)

    def timeseries_table(self, profile: str, region: str, table_name: str) -> tuple[str, str]:
        return commands.timeseries_table(profile, region, table_name)

    def caller_identity(self, profile: str) -> tuple[bool, str, str]:
        return commands.caller_identity(profile)

    def check_account(self, account_id: str) -> None:
        account = str(account_id or "").strip()
        if not account:
            return
        if len(account) != 12 or not account.isdigit():
            from renglo_ops.model.errors import RengloOpsError

            raise RengloOpsError("aws account id must be 12 digits (--account)")

    def tooling(self) -> list[tuple[str, bool, str]]:
        import shutil

        rows: list[tuple[str, bool, str]] = []
        try:
            import aws_cdk  # noqa: F401

            rows.append(("CDK Python libraries", True, "installed"))
        except Exception as exc:
            rows.append(
                (
                    "CDK Python libraries",
                    False,
                    f"not installed ({exc.__class__.__name__}); re-run setup_venv.sh",
                )
            )
        cdk_cli = shutil.which("cdk")
        rows.append(("CDK CLI", bool(cdk_cli), cdk_cli or "not on PATH; re-run setup_venv.sh"))
        aws_cli = shutil.which("aws")
        rows.append(
            (
                "AWS CLI",
                bool(aws_cli),
                aws_cli or "not on PATH; profile checks and deploys need it",
            )
        )
        return rows

    def release_hub(self, **_kwargs) -> int:
        raise NotImplementedError("No release_hub for cloud 'aws'. The BOM workflow releases the hub.")

    def release_console(self, **_kwargs) -> int:
        raise NotImplementedError("No release_console for cloud 'aws'. The BOM workflow releases the console.")

    def release_peer(self, **_kwargs) -> int:
        raise NotImplementedError("No release_peer for cloud 'aws'. The BOM workflow releases peers.")

    def grant_developer(self, *_args, **_kwargs) -> str:
        raise NotImplementedError("No grant_developer for cloud 'aws'. Use the installer role.")

    def apply_auth(self, **_kwargs) -> int:
        raise NotImplementedError("No apply_auth for cloud 'aws'. Cognito providers deploy with stack A.")
