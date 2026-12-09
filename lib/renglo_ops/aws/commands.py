"""AWS CLI actions. boto3 and the CDK CLI stay in this module."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from renglo_ops.model.errors import RengloOpsError
from renglo_ops.model.local import refuse_tool_output, workspace_root


def session(profile: str, region: str):
    import boto3

    kwargs: dict[str, str] = {}
    if profile:
        kwargs["profile_name"] = profile
    if region:
        kwargs["region_name"] = region
    return boto3.Session(**kwargs)


def require_named_profile(profile: str, *, verb: str) -> str:
    chosen = profile.strip()
    if not chosen or chosen == "default":
        raise RengloOpsError(
            f"Refusing {verb} without a named AWS profile.\n"
            "  The default profile is never used.\n"
            "  Set profile in .renglo/local.yaml or pass --profile <name>."
        )
    return chosen


def run_cdk(
    module: str,
    *,
    profile: str,
    region: str,
    extra_env: dict[str, str],
    dry_run: bool,
    stacks: list[str] | None = None,
) -> int:
    chosen = profile.strip() if dry_run else require_named_profile(profile, verb="deploy")
    chosen_region = region.strip()
    if not chosen_region:
        raise RengloOpsError(
            "Refusing to deploy without a region from .renglo/local.yaml.\n"
            "  The default AWS profile is never used."
        )
    root = workspace_root(Path.cwd())
    outdir = root / ".renglo" / "cdk.out"
    refuse_tool_output(outdir)
    env = os.environ.copy()
    env.pop("AWS_DEFAULT_PROFILE", None)
    env["AWS_PROFILE"] = chosen
    env["AWS_REGION"] = chosen_region
    env["AWS_DEFAULT_REGION"] = chosen_region
    env["CDK_DEFAULT_REGION"] = chosen_region
    env.setdefault("RENGLO_WORKSPACE", str(root))
    env.update(extra_env)
    venv_cdk = Path(sys.executable).resolve().parent / "cdk"
    cdk = str(venv_cdk) if venv_cdk.is_file() else (shutil.which("cdk") or "cdk")
    deploy = [
        cdk,
        "deploy",
        "--profile",
        chosen,
        "--region",
        chosen_region,
        "--app",
        f"{shlex.quote(sys.executable)} -m {module}",
        "--output",
        str(outdir),
        "--require-approval",
        "broadening",
    ]
    if stacks:
        deploy.extend(stacks)
    else:
        deploy.append("--all")
    print(" ".join(deploy))
    if dry_run:
        return 0
    outdir.mkdir(parents=True, exist_ok=True)
    return subprocess.run(deploy, env=env, cwd=root).returncode


def deploy_hub(*, tenant, profile: str, region: str, stack: str, dry_run: bool) -> int:
    from renglo.operate import hub_stack_name, parse_stacks
    from renglo_ops.target_role import ensure_bootstrap_policies

    names = [hub_stack_name(tenant.name, part) for part in parse_stacks(stack)]
    chosen = profile.strip() if dry_run else require_named_profile(profile, verb="deploy")
    account = tenant.primary_account()
    if not dry_run and account.id:
        current = session(chosen, region)
        for line in ensure_bootstrap_policies(
            current.client("iam"),
            env_name=tenant.name,
            account_id=account.id,
            region=region,
            email_from=tenant.email_from,
            email_identity=tenant.email_identity,
            namespace=tenant.namespace,
        ):
            print(line)
    return run_cdk(
        "renglo_ops.cdk.hub",
        profile=chosen,
        region=region,
        extra_env={
            "RENGLO_TENANT": str(tenant.path),
            "RENGLO_CREATE_INSTALLER_ROLE": "true",
        },
        dry_run=dry_run,
        stacks=names,
    )


def deploy_peer(*, tenant, profile: str, region: str, peer_id: str, dry_run: bool) -> int:
    extra = {"RENGLO_TENANT": str(tenant.path)}
    if peer_id:
        extra["PEER_ID"] = peer_id
    return run_cdk(
        "renglo_ops.cdk.peer",
        profile=profile,
        region=region,
        extra_env=extra,
        dry_run=dry_run,
    )


def registry_deploy(*, registry_path: Path, profile: str, region: str, dry_run: bool) -> int:
    return run_cdk(
        "renglo_ops.cdk.registry",
        profile=require_named_profile(profile, verb="deploy"),
        region=region,
        extra_env={"RENGLO_REGISTRY": str(registry_path)},
        dry_run=dry_run,
    )


def registry_show(*, registry, profile: str, region: str) -> str:
    from renglo.operate import format_registry_show

    chosen = require_named_profile(profile, verb="show")
    current = session(chosen, region)
    resolved = region or current.region_name or "us-east-1"
    account = current.client("sts").get_caller_identity()["Account"]
    return format_registry_show(
        registry,
        current.client("cloudformation"),
        account_id=str(account),
        region=resolved,
        profile=chosen,
    )


def registry_check(*, registry, profile: str, region: str, package: str, version: str, fmt: str) -> tuple[str, bool]:
    from renglo.operate import format_registry_check

    chosen = require_named_profile(profile, verb="check")
    current = session(chosen, region)
    resolved = region or current.region_name or "us-east-1"
    account = current.client("sts").get_caller_identity()["Account"]
    return format_registry_check(
        registry,
        current.client("codeartifact"),
        package=package,
        version=version,
        fmt=fmt,
        account_id=str(account),
        region=resolved,
    )


def hub_status(*, tenant, profile: str, region: str, stack: str) -> str:
    from renglo.operate import format_hub_status, parse_stacks

    which = parse_stacks(stack)
    return format_hub_status(tenant, session(profile, region).client("cloudformation"), which)


def destroy_hub(*, tenant, profile: str, region: str, stack: str, dry_run: bool, yes: bool) -> int:
    from renglo.operate import delete_stacks, hub_stack_name, parse_stacks, refuse_destroy_a_while_b_exists

    if not yes and not dry_run:
        raise RengloOpsError("pass --yes to destroy a stack")
    which = parse_stacks(stack, default_both=False)
    current = session(profile, region).client("cloudformation")
    refuse_destroy_a_while_b_exists(current, tenant.name, which)
    names = [hub_stack_name(tenant.name, part) for part in reversed(which)]
    if dry_run:
        for name in names:
            print(f"delete {name}")
        return 0
    for line in delete_stacks(current, names):
        print(line)
    return 0


def bootstrap_account(*, tenant, profile: str, region: str, dry_run: bool) -> int:
    from renglo_ops.target_role import (
        bootstrap_arguments,
        ensure_bootstrap_policies,
        failed_toolkit_status,
        toolkit_stack_name,
    )

    chosen = require_named_profile(profile, verb="bootstrap")
    account = tenant.primary_account()
    if not account.id:
        raise RengloOpsError("accounts.staging.id is empty")
    if not region:
        raise RengloOpsError(
            "Refusing to bootstrap without a region from .renglo/local.yaml.\n"
            "  The default AWS profile is never used."
        )
    cdk = shutil.which("cdk") or "cdk"
    root = tenant.path.parent if tenant.path is not None else Path.cwd()
    command = [
        cdk,
        "bootstrap",
        "--profile",
        chosen,
        "--region",
        region,
        *bootstrap_arguments(root, tenant.name, account.id),
        f"aws://{account.id}/{region}",
    ]
    print(" ".join(command))
    if dry_run:
        return 0
    current = session(chosen, region)
    for line in ensure_bootstrap_policies(
        current.client("iam"),
        env_name=tenant.name,
        account_id=account.id,
        region=region,
        email_from=tenant.email_from,
        email_identity=tenant.email_identity,
        namespace=tenant.namespace,
    ):
        print(line)
    cloudformation = current.client("cloudformation")
    stack_name = toolkit_stack_name(tenant.name)
    try:
        described = cloudformation.describe_stacks(StackName=stack_name)
    except Exception as exc:
        code = ""
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            code = str((response.get("Error") or {}).get("Code") or "")
        message = str(exc)
        if code in {"ValidationError", "ClientError"} or "does not exist" in message:
            described = None
        else:
            raise
    if described is not None:
        status = str(described["Stacks"][0].get("StackStatus") or "")
        if failed_toolkit_status(status):
            print(f"deleting failed toolkit stack {stack_name} ({status})")
            cloudformation.delete_stack(StackName=stack_name)
            cloudformation.get_waiter("stack_delete_complete").wait(
                StackName=stack_name,
                WaiterConfig={"Delay": 5, "MaxAttempts": 60},
            )
    env = os.environ.copy()
    env.pop("AWS_DEFAULT_PROFILE", None)
    env["AWS_PROFILE"] = chosen
    env["AWS_REGION"] = region
    env["AWS_DEFAULT_REGION"] = region
    env["CDK_DEFAULT_REGION"] = region
    return subprocess.run(command, env=env).returncode


def peer_status(*, tenant, profile: str, region: str, peer_id: str) -> str:
    from renglo.operate import format_peer_status

    return format_peer_status(tenant, session(profile, region).client("cloudformation"), peer_id)


def destroy_peer(*, tenant, profile: str, region: str, peer_id: str, dry_run: bool, yes: bool) -> int:
    from renglo.operate import delete_stacks
    from renglo_ops.release.peers import peer_stack_name

    if not yes and not dry_run:
        raise RengloOpsError("pass --yes to destroy a peer")
    if not peer_id:
        raise RengloOpsError("pass --peer-id")
    if peer_id not in tenant.placement_peers:
        raise RengloOpsError(f"no peer {peer_id} in placement.peers")
    name = peer_stack_name(tenant.name, peer_id)
    if dry_run:
        print(f"delete {name}")
        return 0
    for line in delete_stacks(session(profile, region).client("cloudformation"), [name]):
        print(line)
    return 0


def state_live(*, tenant, profile: str, region: str) -> str:
    from renglo.operate import format_state_live

    return format_state_live(session(profile, region).client("ssm"), tenant.name)


def status_report(*, tenant, profile: str, region: str, live: bool) -> str:
    from renglo.operate import format_live_status, format_status_urls

    lines = [
        f"name: {tenant.name}",
        f"github: {tenant.github_repo}",
        f"platform: {tenant.platform or '(unset)'}",
        f"release: bom {tenant.release_bom or '-'}  console {tenant.release_console or '-'}",
    ]
    for key, account in tenant.accounts.items():
        state = "enabled" if account.enabled else "disabled"
        lines.append(f"account {key}: {account.id or '(no id)'} {account.region} {state}")
    lines.append(f"profile: {profile or '(unset)'}")
    if profile and region:
        lines.append(f"region: {region}")
    text = "\n".join(lines) + "\n"
    ssm_client = None
    current = None
    if profile:
        current = session(profile, region or tenant.primary_account().region)
        ssm_client = current.client("ssm")
    text += format_status_urls(ssm_client, tenant.name)
    if live:
        if current is None:
            current = session(profile, region or tenant.primary_account().region)
        text += format_live_status(tenant, current.client("cloudformation"), current.client("ssm"))
    return text


def email_sender(*, tenant, profile: str, region: str) -> str:
    from renglo.operate import identity_status, ses_account
    from renglo_ops.target_role import domain_identity_name

    current = session(profile, region)
    sender = tenant.email_from
    identity = tenant.email_from
    if tenant.email_identity == "domain":
        identity = domain_identity_name(tenant.email_from)
    sandbox, mode = ses_account(current.client("sesv2"))
    status = identity_status(current.client("ses"), identity)
    return (
        f"from: {sender}  identity: {identity}  "
        f"verification: {status}  sandbox: {sandbox}  mode: {mode}"
    )


def email_verify(*, tenant, profile: str, region: str) -> str:
    from renglo.operate import verify_sender

    return verify_sender(session(profile, region).client("ses"), tenant)


def email_allow(*, profile: str, region: str, address: str) -> str:
    from renglo.operate import allow_recipient

    current = session(profile, region)
    return allow_recipient(current.client("ses"), current.client("sesv2"), address)


def email_allow_status(*, profile: str, region: str) -> str:
    from renglo.operate import list_identities, ses_account

    current = session(profile, region)
    sandbox, mode = ses_account(current.client("sesv2"))
    lines = [f"sandbox: {sandbox}  mode: {mode}"]
    for name, kind, status in list_identities(current.client("ses")):
        lines.append(f"  {name:<40} {kind:<8} {status}")
    return "\n".join(lines)


def admin_create(*, tenant, profile: str, region: str, email: str, console: str) -> str:
    from renglo.operate import admin_setup_url, cognito_admin_create, console_base, platform_vars

    current = session(profile, region)
    stage = "staging" if console == "staging" else "production"
    vars_block = platform_vars(current.client("ssm"), tenant.name, stage)
    pool = vars_block.get("COGNITO_USERPOOL_ID") or ""
    if not pool:
        raise RengloOpsError(f"COGNITO_USERPOOL_ID is missing from platform-vars/{stage}")
    action = cognito_admin_create(current.client("cognito-idp"), pool, email)
    return action + "\n" + admin_setup_url(console_base(vars_block, console), email)


def admin_show(*, tenant, profile: str, region: str, email: str, console: str) -> str:
    from renglo.operate import cognito_admin_show, platform_vars

    current = session(profile, region)
    stage = "staging" if console == "staging" else "production"
    vars_block = platform_vars(current.client("ssm"), tenant.name, stage)
    pool = vars_block.get("COGNITO_USERPOOL_ID") or ""
    if not pool:
        raise RengloOpsError(f"COGNITO_USERPOOL_ID is missing from platform-vars/{stage}")
    return cognito_admin_show(current.client("cognito-idp"), pool, email)


def webhook_status(*, tenant, profile: str, region: str) -> str:
    from renglo.webhook import format_webhook_report

    current = session(profile, region)
    return format_webhook_report(
        current.client("events"),
        tenant.name,
        lambda_client=current.client("lambda"),
        apigw=current.client("apigatewayv2"),
    )


def webhook_stage(*, tenant, profile: str, region: str, portfolio: str) -> str:
    from renglo.operate import platform_vars
    from renglo.webhook import stage_portfolio

    current = session(profile, region)
    staging = platform_vars(current.client("ssm"), tenant.name, "staging")
    production = platform_vars(current.client("ssm"), tenant.name, "production")
    return stage_portfolio(
        current.client("events"),
        env_name=tenant.name,
        portfolio=portfolio,
        staging_base_url=staging.get("BASE_URL") or "",
        role_arn=production.get("ROLE_ARN") or staging.get("ROLE_ARN") or "",
    )


def webhook_unstage(*, tenant, profile: str, region: str, portfolio: str) -> str:
    from renglo.webhook import unstage_portfolio

    current = session(profile, region)
    return unstage_portfolio(current.client("events"), env_name=tenant.name, portfolio=portfolio)


def invite_user(*, tenant, profile: str, region: str, email: str, team: str, portfolio: str, api_url: str, token: str, admin_email: str, admin_password: str) -> str:
    from renglo.operate import cognito_id_token, invite_user as post_invite, platform_vars

    current = session(profile, region)
    vars_block = platform_vars(current.client("ssm"), tenant.name, "production")
    api = api_url or vars_block.get("BASE_URL") or ""
    if not api:
        raise RengloOpsError("pass --api-url or deploy so BASE_URL is in platform-vars")
    if not token:
        if not admin_email or not admin_password:
            raise RengloOpsError("pass --token, or --admin-email and --admin-password")
        client_id = vars_block.get("COGNITO_APP_CLIENT_ID") or ""
        if not client_id:
            raise RengloOpsError("COGNITO_APP_CLIENT_ID is missing from platform-vars/production")
        token = cognito_id_token(current.client("cognito-idp"), client_id, admin_email, admin_password)
    return post_invite(api, token, email, team, portfolio)


def cloudformation(profile: str, region: str):
    return session(profile, region).client("cloudformation")


def ssm(profile: str, region: str):
    return session(profile, region).client("ssm")


def timeseries_table(profile: str, region: str, table_name: str) -> tuple[str, str]:
    client = session(profile, region).client("dynamodb")
    try:
        client.describe_table(TableName=table_name)
    except Exception as exc:
        code = ""
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            code = str((response.get("Error") or {}).get("Code") or "")
        if code == "ResourceNotFoundException" or "ResourceNotFoundException" in type(exc).__name__:
            return "missing", table_name
        text = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else exc.__class__.__name__
        return "error", text
    return "ok", table_name


def caller_identity(profile: str) -> tuple[bool, str, str]:
    import json

    aws = shutil.which("aws")
    if not aws:
        return False, "", "aws CLI not on PATH"
    command = [aws, "sts", "get-caller-identity", "--output", "json"]
    if profile:
        command.extend(["--profile", profile])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return False, "", "timed out calling sts get-caller-identity"
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "sts get-caller-identity failed").strip()
        return False, "", err.splitlines()[0][:200]
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False, "", "could not parse sts response"
    account = str(data.get("Account") or "").strip()
    if not account:
        return False, "", "sts response missing Account"
    arn = str(data.get("Arn") or "").strip()
    return True, account, arn or account
