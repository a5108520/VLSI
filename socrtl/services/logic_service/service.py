"""Cached, on-demand access to the logic graph of an instance (what the API calls).

The key contains the snapshot id (derived from the design's content and options), the instance, the limit and the
requested driver ids, so a changed design can never be answered with an old graph and unrelated instances are never
invalidated. Nothing is extracted at start-up: the first request for an instance builds it.
"""

from __future__ import annotations

import threading
import time
import weakref
from collections import OrderedDict

from socrtl.model.schema import DesignModel

from .builder import MAX_OPS, _find_by_id, _is_id_sorted, build_logic_graph, prune_index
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
        _REGIONS.clear()
    prune_index(set())


def prune_cache(keep_sids: set[str]) -> None:
    """Keep cached logic graphs, builder indexes and region tables only for snapshots in ``keep_sids``."""
    with _LOCK:
        for k in [k for k in _CACHE if k[0] not in keep_sids]:
            _CACHE.pop(k, None)
        _REGIONS[:] = [
            (ref, sid, ix)
            for ref, sid, ix in _REGIONS
            if ref() is not None and sid in keep_sids
        ]
    prune_index(keep_sids)


_REGIONS: list[tuple[weakref.ref[DesignModel], str, dict]] = []   # weak refs so evicted models are never pinned in RAM


def region_table(model: DesignModel, graph: LogicGraph) -> dict[str, dict]:
    """Where each node of ``graph`` came from in the RTL: region id -> file / line / column. Only regions that nodes
    reference are returned; a node without a region simply has no location (nothing is made up)."""
    with _LOCK:
        alive: list[tuple[weakref.ref[DesignModel], str, dict]] = []
        ix: dict | None = None
        for ref, sid, tbl in _REGIONS:
            m = ref()
            if m is None:
                continue
            if m is model:
                ix = tbl
            alive.append((ref, sid, tbl))
        _REGIONS[:] = alive
    if ix is None:
        ix = {"files": {f.id: f for f in model.files}, "regions": {}, "sorted": _is_id_sorted(model.regions)}
        with _LOCK:
            _REGIONS.insert(0, (weakref.ref(model), model.snapshot_id, ix))
            del _REGIONS[4:]
    out: dict[str, dict] = {}
    reg_cache = ix["regions"]
    reg_sorted = ix["sorted"]
    for n in graph.nodes:
        rid = n.region_id
        if not rid or rid in out:
            continue
        if rid in reg_cache:
            r = reg_cache[rid]
        else:
            r = _find_by_id(model.regions, rid, reg_sorted)
            reg_cache[rid] = r
        f = ix["files"].get(r.file_id) if r else None
        if r is not None and f is not None:
            out[rid] = {"file": f.rel_path, "start_line": r.start_line, "start_col": r.start_col, "end_line": r.end_line,
                        "end_col": r.end_col, "origin": r.origin.value, "macro": r.macro_name}
    return out
