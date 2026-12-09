"""CDK seed Handler is ``index.handler`` (inline ZipFile is always ``index.py``).

The published zip's real entry point is ``handlers_router.handle``.
This module is that function under the seed name, so a CDK update that
resets Handler still reaches the router.
"""

from handlers_router import handle as handler

__all__ = ["handler"]
