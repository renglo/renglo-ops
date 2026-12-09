"""CLOUD selects the operator. The CLI and the selector do not import a cloud SDK."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from renglo_ops.azure.hub import console_login_url, hub_parameter_pairs
from renglo_ops.azure.local_files import render_local_files, status_text
from renglo_ops.azure.naming import peer_parameters
from renglo_ops.azure.operator import AzureOperator
from renglo_ops.azure.peers import plan_peers
from renglo_ops.azure.registry import publish_commands
from renglo_ops.cloud.select import cloud_name, open_operator
from renglo_ops.model.registry import Registry, publisher_feeds
from renglo_ops.model.tenant import Account, Tenant, tenant_to_dict
from renglo_ops.release.configure_codeartifact import feeds_for_cloud

ROOT = Path(__file__).resolve().parents[1]
FACADE_DIRS = (ROOT / "cli" / "renglo", ROOT / "lib" / "renglo_ops" / "cloud")


def _imported(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def _banned(module: str) -> bool:
    """Cloud SDKs. The provider packages under renglo_ops are not SDKs."""
    if module == "boto3" or module.startswith("boto3."):
        return True
    if module == "aws_cdk" or module.startswith("aws_cdk."):
        return True
    return module == "azure" or module.startswith("azure.")


def test_cloud_name_defaults_to_aws(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUD", raising=False)
    assert cloud_name() == "aws"
    assert cloud_name({"CLOUD": "azure"}) == "azure"


def test_open_operator_follows_cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUD", raising=False)
    assert open_operator(tmp_path).cloud == "aws"
    monkeypatch.setenv("CLOUD", "azure")
    assert isinstance(open_operator(tmp_path), AzureOperator)
    monkeypatch.setenv("CLOUD", "gcp")
    with pytest.raises(NotImplementedError, match="gcp"):
        open_operator(tmp_path)


def test_facades_do_not_import_a_cloud_sdk() -> None:
    offenders = []
    for directory in FACADE_DIRS:
        for path in directory.rglob("*.py"):
            for module in _imported(path):
                if _banned(module):
                    offenders.append(f"{path.relative_to(ROOT)} imports {module}")
    assert offenders == []


def test_hub_parameters_leave_peers_empty() -> None:
    pairs = hub_parameter_pairs(
        env_name="acme",
        location="eastus",
        principal_id="principal",
        display_name="Acme",
    )
    assert "peers=[]" in pairs


def test_peer_parameters_and_long_running_compute() -> None:
    rows = peer_parameters(
        "acme",
        "abcd1234",
        [{"id": "handlers", "task_size": "small", "compute": "lambda_only"}],
    )
    assert rows[0]["id"] == "handlers"
    assert rows[0]["instanceMemoryMB"] == 512
    with pytest.raises(NotImplementedError, match="HTTP dispatch"):
        plan_peers("acme", "abcd1234", {"batch": {"compute": "fargate"}})


def test_status_prints_the_console_login_url() -> None:
    text = status_text(
        env_name="arbitiumpoc1",
        location="eastus",
        subscription_id="abcd1234-0000-0000-0000-000000000000",
        outputs={"functionAppHostName": "arbitiumpoc1-abcd1234.azurewebsites.net"},
        console_url="https://mango-sand-0b52c3d0f.8.azurestaticapps.net/login",
    )
    assert "console: https://mango-sand-0b52c3d0f.8.azurestaticapps.net/login" in text


def test_console_login_url_reads_the_static_web_app_hostname() -> None:
    def runner(command):
        assert command[1:3] == ["staticwebapp", "show"]
        assert "cnsl-arbitiumpoc1-abcd1234" in command
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="mango-sand-0b52c3d0f.8.azurestaticapps.net\n",
            stderr="",
        )

    url = console_login_url(env_name="arbitiumpoc1", suffix="abcd1234", runner=runner)
    assert url == "https://mango-sand-0b52c3d0f.8.azurestaticapps.net/login"


def test_console_login_url_is_empty_when_the_app_is_missing() -> None:
    def runner(command):
        return subprocess.CompletedProcess(command, 3, stdout="", stderr="not found")

    assert console_login_url(env_name="arbitiumpoc1", suffix="abcd1234", runner=runner) == ""


def test_local_files_are_the_three_file_contract() -> None:
    files = render_local_files(env_name="acme", location="eastus", outputs={})
    assert set(files) == {"env_config.py", "run.sh", ".env.development"}
    assert "CLOUD = 'azure'" in files["env_config.py"]
    assert "export CLOUD=azure" in files["run.sh"]
    assert "VITE_CLOUD=azure" in files[".env.development"]
    assert "ENTRA_TENANT_ID" in files["env_config.py"]
    assert "AZURE_COSMOS_ACCOUNT_ENDPOINT" in files["env_config.py"]


def test_one_publisher_uploads_to_every_feed() -> None:
    registry = Registry(
        name="renglo",
        github_org="acme",
        feeds=[
            {"cloud": "aws", "domain": "renglo"},
            {"cloud": "azure", "organization": "contoso", "feed": "python-store"},
        ],
    )
    feeds = publisher_feeds(registry)
    assert [item["cloud"] for item in feeds] == ["aws", "azure"]
    commands = publish_commands("dist", feeds)
    assert commands[0][:3] == ["twine", "upload", "--repository"]
    assert "pkgs.dev.azure.com/contoso/_packaging/python-store" in commands[1][3]
    aws_only = feeds_for_cloud(feeds, "aws")
    assert aws_only == [feeds[0]]


def test_aws_tenant_omits_cloud_and_the_matrix_skips_azure() -> None:
    release = Path(__file__).resolve().parents[1] / "lib" / "renglo_ops" / "release"
    sys.path.insert(0, str(release))
    from render_deploy_matrix import _iter_tenant_stages

    tenant = Tenant(
        name="acme",
        github_repo="acme/bom",
        email_from="a@b.c",
        email_identity="email",
        accounts={"staging": Account(id="123456789012", region="us-east-1", enabled=True)},
    )
    assert "cloud" not in tenant_to_dict(tenant)
    tenant.cloud = "azure"
    assert tenant_to_dict(tenant)["cloud"] == "azure"
    rows = _iter_tenant_stages(
        {
            "tenants": {
                "aws-one": {"aws_account": "123456789012", "stages": {"staging": True}},
                "azure-one": {
                    "cloud": "azure",
                    "aws_account": "123456789012",
                    "stages": {"staging": True},
                },
            }
        }
    )
    assert [row["tenant"] for row in rows] == ["aws-one"]


def test_azure_email_is_an_explicit_gap(tmp_path: Path) -> None:
    operator = AzureOperator(tmp_path)
    with pytest.raises(NotImplementedError, match="azure"):
        operator.email_sender()
    with pytest.raises(NotImplementedError, match="azure"):
        operator.webhook_status()
    with pytest.raises(NotImplementedError, match="azure"):
        operator.admin_create()
    operator.check_account("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    with pytest.raises(Exception, match="guid"):
        operator.check_account("123456789012")
