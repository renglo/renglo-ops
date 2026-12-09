"""renglo command. CDK is imported only by the stack modules, not here."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from renglo.help import render
from renglo_ops.model.errors import RengloOpsError
from renglo_ops.model.local import find_local, load_local, refuse_tool_output, workspace_root
from renglo_ops.model.registry import load_registry
from renglo_ops.model.tenant import (
    Account,
    Tenant,
    dump_tenant,
    find_tenant_file,
    load_tenant,
    tenant_from_dict,
    tenant_to_dict,
)


def _die(exc: RengloOpsError) -> None:
    print(str(exc), file=sys.stderr)
    raise SystemExit(2)


def _tenant_from_env():
    raw = os.environ.get("RENGLO_TENANT", "").strip()
    path = Path(raw).expanduser().resolve() if raw else find_tenant_file(Path.cwd())
    return load_tenant(path)


def _profile_region() -> tuple[str, str]:
    local_path = find_local(Path.cwd())
    local = load_local(local_path) if local_path else None
    profile = os.environ.get("AWS_PROFILE", "").strip() or (local.profile if local else "")
    region = os.environ.get("AWS_REGION", "").strip() or (local.region if local else "")
    return profile, region


def _open():
    """Operator for CLOUD. The tenant checkout is the workspace when it is already known."""
    from renglo_ops.cloud.select import open_operator

    try:
        tenant = _tenant_from_env()
    except RengloOpsError:
        tenant = None
    if tenant is not None and tenant.path is not None:
        return open_operator(tenant.path.parent)
    return open_operator(workspace_root(Path.cwd()))


def _cred(args: argparse.Namespace | None) -> tuple:
    tenant = _tenant_from_env()
    profile, region = _profile_region()
    if args is not None:
        profile = getattr(args, "profile", "") or profile
        region = getattr(args, "region", "") or region
    region = (region or tenant.primary_account().region).strip()
    return tenant, profile, region


def _cmd_doctor() -> int:
    from renglo.doctor import doctor_exit_code, format_doctor, run_doctor

    checks = run_doctor(Path.cwd())
    print(format_doctor(checks), end="")
    return doctor_exit_code(checks)


def _cmd_status(args: argparse.Namespace | None = None) -> int:
    tenant, profile, region = _cred(args)
    live = bool(args is not None and getattr(args, "live", False))
    print(
        _open().status_report(tenant=tenant, profile=profile, region=region, live=live),
        end="",
    )
    return 0


def _cmd_show() -> int:
    import json

    tenant = _tenant_from_env()
    print(json.dumps(tenant_to_dict(tenant), indent=2))
    return 0


def _cmd_local_config(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    written = _open().local_config_files(
        tenant=tenant,
        profile=profile,
        region=args.region or region,
        apply=args.apply,
        dry_run=args.dry_run,
    )
    for key, value in written.items():
        print(f"{key}: {value}")
    return 0


def _ask(label: str, *, default: str, interactive: bool) -> str:
    if not interactive:
        return default
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{label}{suffix}: ").strip()
    except EOFError:
        return default
    return answer or default


def _platform_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    for dist in ("renglo-ops", "renglo"):
        try:
            return version(dist)
        except PackageNotFoundError:
            continue
    return "0.1.0"


def _looks_like_bom(path: Path) -> bool:
    return (path / "renglo.yaml").is_file() or (path / "bom").is_dir()


def _bom_default(here: Path, repo: str) -> Path:
    """Where the BOM checkout is, guessed from the directory you ran the command in."""
    from renglo_ops.model.local import is_tool_checkout

    name = repo.split("/")[-1].strip() or "bom"
    if _looks_like_bom(here) and not is_tool_checkout(here):
        return here
    if is_tool_checkout(here):
        return here.parent / name
    if (here / name).is_dir():
        return here / name
    if (here / "ops").is_dir():
        return here / "ops" / name
    return here / name


def _clone_bom(repo: str, dest: Path) -> bool:
    """Best effort: the BOM repo usually exists on GitHub before this command runs."""
    url = f"https://github.com/{repo}.git"
    print(f"cloning {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cloned = subprocess.run(["git", "clone", "--quiet", url, str(dest)])
    if cloned.returncode == 0:
        return True
    print(f"could not clone {url}; creating {dest} locally instead")
    return False


def _is_placeholder(path: Path) -> bool:
    """The example-bom template ships a renglo.yaml nobody has filled in yet."""
    try:
        tenant = load_tenant(path)
    except RengloOpsError:
        return True
    return "CHANGE_ME" in f"{tenant.name} {tenant.github_repo}".upper()


def _local_workspace_for_bom(bom_root: Path) -> Path:
    """Where .renglo/local.yaml belongs: product workspace root, else BOM parent."""
    for candidate in [bom_root, *bom_root.parents]:
        if (candidate / "console").is_dir() and (candidate / "dev").is_dir():
            return candidate
    return bom_root.parent


def _ensure_ignored(workspace: Path) -> None:
    """.renglo/ holds machine state. Keep it out of whatever repo owns the workspace."""
    if not (workspace / ".git").exists():
        return
    path = workspace / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if any(line.strip().rstrip("/") == ".renglo" for line in text.splitlines()):
        return
    separator = "" if not text or text.endswith("\n") else "\n"
    path.write_text(f"{text}{separator}.renglo/\n", encoding="utf-8")
    print(f"added .renglo/ to {path}")


def _cmd_config_init(args: argparse.Namespace) -> int:
    interactive = not args.no_input and sys.stdin.isatty()
    here = Path.cwd().resolve()

    name = args.name or _ask("Environment name", default="", interactive=interactive)
    if not name:
        raise RengloOpsError("environment name is required (--name)")
    repo = args.github_repo or _ask(
        "BOM repository on GitHub (ORG/REPO)",
        default=_origin_slug(here),
        interactive=interactive,
    )
    owner, _, repo_name = repo.partition("/")
    if not owner.strip() or not repo_name.strip():
        raise RengloOpsError("github repo must be ORG/REPO (--github-repo)")
    email_from = args.email_from or _ask(
        "System email address", default="", interactive=interactive
    )
    if not email_from:
        raise RengloOpsError("sender address is required (--email-from)")
    identity = args.email_identity or _ask(
        "System email identity type, email or domain", default="email", interactive=interactive
    )
    from renglo_ops.cloud.select import cloud_name, open_operator

    cloud = cloud_name()
    if cloud == "azure":
        account = args.account or _ask(
            "Azure subscription id, blank to fill in later",
            default="",
            interactive=interactive,
        )
    else:
        account = args.account or _ask(
            "AWS account id, blank to fill in later", default="", interactive=interactive
        )
    open_operator(here).check_account(account)
    if cloud == "azure":
        region = args.region or _ask("Azure location", default="eastus", interactive=interactive)
        profile = ""
    else:
        region = args.region or _ask("AWS region", default="us-east-1", interactive=interactive)
        profile = args.profile or os.environ.get("AWS_PROFILE", "").strip()
        profile = _ask(
            "AWS CLI profile on this machine, blank to decide later",
            default=profile,
            interactive=interactive,
        )

    platform = _platform_version()
    tenant = Tenant(
        name=name,
        github_repo=repo,
        email_from=email_from,
        email_identity=identity,
        platform=platform,
        accounts={
            "staging": Account(id=account, region=region, enabled=True),
            "production": Account(id="", region=region, enabled=False),
        },
        release_bom="0.1.0",
        release_console="0.1.0",
        cloud=cloud,
    )
    document = tenant_to_dict(tenant)
    tenant_from_dict(document)

    bom_root = (
        Path(args.bom).expanduser().resolve() if args.bom else _bom_default(here, repo)
    )
    tenant_path = bom_root / "renglo.yaml"
    refuse_tool_output(tenant_path)
    if not bom_root.exists() and interactive:
        _clone_bom(repo, bom_root)
    if tenant_path.exists() and not args.force and not _is_placeholder(tenant_path):
        raise RengloOpsError(
            f"{tenant_path} already describes an environment. Pass --force to replace it"
        )
    bom_root.mkdir(parents=True, exist_ok=True)
    tenant_path.write_text(dump_tenant(tenant), encoding="utf-8")
    print(f"wrote {tenant_path}")

    local_workspace = _local_workspace_for_bom(bom_root)
    local_path = local_workspace / ".renglo" / "local.yaml"
    try:
        target = str(bom_root.relative_to(local_workspace))
    except ValueError:
        target = str(bom_root)
    if local_path.exists() and not args.force:
        print(f"kept {local_path}")
    else:
        refuse_tool_output(local_path)
        lines = [f"tenant: {target}"]
        if profile:
            lines.append(f"profile: {profile}")
        lines.append(f"region: {region}")
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {local_path}")
        _ensure_ignored(local_workspace)

    if not account:
        kind = "subscription id" if cloud == "azure" else "account id"
        print(f"accounts.staging.id is empty. Fill in the {kind} before you deploy.")
    print("")
    print("Done. This shell, and every new one:")
    print(f"  source {_venv_activate()}")
    print("  renglo status")
    return 0


def _venv_activate() -> str:
    """The activate script of the venv running this command, for the closing hint."""
    prefix = Path(sys.prefix)
    activate = prefix / "bin" / "activate"
    if not activate.is_file():
        return "<renglo-ops>/.venv/bin/activate"
    try:
        return str(activate.relative_to(Path.cwd()))
    except ValueError:
        return str(activate)


def _cmd_check() -> int:
    tenant = _tenant_from_env()
    if tenant.path is None:
        print("ok")
        return 0
    root = tenant.path.parent
    slug = _origin_slug(root)
    if slug and slug != tenant.github_repo:
        print(f"github.repo is {tenant.github_repo} but origin is {slug}", file=sys.stderr)
        return 1
    print(f"ok {tenant.name} {tenant.github_repo}")
    return 0


def _origin_slug(root: Path) -> str:
    if not (root / ".git").exists():
        return ""
    result = subprocess.run(
        ["git", "-C", str(root), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return ""
    url = result.stdout.strip()
    if url.endswith(".git"):
        url = url[:-4]
    if ":" in url and "@" in url and "github.com" in url:
        return url.split(":", 1)[1]
    if "github.com/" in url:
        return url.split("github.com/", 1)[1]
    return ""


def _cmd_stack(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    return _open().deploy_hub(
        tenant=tenant,
        profile=profile,
        region=region,
        stack=args.stack,
        dry_run=args.dry_run,
    )


def _cmd_peer(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    return _open().deploy_peer(
        tenant=tenant,
        profile=profile,
        region=region,
        peer_id=args.peer_id or "",
        dry_run=args.dry_run,
    )


def _resolve_registry_path(raw: str) -> Path:
    registry = (raw or "").strip() or os.environ.get("RENGLO_REGISTRY", "").strip()
    if not registry:
        local_path = find_local(Path.cwd())
        if local_path:
            registry = load_local(local_path).registry.strip()
    if not registry:
        raise RengloOpsError(
            "pass --registry PATH or set registry in .renglo/local.yaml"
        )
    return Path(registry).expanduser().resolve()


def _cmd_registry_deploy(args: argparse.Namespace) -> int:
    _tenant, profile, region = _cred(args)
    return _open().registry_deploy(
        registry_path=_resolve_registry_path(args.registry),
        profile=profile,
        region=region,
        dry_run=args.dry_run,
    )


def _cmd_registry_show(args: argparse.Namespace) -> int:
    _tenant, profile, region = _cred(args)
    registry = load_registry(_resolve_registry_path(args.registry))
    print(_open().registry_show(registry=registry, profile=profile, region=region), end="")
    return 0


def _cmd_registry_check(args: argparse.Namespace) -> int:
    profile = (getattr(args, "profile", "") or "").strip()
    region = (getattr(args, "region", "") or "").strip()
    try:
        _tenant, profile, region = _cred(args)
    except RengloOpsError:
        pass
    from renglo_ops.cloud.select import open_operator

    registry = load_registry(_resolve_registry_path(args.registry))
    text, published = open_operator(workspace_root(Path.cwd())).registry_check(
        registry=registry,
        profile=profile,
        region=region,
        package=args.package,
        version=args.version,
        fmt=args.format,
    )
    print(text, end="")
    return 0 if published else 1


def _cmd_publish(args: argparse.Namespace) -> int:
    package = Path(args.path).resolve()
    command = [sys.executable, "-m", "build", str(package)]
    print(" ".join(command))
    if args.dry_run:
        print("twine upload dist/*")
        return 0
    built = subprocess.run(command)
    if built.returncode != 0:
        return built.returncode
    twine = shutil.which("twine")
    if not twine:
        print("twine is not on PATH", file=sys.stderr)
        return 2
    return subprocess.run([twine, "upload", *sorted((package / "dist").glob("*"))]).returncode


def _cmd_stack_status(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().hub_status(tenant=tenant, profile=profile, region=region, stack=args.stack), end="")
    return 0


def _cmd_stack_destroy(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    return _open().destroy_hub(
        tenant=tenant,
        profile=profile,
        region=region,
        stack=args.stack,
        dry_run=args.dry_run,
        yes=args.yes,
    )


def _cmd_account_bootstrap(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    return _open().bootstrap_account(
        tenant=tenant,
        profile=profile,
        region=args.region or region,
        dry_run=args.dry_run,
    )


def _cmd_peer_list() -> int:
    from renglo.operate import format_peer_list

    print(format_peer_list(_tenant_from_env()), end="")
    return 0


def _cmd_peer_show(args: argparse.Namespace) -> int:
    from renglo.operate import format_peer_show

    print(format_peer_show(_tenant_from_env(), args.peer), end="")
    return 0


def _cmd_peer_status(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().peer_status(tenant=tenant, profile=profile, region=region, peer_id=args.peer_id or ""), end="")
    return 0


def _cmd_peer_destroy(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    return _open().destroy_peer(
        tenant=tenant,
        profile=profile,
        region=region,
        peer_id=args.peer_id or "",
        dry_run=args.dry_run,
        yes=args.yes,
    )


def _cmd_extension_tree() -> int:
    from renglo.operate import format_extension_tree

    print(format_extension_tree(_tenant_from_env()), end="")
    return 0


def _cmd_extension_show(args: argparse.Namespace) -> int:
    from renglo.operate import format_extension_show

    print(format_extension_show(_tenant_from_env(), args.handle), end="")
    return 0


def _cmd_state_live(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().state_live(tenant=tenant, profile=profile, region=region), end="")
    return 0


def _cmd_email_sender(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().email_sender(tenant=tenant, profile=profile, region=region))
    return 0


def _cmd_email_verify(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().email_verify(tenant=tenant, profile=profile, region=region))
    return 0


def _cmd_email_allow(args: argparse.Namespace) -> int:
    _tenant, profile, region = _cred(args)
    print(_open().email_allow(profile=profile, region=region, address=args.address))
    return 0


def _cmd_email_allow_status(args: argparse.Namespace) -> int:
    _tenant, profile, region = _cred(args)
    print(_open().email_allow_status(profile=profile, region=region))
    return 0


def _cmd_admin_create(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().admin_create(tenant=tenant, profile=profile, region=region, email=args.email, console=args.console))
    return 0


def _cmd_admin_show(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().admin_show(tenant=tenant, profile=profile, region=region, email=args.email, console=args.console))
    return 0


def _cmd_webhook_status(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().webhook_status(tenant=tenant, profile=profile, region=region))
    return 0


def _cmd_webhook_stage(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().webhook_stage(tenant=tenant, profile=profile, region=region, portfolio=args.portfolio))
    return 0


def _cmd_webhook_unstage(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    print(_open().webhook_unstage(tenant=tenant, profile=profile, region=region, portfolio=args.portfolio))
    return 0


def _cmd_auth_init(args: argparse.Namespace) -> int:
    from renglo_ops.auth.providers import secret_name_for
    from renglo_ops.auth.scaffold import install_auth_config

    if args.bom.strip():
        bom_root = Path(args.bom).expanduser().resolve()
        tenant = load_tenant(bom_root / "renglo.yaml")
    else:
        tenant = _tenant_from_env()
        if tenant.path is None:
            raise RengloOpsError("renglo.yaml not found")
        bom_root = tenant.path.parent
    result = install_auth_config(
        bom_root,
        tenant.name,
        force=args.force,
        dry_run=args.dry_run,
    )
    labels = {"wrote": "wrote", "kept": "kept", "would-write": "would write"}
    print(f"{labels[result.action]} {result.path}")
    if result.action != "kept":
        secret = secret_name_for(tenant.name, "google")
        print(f"Create the secret {secret}, then run renglo stack deploy --stack a,b.")
    return 0


def _cmd_user_invite(args: argparse.Namespace) -> int:
    tenant, profile, region = _cred(args)
    if args.token and args.api_url:
        from renglo.operate import invite_user

        print(invite_user(args.api_url, args.token, args.email, args.team, args.portfolio))
        return 0
    print(
        _open().invite(
            tenant=tenant,
            profile=profile,
            region=region,
            email=args.email,
            team=args.team,
            portfolio=args.portfolio,
            api_url=args.api_url,
            token=args.token,
            admin_email=args.admin_email,
            admin_password=args.admin_password,
        )
    )
    return 0


def _cmd_release(args: argparse.Namespace) -> int:
    op = _open()
    if args.release_cmd == "hub":
        return op.release_hub(dry_run=args.dry_run)
    if args.release_cmd == "console":
        return op.release_console(dry_run=args.dry_run)
    if args.release_cmd == "peer":
        return op.release_peer(peer_id=args.peer_id, dry_run=args.dry_run)
    raise RengloOpsError("release command must be hub, console, or peer")


def _cmd_grant_developer(args: argparse.Namespace) -> int:
    print(_open().grant_developer(args.principal))
    return 0


def _cmd_auth_apply(args: argparse.Namespace) -> int:
    return _open().apply_auth(
        tenant_id=args.tenant_id,
        google_client_id=args.google_client_id,
        google_client_secret=args.google_client_secret,
        okta_issuer=args.okta_issuer,
        okta_client_id=args.okta_client_id,
        okta_client_secret=args.okta_client_secret,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="renglo")
    parser.add_argument("--profile", default="")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("help").add_argument("topic", nargs="?", default="")
    sub.add_parser("doctor")
    status = sub.add_parser("status")
    status.add_argument("--live", action="store_true")
    state = sub.add_parser("state")
    state_sub = state.add_subparsers(dest="state_cmd")
    state_sub.add_parser("show")
    state_sub.add_parser("live")
    local = state_sub.add_parser("local-config")
    local.add_argument("--apply", action="store_true")
    local.add_argument("--dry-run", action="store_true")
    local.add_argument("--region", default="")

    def _init_flags(parser_: argparse.ArgumentParser) -> None:
        parser_.add_argument("--bom", default="")
        parser_.add_argument("--name", default="")
        parser_.add_argument("--github-repo", default="")
        parser_.add_argument("--email-from", default="")
        parser_.add_argument("--email-identity", default="")
        parser_.add_argument("--account", default="")
        parser_.add_argument("--region", default="")
        parser_.add_argument("--no-input", action="store_true")
        parser_.add_argument("--force", action="store_true")

    _init_flags(sub.add_parser("init"))

    config = sub.add_parser("config")
    config_sub = config.add_subparsers(dest="config_cmd")
    _init_flags(config_sub.add_parser("init"))
    config_sub.add_parser("check")

    auth = sub.add_parser("auth", help="Federated sign-in files in the BOM repo")
    auth_sub = auth.add_subparsers(dest="auth_cmd", required=True)
    auth_init = auth_sub.add_parser(
        "init",
        help="Write auth/providers.yaml next to renglo.yaml",
    )
    auth_init.add_argument("--bom", default="", help="BOM repo root (default: resolved tenant)")
    auth_init.add_argument("--force", action="store_true")
    auth_init.add_argument("--dry-run", action="store_true")
    auth_apply = auth_sub.add_parser("apply", help="Attach Google or Okta on the customer directory")
    auth_apply.add_argument("--tenant-id", required=True)
    auth_apply.add_argument("--google-client-id", default="")
    auth_apply.add_argument("--google-client-secret", default="")
    auth_apply.add_argument("--okta-issuer", default="")
    auth_apply.add_argument("--okta-client-id", default="")
    auth_apply.add_argument("--okta-client-secret", default="")

    release = sub.add_parser("release", help="Publish application code onto the selected cloud")
    release_sub = release.add_subparsers(dest="release_cmd", required=True)
    for name in ("hub", "console"):
        parser_ = release_sub.add_parser(name)
        parser_.add_argument("--dry-run", action="store_true")
    release_peer = release_sub.add_parser("peer")
    release_peer.add_argument("--peer-id", required=True)
    release_peer.add_argument("--dry-run", action="store_true")

    grant = sub.add_parser("developer")
    grant_sub = grant.add_subparsers(dest="developer_cmd", required=True)
    grant_user = grant_sub.add_parser("grant")
    grant_user.add_argument("principal")

    stack = sub.add_parser("stack")
    stack_sub = stack.add_subparsers(dest="stack_cmd")
    deploy = stack_sub.add_parser("deploy")
    deploy.add_argument("--stack", default="")
    deploy.add_argument("--dry-run", action="store_true")
    stack_status = stack_sub.add_parser("status")
    stack_status.add_argument("stack", nargs="?", default="")
    stack_destroy = stack_sub.add_parser("destroy")
    stack_destroy.add_argument("--stack", required=True)
    stack_destroy.add_argument("--yes", action="store_true")
    stack_destroy.add_argument("--dry-run", action="store_true")

    account = sub.add_parser("account")
    account_sub = account.add_subparsers(dest="account_cmd")
    bootstrap = account_sub.add_parser("bootstrap")
    bootstrap.add_argument("--region", default="")
    bootstrap.add_argument("--dry-run", action="store_true")

    peer = sub.add_parser("peer")
    peer_sub = peer.add_subparsers(dest="peer_cmd")
    peer_deploy = peer_sub.add_parser("deploy")
    peer_deploy.add_argument("--peer-id", default="")
    peer_deploy.add_argument("--dry-run", action="store_true")
    peer_sub.add_parser("list")
    peer_show = peer_sub.add_parser("show")
    peer_show.add_argument("peer")
    peer_status = peer_sub.add_parser("status")
    peer_status.add_argument("--peer-id", default="")
    peer_destroy = peer_sub.add_parser("destroy")
    peer_destroy.add_argument("--peer-id", default="")
    peer_destroy.add_argument("--yes", action="store_true")
    peer_destroy.add_argument("--dry-run", action="store_true")

    extension = sub.add_parser("extension")
    extension_sub = extension.add_subparsers(dest="extension_cmd")
    extension_sub.add_parser("tree")
    extension_show = extension_sub.add_parser("show")
    extension_show.add_argument("handle")
    extension_wf = extension_sub.add_parser(
        "workflows",
        help="Compare or copy the shared extension publish workflow and report package configs",
    )
    extension_wf_sub = extension_wf.add_subparsers(dest="extension_wf_cmd", required=True)
    extension_wf_sub.add_parser(
        "check",
        help="Report drift vs the bundled publish workflow and package configs",
    )
    extension_wf_sync = extension_wf_sub.add_parser(
        "sync",
        help="Copy the canonical publish workflow into each extension",
    )
    extension_wf_sync.add_argument("--dry-run", action="store_true")

    wl = sub.add_parser("wl", help="White-label repository maintenance")
    wl_sub = wl.add_subparsers(dest="wl_cmd", required=True)
    wl_sub.add_parser(
        "check",
        help="Report drift vs bundled workflows, wl_build.py, and package configs",
    )
    wl_sync = wl_sub.add_parser(
        "sync",
        help="Copy canonical white-label workflows and wl_build.py",
    )
    wl_sync.add_argument("--dry-run", action="store_true")

    email = sub.add_parser("email")
    email_sub = email.add_subparsers(dest="email_cmd")
    email_sub.add_parser("sender-status")
    email_sub.add_parser("verify-sender")
    email_allow = email_sub.add_parser("allow")
    email_allow.add_argument("address")
    email_sub.add_parser("allow-status")

    webhook = sub.add_parser("webhook")
    webhook_sub = webhook.add_subparsers(dest="webhook_cmd")
    webhook_sub.add_parser("status")
    webhook_stage = webhook_sub.add_parser("stage")
    webhook_stage.add_argument("portfolio")
    webhook_unstage = webhook_sub.add_parser("unstage")
    webhook_unstage.add_argument("portfolio")

    admin = sub.add_parser("admin")
    admin_sub = admin.add_subparsers(dest="admin_cmd")
    admin_create = admin_sub.add_parser("create")
    admin_create.add_argument("email")
    admin_create.add_argument("--console", default="production")
    admin_show = admin_sub.add_parser("show")
    admin_show.add_argument("email")
    admin_show.add_argument("--console", default="production")

    user = sub.add_parser("user")
    user_sub = user.add_subparsers(dest="user_cmd")
    invite = user_sub.add_parser("invite")
    invite.add_argument("email")
    invite.add_argument("--team", required=True)
    invite.add_argument("--portfolio", required=True)
    invite.add_argument("--api-url", default="")
    invite.add_argument("--token", default="")
    invite.add_argument("--admin-email", default="")
    invite.add_argument("--admin-password", default="")

    bom = sub.add_parser("bom", help="Bill-of-materials repository maintenance")
    bom_sub = bom.add_subparsers(dest="bom_cmd", required=True)
    bom_wf = bom_sub.add_parser(
        "workflows",
        help="Compare or copy canonical GitHub Actions files from renglo-ops",
    )
    bom_wf_sub = bom_wf.add_subparsers(dest="bom_wf_cmd", required=True)
    bom_wf_check = bom_wf_sub.add_parser("check", help="Report drift vs bundled templates")
    bom_wf_check.add_argument("--bom", default="", help="BOM repo root (default: resolved tenant)")
    bom_wf_sync = bom_wf_sub.add_parser("sync", help="Copy canonical workflow files into the BOM repo")
    bom_wf_sync.add_argument("--bom", default="", help="BOM repo root (default: resolved tenant)")
    bom_wf_sync.add_argument("--dry-run", action="store_true")

    registry = sub.add_parser("registry")
    registry_sub = registry.add_subparsers(dest="registry_cmd")
    registry_deploy = registry_sub.add_parser("deploy")
    registry_deploy.add_argument("--registry", default="")
    registry_deploy.add_argument("--dry-run", action="store_true")
    registry_show = registry_sub.add_parser(
        "show",
        help="Publisher stack outputs (same AWS profile as deploy)",
    )
    registry_show.add_argument("--registry", default="")
    registry_show.add_argument("--region", default="")
    registry_check = registry_sub.add_parser(
        "check",
        help="See whether a package version is published in this registry",
    )
    registry_check.add_argument(
        "package",
        help="Python name, or an npm name such as @scope/pkg",
    )
    registry_check.add_argument(
        "version",
        help="Version in pyproject.toml or package.json; a leading v is ignored",
    )
    registry_check.add_argument(
        "--format",
        default="",
        choices=("python", "npm"),
        help="python or npm; a leading @ is npm",
    )
    registry_check.add_argument("--registry", default="")
    registry_check.add_argument("--region", default="")

    publish = sub.add_parser("publish")
    publish.add_argument("--path", default=".")
    publish.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd in {None, "help"}:
            topic = getattr(args, "topic", "") if args.cmd == "help" else ""
            print(render(topic), end="")
            return 0
        if args.cmd == "doctor":
            return _cmd_doctor()
        if args.cmd == "bom" and args.bom_cmd == "workflows":
            from renglo.bom_workflows import cmd_check, cmd_sync, resolve_bom_root

            bom_root = resolve_bom_root(Path.cwd(), args.bom)
            if args.bom_wf_cmd == "check":
                return cmd_check(bom_root)
            if args.bom_wf_cmd == "sync":
                return cmd_sync(bom_root, dry_run=args.dry_run)
        if args.cmd == "status":
            return _cmd_status(args)
        if args.cmd == "state" and args.state_cmd == "show":
            return _cmd_show()
        if args.cmd == "state" and args.state_cmd == "live":
            return _cmd_state_live(args)
        if args.cmd == "state" and args.state_cmd == "local-config":
            return _cmd_local_config(args)
        if args.cmd == "init":
            return _cmd_config_init(args)
        if args.cmd == "config" and args.config_cmd == "init":
            return _cmd_config_init(args)
        if args.cmd == "config" and args.config_cmd == "check":
            return _cmd_check()
        if args.cmd == "auth" and args.auth_cmd == "init":
            return _cmd_auth_init(args)
        if args.cmd == "auth" and args.auth_cmd == "apply":
            return _cmd_auth_apply(args)
        if args.cmd == "release":
            return _cmd_release(args)
        if args.cmd == "developer" and args.developer_cmd == "grant":
            return _cmd_grant_developer(args)
        if args.cmd == "stack" and args.stack_cmd == "deploy":
            return _cmd_stack(args)
        if args.cmd == "stack" and args.stack_cmd == "status":
            return _cmd_stack_status(args)
        if args.cmd == "stack" and args.stack_cmd == "destroy":
            return _cmd_stack_destroy(args)
        if args.cmd == "account" and args.account_cmd == "bootstrap":
            return _cmd_account_bootstrap(args)
        if args.cmd == "peer" and args.peer_cmd == "deploy":
            return _cmd_peer(args)
        if args.cmd == "peer" and args.peer_cmd == "list":
            return _cmd_peer_list()
        if args.cmd == "peer" and args.peer_cmd == "show":
            return _cmd_peer_show(args)
        if args.cmd == "peer" and args.peer_cmd == "status":
            return _cmd_peer_status(args)
        if args.cmd == "peer" and args.peer_cmd == "destroy":
            return _cmd_peer_destroy(args)
        if args.cmd == "extension" and args.extension_cmd == "workflows":
            from renglo.product_workflows import cmd_extension_check, cmd_extension_sync

            if args.extension_wf_cmd == "check":
                return cmd_extension_check(Path.cwd())
            if args.extension_wf_cmd == "sync":
                return cmd_extension_sync(Path.cwd(), dry_run=args.dry_run)
        if args.cmd == "wl" and args.wl_cmd == "check":
            from renglo.product_workflows import cmd_wl_check

            return cmd_wl_check(Path.cwd())
        if args.cmd == "wl" and args.wl_cmd == "sync":
            from renglo.product_workflows import cmd_wl_sync

            return cmd_wl_sync(Path.cwd(), dry_run=args.dry_run)
        if args.cmd == "extension" and args.extension_cmd == "tree":
            return _cmd_extension_tree()
        if args.cmd == "extension" and args.extension_cmd == "show":
            return _cmd_extension_show(args)
        if args.cmd == "email" and args.email_cmd == "sender-status":
            return _cmd_email_sender(args)
        if args.cmd == "email" and args.email_cmd == "verify-sender":
            return _cmd_email_verify(args)
        if args.cmd == "email" and args.email_cmd == "allow":
            return _cmd_email_allow(args)
        if args.cmd == "email" and args.email_cmd == "allow-status":
            return _cmd_email_allow_status(args)
        if args.cmd == "webhook" and args.webhook_cmd == "status":
            return _cmd_webhook_status(args)
        if args.cmd == "webhook" and args.webhook_cmd == "stage":
            return _cmd_webhook_stage(args)
        if args.cmd == "webhook" and args.webhook_cmd == "unstage":
            return _cmd_webhook_unstage(args)
        if args.cmd == "webhook":
            raise RengloOpsError("pass status, stage PORTFOLIO, or unstage PORTFOLIO")
        if args.cmd == "admin" and args.admin_cmd == "create":
            return _cmd_admin_create(args)
        if args.cmd == "admin" and args.admin_cmd == "show":
            return _cmd_admin_show(args)
        if args.cmd == "user" and args.user_cmd == "invite":
            return _cmd_user_invite(args)
        if args.cmd == "registry" and args.registry_cmd == "deploy":
            return _cmd_registry_deploy(args)
        if args.cmd == "registry" and args.registry_cmd == "show":
            return _cmd_registry_show(args)
        if args.cmd == "registry" and args.registry_cmd == "check":
            return _cmd_registry_check(args)
        if args.cmd == "publish":
            return _cmd_publish(args)
    except RengloOpsError as exc:
        _die(exc)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
