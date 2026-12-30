"""Which data and graph tables an environment reads.

``v2``: new tables named ``{env}_data`` and ``{env}_graph``.
``migrating``: the old tables stay in use while ``{env}_data_v2`` and
``{env}_graph_v2`` are created and filled.
``migrated``: the runtime reads the ``_v2`` tables. The old ones stay until retired.
"""

from __future__ import annotations

import os
from pathlib import Path

LAYOUTS = ("v2", "migrating", "migrated")
DATA_INDEX_SLOTS = ("a", "b", "c", "d", "e")


def table_suffix(layout: str) -> str:
    return "_v2" if layout == "migrated" else ""


def current_layout() -> str:
    """The ``storage_layout`` of the tenant file in use, else ``v2``."""
    from renglo_ops.model.tenant import find_tenant_file, load_tenant

    raw = os.environ.get("RENGLO_TENANT", "").strip() or os.environ.get("RENGLO_CATALOG", "").strip()
    try:
        path = Path(raw).expanduser().resolve() if raw else find_tenant_file(Path.cwd())
        layout = load_tenant(path).storage_layout
    except Exception:
        return "v2"
    return layout if layout in LAYOUTS else "v2"
