"""Peer Function Apps. Long-running ECS compute is refused."""

from __future__ import annotations

import json

from renglo_ops.azure.azcli import deployment_outputs, run_az
from renglo_ops.azure.hub import bicep_dir, deployment_name
from renglo_ops.azure.naming import long_running, peer_parameters, peers_from_placement
from renglo_ops.model.errors import RengloOpsError


def plan_peers(env_name: str, suffix: str, placement: dict, peer_id: str = "") -> list[dict]:
    rows = peer_parameters(env_name, suffix, peers_from_placement(placement))
    if peer_id:
        rows = [row for row in rows if row["id"] == peer_id]
        if not rows:
            raise RengloOpsError(f"no peer {peer_id} in placement.peers")
    blocked = [row["id"] for row in rows if long_running(str(row.get("compute") or ""))]
    if blocked:
        names = ", ".join(blocked)
        raise NotImplementedError(
            f"No Function App peer for compute on {names!r}. "
            "Azure peers are HTTP dispatch only."
        )
    return rows


def deploy_peer(
    *,
    env_name: str,
    location: str,
    suffix: str,
    placement: dict,
    peer_id: str = "",
    dry_run: bool = False,
    runner=None,
) -> dict:
    rows = plan_peers(env_name, suffix, placement, peer_id)
    if dry_run:
        return {"dry_run": True, "peers": [row["id"] for row in rows]}
    outputs = deployment_outputs(deployment_name(env_name), runner=runner)
    group = str(outputs.get("resourceGroupName") or f"rg-{env_name}")
    template = bicep_dir() / "modules" / "peer-function.bicep"
    ai = str(outputs.get("aiAccountName") or "")
    for row in rows:
        run_az(
            [
                "deployment",
                "group",
                "create",
                "--resource-group",
                group,
                "--name",
                f"peer-{row['id']}",
                "--template-file",
                str(template),
                "--parameters",
                f"location={location}",
                f"envName={env_name}",
                f"peerId={row['id']}",
                f"identityName={row['identityName']}",
                f"planName={row['planName']}",
                f"workspaceName={row['workspaceName']}",
                f"insightsName={row['insightsName']}",
                f"hostStorageAccountName={row['hostStorageAccountName']}",
                f"functionAppName={row['functionAppName']}",
                f"cosmosAccountName={outputs.get('cosmosAccountName') or ''}",
                f"cosmosEndpoint={outputs.get('cosmosEndpoint') or ''}",
                f"cosmosDatabaseName={outputs.get('databaseName') or ''}",
                f"dataStorageAccountName={outputs.get('storageAccountName') or ''}",
                f"foundryAccountName={ai}",
                f"aiEndpoint={outputs.get('aiEndpoint') or ''}",
                f"aiModels={outputs.get('aiModels') or ''}",
                f"aiLocation={location}",
                f"instanceMemoryMB={row['instanceMemoryMB']}",
            ],
            runner=runner,
        )
    return {"dry_run": False, "peers": [row["id"] for row in rows]}


def destroy_peer(*, env_name: str, suffix: str, placement: dict, peer_id: str, runner=None) -> str:
    rows = plan_peers(env_name, suffix, placement, peer_id)
    row = rows[0]
    group = f"rg-{env_name}"
    run_az(
        [
            "functionapp",
            "delete",
            "--name",
            row["functionAppName"],
            "--resource-group",
            group,
        ],
        runner=runner,
    )
    return row["functionAppName"]


def peer_names_json(rows: list[dict]) -> str:
    return json.dumps([row["functionAppName"] for row in rows])
