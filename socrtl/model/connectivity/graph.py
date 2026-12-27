"""Transparent connectivity graph: range-exact propagation through pure wiring.

An edge is *transparent* if it just moves bits (port binding, alias, a whole
continuous assignment, a constant drive) with a known bit mapping. Anything
else (operators, procedural assignments, UNKNOWN mappings, interface bindings)
*consumes* or *transforms* a value, so it ends a resolved path.

* a **driver** is an endpoint with no incoming transparent edge;
* a **load** is an endpoint with any non-transparent outgoing edge, or none;
* a **pass-through** endpoint has only transparent edges, in and out.

This module powers both the stored RESOLVED layer (driver -> final loads) and
the collapsed views of the trace API. The HIERARCHICAL layer is never altered.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from socrtl.model.schema import ids
from socrtl.model.schema.entities import ConnectivityEdge, Endpoint
from socrtl.model.schema.enums import EdgeKind, EdgeLayer, MappingKind

TRANSPARENT_KINDS = frozenset({EdgeKind.PORT_BINDING, EdgeKind.ALIAS,
                               EdgeKind.CONTINUOUS_ASSIGNMENT, EdgeKind.CONSTANT_DRIVE})
_MAX_HOPS = 64
_MAX_REPLICAS = 64


def is_transparent(e: ConnectivityEdge) -> bool:
    return (e.layer == EdgeLayer.HIERARCHICAL and e.kind in TRANSPARENT_KINDS
            and e.mapping != MappingKind.UNKNOWN and e.width is not None
            and e.source_lsb is not None and e.target_lsb is not None)


def target_extent(e: ConnectivityEdge) -> int:
    return e.target_width or e.width or 0


def map_down(e: ConnectivityEdge, lo: int, w: int) -> list[tuple[int, int, int]]:
    """Bits [lo, lo+w) of the edge *source* -> [(target_lo, width, offset_in_query)]."""
    assert e.source_lsb is not None and e.width is not None and e.target_lsb is not None
    a, b = max(lo, e.source_lsb), min(lo + w, e.source_lsb + e.width)
    if a >= b:
        return []
    soff = a - lo
    if e.mapping == MappingKind.REPLICATED:
        reps = max(1, target_extent(e) // e.width)
        if reps > _MAX_REPLICAS:
            return [(e.target_lsb, target_extent(e), soff)]  # coarse: whole replicated range
        return [(e.target_lsb + k * e.width + (a - e.source_lsb), b - a, soff) for k in range(reps)]
    return [(e.target_lsb + (a - e.source_lsb), b - a, soff)]


def map_up(e: ConnectivityEdge, lo: int, w: int) -> list[tuple[int, int, int]]:
    """Bits [lo, lo+w) of the edge *target* -> [(source_lo, width, offset_in_query)]."""
    assert e.source_lsb is not None and e.width is not None and e.target_lsb is not None
    a, b = max(lo, e.target_lsb), min(lo + w, e.target_lsb + target_extent(e))
    if a >= b:
        return []
    if e.mapping == MappingKind.REPLICATED:
        out = []
        for k in range(max(1, target_extent(e) // e.width)):
            blk_lo = e.target_lsb + k * e.width
            x, y = max(a, blk_lo), min(b, blk_lo + e.width)
            if x < y:
                out.append((e.source_lsb + (x - blk_lo), y - x, x - lo))
        return out
    if e.mapping in (MappingKind.ZERO_EXTENDED, MappingKind.SIGN_EXTENDED):
        b = min(b, e.target_lsb + e.width)  # only the low `width` bits come from the source
        if a >= b:
            return []
    return [(e.source_lsb + (a - e.target_lsb), b - a, a - lo)]


@dataclass(frozen=True)
class Reach:
    """A bit range ``[lo, lo+width)`` of ``endpoint_id`` reached from the queried
    range; ``origin_lo`` is where the piece starts in the *queried* endpoint's
    coordinates; ``hops`` are the hierarchical edge ids walked (query -> reach)."""

    endpoint_id: str
    lo: int
    width: int
    origin_lo: int
    hops: tuple[str, ...]
    mappings: tuple[MappingKind, ...]


@dataclass
class Graph:
    endpoints: dict[str, Endpoint]
    edges: Sequence[ConnectivityEdge]
    t_out: dict[str, list[ConnectivityEdge]] = field(default_factory=dict)
    t_in: dict[str, list[ConnectivityEdge]] = field(default_factory=dict)
    out_all: dict[str, list[ConnectivityEdge]] = field(default_factory=dict)
    in_all: dict[str, list[ConnectivityEdge]] = field(default_factory=dict)
    by_id: dict[str, ConnectivityEdge] = field(default_factory=dict)

    def __post_init__(self) -> None:
        edges = self.edges
        if len(edges) > 1000:
            from socrtl.model.gc_pause import paused

            with paused():
                self._build(edges)
        else:
            self._build(edges)

    def _build(self, edges: Sequence[ConnectivityEdge]) -> None:
        by_id = self.by_id
        out_all = self.out_all
        in_all = self.in_all
        t_out = self.t_out
        t_in = self.t_in
        HIER = EdgeLayer.HIERARCHICAL
        BIDIR = EdgeKind.BIDIRECTIONAL
        UNK = MappingKind.UNKNOWN
        TK = TRANSPARENT_KINDS
        for e in edges:
            if e.layer != HIER:
                continue
            by_id[e.id] = e
            src = e.source_id
            dst = e.target_id
            lst = out_all.get(src)
            if lst is None:
                out_all[src] = [e]
            else:
                lst.append(e)
            lst = in_all.get(dst)
            if lst is None:
                in_all[dst] = [e]
            else:
                lst.append(e)
            k = e.kind
            if k == BIDIR:  # flows both ways
                lst = out_all.get(dst)
                if lst is None:
                    out_all[dst] = [e]
                else:
                    lst.append(e)
                lst = in_all.get(src)
                if lst is None:
                    in_all[src] = [e]
                else:
                    lst.append(e)
            elif (k in TK and e.mapping != UNK and e.width is not None
                  and e.source_lsb is not None and e.target_lsb is not None):
                lst = t_out.get(src)
                if lst is None:
                    t_out[src] = [e]
                else:
                    lst.append(e)
                lst = t_in.get(dst)
                if lst is None:
                    t_in[dst] = [e]
                else:
                    lst.append(e)

    # ------------------------------------------------------------ predicates
    def is_driver(self, ep: str) -> bool:
        return not self.t_in.get(ep)

    def is_load(self, ep: str) -> bool:
        outs = self.out_all.get(ep, ())
        return not outs or any(not is_transparent(e) or e.kind == EdgeKind.BIDIRECTIONAL
                               for e in outs)

    def is_passthrough(self, ep: str) -> bool:
        ins, outs = self.in_all.get(ep, ()), self.out_all.get(ep, ())
        return (bool(ins) and bool(outs)
                and all(is_transparent(e) and e.kind != EdgeKind.BIDIRECTIONAL for e in ins)
                and all(is_transparent(e) and e.kind != EdgeKind.BIDIRECTIONAL for e in outs))

    # ------------------------------------------------------------ propagation
    def downstream(self, ep: str, lo: int, w: int) -> list[Reach]:
        """Every load reachable from bits [lo, lo+w) of ``ep`` through transparent edges."""
        out: list[Reach] = []
        self._down(ep, lo, w, lo, (), (), set(), out, ep)
        return out

    def _down(self, ep, lo, w, origin_lo, hops, maps, seen, out, start) -> None:
        if len(hops) >= _MAX_HOPS:
            return
        for e in self.t_out.get(ep, ()):
            for tlo, tw, soff in map_down(e, lo, w):
                key = (e.target_id, tlo, tw, origin_lo + soff)
                if key in seen:
                    continue
                seen.add(key)
                h, m = (*hops, e.id), (*maps, e.mapping)
                if self.is_load(e.target_id):
                    out.append(Reach(e.target_id, tlo, tw, origin_lo + soff, h, m))
                self._down(e.target_id, tlo, tw, origin_lo + soff, h, m, seen, out, start)

    def upstream(self, ep: str, lo: int, w: int) -> list[Reach]:
        """Every driver of bits [lo, lo+w) of ``ep``, through transparent edges. Bits with no
        transparent incoming edge are attributed to the endpoint itself."""
        out: list[Reach] = []
        self._up(ep, lo, w, lo, (), (), set(), out)
        return out

    def _up(self, ep, lo, w, origin_lo, hops, maps, seen, out) -> None:
        covered: list[tuple[int, int]] = []
        if len(hops) < _MAX_HOPS:
            for e in self.t_in.get(ep, ()):
                for slo, sw, toff in map_up(e, lo, w):
                    covered.append((lo + toff, lo + toff + sw))
                    key = (e.source_id, slo, sw, origin_lo + toff)
                    if key in seen:
                        continue
                    seen.add(key)
                    self._up(e.source_id, slo, sw, origin_lo + toff, (*hops, e.id),
                             (*maps, e.mapping), seen, out)
        # bits of this endpoint not produced by any transparent edge: it is their driver
        for a, b in _uncovered(lo, lo + w, covered):
            if hops:  # reached via at least one hop (the queried endpoint itself is not a "driver" row)
                out.append(Reach(ep, a, b - a, origin_lo + (a - lo), hops, maps))
            elif not self.t_in.get(ep):
                out.append(Reach(ep, a, b - a, origin_lo + (a - lo), (), ()))


def _uncovered(lo: int, hi: int, covered: list[tuple[int, int]]) -> list[tuple[int, int]]:
    cur, out = lo, []
    for a, b in sorted(covered):
        if a > cur:
            out.append((cur, min(a, hi)))
        cur = max(cur, b)
    if cur < hi:
        out.append((cur, hi))
    return [(a, b) for a, b in out if a < b]


def compose_mapping(maps: tuple[MappingKind, ...]) -> tuple[MappingKind, str | None]:
    kinds = [m for m in maps if m != MappingKind.DIRECT]
    if not kinds:
        return MappingKind.DIRECT, None
    uniq = list(dict.fromkeys(kinds))
    return uniq[0], ("+".join(k.value for k in uniq) if len(uniq) > 1 else None)


def build_resolved_edges(endpoints: dict[str, Endpoint],
                         edges: list[ConnectivityEdge]) -> list[ConnectivityEdge]:
    """RESOLVED layer: one edge per (driver range -> final load range). Each carries the
    hierarchical edges it collapses (``path_edges``) so the hierarchy is never lost."""
    g = Graph(endpoints, edges)
    out: dict[str, ConnectivityEdge] = {}
    for eid in sorted(g.t_out):
        if not g.is_driver(eid):
            continue
        ep = endpoints.get(eid)
        if ep is None or ep.width is None:
            continue
        for r in g.downstream(eid, 0, ep.width):
            mapping, detail = compose_mapping(r.mappings)
            rid = ids.edge_id("RESOLVED", eid, r.origin_lo, r.endpoint_id, r.lo, r.width,
                              ">".join(r.hops))
            first = g.by_id[r.hops[0]]
            out.setdefault(rid, ConnectivityEdge(
                id=rid, kind=first.kind, layer=EdgeLayer.RESOLVED, source_id=eid,
                source_lsb=r.origin_lo, target_id=r.endpoint_id, target_lsb=r.lo, width=r.width,
                mapping=mapping, detail=detail or f"{len(r.hops)} hops", path_edges=r.hops,
                region_id=None))
    return sorted(out.values(), key=lambda e: e.id)
