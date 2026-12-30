"""Copy the old data and graph tables onto the global-index tables.

The old data key is ``irn:data:{app}`` / ``{instance}:{schema}:{id}``.
The new key is ``irn:data:{app}:{instance}:{schema}`` / ``{id}``.
Slot keys are rebuilt from each document's schema.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterable


def _ensure_lib() -> None:
    try:
        import renglo.data.collection_index  # noqa: F401
        return
    except ImportError:
        pass
    root = Path(__file__).resolve().parents[4] / "dev" / "renglo-lib"
    if root.is_dir():
        sys.path.insert(0, str(root))


def _scan(table) -> Iterable[dict[str, Any]]:
    start = None
    while True:
        kwargs = {}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = table.scan(**kwargs)
        for item in page.get("Items", []):
            yield item
        start = page.get("LastEvaluatedKey")
        if not start:
            return


def _count(table) -> int:
    total = 0
    start = None
    while True:
        kwargs = {"Select": "COUNT"}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = table.scan(**kwargs)
        total += int(page.get("Count") or 0)
        start = page.get("LastEvaluatedKey")
        if not start:
            return total


def _old_location(item: dict[str, Any]):
    portfolio_index = str(item.get("portfolio_index") or "")
    doc_index = str(item.get("doc_index") or "")
    if not portfolio_index.startswith("irn:data:"):
        return None
    app = portfolio_index[len("irn:data:") :]
    parts = doc_index.split(":", 2)
    if len(parts) != 3 or not app:
        org = item.get("org")
        ring = item.get("ring")
        doc_id = item.get("_id")
        if app and org and ring and doc_id:
            return str(app), str(org), str(ring), str(doc_id)
        return None
    return app, parts[0], parts[1], parts[2]


def _latest_schemas(table) -> dict[tuple[str, str], dict[str, Any]]:
    chosen: dict[tuple[str, str], dict[str, Any]] = {}
    for item in _scan(table):
        handle = str(item.get("handle") or "")
        name = str(item.get("name") or "")
        version = str(item.get("version") or "")
        if not handle or not name:
            irn = str(item.get("irn") or "")
            bits = irn.split(":")
            if len(bits) >= 4 and bits[1] == "blueprint":
                handle, name = bits[2], bits[3]
        if not handle or not name or "+draft" in version:
            continue
        key = (handle, name)
        previous = chosen.get(key)
        if previous is None or version > str(previous.get("version") or ""):
            chosen[key] = item
    return chosen


def _schema_for(schemas, app, ring, item):
    found = schemas.get((app, ring)) or schemas.get(("irma", ring))
    if found:
        return found
    return None


def _rewrite_data_item(item, schemas, problems):
    from renglo.data.collection_index import SLOT_ATTRS, slot_keys, slot_mapping
    from renglo.data.collection_keys import collection_key

    location = _old_location(item)
    if not location:
        problems.append(f"skip data item without a readable key: {item.get('doc_index')}")
        return None
    app, org, ring, doc_id = location
    schema = _schema_for(schemas, app, ring, item)
    copied = dict(item)
    copied["portfolio_index"] = collection_key(app, org, ring)
    copied["doc_index"] = doc_id
    copied["_id"] = copied.get("_id") or doc_id
    copied["portfolio"] = copied.get("portfolio") or app
    copied["org"] = copied.get("org") or org
    copied["ring"] = copied.get("ring") or ring
    if schema is None:
        problems.append(f"{app}/{ring}: schema was not found")
        return copied
    _mapping, error = slot_mapping(schema)
    if error:
        problems.append(f"{app}/{ring}: {error}")
    keys = slot_keys(schema, copied.get("attributes") or {}, item=copied, stored=copied)
    for attr in SLOT_ATTRS:
        if keys.get(attr):
            copied[attr] = keys[attr]
        else:
            copied.pop(attr, None)
    copied.pop("path_index", None)
    copied.pop("geo_index", None)
    copied.pop("time_index", None)
    if schema.get("version"):
        copied["blueprint_version"] = copied.get("blueprint_version") or schema.get("version")
    return copied


def _newer(source, dest) -> bool:
    if dest is None:
        return True
    left = str(source.get("modified") or "")
    right = str(dest.get("modified") or "")
    return left > right


def migrate_indexes(
    session,
    env_name: str,
    *,
    copy: bool = False,
    catch_up: bool = False,
    rewrite: bool = False,
    check: bool = False,
    schema: str = "",
    version: str = "",
) -> list[str]:
    """Run the requested migration steps and return the summary lines."""
    _ensure_lib()
    from renglo.data.collection_index import SLOT_ATTRS, slot_keys, slot_mapping
    from renglo.data.collection_keys import collection_key, document_location

    dynamodb = session.resource("dynamodb")
    old_data = dynamodb.Table(f"{env_name}_data")
    new_data = dynamodb.Table(f"{env_name}_data_v2")
    old_graph = dynamodb.Table(f"{env_name}_graph")
    new_graph = dynamodb.Table(f"{env_name}_graph_v2")
    blueprints = dynamodb.Table(f"{env_name}_blueprints")
    schemas = _latest_schemas(blueprints)
    lines: list[str] = []
    problems: list[str] = []

    def copy_data(only_newer: bool) -> int:
        written = 0
        for item in _scan(old_data):
            copied = _rewrite_data_item(item, schemas, problems)
            if copied is None:
                continue
            if only_newer:
                current = new_data.get_item(
                    Key={"portfolio_index": copied["portfolio_index"], "doc_index": copied["doc_index"]}
                ).get("Item")
                if not _newer(copied, current):
                    continue
            new_data.put_item(Item=copied)
            written += 1
        return written

    def copy_graph(only_newer: bool) -> int:
        written = 0
        for item in _scan(old_graph):
            if only_newer:
                current = new_graph.get_item(
                    Key={"graph_index": item["graph_index"], "forward_index": item["forward_index"]}
                ).get("Item")
                if current is not None and str(item.get("updated_at") or "") <= str(current.get("updated_at") or ""):
                    continue
            new_graph.put_item(Item=item)
            written += 1
        return written

    if copy:
        lines.append(f"copied data: {copy_data(False)}")
        lines.append(f"copied graph: {copy_graph(False)}")
    if catch_up:
        lines.append(f"caught up data: {copy_data(True)}")
        lines.append(f"caught up graph: {copy_graph(True)}")
    if rewrite:
        rewritten = 0
        for item in _scan(new_data):
            location = document_location(item)
            if not location:
                continue
            app, org, ring, _doc_id = location
            if schema and ring != schema:
                continue
            if version and str(item.get("blueprint_version") or "") != version:
                continue
            current = _schema_for(schemas, app, ring, item)
            if current is None:
                problems.append(f"{app}/{ring}: schema was not found")
                continue
            stored_version = str(item.get("blueprint_version") or "")
            if stored_version and stored_version == str(current.get("version") or "") and not version:
                mapping, error = slot_mapping(current)
                if not error:
                    wanted = slot_keys(current, item.get("attributes") or {}, item=item, stored=item)
                    if all((item.get(attr) or None) == (wanted.get(attr) or None) for attr in SLOT_ATTRS):
                        continue
            keys = slot_keys(current, item.get("attributes") or {}, item=item, stored=item)
            updated = dict(item)
            for attr in SLOT_ATTRS:
                if keys.get(attr):
                    updated[attr] = keys[attr]
                else:
                    updated.pop(attr, None)
            if current.get("version"):
                updated["blueprint_version"] = current.get("version")
            updated["portfolio_index"] = collection_key(app, org, ring)
            new_data.put_item(Item=updated)
            rewritten += 1
        lines.append(f"rewrote slots: {rewritten}")
    if check or copy or catch_up:
        lines.append(f"old data: {_count(old_data)}")
        lines.append(f"new data: {_count(new_data)}")
        lines.append(f"old graph: {_count(old_graph)}")
        lines.append(f"new graph: {_count(new_graph)}")
    seen = []
    for problem in problems:
        if problem not in seen:
            seen.append(problem)
    if seen:
        lines.append("schemas that could not be converted:")
        lines.extend(f"  {problem}" for problem in seen)
    if not lines:
        lines.append("nothing to do: pass --copy, --catch-up, --rewrite, or --check")
    return lines
