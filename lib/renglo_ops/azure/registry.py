"""Azure Artifacts feeds. Sibling of the CodeArtifact publisher stack.

One publisher can own this feed and a CodeArtifact domain. A package tag
uploads the same bytes to every feed. A tenant install reads only the feed
for its cloud.
"""

from __future__ import annotations

from renglo_ops.azure.azcli import run_az
from renglo_ops.model.registry import Registry, publisher_feeds


def _azure_feeds(registry: Registry) -> list[dict]:
    return [feed for feed in publisher_feeds(registry) if str(feed.get("cloud") or "") == "azure"]


def feed_endpoints(registry: Registry) -> dict[str, str]:
    """Python index URL and npm registry URL for this publisher's Azure feed."""
    feeds = _azure_feeds(registry)
    if not feeds:
        raise NotImplementedError(
            "This publisher has no Azure Artifacts feed. "
            "Add a feed with cloud: azure to registry.yaml."
        )
    feed = feeds[0]
    org = str(feed.get("organization") or "").strip()
    name = str(feed.get("feed") or feed.get("python") or "python-store").strip()
    project = str(feed.get("project") or "").strip()
    if not org:
        raise NotImplementedError("Azure feed requires organization")
    scope = f"{org}/{project}/_packaging/{name}" if project else f"{org}/_packaging/{name}"
    base = f"https://pkgs.dev.azure.com/{scope}"
    return {
        "python": f"{base}/pypi/simple/",
        "npm": f"{base}/npm/registry/",
    }


def deploy_feed(registry: Registry, *, runner=None, dry_run: bool = False) -> dict:
    """Create the Azure Artifacts feeds this publisher lists."""
    feeds = _azure_feeds(registry)
    if not feeds:
        raise NotImplementedError("No Azure feed is listed for this publisher")
    created = []
    for feed in feeds:
        org = str(feed.get("organization") or "").strip()
        name = str(feed.get("feed") or "python-store").strip()
        project = str(feed.get("project") or "").strip()
        command = ["artifacts", "feed", "create", "--name", name, "--organization", f"https://dev.azure.com/{org}"]
        if project:
            command.extend(["--project", project])
        if dry_run:
            created.append({"name": name, "command": command})
            continue
        run_az(command, runner=runner, check=False)
        created.append({"name": name, "organization": org})
    return {"feeds": created}


def publish_commands(dist: str, feeds: list[dict]) -> list[list[str]]:
    """Twine or npm commands for one built artifact. AWS login stays in the workflow."""
    commands: list[list[str]] = []
    for feed in feeds:
        cloud = str(feed.get("cloud") or "aws").strip().lower() or "aws"
        if cloud == "aws":
            commands.append(["twine", "upload", "--repository", "codeartifact", f"{dist}/*"])
        elif cloud == "azure":
            org = str(feed.get("organization") or "").strip()
            name = str(feed.get("feed") or "python-store").strip()
            project = str(feed.get("project") or "").strip()
            scope = f"{org}/{project}/_packaging/{name}" if project else f"{org}/_packaging/{name}"
            url = f"https://pkgs.dev.azure.com/{scope}/pypi/upload/"
            commands.append(["twine", "upload", "--repository-url", url, f"{dist}/*"])
    return commands
