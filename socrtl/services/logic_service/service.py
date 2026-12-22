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