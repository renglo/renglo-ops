"""Azure provider for the renglo operator.

``CLOUD=azure`` selects ``AzureOperator``. The CLI and the rops handlers do
not import this package themselves. They call ``renglo_ops.cloud.select.open_operator``.
"""

from __future__ import annotations

CLOUD = "azure"

