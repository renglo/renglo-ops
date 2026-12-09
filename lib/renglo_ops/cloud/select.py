"""The only module that reads ``CLOUD`` for operator dispatch.

``CLOUD=azure`` loads the Azure operator. ``CLOUD=aws`` loads the AWS
operator. A missing implementation raises ``NotImplementedError``, the same
rule as ``renglo.submodel.load_submodel``. The tenant file does not select
the provider.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def cloud_name(config: dict | None = None) -> str:
    """Provider for this process. Config wins, then the environment, then aws."""
    if config is not None:
        chosen = str(config.get("CLOUD") or "").strip().lower()
        if chosen:
            return chosen
    return (os.environ.get("CLOUD") or "aws").strip().lower() or "aws"


def open_operator(workspace: Path, credentials: dict | None = None, session: Any | None = None):
    """Return the operator for ``CLOUD``. Callers do not import a cloud SDK."""
    cloud = cloud_name()
    root = Path(workspace)
    if cloud == "aws":
        from renglo_ops.aws.operator import AwsOperator

        return AwsOperator(root, session=session)
    if cloud == "azure":
        from renglo_ops.azure.operator import AzureOperator

        return AzureOperator(root, credentials=credentials)
    raise NotImplementedError(f"No operator for cloud {cloud!r}")
