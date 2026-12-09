"""Vendor-neutral operator entry. ``CLOUD`` selects the implementation."""

from renglo_ops.cloud.select import cloud_name, open_operator

__all__ = ["cloud_name", "open_operator"]
