"""Azure CLI process helper. The operator shells out the way AWS shells out to cdk."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Callable


class AzError(RuntimeError):
    def __init__(self, args: list[str], returncode: int, stderr: str) -> None:
        self.args_ = args
        self.returncode = returncode
        self.stderr = stderr
        tail = stderr.strip().splitlines()[-1] if stderr.strip() else f"exit {returncode}"
        super().__init__(tail)


Runner = Callable[..., subprocess.CompletedProcess[str]]


def az_executable() -> str:
    return shutil.which("az") or "az"


def run_az(
    args: list[str],
    *,
    runner: Runner | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    command = [az_executable(), *args]
    if runner is not None:
        completed = runner(command)
    else:
        completed = subprocess.run(command, capture_output=True, text=True)
    if check and completed.returncode != 0:
        raise AzError(command, completed.returncode, completed.stderr or completed.stdout or "")
    return completed


def az_json(args: list[str], *, runner: Runner | None = None):
    completed = run_az([*args, "-o", "json"], runner=runner)
    text = (completed.stdout or "").strip()
    if not text:
        return None
    return json.loads(text)


def account(runner: Runner | None = None) -> dict:
    payload = az_json(["account", "show"], runner=runner) or {}
    if not payload.get("id"):
        raise AzError(["account", "show"], 1, "Not logged in to Azure. Run az login.")
    return payload


def deployment_outputs(name: str, *, runner: Runner | None = None) -> dict:
    payload = az_json(
        ["deployment", "sub", "show", "--name", name, "--query", "properties.outputs"],
        runner=runner,
    )
    if not isinstance(payload, dict):
        return {}
    flat: dict[str, object] = {}
    for key, value in payload.items():
        if isinstance(value, dict) and "value" in value:
            flat[key] = value["value"]
        else:
            flat[key] = value
    return flat
