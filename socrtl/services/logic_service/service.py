"""Cached, on-demand access to the logic graph of an instance (what the API calls).

The key contains the snapshot id (derived from the design's content and options), the instance, the limit and the
requested driver ids, so a changed design can never be answered with an old graph and unrelated instances are never
invalidated. Nothing is extracted at start-up: the first request for an instance builds it.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict

from socrtl.model.schema import DesignModel

from .builder import MAX_OPS, build_logic_graph
from .ir import LogicGraph

_MAX_ENTRIES = 64
_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple, LogicGraph] = OrderedDict()
_STATS = {"hits": 0, "misses": 0}


def logic_graph(model: DesignModel, instance_path: str, *, max_ops: int = MAX_OPS,
                only: tuple[str, ...] | None = None, skip: tuple[str, ...] = ()) -> tuple[LogicGraph, dict]:
    """(graph, info). ``info``: cached (bool), ms (build time, 0 for a hit). KeyError for an unknown instance."""
    key = (model.snapshot_id, instance_path, max_ops, only, skip)
    with _LOCK:
        g = _CACHE.get(key)
        if g is not None:
            _CACHE.move_to_end(key)
            _STATS["hits"] += 1
            return g, {"cached": True, "ms": 0.0}
    t0 = time.perf_counter()
    g = build_logic_graph(model, instance_path, max_ops=max_ops, only=only, skip=skip)
    ms = (time.perf_counter() - t0) * 1000
    with _LOCK:
        _STATS["misses"] += 1
        _CACHE[key] = g
        while len(_CACHE) > _MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return g, {"cached": False, "ms": round(ms, 2)}


def cache_stats() -> dict:
    with _LOCK:
        n = _STATS["hits"] + _STATS["misses"]
        return {**_STATS, "entries": len(_CACHE), "hit_rate": round(_STATS["hits"] / n, 3) if n else None}


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
        _STATS.update(hits=0, misses=0)


_REGIONS: list[tuple[DesignModel, dict]] = []   # a few recent snapshot models (identity-checked)


def region_table(model: DesignModel, graph: LogicGraph) -> dict[str, dict]:
    """Where each node of ``graph`` came from in the RTL: region id -> file / line / column. Only regions that nodes
    reference are returned; a node without a region simply has no location (nothing is made up)."""
    for m, ix in _REGIONS:
        if m is model:
            break
    else:
        ix = {"files": {f.id: f for f in model.files}, "regions": {r.id: r for r in model.regions}}
        _REGIONS.insert(0, (model, ix))
        del _REGIONS[4:]
    out: dict[str, dict] = {}
    for n in graph.nodes:
        rid = n.region_id
        if not rid or rid in out:
            continue
        r = ix["regions"].get(rid)
        f = ix["files"].get(r.file_id) if r else None
        if r is not None and f is not None:
            out[rid] = {"file": f.rel_path, "start_line": r.start_line, "start_col": r.start_col, "end_line": r.end_line,
                        "end_col": r.end_col, "origin": r.origin.value, "macro": r.macro_name}
    return out
