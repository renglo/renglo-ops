"""Azure resource names shared by hub deploy, peer deploy, and grants."""

from __future__ import annotations

import hashlib


def subscription_suffix(subscription_id: str) -> str:
    return subscription_id.replace("-", "")[:8]


def fit(value: str, limit: int, label: str) -> str:
    if len(value) <= limit:
        return value
    raise ValueError(f"{label} {value!r} is {len(value)} characters; the limit is {limit}")


def memory_mb(task_size: str) -> int:
    if task_size == "small":
        return 512
    return 4096


def peer_parameters(env_name: str, suffix: str, peers: list[dict]) -> list[dict]:
    """One Function App parameter object per peer. Empty deploys no peer apps."""
    compact = env_name.replace("-", "").lower()
    rows = []
    for peer in peers:
        peer_id = str(peer["id"])
        digest = hashlib.sha256(f"{env_name}:{peer_id}".encode()).hexdigest()[:6]
        function_app = fit(f"{env_name}-peer-{peer_id}-{suffix}", 60, "Function App name")
        storage = fit(f"p{digest}{compact[:8]}{suffix}", 24, "host storage account")
        plan = f"flex-{peer_id}-{suffix}"
        if len(plan) > 40:
            plan = f"flex-{digest}-{suffix}"
        plan = fit(plan, 40, "plan name")
        workspace = f"log-{env_name}-peer-{peer_id}"
        if len(workspace) > 63:
            workspace = f"log-{digest}-{suffix}"
        insights = f"appi-{env_name}-peer-{peer_id}"
        if len(insights) > 260:
            insights = f"appi-{digest}-{suffix}"
        identity = fit(f"id-{env_name}-peer-{peer_id}", 128, "identity name")
        rows.append(
            {
                "id": peer_id,
                "functionAppName": function_app,
                "hostStorageAccountName": storage,
                "planName": plan,
                "workspaceName": workspace,
                "insightsName": insights,
                "identityName": identity,
                "instanceMemoryMB": memory_mb(str(peer.get("task_size") or "medium")),
                "compute": str(peer.get("compute") or ""),
            }
        )
    return rows


def peers_from_placement(placement: dict) -> list[dict]:
    rows = []
    for peer_id, spec in sorted(placement.items()):
        body = spec if isinstance(spec, dict) else {}
        rows.append(
            {
                "id": str(peer_id),
                "task_size": str(body.get("task_size") or "medium"),
                "compute": str(body.get("compute") or "lambda_only"),
            }
        )
    return rows


def long_running(compute: str) -> bool:
    """ECS-class peers have no Function App equivalent."""
    return compute in {"fargate", "ec2"}
