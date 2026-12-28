"""Per-block copies of what a schematic level needs, so one level can be read without loading the design.

One row per (kind, block): compressed JSON of the objects of that block. The child counts and the findings below a block
(shown on its node) are kept per block too. Extra data next to the normal tables: they stay the source of truth.
"""

from __future__ import annotations

import sqlite3
import zlib
from typing import Any

from pydantic import TypeAdapter

from socrtl.model.schema import (CheckFinding, ConnectivityEdge, DesignModel, Endpoint, EndpointKind, Instance,
                                 InterfaceGroup, PortConnection)

_CLASSES: dict[str, type] = {"children": Instance, "ports": Endpoint, "inner": Endpoint, "connections": PortConnection,
                             "edges": ConnectivityEdge, "groups": InterfaceGroup, "findings": CheckFinding}
_ADAPTERS = {k: TypeAdapter(list[c]) for k, c in _CLASSES.items()}   # type: ignore[valid-type]

_SCHEMA = ("CREATE TABLE IF NOT EXISTS snapshot_blocks (snapshot_id TEXT, kind TEXT, block TEXT, data BLOB, "
           "PRIMARY KEY (snapshot_id, kind, block)) WITHOUT ROWID")


def block_rows(model: DesignModel) -> dict[tuple[str, str], list[Any]]:
    """{(kind, block instance id): objects}."""
    rows: dict[tuple[str, str], list[Any]] = {}

    def put(kind: str, block: str | None, obj: Any) -> None:
        if block:
            rows.setdefault((kind, block), []).append(obj)

    for i in model.instances:
        put("children", i.parent_id or "<top>", i)
    for e in model.endpoints:
        put("ports" if e.kind == EndpointKind.PORT else "inner", e.instance_id, e)
    for c in model.port_connections:
        put("connections", c.instance_id, c)
    for e in model.edges:
        if e.binding_id:
            put("edges", e.binding_id.partition("/")[0], e)
    for g in model.interface_groups:
        put("groups", g.instance_id, g)
    by_path = {i.path: i.id for i in model.instances}
    for f in model.check_findings:
        put("findings", by_path.get(f.instance_path or ""), f)
    return rows


def save_blocks(conn: sqlite3.Connection, sid: str, model: DesignModel) -> None:
    """Write the per-block rows of a snapshot (inside the caller's transaction)."""
    conn.execute(_SCHEMA)
    conn.executemany(
        "INSERT OR REPLACE INTO snapshot_blocks VALUES (?,?,?,?)",
        ((sid, kind, block, zlib.compress(_ADAPTERS[kind].dump_json(objs), 1))
         for (kind, block), objs in block_rows(model).items()))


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