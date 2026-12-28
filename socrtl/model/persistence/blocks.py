"""Per-block copies of what a schematic level needs, so one level can be read without loading the design.

One row per (kind, block): compressed JSON of the objects of that block. The child counts and the findings below a block
(shown on its node) are kept per block too. Extra data next to the normal tables: they stay the source of truth.
"""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections import Counter
from collections.abc import Iterator
from typing import Any

from pydantic import TypeAdapter

from socrtl.model.schema import (CheckFinding, Compilation, ConnectivityEdge, Definition, DesignModel, Endpoint, EndpointKind,
                                 Expression, Instance, InterfaceGroup, Port, PortConnection, Project, SourceFile, SourceRegion)

_CLASSES: dict[str, type] = {"children": Instance, "ports": Endpoint, "inner": Endpoint, "connections": PortConnection,
                             "edges": ConnectivityEdge, "groups": InterfaceGroup, "findings": CheckFinding, "all_findings": CheckFinding,
                             "definitions": Definition, "def_ports": Port, "def_regions": SourceRegion,
                             "expressions": Expression, "files": SourceFile}
_ADAPTERS = {k: TypeAdapter(list[c]) for k, c in _CLASSES.items()}   # type: ignore[valid-type]

_SCHEMA = ("CREATE TABLE IF NOT EXISTS snapshot_blocks (snapshot_id TEXT, kind TEXT, block TEXT, data BLOB, "
           "PRIMARY KEY (snapshot_id, kind, block)) WITHOUT ROWID")


def block_rows(model: DesignModel) -> Iterator[dict[tuple[str, str], list[Any]]]:
    """{(kind, block instance id): objects}, one group of kinds at a time so only its lists are held in memory."""
    rows: dict[tuple[str, str], list[Any]] = {}

    def put(kind: str, block: str | None, obj: Any) -> None:
        if block:
            rows.setdefault((kind, block), []).append(obj)

    def done() -> dict[tuple[str, str], list[Any]]:
        nonlocal rows
        out, rows = rows, {}
        return out

    for i in model.instances:
        put("children", i.parent_id or "<top>", i)
    yield done()
    for e in model.endpoints:
        put("ports" if e.kind == EndpointKind.PORT else "inner", e.instance_id, e)
    yield done()
    for c in model.port_connections:
        put("connections", c.instance_id, c)
    yield done()
    for e in model.edges:
        if e.binding_id:
            put("edges", e.binding_id.partition("/")[0], e)
    yield done()
    for g in model.interface_groups:
        put("groups", g.instance_id, g)
    yield done()
    by_path = {i.path: i.id for i in model.instances}
    for f in model.check_findings:   # "findings": at an instance or anywhere below it (a node's badge counts them all)
        put("all_findings", "<all>", f)
        path = f.instance_path or ""
        while path:
            put("findings", by_path.get(path), f)
            path = path.rpartition(".")[0]
    yield done()
    regions = {r.id: r for r in model.regions}
    for d in model.definitions:
        put("definitions", d.id, d)
        if d.region_id in regions:
            put("def_regions", d.id, regions[d.region_id])
    yield done()
    for p in model.ports:
        put("def_ports", p.definition_id, p)
    yield done()
    exprs = {x.id: x for x in model.expressions}
    for c in model.port_connections:
        if c.expression_id in exprs:
            put("expressions", c.instance_id, exprs[c.expression_id])
    yield done()
    for f in model.files:
        put("files", "<all>", f)
    yield done()


def head_info(model: DesignModel) -> dict[str, Any]:
    """What the first screen shows about the whole design, kept so it needs no full load."""
    return {"instances": len(model.instances), "endpoints": len(model.endpoints), "edges": len(model.edges),
            "findings": len(model.check_findings), "errors": model.error_count, "warnings": model.warning_count,
            "issues": dict(Counter(f.severity.value for f in model.check_findings))}


def load_head_info(conn: sqlite3.Connection, sid: str) -> dict[str, Any] | None:
    """None when the snapshot was built without per-block data (an older build): use the full load then."""
    try:
        row = conn.execute("SELECT data FROM snapshot_blocks WHERE snapshot_id = ? AND kind = 'head'", (sid,)).fetchone()
    except sqlite3.OperationalError:   # no such table
        return None
    return json.loads(zlib.decompress(row[0])) if row else None


def save_blocks(conn: sqlite3.Connection, sid: str, model: DesignModel) -> None:
    """Write the per-block rows of a snapshot (inside the caller's transaction)."""
    conn.execute(_SCHEMA)
    conn.executemany(
        "INSERT OR REPLACE INTO snapshot_blocks VALUES (?,?,?,?)",
        ((sid, kind, block, zlib.compress(_ADAPTERS[kind].dump_json(objs), 1))
         for rows in block_rows(model) for (kind, block), objs in rows.items()))
    conn.execute("INSERT OR REPLACE INTO snapshot_blocks VALUES (?,'head','<all>',?)",
                 (sid, zlib.compress(json.dumps(head_info(model)).encode("utf-8"), 1)))


def load_level(conn: sqlite3.Connection, sid: str, scope: str, project: Project, compilation: Compilation) -> DesignModel:
    """A partial model holding what the schematic of the instance ``scope`` needs, read from the per-block rows only."""
    scope_id = f"inst:{scope}"
    # the parent is not always "the path before the last dot": a generate block is part of the path but is no instance
    siblings = read_blocks(conn, sid, "children", ["<top>", *_owners(scope_id)])
    top = next((i for i in siblings if i.path == scope), None)
    if top is None:
        raise KeyError(f"no instance '{scope}' in the per-block data")
    kids = read_blocks(conn, sid, "children", [scope_id])
    kid_ids = [k.id for k in kids]
    blocks = [scope_id, *kid_ids]
    edges = [e for e in read_blocks(conn, sid, "edges", blocks)
             if e.binding_id.partition("/")[0] == scope_id or "/conn:" in e.binding_id]
    groups = read_blocks(conn, sid, "groups", blocks)
    wired = {x for e in edges for x in (e.source_id, e.target_id)} | {m.endpoint_id for g in groups for m in g.members}
    eps = [*read_blocks(conn, sid, "ports", blocks),
           *read_blocks(conn, sid, "inner", [scope_id]),
           *(e for e in read_blocks(conn, sid, "inner", kid_ids) if e.id in wired)]
    def_ids = sorted({i.definition_id for i in (top, *kids)})
    # an edge can end outside the level (a binding through to an outer net): fetch those ends from their own blocks
    missing = {x for e in edges for x in (e.source_id, e.target_id)} - {e.id for e in eps}
    if missing:
        outer = sorted({owner for x in missing for owner in _owners(x)})
        found = [*read_blocks(conn, sid, "ports", outer), *read_blocks(conn, sid, "inner", outer)]
        eps += [e for e in found if e.id in missing]
    ep_ids = {e.id for e in eps}
    findings = {f.id: f for f in read_blocks(conn, sid, "findings", [scope_id])
                if f.instance_path == scope or f.endpoint_id in ep_ids or (f.instance_path or "").startswith(scope + ".")}

    def ordered(items: Any) -> tuple[Any, ...]:   # by id, the order of a full load
        return tuple(sorted(items, key=lambda o: o.id))

    fields: dict[str, Any] = {name: () for name, f in DesignModel.model_fields.items() if name not in ("project", "compilation")}
    fields.update(
        instances=ordered([top, *kids, *read_blocks(conn, sid, "children", kid_ids)]),
        endpoints=ordered(eps), edges=ordered(edges), interface_groups=ordered(groups),
        definitions=ordered(read_blocks(conn, sid, "definitions", def_ids)),
        regions=ordered(read_blocks(conn, sid, "def_regions", def_ids)),
        ports=ordered(read_blocks(conn, sid, "def_ports", def_ids)),
        port_connections=ordered(read_blocks(conn, sid, "connections", kid_ids)),
        expressions=ordered(read_blocks(conn, sid, "expressions", kid_ids)),
        files=ordered(read_blocks(conn, sid, "files", ["<all>"])),
        check_findings=ordered(findings.values()))
    return DesignModel.model_construct(project=project, compilation=compilation, **fields)


def _owners(endpoint_id: str) -> list[str]:
    """The instance ids an endpoint id can belong to: every prefix of its path ("ep:a.b.net" -> inst:a.b, inst:a)."""
    path = endpoint_id.split(":", 1)[1]
    out = []
    while "." in path:
        path = path.rpartition(".")[0]
        out.append(f"inst:{path}")
    return out


def read_blocks(conn: sqlite3.Connection, sid: str, kind: str, blocks: list[str]) -> list[Any]:
    """The objects of ``kind`` in ``blocks``, in one query per 900 blocks."""
    out: list[Any] = []
    for n in range(0, len(blocks), 900):
        part = blocks[n:n + 900]
        marks = ",".join("?" * len(part))
        for (data,) in conn.execute(
                f"SELECT data FROM snapshot_blocks WHERE snapshot_id = ? AND kind = ? AND block IN ({marks}) ORDER BY block",
                (sid, kind, *part)):
            out += _ADAPTERS[kind].validate_json(zlib.decompress(data))
    return out