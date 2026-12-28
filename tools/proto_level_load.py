"""Prototype (not used by the tool): how much of a design does ONE level need, and does loading only that match?

    python tools/proto_level_load.py <design.db> <instance path>

Reads the latest snapshot in full (small designs only), groups instances / endpoints / port connections / edges by
instance into a temporary SQLite file with an index, loads one level back from it and compares with the full model.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from socrtl.model.persistence import SnapshotStore  # noqa: E402
from socrtl.model.schema import ConnectivityEdge, Endpoint, Instance, PortConnection  # noqa: E402


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    store = SnapshotStore(Path(sys.argv[1]), read_only=True)
    m = store.load(store.latest_snapshot_id())
    store.close()
    level = next(i for i in m.instances if i.path == sys.argv[2])

    parent = {i.id: i.parent_id or "" for i in m.instances}
    is_port = lambda e: str(getattr(e.kind, "value", e.kind)).lower() == "port"
    # the levels an object is drawn in: a port in its own block and in the parent's; anything else in its own block only
    seen_in = {e.id: {e.instance_id, parent.get(e.instance_id)} if is_port(e) else {e.instance_id} for e in m.endpoints}
    db = sqlite3.connect(Path(tempfile.mkdtemp()) / "by_block.db")
    db.execute("CREATE TABLE rows (kind TEXT, block TEXT, data TEXT)")
    put = lambda kind, block, o: db.execute("INSERT INTO rows VALUES (?,?,?)", (kind, block, o.model_dump_json()))
    for i in m.instances:
        put("inst", i.parent_id or "", i)
    for e in m.endpoints:
        put("port" if is_port(e) else "inner", e.instance_id, e)
    for c in m.port_connections:
        put("pc", c.instance_id, c)
    for e in m.edges:
        for block in seen_in.get(e.source_id, set()) & seen_in.get(e.target_id, set()):
            put("edge", block, e)
    db.execute("CREATE INDEX ix ON rows (kind, block)")
    db.commit()

    def read(kind, cls, blocks):
        out = []
        for n in range(0, len(blocks), 900):
            part = blocks[n:n + 900]
            q = f"SELECT data FROM rows WHERE kind = ? AND block IN ({','.join('?' * len(part))})"
            out += [cls.model_validate_json(r[0]) for r in db.execute(q, (kind, *part))]
        return out

    started = time.perf_counter()
    children = read("inst", Instance, [level.id])
    kids = [c.id for c in children]
    eps = read("port", Endpoint, [level.id, *kids]) + read("inner", Endpoint, [level.id])
    pcs = read("pc", PortConnection, kids)
    edges = {e.id: e for e in read("edge", ConnectivityEdge, [level.id])}
    print(f"RESULT one level read: {time.perf_counter() - started:.2f} s", flush=True)

    ids = {e.id for e in eps}
    blocks = {level.id, *kids}
    want_eps = {e.id for e in m.endpoints if e.instance_id == level.id or (e.instance_id in blocks and is_port(e))}
    want_edges = {e.id for e in m.edges if level.id in seen_in.get(e.source_id, set()) & seen_in.get(e.target_id, set())}
    ok = ({c.id for c in children} == {i.id for i in m.instances if i.parent_id == level.id}
          and ids == want_eps and set(edges) == want_edges)
    for name, got, total in (("instances", len(children) + 1, len(m.instances)), ("endpoints", len(eps), len(m.endpoints)),
                             ("port connections", len(pcs), len(m.port_connections)), ("edges", len(edges), len(m.edges))):
        print(f"RESULT {name}: {got} of {total} ({100 * got / max(total, 1):.1f}%)")
    print(f"RESULT matches the full load: {ok}")


if __name__ == "__main__":
    main()