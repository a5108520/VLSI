"""Prototype (not used by the tool): how much memory would compact classes save for the biggest object kinds?

    python tools/proto_compact.py <design.db>

Holds endpoints / edges / port connections / expressions / summaries in three forms and measures each with tracemalloc.
"""

from __future__ import annotations

import dataclasses
import gc
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from socrtl.model.persistence import SnapshotStore  # noqa: E402
from socrtl.model.persistence import store as S  # noqa: E402

ATTRS = ("endpoints", "edges", "port_connections", "expressions", "endpoint_summaries")


def main() -> None:
    store = SnapshotStore(Path(sys.argv[1]), read_only=True)
    model = store.load(store.latest_snapshot_id())
    store.close()
    tables = {t.attr: t.cls for t in S.TABLES if t.attr in ATTRS}
    raw = {a: S._adapter(c).dump_json(list(getattr(model, a))) for a, c in tables.items()}
    counts = {a: len(getattr(model, a)) for a in tables}
    del model
    gc.collect()
    print("RESULT objects: " + ", ".join(f"{a}={n}" for a, n in counts.items()), flush=True)

    def measure(name: str, build) -> None:
        gc.collect()
        gc.disable()
        tracemalloc.start()
        t = time.perf_counter()
        held = {a: build(a) for a in tables}
        seconds = time.perf_counter() - t
        size = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        gc.enable()
        total = sum(len(v) for v in held.values())
        print(f"RESULT {name}: {size / 1e9:.2f} GB, {size / total:.0f} bytes per object (built in {seconds:.1f} s, traced)", flush=True)
        del held

    measure("today (pydantic)", lambda a: S._decode_chunk(tables[a], raw[a]))

    compact = {a: dataclasses.make_dataclass(c.__name__, list(c.model_fields), slots=True, frozen=False)
               for a, c in tables.items()}
    import pydantic_core

    def slotted(a: str):
        names = list(tables[a].model_fields)
        make = compact[a]
        return [make(*[d.get(n) for n in names]) for d in pydantic_core.from_json(raw[a])]

    measure("slotted dataclass", slotted)

    try:
        import msgspec
    except ImportError:
        print("RESULT msgspec: not installed")
        return
    structs = {a: msgspec.defstruct(c.__name__, list(c.model_fields), gc=False) for a, c in tables.items()}
    measure("msgspec struct", lambda a: msgspec.json.decode(raw[a], type=list[structs[a]]))


if __name__ == "__main__":
    main()