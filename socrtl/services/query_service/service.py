"""Query Service: reads ONLY the normalized design model (never a compiler).

Trace semantics
---------------
* ``hierarchical`` (default): every hop of the source-faithful graph, including
  operators and procedural assignments.
* ``collapsed``: same graph, but pure pass-through endpoints (only wiring in and out)
  are hidden; the edge records how many hops it spans and which endpoints it skipped.
* ``resolved`` (``preserve_hierarchy=False``): driver -> final loads, one edge each.

Bit ranges are tracked through every step (``bits=(lo, width)`` starts at a slice);
edges whose range is unknown (operators) are followed but flagged. All traces are
bounded by ``max_depth`` and ``max_nodes`` (default 500); ``truncated`` says if the cap hit.
"""

from __future__ import annotations

from bisect import bisect_right
import difflib
import heapq
import re
import threading
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any

from socrtl.model.connectivity.graph import (
    Graph,
    compose_mapping,
    is_transparent,
    map_down,
    map_up,
)
from socrtl.model.persistence import SnapshotStore, StoreError
from socrtl.model.schema import (
    Definition,
    DesignModel,
    Diagnostic,
    Endpoint,
    EndpointKind,
    Instance,
    MappingKind,
    Severity,
)
from socrtl.model.schema.entities import ConnectivityEdge
from socrtl.model.schema.enums import EdgeKind, EdgeLayer
from socrtl.source.source_map import SourceMap, SourceSnippet

from .grouping import group_paths
from .portgroups import _CLK, _RST
from .models import (
    BindingInfo,
    EndpointInfo,
    Hop,
    InstanceInfo,
    PortInfo,
    QueryError,
    TraceEdge,
    TraceFrontier,
    TraceNode,
    TraceResult,
)

DEFAULT_MAX_NODES = 500
_SEV_ORDER = {Severity.NOTE: 0, Severity.WARNING: 1, Severity.ERROR: 2, Severity.FATAL: 3}
_NUM_RE = re.compile(r"(\d+)")
_CONN_CACHE_MAX = 64


def _natural(s: str) -> list[int | str]:
    return [int(t) if t.isdigit() else t for t in _NUM_RE.split(s)]


@dataclass(frozen=True)
class _Step:
    neighbour: str
    rng: tuple[int, int] | None  # (lo, width) in the neighbour's coordinates, None = unknown
    edge: ConnectivityEdge
    mappings: tuple[MappingKind, ...]
    via: tuple[str, ...]
    hops: int
    edge_ids: tuple[str, ...]
    unknown_range: bool


class QueryService:
    def __init__(self, model: DesignModel) -> None:
        from socrtl.model.gc_pause import paused

        with paused():   # the indexes are millions of entries on a big design: 5x faster without the collector
            self._index(model)

    def _index(self, model: DesignModel) -> None:
        self.model = model
        m = model
        self._idx_lock = threading.RLock()
        inst: dict[str, Instance] = {}
        inst_by_id: dict[str, Instance] = {}
        children: dict[str, list[Instance]] = {}
        for i in m.instances:
            inst[i.path] = i
            inst_by_id[i.id] = i
            pid = i.parent_id
            if pid:
                lst = children.get(pid)
                if lst is None:
                    children[pid] = [i]
                else:
                    lst.append(i)
        self._inst = inst
        self._inst_by_id = inst_by_id
        self._children = children
        self._children_sorted: set[str] = set()
        self._defs = {d.name: d for d in m.definitions}
        self._defs_by_id = {d.id: d for d in m.definitions}
        ports_by_def: dict[str, list] = {}
        for p in m.ports:
            lst = ports_by_def.get(p.definition_id)
            if lst is None:
                ports_by_def[p.definition_id] = [p]
            else:
                lst.append(p)
        for v in ports_by_def.values():
            if len(v) > 1:
                v.sort(key=lambda p: p.index)
        self._ports_by_def = ports_by_def
        # Heavy full-chip indexes built lazily on first access so QueryService(model) stays fast on 100k+ instance SoCs
        self._ep_idx: dict[str, Endpoint] | None = None
        self._ep_by_id_idx: dict[str, Endpoint] | None = None
        self._ep_by_inst_idx: dict[str, list[Endpoint]] | None = None
        self._summary_idx: dict[str, object] | None = None
        self._conn_idx: dict[tuple[str, str], object] | None = None
        self._expr_idx: dict[str, object] | None = None
        self._graph: Graph | None = None
        self._smap: SourceMap | None = None
        self._edges_by_binding: dict[str, list[ConnectivityEdge]] | None = None
        self._ff_edge_ids: frozenset[str] | None = None
        self._conn_cache: OrderedDict[tuple, dict] = OrderedDict()

    def _ensure_ep_maps(self) -> None:
        if self._ep_idx is not None:
            return
        with self._idx_lock:
            if self._ep_idx is not None:
                return
            from socrtl.model.gc_pause import paused

            with paused():
                ep: dict[str, Endpoint] = {}
                ep_by_id: dict[str, Endpoint] = {}
                for e in self.model.endpoints:
                    ep[e.path] = e
                    ep_by_id[e.id] = e
                self._ep_by_id_idx = ep_by_id
                self._ep_idx = ep

    @property
    def _ep(self) -> dict[str, Endpoint]:
        if self._ep_idx is None:
            self._ensure_ep_maps()
        return self._ep_idx  # type: ignore[return-value]

    @property
    def _ep_by_id(self) -> dict[str, Endpoint]:
        if self._ep_by_id_idx is None:
            self._ensure_ep_maps()
        return self._ep_by_id_idx  # type: ignore[return-value]

    @property
    def _ep_by_inst(self) -> dict[str, list[Endpoint]]:
        idx = self._ep_by_inst_idx
        if idx is None:
            with self._idx_lock:
                idx = self._ep_by_inst_idx
                if idx is None:
                    from socrtl.model.gc_pause import paused

                    with paused():
                        idx = {}
                        for e in self.model.endpoints:
                            iid = e.instance_id
                            lst = idx.get(iid)
                            if lst is None:
                                idx[iid] = [e]
                            else:
                                lst.append(e)
                        self._ep_by_inst_idx = idx
        return idx

    @property
    def _summary(self) -> dict[str, Any]:
        idx = self._summary_idx
        if idx is None:
            with self._idx_lock:
                idx = self._summary_idx
                if idx is None:
                    from socrtl.model.gc_pause import paused

                    with paused():
                        idx = {s.endpoint_id: s for s in self.model.endpoint_summaries}
                        self._summary_idx = idx
        return idx

    @property
    def _conn(self) -> dict[tuple[str, str], Any]:
        idx = self._conn_idx
        if idx is None:
            with self._idx_lock:
                idx = self._conn_idx
                if idx is None:
                    from socrtl.model.gc_pause import paused

                    with paused():
                        idx = {(c.instance_id, c.port_name): c for c in self.model.port_connections}
                        self._conn_idx = idx
        return idx

    @property
    def _expr(self) -> dict[str, Any]:
        idx = self._expr_idx
        if idx is None:
            with self._idx_lock:
                idx = self._expr_idx
                if idx is None:
                    from socrtl.model.gc_pause import paused

                    with paused():
                        idx = {x.id: x for x in self.model.expressions}
                        self._expr_idx = idx
        return idx

    @property
    def inst_by_path(self) -> dict[str, Instance]:
        """Read-only view of instance path -> Instance mapping."""
        return self._inst

    @property
    def children_map(self) -> dict[str, list[Instance]]:
        """Read-only view of parent instance id -> child Instance list."""
        return self._children

    @property
    def ep_by_id_map(self) -> dict[str, Endpoint]:
        """Read-only view of endpoint id -> Endpoint mapping (lazily built)."""
        return self._ep_by_id

    @property
    def ep_by_inst_map(self) -> dict[str, list[Endpoint]]:
        """Read-only view of instance id -> Endpoint list (lazily built)."""
        return self._ep_by_inst

    @classmethod
    def from_store(cls, store: SnapshotStore, snapshot_id: str | None = None) -> QueryService:
        sid = snapshot_id or store.latest_snapshot_id()
        if sid is None:
            raise QueryError("the database contains no snapshots: run 'compile' first")
        from socrtl.model.gc_pause import collect_before_load, freeze, paused

        collect_before_load()
        try:
            with paused():
                q = cls(store.load(sid))
        except StoreError as exc:
            raise QueryError(str(exc)) from exc
        freeze()   # later collections skip the loaded design (a full one scanned it all: seconds, at random moments)
        return q

    @property
    def graph(self) -> Graph:
        g = self._graph
        if g is None:
            with self._idx_lock:
                g = self._graph
                if g is None:
                    from socrtl.model.gc_pause import paused

                    with paused():
                        g = Graph(self._ep_by_id, self.model.edges)
                        self._graph = g
        return g

    # ------------------------------------------------------------ lookups
    def _suggest(self, key: str, universe: list[str], what: str) -> QueryError:
        close = difflib.get_close_matches(key, universe, n=3, cutoff=0.6)
        hint = f" Did you mean: {', '.join(close)}?" if close else ""
        return QueryError(f"unknown {what} '{key}'.{hint}")

    def get_top(self) -> list[Instance]:
        return sorted((i for i in self.model.instances if i.is_top), key=lambda i: i.path)

    def get_definition(self, name: str) -> Definition:
        d = self._defs.get(name)
        if d is None:
            raise self._suggest(name, sorted(self._defs), "definition")
        return d

    def get_instance(self, path: str) -> InstanceInfo:
        path = path.removeprefix("inst:")
        i = self._inst.get(path)
        if i is None:
            raise self._suggest(path, sorted(self._inst), "instance")
        d = self._defs_by_id[i.definition_id]
        return InstanceInfo(instance=i, definition=d, children=len(self._children.get(i.id, ())),
                            ports=len(self._ports_by_def.get(d.id, ())),
                            parameters=dict(i.parameter_values))

    def _sorted_children(self, inst_id: str) -> list[Instance]:
        kids = self._children.get(inst_id)
        if not kids:
            return []
        if len(kids) > 1 and inst_id not in self._children_sorted:
            with self._idx_lock:
                if inst_id not in self._children_sorted:
                    kids = sorted(kids, key=lambda i: _natural(i.path))
                    self._children[inst_id] = kids
                    self._children_sorted.add(inst_id)
        return self._children[inst_id]

    def list_children(self, path: str) -> list[Instance]:
        i = self.get_instance(path).instance
        return list(self._sorted_children(i.id))

    def hierarchy(self, depth: int = 5, root: str | None = None,
                  group_replicated: bool = True) -> list[dict]:
        """Depth-first listing. Replicated siblings (u[0], u[1], ...) collapse into one row
        labelled ``u[0:3]`` with ``group_size`` when ``group_replicated``."""
        from .grouping import _label, group_key

        tops = [self.get_instance(root).instance] if root else self.get_top()
        rows: list[dict] = []

        def visit(inst: Instance, d: int, label: str | None = None, size: int = 1) -> None:
            kids = self._sorted_children(inst.id) if d < depth else self._children.get(inst.id, ())
            rows.append({"path": inst.path, "name": label or inst.name,
                         "definition": inst.definition_name, "depth": d,
                         "child_count": len(kids), "group_size": size})
            if d >= depth:
                return
            seen: dict[str, list[Instance]] = {}
            order: list[str] = []
            for k in kids:
                key = group_key(k.path) if group_replicated else k.path
                if key not in seen:
                    order.append(key)
                seen.setdefault(key, []).append(k)
            for key in order:
                members = seen[key]
                if len(members) > 1 and group_replicated and key != members[0].path:
                    full = _label(key, [m.path for m in members])
                    lbl = full[len(inst.path) + 1:] if full.startswith(inst.path + ".") else full
                    visit(members[0], d + 1, lbl, len(members))
                else:
                    for m in members:
                        visit(m, d + 1)

        for t in tops:
            visit(t, 0)
        return rows

    def hierarchy_search(self, query: str, limit: int = 300) -> dict:
        """Server-side hierarchy search: returns matched instances + their ancestor chains as flat depth-first rows."""
        from socrtl.services.pattern import compile_pattern

        q = query.strip()
        if not q:
            return {"rows": [], "matches": 0, "truncated": False}
        m = compile_pattern(q, "substring")
        keep: set[str] = set()
        matches = 0
        truncated = False

        def walk(inst: Instance, ancestors: list[str]) -> None:
            nonlocal matches, truncated
            if m(inst.name) or m(inst.path) or m(inst.definition_name):
                if matches >= limit:
                    truncated = True
                    return
                matches += 1
                keep.update(ancestors)
                keep.add(inst.id)
            ancestors.append(inst.id)
            for k in self._sorted_children(inst.id):
                walk(k, ancestors)
            ancestors.pop()

        for t in self.get_top():
            walk(t, [])

        rows: list[dict] = []

        def emit(inst: Instance, d: int) -> None:
            if inst.id not in keep:
                return
            kids = self._sorted_children(inst.id)
            rows.append({"path": inst.path, "name": inst.name,
                         "definition": inst.definition_name, "depth": d,
                         "child_count": len(kids), "group_size": 1})
            for k in kids:
                emit(k, d + 1)

        for t in self.get_top():
            emit(t, 0)
        return {"rows": rows, "matches": matches, "truncated": truncated}

    def instance_connectivity(
        self,
        instance_path: str,
        mode: str = "resolved",
        max_hops: int = 64,
        max_peers_per_port: int = 200,
        max_rows: int = 2000,
        ignore_clk_rst: bool = False,
    ) -> dict:
        """All instances/cells connected to ``instance_path``, with a per-port net / from / to detail table.

        ``mode="resolved"`` traces through transparent pass-through hierarchy to the real connected cell ports;
        ``mode="direct"`` stops at immediate sibling / parent ports. Bit ranges are tracked through every step.

        ``max_peers_per_port`` (0 = unlimited) and ``max_rows`` (0 = unlimited) bound fanout on high-fanout nets
        (clocks, resets, broadcast buses) so huge SoCs respond in milliseconds; ``ignore_clk_rst=True`` skips
        clock/reset ports and avoids expanding through clk/rst nets.
        """
        if mode not in ("resolved", "direct"):
            raise QueryError("mode must be 'resolved' or 'direct'")
        if max_peers_per_port < 0 or max_rows < 0:
            raise QueryError("max_peers_per_port and max_rows must be >= 0")

        norm_path = instance_path.removeprefix("inst:")
        cache_key = (norm_path, mode, max_hops, max_peers_per_port, max_rows, bool(ignore_clk_rst))
        with self._idx_lock:
            hit = self._conn_cache.get(cache_key)
            if hit is not None:
                self._conn_cache.move_to_end(cache_key)
                return hit

        info = self.get_instance(norm_path)
        target = info.instance
        target_path = target.path
        target_prefix = target_path + "."
        target_id = target.id
        target_parent_id = target.parent_id
        target_is_top = target.is_top
        ports = self.list_ports(target_path)
        g = self.graph

        ep_map = self._ep
        ep_by_id = self._ep_by_id
        inst_by_id = self._inst_by_id
        children_map = self._children
        out_all = g.out_all
        in_all = g.in_all
        BIDIR = EdgeKind.BIDIRECTIONAL
        CONST_DRIVE = EdgeKind.CONSTANT_DRIVE
        EP_CONST = EndpointKind.CONSTANT
        EP_PORT = EndpointKind.PORT
        EP_NET = EndpointKind.NET
        EP_VAR = EndpointKind.VARIABLE
        is_direct_mode = mode == "direct"
        is_resolved_mode = mode == "resolved"

        def _fmt_rng(rng: tuple[int, int] | None) -> str:
            if rng is None:
                return ""
            lo, w = rng
            return f"[{lo + w - 1}:{lo}]" if w > 1 else f"[{lo}]"

        rows: list[dict] = []
        seen_rows: set[tuple] = set()
        truncated = False
        rows_capped = False
        truncated_ports: list[dict] = []
        skipped_clk_rst = 0
        port_row_count = 0
        port_capped = False

        def _add_row(p: PortInfo, link_dir: str, net: str, peer_kind: str, peer_inst: str, peer_def: str,
                     peer_port: str, hops: int, via: tuple[str, ...], mapping: str,
                     target_rng: tuple[int, int] | None = None,
                     peer_rng: tuple[int, int] | None = None) -> bool:
            nonlocal truncated, rows_capped, port_row_count, port_capped
            tr = _fmt_rng(target_rng)
            pr = _fmt_rng(peer_rng)
            key = (p.name, link_dir, net, peer_kind, peer_inst, peer_port, tr, pr)
            if key in seen_rows:
                return True
            if max_peers_per_port > 0 and port_row_count >= max_peers_per_port:
                port_capped = True
                truncated = True
                return False
            if max_rows > 0 and len(rows) >= max_rows:
                rows_capped = True
                truncated = True
                return False
            seen_rows.add(key)
            if peer_kind == "unconnected":
                if link_dir == "in":
                    from_inst, from_port, to_inst, to_port = "", "", target_path, p.name
                elif link_dir == "out":
                    from_inst, from_port, to_inst, to_port = target_path, p.name, "", ""
                else:
                    from_inst, from_port, to_inst, to_port = target_path, p.name, target_path, p.name
            elif link_dir == "in":
                from_inst, from_port, to_inst, to_port = peer_inst, peer_port, target_path, p.name
            else:
                from_inst, from_port, to_inst, to_port = target_path, p.name, peer_inst, peer_port
            rows.append({
                "target_port": p.name,
                "target_direction": p.direction,
                "target_range": tr,
                "width": target_rng[1] if target_rng is not None else p.width,
                "link_direction": link_dir,
                "net": net,
                "expression": p.expression or "",
                "peer_kind": peer_kind,
                "peer_instance": peer_inst,
                "peer_definition": peer_def,
                "peer_port": peer_port,
                "peer_range": pr,
                "from_instance": from_inst,
                "from_port": from_port,
                "to_instance": to_inst,
                "to_port": to_port,
                "hops": hops,
                "via": list(via),
                "mapping": mapping,
            })
            port_row_count += 1
            return True

        for p in ports:
            if rows_capped:
                break
            if ignore_clk_rst and (_CLK.search(p.name) or _RST.search(p.name)):
                skipped_clk_rst += 1
                continue

            port_row_count = 0
            port_capped = False
            ep = ep_map.get(f"{target_path}.{p.name}")
            if target_is_top:
                dirs = ([("loads", "out")] if p.direction == "input"
                        else [("drivers", "in")] if p.direction == "output"
                        else [("drivers", "in"), ("loads", "out")])
            else:
                dirs = ([("drivers", "in")] if p.direction == "input"
                        else [("loads", "out")] if p.direction == "output"
                        else [("drivers", "in"), ("loads", "out")])
            found_any = False
            start_rng = (0, ep.width) if ep is not None and ep.width else None
            if ep is not None:
                ep_id = ep.id
                for trace_dir, link_dir in dirs:
                    if port_capped or rows_capped:
                        break
                    is_loads = trace_dir == "loads"
                    edges_map = out_all if is_loads else in_all
                    # (cur_id, cur_rng, orig_rng, hops, first_net, via, last_map)
                    q: deque[tuple[str, tuple[int, int] | None, tuple[int, int] | None, int, str, tuple[str, ...], str]] = deque(
                        [(ep_id, start_rng, start_rng, 0, "", (), "DIRECT")])
                    visited: set[tuple[str, tuple[int, int] | None]] = {(ep_id, start_rng)}
                    while q and not port_capped and not rows_capped:
                        cur_id, cur_rng, orig_rng, hops, first_net, via, last_map = q.popleft()
                        cur_edges = edges_map.get(cur_id)
                        if not cur_edges:
                            continue
                        is_root = cur_id == ep_id
                        for e in cur_edges:
                            if port_capped or rows_capped:
                                break
                            ek = e.kind
                            rev = (ek == BIDIR and ((is_loads and e.target_id == cur_id)
                                                    or (not is_loads and e.source_id == cur_id)))
                            nb_id = (e.source_id if rev else e.target_id) if is_loads else (
                                e.target_id if rev else e.source_id)
                            nb = ep_by_id.get(nb_id)
                            if nb is None:
                                continue
                            nb_inst = inst_by_id.get(nb.instance_id)
                            if nb_inst is None:
                                continue
                            if is_root:
                                nb_ip = nb_inst.path
                                inside = nb_ip == target_path or nb_ip.startswith(target_prefix)
                                if not target_is_top and inside:
                                    continue
                                if target_is_top and not inside:
                                    continue
                            if ignore_clk_rst and (_CLK.search(nb.name) or _RST.search(nb.name)):
                                continue

                            down = is_loads != rev
                            pieces: list[tuple[tuple[int, int] | None, tuple[int, int] | None]]
                            if cur_rng is None or not is_transparent_range(e):
                                nb_w = nb.width
                                pieces = [((0, nb_w) if nb_w else None, orig_rng)]
                            else:
                                mapped = map_down(e, *cur_rng) if down else map_up(e, *cur_rng)
                                if not mapped:
                                    continue
                                pieces = []
                                for n_lo, n_w, off in mapped:
                                    if orig_rng is not None:
                                        o_w = min(n_w, max(1, orig_rng[1] - off))
                                        n_orig: tuple[int, int] | None = (orig_rng[0] + off, o_w)
                                    else:
                                        n_orig = None
                                    pieces.append(((n_lo, n_w), n_orig))

                            nb_kind = nb.kind
                            net_path = first_net or (nb.path if (nb_kind == EP_NET or nb_kind == EP_VAR) else "")
                            mp = e.mapping.value if hasattr(e.mapping, "value") else str(e.mapping)
                            for nb_rng, step_orig in pieces:
                                if port_capped or rows_capped:
                                    break
                                if ek == CONST_DRIVE or nb_kind == EP_CONST:
                                    if _add_row(p, link_dir, net_path or p.expression or "", "constant", "<const>", "",
                                                e.detail or nb.name or p.expression or "const", hops + 1, via, mp,
                                                step_orig, nb_rng):
                                        found_any = True
                                    continue
                                if nb_kind == EP_PORT:
                                    if nb_inst.id == target_id:
                                        if _add_row(p, link_dir, net_path or p.expression or "", "instance",
                                                    nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                    step_orig, nb_rng):
                                            found_any = True
                                        continue
                                    if nb_inst.is_top:
                                        if _add_row(p, link_dir, net_path or p.expression or "", "top_port",
                                                    nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                    step_orig, nb_rng):
                                            found_any = True
                                        continue
                                    if is_direct_mode and (
                                        nb_inst.parent_id == target_parent_id
                                        or nb_inst.id == target_parent_id
                                        or (target_is_top and nb_inst.parent_id == target_id)
                                    ):
                                        if _add_row(p, link_dir, net_path or p.expression or "", "instance",
                                                    nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                    step_orig, nb_rng):
                                            found_any = True
                                        continue
                                    # In resolved mode, pass through ONLY hierarchical containers (instances with
                                    # children), never stepping into a leaf cell's internal continuous assignments.
                                    if is_resolved_mode and children_map.get(nb_inst.id):
                                        nb_next = edges_map.get(nb_id)
                                        if nb_next:
                                            has_trans = False
                                            for ne in nb_next:
                                                nrev = (ne.kind == BIDIR and ((is_loads and ne.target_id == nb_id)
                                                                              or (not is_loads and ne.source_id == nb_id)))
                                                nnb_id = (ne.source_id if nrev else ne.target_id) if is_loads else (
                                                    ne.target_id if nrev else ne.source_id)
                                                if nnb_id == cur_id or nnb_id not in ep_by_id:
                                                    continue
                                                if is_transparent(ne):
                                                    has_trans = True
                                                    break
                                            if has_trans:
                                                if hops + 1 < max_hops:
                                                    st = (nb_id, nb_rng)
                                                    if st not in visited:
                                                        visited.add(st)
                                                        q.append((nb_id, nb_rng, step_orig, hops + 1, net_path, (*via, nb.path), mp))
                                                    continue
                                                truncated = True
                                    if _add_row(p, link_dir, net_path or p.expression or "", "instance",
                                                nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                step_orig, nb_rng):
                                        found_any = True
                                    continue
                                # NET / VARIABLE
                                if is_transparent(e):
                                    nb_next = edges_map.get(nb_id)
                                    if nb_next:
                                        has_nxt = False
                                        has_trans = False
                                        for ne in nb_next:
                                            nrev = (ne.kind == BIDIR and ((is_loads and ne.target_id == nb_id)
                                                                          or (not is_loads and ne.source_id == nb_id)))
                                            nnb_id = (ne.source_id if nrev else ne.target_id) if is_loads else (
                                                ne.target_id if nrev else ne.source_id)
                                            if nnb_id == cur_id or nnb_id not in ep_by_id:
                                                continue
                                            has_nxt = True
                                            if is_transparent(ne):
                                                has_trans = True
                                                break
                                        if has_nxt:
                                            if has_trans:
                                                if hops + 1 < max_hops:
                                                    st = (nb_id, nb_rng)
                                                    if st not in visited:
                                                        visited.add(st)
                                                        q.append((nb_id, nb_rng, step_orig, hops + 1, net_path, via, mp))
                                                    continue
                                                truncated = True
                                            if _add_row(p, link_dir, net_path or nb.path, "logic",
                                                        nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                        step_orig, nb_rng):
                                                found_any = True
                                            continue
                                else:
                                    if _add_row(p, link_dir, net_path or nb.path, "logic",
                                                nb_inst.path, nb_inst.definition_name, nb.name, hops + 1, via, mp,
                                                step_orig, nb_rng):
                                        found_any = True
            if port_capped:
                truncated_ports.append({"port": p.name, "shown": port_row_count, "limit": max_peers_per_port})
            if not found_any and not port_capped and not rows_capped:
                if p.direction == "inout":
                    link_dir = "inout"
                else:
                    link_dir = ("out" if p.direction == "input" else "in") if target_is_top else (
                        "in" if p.direction == "input" else "out")
                _add_row(p, link_dir, p.expression or "", "unconnected", "", "", "", 0, (), "", start_rng, None)

        peer_map: dict[tuple[str, str, str], dict] = {}
        for r in rows:
            if r["peer_kind"] == "unconnected":
                continue
            pk = (r["peer_instance"], r["peer_definition"], r["peer_kind"])
            pm = peer_map.get(pk)
            if pm is None:
                pm = {
                    "instance": r["peer_instance"],
                    "definition": r["peer_definition"],
                    "kind": r["peer_kind"],
                    "in_count": 0,
                    "out_count": 0,
                    "total_links": 0,
                    "ports": [],
                }
                peer_map[pk] = pm
            pm["total_links"] += 1
            if r["link_direction"] == "in":
                pm["in_count"] += 1
            else:
                pm["out_count"] += 1
            if len(pm["ports"]) < 12 and r["target_port"] not in pm["ports"]:
                pm["ports"].append(r["target_port"])

        peers = sorted(peer_map.values(), key=lambda x: (-x["total_links"], x["instance"]))
        rows.sort(key=lambda r: (_natural(r["target_port"]), r["link_direction"], r["target_range"], r["peer_instance"], r["peer_port"]))
        result = {
            "instance": target_path,
            "name": target.name,
            "definition": info.definition.name,
            "is_top": target_is_top,
            "mode": mode,
            "truncated": truncated,
            "rows_truncated": rows_capped,
            "truncated_ports": truncated_ports,
            "max_rows": max_rows,
            "max_peers_per_port": max_peers_per_port,
            "ignore_clk_rst": bool(ignore_clk_rst),
            "skipped_clk_rst": skipped_clk_rst,
            "peer_count": len(peers),
            "port_count": len(ports),
            "peers": peers,
            "rows": rows,
        }
        with self._idx_lock:
            self._conn_cache[cache_key] = result
            while len(self._conn_cache) > _CONN_CACHE_MAX:
                self._conn_cache.popitem(last=False)
        return result

    def list_ports(self, instance_path: str) -> list[PortInfo]:
        info = self.get_instance(instance_path)
        i = info.instance
        i_id = i.id
        i_prefix = f"{i.path}."
        ep_map = self._ep
        conn_map = self._conn
        expr_map = self._expr
        sum_map = self._summary
        out = []
        for p in self._ports_by_def.get(info.definition.id, ()):
            pname = p.name
            ep = ep_map.get(i_prefix + pname)
            conn = conn_map.get((i_id, pname))
            expr = expr_map.get(conn.expression_id) if conn and conn.expression_id else None
            s = sum_map.get(ep.id) if ep else None
            out.append(PortInfo.model_construct(
                name=pname, direction=p.direction.value, width=p.width, type_text=p.type_text,
                endpoint_id=ep.id if ep else None,
                connected=bool(expr) or (conn is not None and conn.expression_id is not None),
                expression=expr.text if expr else None,
                drivers=s.in_edges if s else 0, loads=s.out_edges if s else 0,
                fully_driven=s.fully_driven if s else None))
        return out

    def get_endpoint(self, path: str) -> EndpointInfo:
        ep = self._resolve_endpoint(path)
        inst = self._inst_by_id[ep.instance_id]
        return EndpointInfo(endpoint=ep, summary=self._summary.get(ep.id), instance_path=inst.path)

    def _resolve_endpoint(self, path: str) -> Endpoint:
        path = path.removeprefix("ep:")
        ep = self._ep.get(path)
        if ep is None:
            raise self._suggest(path, sorted(self._ep), "endpoint")
        return ep

    def find_signal(self, scope: str, name: str) -> list[Endpoint]:
        i = self.get_instance(scope).instance
        eps = self._ep_by_inst.get(i.id, [])
        exact = [e for e in eps if e.name == name]
        if exact:
            return exact
        key = re.sub(r"\[\d+\]", "[*]", name)
        return [e for e in eps if re.sub(r"\[\d+\]", "[*]", e.name) == key]

    def get_port_binding(self, instance_path: str, port: str) -> BindingInfo:
        i = self.get_instance(instance_path).instance
        c = self._conn.get((i.id, port))
        if c is None:
            names = [p.name for p in self._ports_by_def.get(i.definition_id, ())]
            raise self._suggest(port, names, f"port of {i.path}")
        expr = self._expr.get(c.expression_id) if c.expression_id else None
        if self._edges_by_binding is None:
            idx: dict[str, list[ConnectivityEdge]] = {}
            for e in self.model.edges:
                if e.binding_id:
                    idx.setdefault(e.binding_id, []).append(e)
            self._edges_by_binding = idx
        edges = tuple(self._edges_by_binding.get(c.id, ()))
        return BindingInfo(instance=i.path, port=port, connection=c,
                           expression_text=expr.text if expr else None,
                           unconnected=c.expression_id is None, edges=edges)

    # ------------------------------------------------------- driver / load
    def _range(self, ep: Endpoint, bits: tuple[int, int] | None) -> tuple[int, int] | None:
        if bits is not None:
            lo, w = bits
            if ep.width is not None and (lo < 0 or w <= 0 or lo + w > ep.width):
                raise QueryError(f"bits [{lo}+:{w}] are outside {ep.path} (width {ep.width})")
            return bits
        return (0, ep.width) if ep.width else None

    def find_drivers(self, endpoint: str, bits: tuple[int, int] | None = None,
                     resolved: bool = False) -> list[Hop]:
        return self._neighbours(endpoint, bits, resolved, "drivers")

    def find_loads(self, endpoint: str, bits: tuple[int, int] | None = None,
                   resolved: bool = False) -> list[Hop]:
        return self._neighbours(endpoint, bits, resolved, "loads")

    def _neighbours(self, endpoint: str, bits, resolved: bool, direction: str) -> list[Hop]:
        ep = self._resolve_endpoint(endpoint)
        rng = self._range(ep, bits)
        out: list[Hop] = []
        if resolved:
            g = self.graph
            if rng is None:
                raise QueryError(f"{ep.path} has no fixed width: resolved queries need a bit range")
            reaches = (g.upstream if direction == "drivers" else g.downstream)(ep.id, *rng)
            for r in reaches:
                mapping, detail = compose_mapping(r.mappings)
                via = tuple(self._via_ids(r.hops, direction))
                out.append(Hop(endpoint_id=r.endpoint_id, path=r.endpoint_id.removeprefix("ep:"),
                               lo=r.lo, width=r.width, mapping=mapping.value,
                               kind=g.by_id[r.hops[0]].kind.value if r.hops else "",
                               layer=EdgeLayer.RESOLVED.value, via=via, hops=len(r.hops),
                               detail=detail))
            if direction == "loads":  # also direct consumers that are not wiring
                out.extend(self._direct(ep, rng, direction, only_nontransparent=True))
        else:
            out = self._direct(ep, rng, direction)
        out.sort(key=lambda h: _natural(h.path))
        return out

    def _via_ids(self, hops: tuple[str, ...], direction: str) -> list[str]:
        ids_: list[str] = []
        for h in hops[:-1] if direction == "loads" else hops[:-1]:
            e = self.graph.by_id[h]
            ids_.append((e.target_id if direction == "loads" else e.source_id).removeprefix("ep:"))
        return ids_

    def _direct(self, ep: Endpoint, rng, direction: str, only_nontransparent: bool = False
                ) -> list[Hop]:
        out = []
        for st in self._steps(ep.id, rng, direction, collapse=False):
            if only_nontransparent and is_transparent(st.edge):
                continue
            out.append(self._hop(st))
        return out

    def _hop(self, st: _Step) -> Hop:
        mapping, detail = compose_mapping(st.mappings)
        lo, w = st.rng if st.rng else (None, None)
        return Hop(endpoint_id=st.neighbour, path=st.neighbour.removeprefix("ep:"), lo=lo, width=w,
                   mapping=st.edge.mapping.value if st.hops == 1 else mapping.value,
                   kind=st.edge.kind.value, layer=st.edge.layer.value,
                   via=tuple(v.removeprefix("ep:") for v in st.via), hops=st.hops,
                   detail=st.edge.detail if st.hops == 1 else detail, edge_id=st.edge.id)

    # ---------------------------------------------------------------- steps
    def _steps(self, ep_id: str, rng, direction: str, collapse: bool,
               _seen: set | None = None, _via: tuple[str, ...] = (),
               _maps: tuple[MappingKind, ...] = (), _eids: tuple[str, ...] = (),
               root: str | None = None) -> list[_Step]:
        g = self.graph
        edges = g.out_all if direction == "loads" else g.in_all
        out: list[_Step] = []
        seen = _seen if _seen is not None else set()
        for e in edges.get(ep_id, ()):
            rev = (e.kind == EdgeKind.BIDIRECTIONAL and
                   ((direction == "loads" and e.target_id == ep_id) or
                    (direction == "drivers" and e.source_id == ep_id)))
            nb = (e.source_id if rev else e.target_id) if direction == "loads" else (
                e.target_id if rev else e.source_id)
            down = (direction == "loads") != rev
            pieces: list[tuple[int, int] | None]
            unknown = False
            if rng is None or not is_transparent_range(e):
                pieces, unknown = [self._full(nb)], True
            else:
                mapped = map_down(e, *rng) if down else map_up(e, *rng)
                pieces = [(a, b) for a, b, _ in mapped]
                if not pieces:
                    continue
            for p in pieces:
                key = (ep_id, nb, p, e.id)
                if key in seen:
                    continue
                seen.add(key)
                maps = (*_maps, e.mapping)
                eids = (*_eids, e.id)
                if collapse and nb != root and g.is_passthrough(nb) and len(eids) < 64:
                    out.extend(self._steps(nb, p, direction, True, seen, (*_via, nb), maps,
                                           eids, root))
                else:
                    out.append(_Step(nb, p, e, maps, _via, len(eids), eids, unknown))
        return out

    def _full(self, ep_id: str) -> tuple[int, int] | None:
        ep = self._ep_by_id.get(ep_id)
        return (0, ep.width) if ep and ep.width else None

    # ---------------------------------------------------------------- trace
    def _ff_edges(self) -> frozenset[str]:
        """IDs of procedural assignment edges belonging to an ``always_ff`` block (cached lazily)."""
        if self._ff_edge_ids is not None:
            return self._ff_edge_ids
        regions = {r.id: r for r in self.model.regions}
        procs: dict[str, list[tuple[int, int, str]]] = {}
        for p in self.model.processes:
            r = regions.get(p.region_id or "")
            if r is not None and p.kind.value != "continuous_assign":
                procs.setdefault(r.file_id, []).append((r.start_byte, r.end_byte, p.kind.value))
        proc_starts: dict[str, list[int]] = {}
        for fid, plist in procs.items():
            plist.sort(key=lambda x: (x[0], -(x[1] - x[0])))
            proc_starts[fid] = [x[0] for x in plist]
        region_is_ff: dict[str, bool] = {}
        ff_ids: set[str] = set()
        for e in self.model.edges:
            if e.kind != EdgeKind.PROCEDURAL_ASSIGNMENT or not e.region_id:
                continue
            rid = e.region_id
            is_ff = region_is_ff.get(rid)
            if is_ff is None:
                is_ff = False
                r = regions.get(rid)
                if r is not None:
                    plist = procs.get(r.file_id)
                    if plist:
                        idx = bisect_right(proc_starts[r.file_id], r.start_byte) - 1
                        best_span = None
                        best_kind = ""
                        while idx >= 0:
                            ps, pe, pk = plist[idx]
                            if r.start_byte < pe:
                                span = pe - ps
                                if best_span is None or span < best_span:
                                    best_span = span
                                    best_kind = pk
                            idx -= 1
                        is_ff = best_kind == "always_ff"
                region_is_ff[rid] = is_ff
            if is_ff:
                ff_ids.add(e.id)
        self._ff_edge_ids = frozenset(ff_ids)
        return self._ff_edge_ids

    @staticmethod
    def _is_clk_rst(ep: Endpoint) -> bool:
        return bool(_CLK.search(ep.name) or _RST.search(ep.name))

    def _parse_endpoint_bits(self, spec: str) -> tuple[str, tuple[int, int] | None]:
        """Parse an optional trailing bit slice ``path[msb:lsb]`` or ``path[bit]`` when ``path`` is not itself an endpoint."""
        raw = spec.removeprefix("ep:")
        if raw in self._ep:
            return raw, None
        m = re.match(r"^(.*)\[(\d+):(\d+)\]$", raw)
        if m and m.group(1) in self._ep:
            a, b = int(m.group(2)), int(m.group(3))
            lo = min(a, b)
            return m.group(1), (lo, abs(a - b) + 1)
        m = re.match(r"^(.*)\[(\d+)\]$", raw)
        if m and m.group(1) in self._ep:
            return m.group(1), (int(m.group(2)), 1)
        return raw, None

    def trace_upstream(self, endpoint: str, **kw) -> TraceResult:
        return self.trace_connectivity(endpoint, direction="drivers", **kw)

    def trace_downstream(self, endpoint: str, **kw) -> TraceResult:
        return self.trace_connectivity(endpoint, direction="loads", **kw)

    def trace_connectivity(self, endpoint: str, direction: str = "both", max_depth: int = 10,
                           max_nodes: int = DEFAULT_MAX_NODES, preserve_hierarchy: bool = True,
                           collapse_passthrough: bool = False,
                           bits: tuple[int, int] | None = None,
                           group_replicated: bool = True,
                           stop_at_ff: bool = False,
                           ignore_clk_rst: bool = False) -> TraceResult:
        if direction not in ("loads", "drivers", "both"):
            raise QueryError("direction must be 'loads', 'drivers' or 'both'")
        if max_nodes < 1 or max_depth < 0:
            raise QueryError("max_nodes must be >= 1 and max_depth >= 0")
        ep_path, parsed_bits = self._parse_endpoint_bits(endpoint)
        root = self._resolve_endpoint(ep_path)
        use_bits = bits if bits is not None else parsed_bits
        rng = self._range(root, use_bits)
        mode = ("resolved" if not preserve_hierarchy
                else "collapsed" if collapse_passthrough else "hierarchical")
        nodes: dict[str, TraceNode] = {root.id: self._node(root, 0, "root")}
        edges: dict[tuple, TraceEdge] = {}
        notes: list[str] = []
        truncated = False
        cut: dict[tuple[str, str], None] = {}   # (endpoint id, direction) the trace stopped at, in order
        ff_stopped = False
        clk_rst_skipped = False

        dirs = ("loads", "drivers") if direction == "both" else (direction,)
        for d in dirs:
            if mode == "resolved":
                truncated |= self._trace_resolved(root, rng, d, max_nodes, nodes, edges, cut,
                                                  ignore_clk_rst=ignore_clk_rst)
            else:
                tr, ffs, crs = self._trace_bfs(root, rng, d, max_depth, max_nodes,
                                               mode == "collapsed", nodes, edges, cut,
                                               stop_at_ff=stop_at_ff, ignore_clk_rst=ignore_clk_rst)
                truncated |= tr
                ff_stopped |= ffs
                clk_rst_skipped |= crs
        if any(e.mapping == MappingKind.UNKNOWN.value for e in edges.values()):
            notes.append("some edges have no bit mapping (operators/dynamic selects): "
                         "traced as dependencies, ranges below them are not narrowed")
        if ff_stopped:
            notes.append("stopped at flip-flop (always_ff) boundaries")
        if clk_rst_skipped:
            notes.append("skipped clock/reset endpoints")
        paths = [n.path for n in nodes.values() if n.endpoint_id != root.id]
        return TraceResult(
            root=root.path, direction=direction, mode=mode, bits=use_bits, max_depth=max_depth,
            max_nodes=max_nodes, truncated=truncated, nodes=tuple(nodes.values()),
            edges=tuple(edges.values()),
            groups=group_paths(paths) if group_replicated else (), notes=tuple(notes),
            frontier=tuple(TraceFrontier(path=self._ep_by_id[i].path, direction=d) for i, d in cut))

    def _node(self, ep: Endpoint, depth: int, direction: str | None) -> TraceNode:
        pdir = ep.direction.value if ep.kind == EndpointKind.PORT and ep.direction is not None else None
        return TraceNode(endpoint_id=ep.id, path=ep.path, kind=ep.kind.value,
                         instance_path=self._inst_by_id[ep.instance_id].path, width=ep.width,
                         depth=depth, direction=direction, port_direction=pdir)

    def _trace_bfs(self, root: Endpoint, rng, direction: str, max_depth: int, max_nodes: int,
                   collapse: bool, nodes: dict, edges: dict,
                   cut: dict[tuple[str, str], None] | None = None,
                   stop_at_ff: bool = False, ignore_clk_rst: bool = False) -> tuple[bool, bool, bool]:
        """Breadth-first; ``cut`` gets each node whose neighbours the depth / node limit left out."""
        truncated = False
        ff_stopped = False
        clk_rst_skipped = False
        cut = {} if cut is None else cut
        ff_ids = self._ff_edges() if stop_at_ff else frozenset()
        q: deque[tuple[str, tuple[int, int] | None, int]] = deque([(root.id, rng, 0)])
        visited: set[tuple] = {(root.id, rng)}
        while q:
            cur, crng, depth = q.popleft()
            if depth >= max_depth:
                # truncated only if the cap hides a node we have not already reached
                for s in self._steps(cur, crng, direction, collapse, root=root.id):
                    if ignore_clk_rst and s.neighbour != root.id and self._is_clk_rst(self._ep_by_id[s.neighbour]):
                        continue
                    if stop_at_ff and direction == "drivers" and depth > 0 and s.edge.id in ff_ids:
                        continue
                    if s.neighbour not in nodes:
                        truncated = True
                        cut[(cur, direction)] = None
                        break
                continue
            for st in self._steps(cur, crng, direction, collapse, root=root.id):
                nb_ep = self._ep_by_id[st.neighbour]
                if ignore_clk_rst and st.neighbour != root.id and self._is_clk_rst(nb_ep):
                    clk_rst_skipped = True
                    continue
                is_ff_step = stop_at_ff and any(eid in ff_ids for eid in st.edge_ids)
                if is_ff_step and direction == "drivers" and depth > 0:
                    # Stop at the launching flop's Q output (do not cross into its D-cone)
                    ff_stopped = True
                    continue
                if st.neighbour not in nodes:
                    if len(nodes) >= max_nodes:
                        truncated = True
                        cut[(cur, direction)] = None
                        continue
                    nodes[st.neighbour] = self._node(nb_ep, depth + 1, direction)
                src, dst = (cur, st.neighbour) if direction == "loads" else (st.neighbour, cur)
                key = (st.edge.id if st.hops == 1 else "|".join(st.edge_ids), src, dst)
                if key not in edges:
                    mapping, detail = compose_mapping(st.mappings)
                    edges[key] = TraceEdge(
                        source=src.removeprefix("ep:"), target=dst.removeprefix("ep:"),
                        kind=st.edge.kind.value, layer=st.edge.layer.value,
                        mapping=st.edge.mapping.value if st.hops == 1 else mapping.value,
                        source_lsb=st.edge.source_lsb if st.hops == 1 else None,
                        target_lsb=st.edge.target_lsb if st.hops == 1 else None,
                        width=st.edge.width if st.hops == 1 else None,
                        target_width=st.edge.target_width if st.hops == 1 else None,
                        hops=st.hops, via=tuple(v.removeprefix("ep:") for v in st.via),
                        detail=st.edge.detail if st.hops == 1 else detail, edge_id=st.edge.id)
                if is_ff_step and direction == "loads":
                    # Capturing flop reached as a leaf; do not continue past its Q output
                    ff_stopped = True
                    continue
                state = (st.neighbour, st.rng)
                if state not in visited and st.neighbour in nodes:
                    visited.add(state)
                    q.append((st.neighbour, st.rng, depth + 1))
        return truncated, ff_stopped, clk_rst_skipped

    def _trace_resolved(self, root: Endpoint, rng, direction: str, max_nodes: int,
                        nodes: dict, edges: dict,
                        cut: dict[tuple[str, str], None] | None = None,
                        ignore_clk_rst: bool = False) -> bool:
        truncated = False
        hops = self._neighbours(root.path, rng if rng and rng != (0, root.width) else None,
                                True, direction) if rng else []
        for h in hops:
            nb_ep = self._ep_by_id.get(h.endpoint_id)
            if ignore_clk_rst and nb_ep is not None and h.endpoint_id != root.id and self._is_clk_rst(nb_ep):
                continue
            if h.endpoint_id not in nodes:
                if len(nodes) >= max_nodes:
                    truncated = True
                    if cut is not None:
                        cut[(root.id, direction)] = None
                    continue
                nodes[h.endpoint_id] = self._node(self._ep_by_id[h.endpoint_id], 1, direction)
            src, dst = (root.path, h.path) if direction == "loads" else (h.path, root.path)
            key = (h.edge_id or h.endpoint_id, h.layer, src, dst, h.lo, h.width)
            edges.setdefault(key, TraceEdge(
                source=src, target=dst, kind=h.kind, layer=h.layer, mapping=h.mapping,
                source_lsb=None, target_lsb=h.lo, width=h.width, target_width=None,
                hops=h.hops, via=h.via, detail=h.detail, edge_id=h.edge_id))
        return truncated

    @staticmethod
    def _ranges_overlap(a: tuple[int, int] | None, b: tuple[int, int] | None) -> bool:
        if a is None or b is None:
            return True
        return max(a[0], b[0]) < min(a[0] + a[1], b[0] + b[1])

    @staticmethod
    def _is_direct_edge(e: ConnectivityEdge) -> bool:
        """True for pure wire/port edges (skipping through-logic / procedural / operator edges)."""
        return is_transparent(e) or (e.kind == EdgeKind.BIDIRECTIONAL and e.mapping != MappingKind.UNKNOWN)

    def _path_bfs_states(self, s: Endpoint, s_rng: tuple[int, int] | None, max_depth: int,
                         want: dict[str, tuple[int, int] | None], stop_on_first: bool,
                         mode: str = "resolved",
                         forbidden_nodes: set[str] | None = None,
                         forbidden_edges: set[tuple[str, str]] | None = None
                         ) -> tuple[dict[tuple[str, tuple[int, int] | None], tuple[tuple[str, tuple[int, int] | None], ConnectivityEdge]],
                                    dict[str, tuple[str, tuple[int, int] | None]]]:
        """Bit-slice-aware BFS from ``(s.id, s_rng)`` over outgoing edges using ``map_down``/``map_up``."""
        if mode not in ("resolved", "direct"):
            raise QueryError("mode must be 'resolved' or 'direct'")
        g = self.graph
        start: tuple[str, tuple[int, int] | None] = (s.id, s_rng)
        prev: dict[tuple[str, tuple[int, int] | None], tuple[tuple[str, tuple[int, int] | None], ConnectivityEdge]] = {}
        reached: dict[str, tuple[str, tuple[int, int] | None]] = {}
        if s.id in want and self._ranges_overlap(s_rng, want[s.id]):
            reached[s.id] = start
            if stop_on_first:
                return prev, reached
        q: deque[tuple[str, tuple[int, int] | None, int]] = deque([(s.id, s_rng, 0)])
        seen: set[tuple[str, tuple[int, int] | None]] = {start}
        direct_only = mode == "direct"
        while q:
            cur, crng, d = q.popleft()
            if d >= max_depth:
                continue
            for e in g.out_all.get(cur, ()):
                if direct_only and not self._is_direct_edge(e):
                    continue
                if forbidden_edges and (cur, e.id) in forbidden_edges:
                    continue
                rev = (e.kind == EdgeKind.BIDIRECTIONAL and e.target_id == cur)
                nb = e.source_id if rev else e.target_id
                if forbidden_nodes and nb in forbidden_nodes:
                    continue
                down = not rev
                if crng is None or not is_transparent_range(e):
                    pieces: list[tuple[int, int] | None] = [self._full(nb)]
                else:
                    mapped = map_down(e, *crng) if down else map_up(e, *crng)
                    pieces = [(a, b) for a, b, _ in mapped]
                    if not pieces:
                        continue
                for nrng in pieces:
                    st = (nb, nrng)
                    if st in seen:
                        continue
                    seen.add(st)
                    prev[st] = ((cur, crng), e)
                    if nb in want and nb not in reached and self._ranges_overlap(nrng, want[nb]):
                        reached[nb] = st
                        if stop_on_first:
                            return prev, reached
                    q.append((nb, nrng, d + 1))
        return prev, reached

    def _shortest_state_path(self, s: Endpoint, s_rng: tuple[int, int] | None, t_id: str,
                             t_filter: tuple[int, int] | None, max_depth: int, mode: str,
                             forbidden_nodes: set[str] | None = None,
                             forbidden_edges: set[tuple[str, str]] | None = None
                             ) -> list[tuple[str, tuple[int, int] | None, ConnectivityEdge, str, tuple[int, int] | None]] | None:
        prev, reached = self._path_bfs_states(s, s_rng, max_depth, {t_id: t_filter}, stop_on_first=True,
                                              mode=mode, forbidden_nodes=forbidden_nodes,
                                              forbidden_edges=forbidden_edges)
        if t_id not in reached:
            return None
        steps: list[tuple[str, tuple[int, int] | None, ConnectivityEdge, str, tuple[int, int] | None]] = []
        cur_st = reached[t_id]
        start_st = (s.id, s_rng)
        while cur_st != start_st:
            p_st, e = prev[cur_st]
            steps.append((p_st[0], p_st[1], e, cur_st[0], cur_st[1]))
            cur_st = p_st
        steps.reverse()
        return steps

    def get_connection_path(self, source: str, destination: str, max_depth: int = 64,
                            src_bits: tuple[int, int] | None = None,
                            dst_bits: tuple[int, int] | None = None,
                            mode: str = "resolved") -> TraceResult:
        """Shortest bit-valid chain of hierarchical edges from ``source`` to ``destination``
        (supports optional ``path[msb:lsb]`` / ``path[bit]`` bit slices). Empty if none.
        ``mode="direct"`` restricts traversal to wire/port-only edges (skipping through-logic)."""
        if mode not in ("resolved", "direct"):
            raise QueryError("mode must be 'resolved' or 'direct'")
        if max_depth < 1:
            raise QueryError("max_depth must be >= 1")
        s_path, s_parsed = self._parse_endpoint_bits(source)
        t_path, t_parsed = self._parse_endpoint_bits(destination)
        s, t = self._resolve_endpoint(s_path), self._resolve_endpoint(t_path)
        s_use = src_bits if src_bits is not None else s_parsed
        t_use = dst_bits if dst_bits is not None else t_parsed
        s_rng = self._range(s, s_use)
        t_filter = self._range(t, t_use) if t_use is not None else None
        steps = self._shortest_state_path(s, s_rng, t.id, t_filter, max_depth, mode)
        found = steps is not None
        chain = [(st[0], st[2]) for st in (steps or ())]
        return self._path_result(s, chain, max_depth,
                                 () if found else (f"no connection from {source} to {destination}",),
                                 bits=s_use, result_mode="path" if mode == "resolved" else "direct")

    def get_connection_paths(self, source: str, destination: str, max_depth: int = 64,
                             src_bits: tuple[int, int] | None = None,
                             dst_bits: tuple[int, int] | None = None,
                             mode: str = "resolved", max_paths: int = 1) -> list[TraceResult]:
        """Up to ``max_paths`` shortest simple bit-valid paths from ``source`` to ``destination`` (Yen's algorithm)."""
        if mode not in ("resolved", "direct"):
            raise QueryError("mode must be 'resolved' or 'direct'")
        if max_depth < 1 or max_paths < 1:
            raise QueryError("max_depth and max_paths must be >= 1")
        s_path, s_parsed = self._parse_endpoint_bits(source)
        t_path, t_parsed = self._parse_endpoint_bits(destination)
        s, t = self._resolve_endpoint(s_path), self._resolve_endpoint(t_path)
        s_use = src_bits if src_bits is not None else s_parsed
        t_use = dst_bits if dst_bits is not None else t_parsed
        s_rng = self._range(s, s_use)
        t_filter = self._range(t, t_use) if t_use is not None else None
        rmode = "path" if mode == "resolved" else "direct"

        first = self._shortest_state_path(s, s_rng, t.id, t_filter, max_depth, mode)
        if first is None:
            return []
        if max_paths == 1 or not first:
            return [self._path_result(s, [(st[0], st[2]) for st in first], max_depth, (), bits=s_use, result_mode=rmode)]

        accepted = [first]
        seen_keys: set[tuple[str, ...]] = {tuple(st[2].id for st in first)}
        candidates: list[tuple[int, tuple[str, ...], int, list]] = []
        seq = 0

        while len(accepted) < max_paths:
            prev_path = accepted[-1]
            for i in range(len(prev_path)):
                spur_ep_id, spur_rng = prev_path[i][0], prev_path[i][1]
                root_path = prev_path[:i]
                root_edge_ids = [st[2].id for st in root_path]
                forbidden_nodes = {st[0] for st in root_path}
                forbidden_edges: set[tuple[str, str]] = set()
                for p in accepted:
                    if len(p) > i and [st[2].id for st in p[:i]] == root_edge_ids and p[i][0] == spur_ep_id:
                        forbidden_edges.add((p[i][0], p[i][2].id))
                rem_depth = max_depth - len(root_path)
                if rem_depth <= 0:
                    continue
                spur_ep = self._ep_by_id[spur_ep_id]
                spur_path = self._shortest_state_path(spur_ep, spur_rng, t.id, t_filter, rem_depth, mode,
                                                      forbidden_nodes=forbidden_nodes,
                                                      forbidden_edges=forbidden_edges)
                if spur_path is None:
                    continue
                total_path = root_path + spur_path
                # Ensure path is simple (no repeated endpoint along nodes)
                node_seq = [s.id, *(st[3] for st in total_path)]
                if len(node_seq) != len(set(node_seq)):
                    continue
                ekey = tuple(st[2].id for st in total_path)
                if ekey in seen_keys:
                    continue
                seen_keys.add(ekey)
                seq += 1
                heapq.heappush(candidates, (len(total_path), ekey, seq, total_path))
            if not candidates:
                break
            _, _, _, best = heapq.heappop(candidates)
            accepted.append(best)

        return [
            self._path_result(s, [(st[0], st[2]) for st in path], max_depth, (), bits=s_use, result_mode=rmode)
            for path in accepted
        ]

    def endpoints_matching(self, pattern: str, limit: int = 500) -> tuple[list[Endpoint], bool]:
        """Ports / nets / variables whose full path matches ``pattern`` (glob / regex, see socrtl.services.pattern),
        sorted; a literal is resolved exactly (stripping optional trailing bit-slice). Returns (endpoints, truncated)."""
        from socrtl.services.pattern import compile_pattern, is_pattern

        if not is_pattern(pattern):
            ep_path, _ = self._parse_endpoint_bits(pattern)
            return [self._resolve_endpoint(ep_path)], False
        m = compile_pattern(pattern)
        hits = sorted((e for e in self.model.endpoints
                       if e.kind in (EndpointKind.PORT, EndpointKind.NET, EndpointKind.VARIABLE) and m(e.path)),
                      key=lambda e: e.path)
        return hits[:limit], len(hits) > limit

    def find_paths(self, source: str, destination: str, max_depth: int = 64, max_sources: int = 200,
                   max_destinations: int = 2000, max_paths: int = 200, mode: str = "resolved") -> dict:
        """Path finder over PATTERNS: the shortest bit-valid chain from every source matching ``source`` to every
        destination matching ``destination`` (one breadth-first search per source). Shortest paths first, capped."""
        from socrtl.services.pattern import is_pattern

        if mode not in ("resolved", "direct"):
            raise QueryError("mode must be 'resolved' or 'direct'")
        if max_depth < 1:
            raise QueryError("max_depth must be >= 1")
        _, s_parsed = (None, None) if is_pattern(source) else self._parse_endpoint_bits(source)
        _, d_parsed = (None, None) if is_pattern(destination) else self._parse_endpoint_bits(destination)
        srcs, s_trunc = self.endpoints_matching(source, max_sources)
        dsts, d_trunc = self.endpoints_matching(destination, max_destinations)
        want = {d.id: (self._range(d, d_parsed) if d_parsed is not None else None) for d in dsts}
        rmode = "path" if mode == "resolved" else "direct"
        found: list[TraceResult] = []
        unreached = 0
        for s in srcs:
            s_rng = self._range(s, s_parsed)
            prev, reached = self._path_bfs_states(s, s_rng, max_depth, want, stop_on_first=False, mode=mode)
            unreached += sum(1 for d_ in dsts if d_.id != s.id and d_.id not in reached)
            start_st = (s.id, s_rng)
            for t_id, goal_st in reached.items():
                if t_id == s.id:
                    continue
                chain: list[tuple[str, ConnectivityEdge]] = []
                cur_st = goal_st
                while cur_st != start_st:
                    p_st, e = prev[cur_st]
                    chain.append((p_st[0], e))
                    cur_st = p_st
                chain.reverse()
                found.append(self._path_result(s, chain, max_depth, (), bits=s_parsed, result_mode=rmode))
        found.sort(key=lambda r: (len(r.edges), r.root, r.edges[-1].target if r.edges else ""))
        return {"sources": len(srcs), "destinations": len(dsts), "sources_truncated": s_trunc,
                "destinations_truncated": d_trunc, "found": len(found), "unconnected_pairs": unreached,
                "truncated": len(found) > max_paths,
                "paths": [r.model_dump(mode="json") for r in found[:max_paths]]}

    def _path_result(self, s: Endpoint, chain: list[tuple[str, ConnectivityEdge]], max_depth: int,
                     notes: tuple[str, ...], bits: tuple[int, int] | None = None,
                     result_mode: str = "path") -> TraceResult:
        nodes = {s.id: self._node(s, 0, "root")}
        tedges: list[TraceEdge] = []
        for depth, (p, e) in enumerate(chain, 1):
            nb = e.target_id if e.target_id != p else e.source_id
            nodes[nb] = self._node(self._ep_by_id[nb], depth, "loads")
            tedges.append(TraceEdge(
                source=p.removeprefix("ep:"), target=nb.removeprefix("ep:"), kind=e.kind.value,
                layer=e.layer.value, mapping=e.mapping.value, source_lsb=e.source_lsb,
                target_lsb=e.target_lsb, width=e.width, target_width=e.target_width,
                detail=e.detail, edge_id=e.id))
        return TraceResult(
            root=s.path, direction="loads", mode=result_mode, bits=bits, max_depth=max_depth,
            max_nodes=len(nodes), truncated=False, nodes=tuple(nodes.values()),
            edges=tuple(tedges), notes=notes)

    # ------------------------------------------------------------- misc
    def find_references(self, object_id: str) -> dict[str, list[str]]:
        """Everything that points at ``object_id`` (endpoint path/id, instance path/id, definition)."""
        m = self.model
        refs: dict[str, list[str]] = {}
        oid = object_id
        ep = self._ep.get(oid.removeprefix("ep:"))
        if ep is not None:
            refs["edges_in"] = [e.id for e in m.edges if e.target_id == ep.id]
            refs["edges_out"] = [e.id for e in m.edges if e.source_id == ep.id]
            refs["expressions"] = [x.id for x in m.expressions if x.endpoint_id == ep.id]
            refs["port_connections"] = [c.id for c in m.port_connections
                                        if c.port_endpoint_id == ep.id]
            return {k: v for k, v in refs.items() if v}
        inst = self._inst.get(oid.removeprefix("inst:"))
        if inst is not None:
            refs["children"] = [c.id for c in self._sorted_children(inst.id)]
            refs["port_connections"] = [c.id for c in m.port_connections
                                        if c.instance_id == inst.id]
            refs["endpoints"] = [e.id for e in self._ep_by_inst.get(inst.id, ())]
            return {k: v for k, v in refs.items() if v}
        d = self._defs.get(oid) or self._defs_by_id.get(oid)
        if d is not None:
            refs["instances"] = [i.id for i in m.instances if i.definition_id == d.id]
            return refs
        raise QueryError(f"unknown object '{object_id}' (expected an endpoint/instance path or definition)")

    def object_region_id(self, object_id: str) -> str | None:
        """Region of any object: region / finding / expression / connection id, endpoint or
        instance path (with or without prefix), definition name, port/signal ids."""
        m = self.model
        if not hasattr(self, "_obj_region"):
            idx: dict[str, str] = {}
            for coll in (m.definitions, m.ports, m.parameters, m.signals, m.processes,
                         m.instances, m.expressions, m.port_connections, m.endpoints,
                         m.diagnostics, m.check_findings):
                for o in coll:
                    r = getattr(o, "region_id", None)
                    if r:
                        idx[o.id] = r
            for c in m.port_connections:  # an unconnected `.p()` has no expression region
                if c.id not in idx:
                    sx = next((x for x in m.instance_syntax if x.instance_id == c.instance_id), None)
                    it = next((i for i in sx.items if i.name == c.port_name), None) if sx else None
                    if it and it.item_region_id:
                        idx[c.id] = it.item_region_id
            self._obj_region = idx
        idx = self._obj_region  # type: ignore[attr-defined]
        for cand in (object_id, f"ep:{object_id}", f"inst:{object_id}"):
            if cand in idx:
                return idx[cand]
        if "." in object_id:  # an instance port without a region of its own: its binding in the parent (`.din(mux_y[3:0])`)
            inst, name = object_id.rsplit(".", 1)
            if f"inst:{inst}/conn:{name}" in idx:
                return idx[f"inst:{inst}/conn:{name}"]
        d = self._defs.get(object_id)
        if d is not None:
            return idx.get(d.id)
        if object_id.startswith("region:") and any(r.id == object_id for r in m.regions):
            return object_id
        return None

    def get_source(self, object_id: str) -> SourceSnippet:
        rid = self.object_region_id(object_id)
        if rid is None:
            raise QueryError(f"object '{object_id}' has no source region")
        if self._smap is None:
            self._smap = SourceMap(self.model)
        self._smap._object_region[object_id] = rid  # type: ignore[attr-defined]
        return self._smap.get_source(object_id)

    def get_diagnostics(self, min_severity: Severity | None = None) -> list[Diagnostic]:
        floor = _SEV_ORDER[min_severity] if min_severity else -1
        return [d for d in self.model.diagnostics if _SEV_ORDER[d.severity] >= floor]


def is_transparent_range(e: ConnectivityEdge) -> bool:
    """True if the edge carries an exact bit mapping usable for range narrowing."""
    return (e.mapping != MappingKind.UNKNOWN and e.width is not None
            and e.source_lsb is not None and e.target_lsb is not None)
