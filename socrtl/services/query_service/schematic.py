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

from collections import defaultdict
from dataclasses import dataclass, field

from socrtl.model.connectivity.graph import is_transparent
from socrtl.model.schema import (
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
    """Whole-design lookups built ONCE per (immutable) snapshot model, so a scope request only touches its scope:
    the cost of one schematic level no longer grows with the size of the design."""

    def __init__(self, model: DesignModel) -> None:
        self.inst = {i.path: i for i in model.instances}
        # definition id -> "SV" / "V" / "VHDL" (the file extension tells Verilog-2001 .v from SystemVerilog)
        files = {f.id: f.rel_path.lower() for f in model.files}
        regions = {r.id: r.file_id for r in model.regions}
        self.lang: dict[str, str] = {}
        for d in model.definitions:
            lang = d.language.value if hasattr(d.language, "value") else str(d.language)
            fname = files.get(regions.get(d.region_id or "", ""), "")
            self.lang[d.id] = "VHDL" if lang == "vhdl" or fname.endswith((".vhd", ".vhdl")) else \
                "V" if fname.endswith((".v", ".vh")) or lang == "verilog" else "SV"
        self.ep_by_id = {e.id: e for e in model.endpoints}
        self.children: dict[str, list] = defaultdict(list)
        for i in model.instances:
            if i.parent_id:
                self.children[i.parent_id].append(i)
        self.eps_of: dict[str, list[Endpoint]] = defaultdict(list)   # instance id -> its endpoints, model order
        for e in model.endpoints:
            self.eps_of[e.instance_id].append(e)
        self.edges_by_owner: dict[str, list[tuple[int, ConnectivityEdge]]] = defaultdict(list)
        for n, e in enumerate(model.edges):
            if e.binding_id:
                self.edges_by_owner[e.binding_id.split("/")[0]].append((n, e))
        # findings: counts at an instance path and everything below it; worst severity per endpoint
        self.sev_under: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.sev_at: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.sev_by_ep: dict[str, str] = {}
        for f in model.check_findings:
            ip = f.instance_path or ""
            if ip:
                self.sev_at[ip][f.severity.value] += 1
                parts = ip.split(".")
                for k in range(1, len(parts) + 1):
                    self.sev_under[".".join(parts[:k])][f.severity.value] += 1
            if f.endpoint_id:
                cur = self.sev_by_ep.get(f.endpoint_id)
                if cur is None or _SEV_RANK[f.severity.value] > _SEV_RANK[cur]:
                    self.sev_by_ep[f.endpoint_id] = f.severity.value
        self.if_findings = [f for f in model.check_findings if f.check_id.startswith("IF")]
        self.iface_by_id = {g_.id: g_ for g_ in model.interface_groups}
        self.bus_by_inst: dict[str, list] = defaultdict(list)
        self.grp_by_ep: dict[str, object] = {}
        for g_ in model.interface_groups:
            if g_.kind == "bus":
                self.bus_by_inst[g_.instance_id].append(g_)
                for m_ in g_.members:
                    self.grp_by_ep[self.ep_by_id[m_.endpoint_id].path] = g_
        expr_text = {x.id: x.text for x in model.expressions}
        self.conn_expr: dict[tuple[str, str], str] = {}
        for c_ in model.port_connections:
            if c_.expression_id and c_.expression_id in expr_text:
                self.conn_expr[(c_.instance_id, c_.port_name)] = expr_text[c_.expression_id]
        port_index = {p.id: p.index for p in model.ports}
        self.port_order = {e.path: port_index.get(e.port_id or "", 10**9) for e in model.endpoints
                           if e.kind == EndpointKind.PORT}


_INDEX: list[tuple[DesignModel, _Index]] = []   # a few recent snapshot models (identity-checked)


def model_index(model: DesignModel) -> _Index:
    for m, ix in _INDEX:
        if m is model:
            return ix
    ix = _Index(model)
    _INDEX.insert(0, (model, ix))
    del _INDEX[4:]
    return ix


def scope_graph(model: DesignModel, scope: str, expand: tuple[str, ...] = (),
                max_nodes: int = 500, group_replicated: bool = True, detail: bool = False) -> SchGraph:
    ix = model_index(model)
    inst = ix.inst
    if scope not in inst:
        raise KeyError(scope)
    S = inst[scope]
    ep_by_id = ix.ep_by_id
    children = ix.children.get(S.id, [])
    kids_of = {i_id: len(v) for i_id, v in ix.children.items()}

    # ---- which node does an endpoint belong to?
    child_by_id = {c.id: c for c in children}
    child_inst_ids = set(child_by_id)

    def node_of(ep: Endpoint) -> str | None:
        if ep.instance_id == S.id:
            if ep.kind == EndpointKind.CONSTANT:
                return CONST
            if ep.kind == EndpointKind.PORT:
                return BOUNDARY
            return None  # a net/variable of the scope: junction
        c = child_by_id.get(ep.instance_id)
        if c is not None:
            return c.path if ep.kind == EndpointKind.PORT else None
        # endpoint deeper in a child (generate scope / grandchild): attribute to the child
        # whose path is a prefix, only if it is a port of that child's *direct* boundary
        return None

    # ---- union-find over scope-owned endpoints through transparent wiring
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    def owned(ep: Endpoint) -> bool:
        return ep.instance_id == S.id

    # An edge belongs to this scope only if it was *created here*: an assignment in the scope
    # itself, or a port binding of one of its children. Logic inside a child is that child's.
    cand_edges = list(ix.edges_by_owner.get(S.id, ()))
    for cid in child_inst_ids:
        cand_edges.extend(x for x in ix.edges_by_owner.get(cid, ()) if "/conn:" in (x[1].binding_id or ""))
    cand_edges.sort(key=lambda x: x[0])   # model order, as before
    scope_edges: list[ConnectivityEdge] = []
    for _, e in cand_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        if (owned(s) or s.instance_id in child_by_id) and (owned(t) or t.instance_id in child_by_id):
            scope_edges.append(e)

    for e in scope_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        if owned(s) and owned(t) and is_transparent(e) and s.kind != EndpointKind.CONSTANT:
            union(s.id, t.id)  # net-to-net wiring inside the scope forms one signal group
    # the scope's own ports are boundary terminals but their *internal* wire is also a junction
    groups: dict[str, _Group] = defaultdict(_Group)
    logic_in: set[str] = set()   # junction roots consumed by logic
    logic_out: set[str] = set()  # junction roots produced by logic

    def junction(ep: Endpoint) -> str:
        return find(ep.id)

    for e in scope_edges:
        s, t = ep_by_id[e.source_id], ep_by_id[e.target_id]
        transparent = is_transparent(e) or e.kind in (EdgeKind.INTERFACE_BINDING,
                                                      EdgeKind.MODPORT_BINDING)
        sn, tn = node_of(s), node_of(t)
        if not transparent:  # operators / procedural: glue logic
            if sn is not None:
                groups[f"T:{s.id}"].drivers.add(s.id)
                logic_in.add(f"T:{s.id}")
            elif owned(s):
                logic_in.add(junction(s))
            if tn is not None:
                groups[f"T:{t.id}"].loads.add(t.id)
                logic_out.add(f"T:{t.id}")
            elif owned(t):
                logic_out.add(junction(t))
            continue
        if sn is not None and tn is None and owned(t):  # terminal -> junction
            g = groups[junction(t)]
            g.members.add(t.id)
            g.drivers.add(s.id)
            g.dr.setdefault(s.id, set()).add((e.source_lsb, e.target_lsb, _bits(e), _adapt(e)))
        elif sn is None and tn is not None and owned(s):  # junction -> terminal
            g = groups[junction(s)]
            g.members.add(s.id)
            g.loads.add(t.id)
            g.lr.setdefault(t.id, set()).add((e.target_lsb, e.source_lsb, _bits(e), _adapt(e)))
        elif sn is not None and tn is not None:  # terminal -> terminal directly
            g = groups[f"D:{s.id}>{t.id}"]
            g.drivers.add(s.id)
            g.loads.add(t.id)
            g.dr.setdefault(s.id, set()).add((e.source_lsb, None, _bits(e), _adapt(e)))
            g.lr.setdefault(t.id, set()).add((e.target_lsb, None, _bits(e), _adapt(e)))
        elif owned(s) and owned(t):
            g = groups[junction(t)]
            g.members.update((s.id, t.id))
    # scope-owned port endpoints are terminals of their own junction as well
    for ep in ix.eps_of.get(S.id, ()):
        if ep.kind == EndpointKind.PORT:
            j = junction(ep) if ep.id in parent else None
            if j is not None and j in groups:
                g = groups[j]
                if ep.direction == PortDirection.INPUT:
                    g.drivers.add(ep.id)
                elif ep.direction == PortDirection.OUTPUT:
                    g.loads.add(ep.id)

    # ---- findings overlay
    sev_by_inst: dict[str, dict[str, int]] = {}
    for c in children:
        if c.path in ix.sev_under:
            sev_by_inst[c.path] = ix.sev_under[c.path]
    if scope in ix.sev_at:
        sev_by_inst[BOUNDARY] = ix.sev_at[scope]
    sev_by_ep = ix.sev_by_ep

    # ---- connections between nodes
    bundles: dict[tuple[str, str], list[SchSignal]] = defaultdict(list)
    kinds: dict[tuple[str, str], str] = {}

    def term_node(ep_id: str) -> str:
        n = node_of(ep_by_id[ep_id])
        return n if n is not None else BOUNDARY

    for gid, g in groups.items():
        drivers = {term_node(d) for d in g.drivers}
        loads = {term_node(x) for x in g.loads}
        name_ep = ep_by_id[next(iter(sorted(g.members)))] if g.members else None
        for d in sorted(g.drivers):
            for ld in sorted(g.loads):
                dn, ln = term_node(d), term_node(ld)
                if dn == ln:
                    continue  # no self loops
                label_ep = name_ep or ep_by_id[d]
                if ep_by_id[d].kind == EndpointKind.CONSTANT:  # show the value, not an internal id
                    label_ep = ep_by_id[d]
                nm = (label_ep.constant_value or label_ep.path) if label_ep.kind == EndpointKind.CONSTANT else label_ep.path
                if detail:
                    for rd in sorted(g.dr.get(d) or {None}, key=str):
                        for rl in sorted(g.lr.get(ld) or {None}, key=str):
                            bundles[(dn, ln)].append(SchSignal(
                                name=nm, width=label_ep.width, driver=ep_by_id[d].path, load=ep_by_id[ld].path,
                                driver_range=_rng(ep_by_id[d], rd[0], rd[2]) if rd else None,
                                net_in_range=_rng(name_ep, rd[1], rd[2]) if rd and name_ep else None,
                                load_range=_rng(ep_by_id[ld], rl[0], rl[2]) if rl else None,
                                net_out_range=_rng(name_ep, rl[1], rl[2]) if rl and name_ep else None,
                                note=_note(rd, rl, ep_by_id[d], ep_by_id[ld])))
                else:
                    bundles[(dn, ln)].append(SchSignal(
                        name=nm, width=label_ep.width, driver=ep_by_id[d].path, load=ep_by_id[ld].path))
                kinds.setdefault((dn, ln), "const" if dn == CONST else "wire")
                if ep_by_id[ld].direction == PortDirection.INTERFACE or ep_by_id[d].kind in (
                        EndpointKind.INTERFACE_INSTANCE, EndpointKind.INTERFACE_MEMBER):
                    kinds[(dn, ln)] = "interface"
        if logic_in and gid in logic_in:
            for d in g.drivers:
                bundles[(term_node(d), LOGIC)].append(SchSignal(
                    name=(name_ep or ep_by_id[d]).path, width=(name_ep or ep_by_id[d]).width,
                    driver=ep_by_id[d].path, load=LOGIC))
                kinds[(term_node(d), LOGIC)] = "logic"
        if gid in logic_out:
            for ld in g.loads:
                bundles[(LOGIC, term_node(ld))].append(SchSignal(
                    name=(name_ep or ep_by_id[ld]).path, width=(name_ep or ep_by_id[ld]).width,
                    driver=LOGIC, load=ep_by_id[ld].path))
                kinds[(LOGIC, term_node(ld))] = "logic"
    # logic that only touches scope-owned junction nets (e.g. `assign o = a ^ b` between nets)
    # still shows up as a node if it has any terminal-attached side (handled above).

    # ---- logical interfaces: a connected pair of groups is ONE connection, not N wires
    grp_by_ep = ix.grp_by_ep
    cand: dict[tuple[str, str, str, str], list[SchSignal]] = defaultdict(list)
    for (dn, ln), sigs in list(bundles.items()) if not detail else []:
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

    def groups_for(inst_id: str) -> tuple[PortGroupInfo, ...]:
        # ports that belong to a logical bus interface are shown as that interface, not as ports
        bus = bus_by_inst.get(inst_id, [])
        owned_ports = {m.port_name for g_ in bus for m in g_.members}
        buckets: dict[str, list[Endpoint]] = defaultdict(list)
        for ep in ix.eps_of.get(inst_id, ()):
            if ep.kind == EndpointKind.PORT and ep.name not in owned_ports:
                buckets[port_group(ep.name, ep.direction.value if ep.direction else "")].append(ep)
        out = []
        for g in GROUPS:
            eps = buckets.get(g, [])
            names = tuple(sorted(e.name for e in eps))[:6]
            ifs: tuple[str, ...] = ()
            count, ins, outs = len(eps), sum(1 for e in eps if e.direction == PortDirection.INPUT), \
                sum(1 for e in eps if e.direction == PortDirection.OUTPUT)
            if g == "Interfaces" and bus:
                ifs = tuple(f"{g_.name} · {g_.protocol}{' ' + g_.role if g_.role else ''}" for g_ in bus)
                count += len(bus)
                names = ifs[:6] + names
            if count:
                out.append(PortGroupInfo(group=g, count=count, inputs=ins, outputs=outs,
                                         names=names, interfaces=ifs))
        return tuple(out)

    conn_expr = ix.conn_expr
    pins_by_inst: dict[str, list[SchPin]] = defaultdict(list)
    if detail:
        wanted = [c.id for c in children] + [S.id]
        for ep in (x for w in wanted for x in ix.eps_of.get(w, ())):
            if ep.kind == EndpointKind.PORT:
                is_scope = ep.instance_id == S.id
                expr = None if is_scope else conn_expr.get((ep.instance_id, ep.name))
                pins_by_inst[ep.instance_id].append(SchPin(
                    name=ep.name, path=ep.path, direction=ep.direction.value if ep.direction else "inout",
                    width=ep.width, msb=ep.msb, lsb=ep.lsb,
                    group=port_group(ep.name, ep.direction.value if ep.direction else ""),
                    connected=True if is_scope else expr is not None, expression=expr,
                    issue=sev_by_ep.get(ep.id)))
        order = ix.port_order
        for lst in pins_by_inst.values():
            lst.sort(key=lambda q: (order.get(q.path, 10**9), q.name))  # declaration order

    present: set[str] = set()
    for (a, b) in bundles:
        present.add(a)
        present.add(b)
    for c in children:
        if c.path in reps and reps[c.path] != c.path:
            continue
        members = folded.get(c.path, [c.path])
        issues: dict[str, int] = defaultdict(int)
        for m in members:
            for sev, n in sev_by_inst.get(m, {}).items():
                issues[sev] += n
        label = c.name
        glabel = None
        if len(members) > 1:
            from .grouping import _label

            full = _label(group_key(c.path), members)
            glabel = full[len(scope) + 1:] if full.startswith(scope + ".") else full
            label = glabel
        shown.append(SchNode(
            id=c.path, kind="instance", label=label, definition=c.definition_name,
            children=kids_of.get(c.id, 0), port_groups=groups_for(c.id), issues=dict(issues),
            group_size=len(members), group_label=glabel, members=tuple(members),
            expanded=c.path in expand, pins=tuple(pins_by_inst.get(c.id, ())), lang=ix.lang.get(c.definition_id)))
    shown.append(SchNode(
        id=BOUNDARY, kind="boundary", label=scope.rsplit(".", 1)[-1] + " (ports)",
        definition=S.definition_name, port_groups=groups_for(S.id),
        issues=dict(sev_by_inst.get(BOUNDARY, {})), pins=tuple(pins_by_inst.get(S.id, ()))))
    if LOGIC in present:
        shown.append(SchNode(id=LOGIC, kind="logic", label="glue logic"))
    if CONST in present:
        shown.append(SchNode(id=CONST, kind="const", label="constants"))

    truncated = False
    if len(shown) > max_nodes:
        shown, truncated = shown[:max_nodes], True
        notes.append(f"showing {max_nodes} of {len(children) + 1} nodes")
    ids = {n.id for n in shown}

    # fold replicated members into their representative node id
    def rep(n: str) -> str:
        return reps.get(n, n)

    merged: dict[tuple[str, str], list[SchSignal]] = defaultdict(list)
    for (a, b), sigs in bundles.items():
        key = (rep(a), rep(b))
        if key[0] in ids and key[1] in ids and key[0] != key[1] or (
                key[0] == key[1] and key[0] in ids and (a != b)):
            seen = {(s.name, s.driver, s.load) for s in merged[key]}
            for s in sigs:
                if (s.name, s.driver, s.load) not in seen:
                    merged[key].append(s)
    edges: list[SchEdge] = []
    for (a, b), sigs in sorted(merged.items()):
        if a == b:
            continue
        worst = None
        for s in sigs:
            for epid in (f"ep:{s.driver}", f"ep:{s.load}", f"ep:{s.name}"):
                sv = sev_by_ep.get(epid)
                if sv and (worst is None or _SEV_RANK[sv] > _SEV_RANK[worst]):
                    worst = sv
        # distinct nets (not terminals) are what the engineer counts
        nets = sorted({s.name for s in sigs})
        nets_label = [n if "." not in n or n.startswith(("1'", "0'", "'")) else n.rsplit(".", 1)[-1] for n in nets]
        kind = next((kinds[k] for k in bundles if rep(k[0]) == a and rep(k[1]) == b and k in kinds),
                    "wire")
        w = {s.width for s in sigs if s.width}
        edges.append(SchEdge(
            id=f"{a}>{b}", source=a, target=b,
            label=(nets_label[0] if len(nets) == 1 else f"{len(nets)} signals"),
            signal_count=len(nets), signals=tuple(sigs), kind=kind, issue=worst,
            width=next(iter(w)) if len(w) == 1 else None))
    if_findings = ix.if_findings
    for (a, b, ga_id, gb_id), slot in sorted(iface_edges.items()):
        ra, rb = rep(a), rep(b)
        if ra not in ids or rb not in ids or ra == rb:
            continue
        ga = ix.iface_by_id[ga_id]
        sigs = list({(s_.name, s_.driver, s_.load): s_ for s_ in slot["sigs"]}.values())
        worst = None
        for f in if_findings:
            if f.evidence.get("source_interface") in (ga_id, gb_id) or \
                    f.evidence.get("target_interface") in (ga_id, gb_id):
                if worst is None or _SEV_RANK[f.severity.value] > _SEV_RANK[worst]:
                    worst = f.severity.value
        edges.append(SchEdge(
            id=f"{ra}>{rb}::{ga.name}", source=ra, target=rb, label=ga.protocol,
            signal_count=len({s_.name for s_ in sigs}), signals=tuple(sigs), kind="interface",
            issue=worst, bidirectional=len(slot["dirs"]) > 1, interfaces=(ga_id, gb_id)))
    return SchGraph(scope=scope, nodes=tuple(shown), edges=tuple(edges), truncated=truncated,
                    max_nodes=max_nodes, notes=tuple(notes))
