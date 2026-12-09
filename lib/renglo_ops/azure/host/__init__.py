"""Host files packaged onto Function Apps. Not imported by the CLI."""

from __future__ import annotations

from pathlib import Path


def package_root() -> Path:
    return Path(__file__).resolve().parent
