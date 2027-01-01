"""Schematic scope graph: one hierarchy level as nodes + bundled connections.

Built from the normalized model only. A *scope* is one instance; the view shows
its child instances as boxes and its own boundary ports, and connects them:

* a net inside the scope is a *junction*, not a box: the connection is drawn from the
  driver (child output / scope input) to each load (child input / scope output);
* operators / procedural logic inside the scope become one explicit ``logic`` node
  (connectivity is shown, not guessed);
* connections between the same pair of nodes are bundled (``n signals``), buses stay one
  signal (never one line per bit);
* ports are grouped (Clock/Reset, Interfaces, Interrupts, DFT, Other), never listed one by one;
* findings are overlaid on nodes and connections.

Everything is capped by ``max_nodes`` (default 500) and says so when truncated.
"""

from __future__ import annotations

import threading
from collections import OrderedDict, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from socrtl.model.connectivity.graph import is_transparent
from socrtl.model.schema import (
    CheckFinding,
    ConnectivityEdge,
    DesignModel,
    EdgeKind,
    EndpointKind,
    PortDirection,
    Severity,
)
from socrtl.model.schema.entities import Endpoint

from .grouping import group_key
from .models import _M
from .portgroups import GROUPS, port_group

LOGIC = "<logic>"
BOUNDARY = "<boundary>"
CONST = "<const>"


class PortGroupInfo(_M):
    group: str
    count: int
    inputs: int
    outputs: int
    names: tuple[str, ...]  # first few, for tooltips
    interfaces: tuple[str, ...] = ()  # logical interfaces, e.g. "axi_m · AXI4 master"


class SchPin(_M):
    """One port of a node, exactly (detail view)."""

    name: str
    path: str  # endpoint path: the id used by SchSignal.driver / .load
    direction: str  # input | output | inout | interface
    width: int | None
    msb: int | None = None
    lsb: int | None = None
    group: str = "Other"
    connected: bool = True
    expression: str | None = None  # what the parent binds it to, e.g. `bus[3:0]` or `1'b0`
    issue: str | None = None  # worst finding severity on this pin


class SchNode(_M):
    id: str  # instance path, BOUNDARY, LOGIC or CONST
    kind: str  # instance | boundary | logic | const
    label: str
    definition: str | None = None
    children: int = 0
    port_groups: tuple[PortGroupInfo, ...] = ()
    issues: dict[str, int] = {}  # severity -> count, findings located in/at this node
    group_size: int = 1  # >1: replicated siblings folded into this node
    group_label: str | None = None
    members: tuple[str, ...] = ()
    expanded: bool = False
    parent: str | None = None  # compound parent when its parent instance is expanded
    pins: tuple[SchPin, ...] = ()  # every port, in declaration order (detail view only)
    lang: str | None = None  # SV | V | VHDL: the language of the definition (from its file)


class SchSignal(_M):
    name: str  # endpoint path (net or port) the connection travels on
    width: int | None
    driver: str  # endpoint path of the driving terminal
    load: str
    # detail view: the exact bits. `[hi:lo]` of the terminal, and of the net on the way in / out
    driver_range: str | None = None
    load_range: str | None = None
    net_in_range: str | None = None
    net_out_range: str | None = None
    # a width-adapting binding (port wider / narrower than the connected bits): what happens to the other bits,
    # e.g. "4 of 8 bits; din[7:4] zero-extended" - the drawn ranges are the bits that really travel on the wire
    note: str | None = None


class SchEdge(_M):
    id: str
    source: str
    target: str
    label: str
    signal_count: int
    signals: tuple[SchSignal, ...]
    kind: str  # wire | logic | const | interface
    issue: str | None = None  # worst severity on this connection, if any
    width: int | None = None
    bidirectional: bool = False  # interface edges carry both directions (e.g. AXI valid/ready)
    interfaces: tuple[str, ...] = ()  # (initiator group id, target group id) for interface edges


class SchGraph(_M):
    scope: str
    nodes: tuple[SchNode, ...]
    edges: tuple[SchEdge, ...]
    truncated: bool
    max_nodes: int
    notes: tuple[str, ...] = ()


@dataclass
class _Group:
    members: set[str] = field(default_factory=set)  # scope-owned endpoint ids (junction)
    drivers: set[str] = field(default_factory=set)  # terminal endpoint ids
    loads: set[str] = field(default_factory=set)
    dr: dict[str, set] = field(default_factory=dict)  # driver id -> {(terminal lsb, net lsb, width)}
    lr: dict[str, set] = field(default_factory=dict)  # load id -> {(terminal lsb, net lsb, width)}


_SEV_RANK = {"note": 0, "warning": 1, "error": 2, "fatal": 3}


def _bits(e) -> int | None:
    """The bits that really travel on a binding: a zero/sign-extended port gets only ``width`` bits from the net, a
    truncating one keeps only ``target_width`` of them."""
    if e.width is None:
        return e.target_width
    return min(e.width, e.target_width) if e.target_width else e.width


def _adapt(e) -> tuple[str, int, int] | None:
    """(mapping, source width, target width) of a width-adapting binding, else None."""
    m = e.mapping.value if hasattr(e.mapping, "value") else str(e.mapping)
    if e.width and e.target_width and e.width != e.target_width:
        return (m, e.width, e.target_width)
    return None


def _note(rd, rl, d: Endpoint, ld: Endpoint) -> str | None:
    for r, ep in ((rl, ld), (rd, d)):
        a = r[3] if r and len(r) > 3 else None
        if not a:
            continue
        m, sw, tw = a
        leaf = ld.path.rsplit(".", 1)[-1]
        if tw > sw:
            hi, lo = (ld.lsb or 0) + tw - 1, (ld.lsb or 0) + sw
            how = "sign-extended" if m == "SIGN_EXTENDED" else "zero-extended" if m == "ZERO_EXTENDED" else "extended"
            return f"{sw} of {tw} bits; {leaf}[{hi}:{lo}] {how}" if hi > lo else f"{sw} of {tw} bits; {leaf}[{hi}] {how}"
        return f"truncated: {tw} of {sw} bits reach {leaf}; the upper {sw - tw} bit(s) are dropped"
    return None


def _rng(ep: Endpoint, lsb_off: int | None, width: int | None) -> str | None:
    """Bit offsets (0 = LSB of the endpoint) -> the declared index range text, `[hi:lo]`."""
    if lsb_off is None or width is None or ep.width is None or ep.width <= 1:
        return None
    base = ep.lsb if ep.lsb is not None else 0
    lo = base + lsb_off
    hi = lo + width - 1
    return f"[{hi}:{lo}]" if width > 1 else f"[{lo}]"


class _Index:
    """Whole-design structural lookups built ONCE per (immutable) snapshot, decoupled from check_findings,
    so waiver changes never rebuild the full-chip structural index and a scope request only touches its scope."""

    def __init__(self, model: DesignModel, *, query_service: Any | None = None) -> None:
        from socrtl.model.gc_pause import paused

        self._model = model
        self._conn_expr: dict[tuple[str, str], str] | None = None
        self._port_index: dict[str, int] | None = None
        self._port_order: dict[str, int] | None = None

        with paused():
            self._build(model, query_service=query_service)

    def _build(self, model: DesignModel, *, query_service: Any | None = None) -> None:
        qs_ok = (
            query_service is not None
            and getattr(query_service, "model", None) is not None
            and query_service.model.instances is model.instances
        )
        if qs_ok:
            self.inst: dict[str, Any] = query_service.inst_by_path
            self.children: dict[str, list] = query_service.children_map
        else:
            inst: dict[str, Any] = {}
            children: dict[str, list] = {}
            for i in model.instances:
                inst[i.path] = i
                pid = i.parent_id
                if pid:
                    lst = children.get(pid)
                    if lst is None:
                        children[pid] = [i]
                    else:
                        lst.append(i)
            self.inst = inst
            self.children = children

        # definition id -> "SV" / "V" / "VHDL" (the file extension tells Verilog-2001 .v from SystemVerilog)
        files = {f.id: f.rel_path.lower() for f in model.files}
        regions = {r.id: r.file_id for r in model.regions}
        lang_map: dict[str, str] = {}
        for d in model.definitions:
            lang = d.language.value if hasattr(d.language, "value") else str(d.language)
            fname = files.get(regions.get(d.region_id or "", ""), "")
            lang_map[d.id] = (
                "VHDL" if lang == "vhdl" or fname.endswith((".vhd", ".vhdl"))
                else "V" if fname.endswith((".v", ".vh")) or lang == "verilog"
                else "SV"
            )
        self.lang = lang_map

        if qs_ok:
            ep_by_id: dict[str, Endpoint] = query_service.ep_by_id_map
            eps_of: dict[str, list[Endpoint]] = query_service.ep_by_inst_map
        else:
            ep_by_id = {}
            eps_of = {}
            for e in model.endpoints:
                ep_by_id[e.id] = e
                iid = e.instance_id
                lst = eps_of.get(iid)
                if lst is None:
                    eps_of[iid] = [e]
                else:
                    lst.append(e)
        self.ep_by_id = ep_by_id
        self.eps_of = eps_of

        edges_by_owner: dict[str, list[tuple[int, ConnectivityEdge]]] = {}
        for n, e in enumerate(model.edges):
            bid = e.binding_id
            if bid:
                owner = bid.partition("/")[0]
                lst = edges_by_owner.get(owner)
                if lst is None:
                    edges_by_owner[owner] = [(n, e)]
                else:
                    lst.append((n, e))
        self.edges_by_owner = edges_by_owner

        iface_by_id: dict[str, Any] = {}
        bus_by_inst: dict[str, list] = {}
        grp_by_ep: dict[str, Any] = {}
        for g_ in model.interface_groups:
            iface_by_id[g_.id] = g_
            if g_.kind == "bus":
                lst = bus_by_inst.get(g_.instance_id)
                if lst is None:
                    bus_by_inst[g_.instance_id] = [g_]
                else:
                    lst.append(g_)
                for m_ in g_.members:
                    grp_by_ep[ep_by_id[m_.endpoint_id].path] = g_
        self.iface_by_id = iface_by_id
        self.bus_by_inst = bus_by_inst
        self.grp_by_ep = grp_by_ep

    @property
    def conn_expr(self) -> dict[tuple[str, str], str]:
        """Built lazily: only needed for detail (pin-level) schematic views."""
        if self._conn_expr is None:
            from socrtl.model.gc_pause import paused

            with paused():
                m = self._model
                expr_text = {x.id: x.text for x in m.expressions}
                ce: dict[tuple[str, str], str] = {}
                for c_ in m.port_connections:
                    eid = c_.expression_id
                    if eid:
                        txt = expr_text.get(eid)
                        if txt is not None:
                            ce[(c_.instance_id, c_.port_name)] = txt
                self._conn_expr = ce
        return self._conn_expr

    @property
    def port_index(self) -> dict[str, int]:
        """Definition-level port id -> declaration index (tiny: O(def ports), never scans chip endpoints)."""
        if self._port_index is None:
            self._port_index = {p.id: p.index for p in self._model.ports}
        return self._port_index

    @property
    def port_by_id(self) -> dict[str, Any]:
        if getattr(self, "_port_by_id", None) is None:
            self._port_by_id = {p.id: p for p in self._model.ports}
        return self._port_by_id

    @property
    def params_by_def(self) -> dict[str, list]:
        if getattr(self, "_params_by_def", None) is None:
            by: dict[str, list] = {}
            for p in self._model.parameters:
                by.setdefault(p.definition_id, []).append(p)
            self._params_by_def = by
        return self._params_by_def

    @property
    def port_order(self) -> dict[str, int]:
        """Built lazily only if requested directly."""
        if self._port_order is None:
            from socrtl.model.gc_pause import paused

            with paused():
                m = self._model
                pidx = self.port_index
                ep_port = EndpointKind.PORT
                self._port_order = {
                    e.path: pidx.get(e.port_id or "", 10**9)
                    for e in m.endpoints
                    if e.kind == ep_port
                }
        return self._port_order


class _FindingOverlay:
    """Finding rollups (counts per instance/subtree, worst severity per endpoint, IF findings),
    cached separately from the structural _Index so waiver changes are cheap."""

    __slots__ = ("sev_under", "sev_at", "sev_by_ep", "if_findings")

    def __init__(self, findings: Sequence[CheckFinding]) -> None:
        from socrtl.model.gc_pause import paused

        with paused():
            sev_under: dict[str, dict[str, int]] = {}
            sev_at: dict[str, dict[str, int]] = {}
            sev_by_ep: dict[str, str] = {}
            if_findings: list[CheckFinding] = []
            sev_rank = _SEV_RANK
            for f in findings:
                if f.check_id.startswith("IF"):
                    if_findings.append(f)
                sv = f.severity.value
                ip = f.instance_path or ""
                if ip:
                    b_at = sev_at.get(ip)
                    if b_at is None:
                        sev_at[ip] = {sv: 1}
                    else:
                        b_at[sv] = b_at.get(sv, 0) + 1
                    # Walk ancestor prefixes without allocating intermediate split lists
                    pos = ip.find(".")
                    while pos != -1:
                        anc = ip[:pos]
                        b_u = sev_under.get(anc)
                        if b_u is None:
                            sev_under[anc] = {sv: 1}
                        else:
                            b_u[sv] = b_u.get(sv, 0) + 1
                        pos = ip.find(".", pos + 1)
                    b_u = sev_under.get(ip)
                    if b_u is None:
                        sev_under[ip] = {sv: 1}
                    else:
                        b_u[sv] = b_u.get(sv, 0) + 1
                epid = f.endpoint_id
                if epid:
                    cur = sev_by_ep.get(epid)
                    if cur is None or sev_rank[sv] > sev_rank[cur]:
                        sev_by_ep[epid] = sv
            self.sev_under = sev_under
            self.sev_at = sev_at
            self.sev_by_ep = sev_by_ep
            self.if_findings = if_findings


_INDEX_LOCK = threading.Lock()
_INDEX_MAX = 2
_INDEX: OrderedDict[str, _Index] = OrderedDict()   # snapshot_id -> structural _Index
_OVERLAY_MAX = 8
# (snapshot_id, id(findings)) -> (strong ref to findings to prevent id reuse, _FindingOverlay)
_OVERLAY: OrderedDict[tuple[str, int], tuple[Sequence[CheckFinding], _FindingOverlay]] = OrderedDict()


def prune_schematic_index(keep: set[str]) -> None:
    """Drop cached structural indexes and finding overlays for snapshots not in ``keep``."""
    with _INDEX_LOCK:
        for sid in [k for k in _INDEX if k not in keep]:
            _INDEX.pop(sid, None)
        for okey in [k for k in _OVERLAY if k[0] not in keep]:
            _OVERLAY.pop(okey, None)


def model_index(model: DesignModel, *, query_service: Any | None = None) -> _Index:
    sid = model.snapshot_id
    with _INDEX_LOCK:
        ix = _INDEX.get(sid)
        if ix is not None and ix._model.instances is model.instances and ix._model.edges is model.edges:
            _INDEX.move_to_end(sid)
            return ix
        ix = _Index(model, query_service=query_service)
        _INDEX[sid] = ix
        _INDEX.move_to_end(sid)
        while len(_INDEX) > _INDEX_MAX:
            _INDEX.popitem(last=False)
        return ix


def _finding_overlay(snapshot_id: str, findings: Sequence[CheckFinding]) -> _FindingOverlay:
    okey = (snapshot_id, id(findings))
    with _INDEX_LOCK:
        hit = _OVERLAY.get(okey)
        if hit is not None and hit[0] is findings:
            _OVERLAY.move_to_end(okey)
            return hit[1]
        ov = _FindingOverlay(findings)
        _OVERLAY[okey] = (findings, ov)
        _OVERLAY.move_to_end(okey)
        while len(_OVERLAY) > _OVERLAY_MAX:
            _OVERLAY.popitem(last=False)
        return ov


def scope_graph(
    model: DesignModel,
    scope: str,
    expand: tuple[str, ...] = (),
    max_nodes: int = 500,
    group_replicated: bool = True,
    detail: bool = False,
    *,
    active_findings: Sequence[CheckFinding] | None = None,
    query_service: Any | None = None,
) -> SchGraph:
    ix = model_index(model, query_service=query_service)
    ov = _finding_overlay(
        model.snapshot_id,
        model.check_findings if active_findings is None else active_findings,
    )
    inst = ix.inst
    if scope not in inst:
        raise KeyError(scope)
    S = inst[scope]
    ep_by_id = ix.ep_by_id
    children = ix.children.get(S.id, ())

    # ---- which node does an endpoint belong to?
    child_by_id = {c.id: c for c in children}
    S_id = S.id
    EP_CONST = EndpointKind.CONSTANT
    EP_PORT = EndpointKind.PORT
    EP_IF_INST = EndpointKind.INTERFACE_INSTANCE
    EP_IF_MEM = EndpointKind.INTERFACE_MEMBER
    DIR_IF = PortDirection.INTERFACE
    _mk_sig = SchSignal.model_construct
    _mk_pin = SchPin.model_construct
    _mk_pg = PortGroupInfo.model_construct
    _mk_node = SchNode.model_construct
    _mk_edge = SchEdge.model_construct
    _mk_graph = SchGraph.model_construct

    def node_of(ep: Endpoint) -> str | None:
        iid = ep.instance_id
        if iid == S_id:
            if ep.kind == EP_CONST:
                return CONST
            if ep.kind == EP_PORT:
                return BOUNDARY
            return None  # a net/variable of the scope: junction
        c = child_by_id.get(iid)
        if c is not None:
            return c.path if ep.kind == EP_PORT else None
        # endpoint deeper in a child (generate scope / grandchild): attribute to the child
        # whose path is a prefix, only if it is a port of that child's *direct* boundary
        return None

    # ---- union-find over scope-owned endpoints through transparent wiring
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        p = parent.get(x)
        if p is None:
            parent[x] = x
            return x
        while p != x:
            gp = parent.get(p, p)
            parent[x] = gp
            x = gp
            p = parent.get(x, x)
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    # An edge belongs to this scope only if it was *created here*: an assignment in the scope
    # itself, or a port binding of one of its children. Logic inside a child is that child's.
    edges_by_owner = ix.edges_by_owner
    cand_edges = list(edges_by_owner.get(S_id, ()))
    for cid in child_by_id:
        ce = edges_by_owner.get(cid)
        if ce:
            for x in ce:
                if "/conn:" in (x[1].binding_id or ""):
                    cand_edges.append(x)
    cand_edges.sort(key=lambda x: x[0])   # model order, as before
    scope_edges: list[ConnectivityEdge] = []
    for _, e in cand_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        si, ti = s.instance_id, t.instance_id
        if (si == S_id or si in child_by_id) and (ti == S_id or ti in child_by_id):
            scope_edges.append(e)

    for e in scope_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        if s.instance_id == S_id and t.instance_id == S_id and is_transparent(e) and s.kind != EP_CONST:
            union(s.id, t.id)  # net-to-net wiring inside the scope forms one signal group
    # the scope's own ports are boundary terminals but their *internal* wire is also a junction
    groups: dict[str, _Group] = defaultdict(_Group)
    logic_in: set[str] = set()   # junction roots consumed by logic
    logic_out: set[str] = set()  # junction roots produced by logic

    IF_KINDS = (EdgeKind.INTERFACE_BINDING, EdgeKind.MODPORT_BINDING)
    for e in scope_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        transparent = is_transparent(e) or e.kind in IF_KINDS
        sn, tn = node_of(s), node_of(t)
        s_owned = s.instance_id == S_id
        t_owned = t.instance_id == S_id
        if not transparent:  # operators / procedural: glue logic
            if sn is not None:
                groups[f"T:{s.id}"].drivers.add(s.id)
                logic_in.add(f"T:{s.id}")
            elif s_owned:
                logic_in.add(find(s.id))
            if tn is not None:
                groups[f"T:{t.id}"].loads.add(t.id)
                logic_out.add(f"T:{t.id}")
            elif t_owned:
                logic_out.add(find(t.id))
            continue
        if sn is not None and tn is None and t_owned:  # terminal -> junction
            g = groups[find(t.id)]
            g.members.add(t.id)
            g.drivers.add(s.id)
            if detail:
                g.dr.setdefault(s.id, set()).add((e.source_lsb, e.target_lsb, _bits(e), _adapt(e)))
        elif sn is None and tn is not None and s_owned:  # junction -> terminal
            g = groups[find(s.id)]
            g.members.add(s.id)
            g.loads.add(t.id)
            if detail:
                g.lr.setdefault(t.id, set()).add((e.target_lsb, e.source_lsb, _bits(e), _adapt(e)))
        elif sn is not None and tn is not None:  # terminal -> terminal directly
            g = groups[f"D:{s.id}>{t.id}"]
            g.drivers.add(s.id)
            g.loads.add(t.id)
            if detail:
                g.dr.setdefault(s.id, set()).add((e.source_lsb, None, _bits(e), _adapt(e)))
                g.lr.setdefault(t.id, set()).add((e.target_lsb, None, _bits(e), _adapt(e)))
        elif s_owned and t_owned:
            g = groups[find(t.id)]
            g.members.add(s.id)
            g.members.add(t.id)
    # scope-owned port endpoints are terminals of their own junction as well
    for ep in ix.eps_of.get(S_id, ()):
        if ep.kind == EP_PORT and ep.id in parent:
            j = find(ep.id)
            g = groups.get(j)
            if g is not None:
                if ep.direction == PortDirection.INPUT:
                    g.drivers.add(ep.id)
                elif ep.direction == PortDirection.OUTPUT:
                    g.loads.add(ep.id)

    # ---- findings overlay
    sev_by_inst: dict[str, dict[str, int]] = {}
    sev_under = ov.sev_under
    for c in children:
        su = sev_under.get(c.path)
        if su is not None:
            sev_by_inst[c.path] = su
    sa = ov.sev_at.get(scope)
    if sa is not None:
        sev_by_inst[BOUNDARY] = sa
    sev_by_ep = ov.sev_by_ep

    # ---- connections between nodes
    bundles: dict[tuple[str, str], list[SchSignal]] = defaultdict(list)
    kinds: dict[tuple[str, str], str] = {}

    def term_node(ep: Endpoint) -> str:
        n = node_of(ep)
        return n if n is not None else BOUNDARY

    for gid, g in groups.items():
        name_ep = ep_by_id[min(g.members)] if g.members else None
        if g.drivers and g.loads:
            sorted_loads = [(ld, ep_by_id[ld], term_node(ep_by_id[ld])) for ld in sorted(g.loads)]
            for d in sorted(g.drivers):
                d_ep = ep_by_id[d]
                dn = term_node(d_ep)
                d_is_const = d_ep.kind == EP_CONST
                label_ep = d_ep if d_is_const else (name_ep or d_ep)
                nm = (label_ep.constant_value or label_ep.path) if label_ep.kind == EP_CONST else label_ep.path
                d_is_if = d_ep.kind in (EP_IF_INST, EP_IF_MEM)
                dr_list = sorted(g.dr.get(d) or (None,), key=str) if detail else None
                for ld, ld_ep, ln in sorted_loads:
                    if dn == ln:
                        continue  # no self loops
                    pair = (dn, ln)
                    blist = bundles[pair]
                    if detail:
                        lr_list = sorted(g.lr.get(ld) or (None,), key=str)
                        for rd in dr_list:  # type: ignore[union-attr]
                            d_rng = _rng(d_ep, rd[0], rd[2]) if rd else None
                            ni_rng = _rng(name_ep, rd[1], rd[2]) if rd and name_ep else None
                            for rl in lr_list:
                                blist.append(_mk_sig(
                                    name=nm, width=label_ep.width, driver=d_ep.path, load=ld_ep.path,
                                    driver_range=d_rng, net_in_range=ni_rng,
                                    load_range=_rng(ld_ep, rl[0], rl[2]) if rl else None,
                                    net_out_range=_rng(name_ep, rl[1], rl[2]) if rl and name_ep else None,
                                    note=_note(rd, rl, d_ep, ld_ep)))
                    else:
                        blist.append(_mk_sig(
                            name=nm, width=label_ep.width, driver=d_ep.path, load=ld_ep.path))
                    if pair not in kinds:
                        kinds[pair] = "const" if dn == CONST else "wire"
                    if ld_ep.direction == DIR_IF or d_is_if:
                        kinds[pair] = "interface"
        if logic_in and gid in logic_in:
            for d in g.drivers:
                d_ep = ep_by_id[d]
                dn = term_node(d_ep)
                lbl = name_ep or d_ep
                bundles[(dn, LOGIC)].append(_mk_sig(
                    name=lbl.path, width=lbl.width, driver=d_ep.path, load=LOGIC))
                kinds[(dn, LOGIC)] = "logic"
        if logic_out and gid in logic_out:
            for ld in g.loads:
                ld_ep = ep_by_id[ld]
                ln = term_node(ld_ep)
                lbl = name_ep or ld_ep
                bundles[(LOGIC, ln)].append(_mk_sig(
                    name=lbl.path, width=lbl.width, driver=LOGIC, load=ld_ep.path))
                kinds[(LOGIC, ln)] = "logic"
    # logic that only touches scope-owned junction nets (e.g. `assign o = a ^ b` between nets)
    # still shows up as a node if it has any terminal-attached side (handled above).

    # ---- logical interfaces: a connected pair of groups is ONE connection, not N wires
    grp_by_ep = ix.grp_by_ep
    cand: dict[tuple[str, str, str, str], list[SchSignal]] = defaultdict(list)
    if not detail and grp_by_ep:
        for (dn, ln), sigs in list(bundles.items()):
            keep = []
            for s_ in sigs:
                ga, gb = grp_by_ep.get(s_.driver), grp_by_ep.get(s_.load)
                if ga is not None and gb is not None and ga.id != gb.id:  # type: ignore[attr-defined]
                    cand[(dn, ln, ga.id, gb.id)].append(s_)  # type: ignore[attr-defined]
                else:
                    keep.append(s_)
            if keep:
                bundles[(dn, ln)] = keep
            else:
                del bundles[(dn, ln)]
    # merge both directions of a group pair first, THEN apply the size threshold
    iface_edges: dict[tuple[str, str, str, str], dict] = {}
    for (dn, ln, ga_id, gb_id), sigs in cand.items():
        ga, gb = ix.iface_by_id[ga_id], ix.iface_by_id[gb_id]
        a_first = not (ga.role == "slave" and gb.role == "master")  # initiator on the source side
        key = (dn, ln, ga_id, gb_id) if a_first else (ln, dn, gb_id, ga_id)
        slot = iface_edges.setdefault(key, {"sigs": [], "dirs": set(), "origin": []})
        slot["sigs"].extend(sigs)
        slot["dirs"].add((dn, ln))
        slot["origin"].append(((dn, ln), sigs))
    for key, slot in list(iface_edges.items()):
        if len({(s_.name, s_.driver, s_.load) for s_ in slot["sigs"]}) < 3:
            for pair, sigs in slot["origin"]:  # too small to be an interface connection: plain wires
                bundles[pair] = [*bundles.get(pair, []), *sigs]
            del iface_edges[key]
        else:
            for pair in slot["dirs"]:
                kinds.setdefault(pair, "interface")

    # ---- nodes
    notes: list[str] = []
    shown: list[SchNode] = []
    folded: dict[str, list[str]] = {}
    reps: dict[str, str] = {}  # child path -> representative path
    if group_replicated:
        by_key: dict[str, list[str]] = defaultdict(list)
        for c in children:
            by_key[group_key(c.path)].append(c.path)
        for k, members in by_key.items():
            if len(members) > 1 and k != members[0]:
                folded[members[0]] = members
                for m in members:
                    reps[m] = members[0]

    bus_by_inst = ix.bus_by_inst
    eps_of = ix.eps_of

    def groups_for(inst_id: str) -> tuple[PortGroupInfo, ...]:
        # ports that belong to a logical bus interface are shown as that interface, not as ports
        bus = bus_by_inst.get(inst_id, ())
        owned_ports = {m.port_name for g_ in bus for m in g_.members} if bus else ()
        buckets: dict[str, list[Endpoint]] = {}
        for ep in eps_of.get(inst_id, ()):
            if ep.kind == EP_PORT and (not owned_ports or ep.name not in owned_ports):
                pg = port_group(ep.name, ep.direction.value if ep.direction else "")
                lst = buckets.get(pg)
                if lst is None:
                    buckets[pg] = [ep]
                else:
                    lst.append(ep)
        out = []
        for g in GROUPS:
            eps = buckets.get(g)
            if not eps and not (g == "Interfaces" and bus):
                continue
            eps = eps or ()
            names = tuple(sorted(e.name for e in eps))[:6]
            ifs: tuple[str, ...] = ()
            count = len(eps)
            ins = sum(1 for e in eps if e.direction == PortDirection.INPUT)
            outs = sum(1 for e in eps if e.direction == PortDirection.OUTPUT)
            if g == "Interfaces" and bus:
                ifs = tuple(f"{g_.name} · {g_.protocol}{' ' + g_.role if g_.role else ''}" for g_ in bus)
                count += len(bus)
                names = ifs[:6] + names
            if count:
                out.append(_mk_pg(group=g, count=count, inputs=ins, outputs=outs,
                                  names=names, interfaces=ifs))
        return tuple(out)

    pins_by_inst: dict[str, list[SchPin]] = defaultdict(list)
    if detail:
        conn_expr = ix.conn_expr
        pidx = ix.port_index
        wanted = [c.id for c in children] + [S_id]
        for w_id in wanted:
            is_scope = w_id == S_id
            items_with_ord: list[tuple[int, str, SchPin]] = []
            for ep in eps_of.get(w_id, ()):
                if ep.kind == EP_PORT:
                    expr = None if is_scope else conn_expr.get((w_id, ep.name))
                    dval = ep.direction.value if ep.direction else "inout"
                    pin = _mk_pin(
                        name=ep.name, path=ep.path, direction=dval,
                        width=ep.width, msb=ep.msb, lsb=ep.lsb,
                        group=port_group(ep.name, ep.direction.value if ep.direction else ""),
                        connected=True if is_scope else expr is not None, expression=expr,
                        issue=sev_by_ep.get(ep.id))
                    items_with_ord.append((pidx.get(ep.port_id or "", 10**9), ep.name, pin))
            if items_with_ord:
                items_with_ord.sort(key=lambda t: (t[0], t[1]))  # declaration order
                pins_by_inst[w_id] = [t[2] for t in items_with_ord]

    present: set[str] = set()
    for (a, b) in bundles:
        present.add(a)
        present.add(b)
    ix_children = ix.children
    ix_lang = ix.lang
    for c in children:
        cp = c.path
        if cp in reps and reps[cp] != cp:
            continue
        members = folded.get(cp, [cp])
        issues: dict[str, int] = {}
        for m in members:
            sm = sev_by_inst.get(m)
            if sm:
                for sev, n in sm.items():
                    issues[sev] = issues.get(sev, 0) + n
        label = c.name
        glabel = None
        if len(members) > 1:
            from .grouping import _label

            full = _label(group_key(cp), members)
            glabel = full[len(scope) + 1:] if full.startswith(scope + ".") else full
            label = glabel
        shown.append(_mk_node(
            id=cp, kind="instance", label=label, definition=c.definition_name,
            children=len(ix_children.get(c.id, ())), port_groups=groups_for(c.id), issues=issues,
            group_size=len(members), group_label=glabel, members=tuple(members),
            expanded=cp in expand, pins=tuple(pins_by_inst.get(c.id, ())), lang=ix_lang.get(c.definition_id)))
    shown.append(_mk_node(
        id=BOUNDARY, kind="boundary", label=scope.rsplit(".", 1)[-1] + " (ports)",
        definition=S.definition_name, port_groups=groups_for(S_id),
        issues=dict(sev_by_inst.get(BOUNDARY, {})), pins=tuple(pins_by_inst.get(S_id, ()))))
    if LOGIC in present:
        shown.append(_mk_node(id=LOGIC, kind="logic", label="glue logic"))
    if CONST in present:
        shown.append(_mk_node(id=CONST, kind="const", label="constants"))

    truncated = False
    if len(shown) > max_nodes:
        shown, truncated = shown[:max_nodes], True
        notes.append(f"showing {max_nodes} of {len(children) + 1} nodes")
    ids = {n.id for n in shown}

    # fold replicated members into their representative node id (O(E) single pass, no O(E^2) scans!)
    def rep(n: str) -> str:
        return reps.get(n, n)

    merged: dict[tuple[str, str], list[SchSignal]] = {}
    merged_seen: dict[tuple[str, str], set[tuple[str, str, str]]] = {}
    merged_kind: dict[tuple[str, str], str] = {}
    for (a, b), sigs in bundles.items():
        ra, rb = reps.get(a, a), reps.get(b, b)
        key = (ra, rb)
        if ra in ids and rb in ids and (ra != rb or a != b):
            if key not in merged_kind:
                kval = kinds.get((a, b))
                if kval is not None:
                    merged_kind[key] = kval
            mlist = merged.get(key)
            if mlist is None:
                mlist = []
                merged[key] = mlist
                seen_set: set[tuple[str, str, str]] = set()
                merged_seen[key] = seen_set
            else:
                seen_set = merged_seen[key]
            for s in sigs:
                skey = (s.name, s.driver, s.load)
                if skey not in seen_set:
                    seen_set.add(skey)
                    mlist.append(s)

    sev_rank = _SEV_RANK
    edges: list[SchEdge] = []
    for (a, b), sigs in sorted(merged.items()):
        if a == b:
            continue
        worst = None
        if sev_by_ep:
            for s in sigs:
                for epid in (f"ep:{s.driver}", f"ep:{s.load}", f"ep:{s.name}"):
                    sv = sev_by_ep.get(epid)
                    if sv and (worst is None or sev_rank[sv] > sev_rank[worst]):
                        worst = sv
        # distinct nets (not terminals) are what the engineer counts
        nets = sorted({s.name for s in sigs})
        if len(nets) == 1:
            n0 = nets[0]
            lbl_text = n0 if "." not in n0 or n0.startswith(("1'", "0'", "'")) else n0.rsplit(".", 1)[-1]
        else:
            lbl_text = f"{len(nets)} signals"
        kind = merged_kind.get((a, b), "wire")
        w = {s.width for s in sigs if s.width}
        edges.append(_mk_edge(
            id=f"{a}>{b}", source=a, target=b,
            label=lbl_text,
            signal_count=len(nets), signals=tuple(sigs), kind=kind, issue=worst,
            width=next(iter(w)) if len(w) == 1 else None))
    if_findings = ov.if_findings
    for (a, b, ga_id, gb_id), slot in sorted(iface_edges.items()):
        ra, rb = reps.get(a, a), reps.get(b, b)
        if ra not in ids or rb not in ids or ra == rb:
            continue
        ga = ix.iface_by_id[ga_id]
        sigs = list({(s_.name, s_.driver, s_.load): s_ for s_ in slot["sigs"]}.values())
        worst = None
        for f in if_findings:
            if f.evidence.get("source_interface") in (ga_id, gb_id) or \
                    f.evidence.get("target_interface") in (ga_id, gb_id):
                if worst is None or sev_rank[f.severity.value] > sev_rank[worst]:
                    worst = f.severity.value
        edges.append(_mk_edge(
            id=f"{ra}>{rb}::{ga.name}", source=ra, target=rb, label=ga.protocol,
            signal_count=len({s_.name for s_ in sigs}), signals=tuple(sigs), kind="interface",
            issue=worst, bidirectional=len(slot["dirs"]) > 1, interfaces=(ga_id, gb_id)))
    return _mk_graph(scope=scope, nodes=tuple(shown), edges=tuple(edges), truncated=truncated,
                     max_nodes=max_nodes, notes=tuple(notes))
