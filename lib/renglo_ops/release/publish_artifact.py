"""Upload one built artifact to every feed a publisher owns."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from renglo_ops.azure.registry import publish_commands


def load_feeds(raw: str = "") -> list[dict]:
    text = (raw or os.environ.get("PUBLISHER_FEEDS") or "").strip()
    if not text:
        return [{"cloud": "aws"}]
    payload = json.loads(text)
    if isinstance(payload, dict):
        payload = payload.get("feeds") or []
    if not isinstance(payload, list) or not payload:
        return [{"cloud": "aws"}]
    return [item for item in payload if isinstance(item, dict)]


def publish(dist: Path, feeds: list[dict], *, run=None) -> int:
    runner = run or subprocess.run
    for command in publish_commands(str(dist), feeds):
        completed = runner(command)
        code = getattr(completed, "returncode", completed)
        if code:
            return int(code)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload one artifact to every publisher feed")
    parser.add_argument("--dist", default="dist")
    parser.add_argument("--feeds", default="", help="JSON feed list. Defaults to PUBLISHER_FEEDS")
    args = parser.parse_args(argv)
    return publish(Path(args.dist), load_feeds(args.feeds))


if __name__ == "__main__":
    raise SystemExit(main())
