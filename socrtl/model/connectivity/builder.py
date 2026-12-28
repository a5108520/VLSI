"""Connectivity construction: raw export -> endpoints, expressions, range edges, summaries.

Operates only on frontend-neutral DTOs (``RawExpr`` trees) - never on a
compiler. Two layers live in the edge table (see ``EdgeLayer``); this module
produces the HIERARCHICAL layer: one edge (or one edge per concatenation piece)
per RTL construct, never flattened across hierarchy.

Resolution policy:

* whole references, bit selects and constant part/indexed-part selects of flat
  descending bit vectors resolve to exact ``[lsb +: width]`` ranges;
* a concatenation is split into positioned pieces (CONCATENATED), a replication
  of a single slice/constant is one REPLICATED edge (``width`` source bits,
  ``target_width = width * count`` target bits);
* implicit width conversions yield TRUNCATED / ZERO_EXTENDED / SIGN_EXTENDED
  from the real widths and signedness (``target_width`` records the target
  bits an extension drives);
* constants yield CONSTANT_DRIVE from a CONSTANT endpoint;
* operators (unary/binary/ternary), dynamic selects, aggregate selects, member
  accesses: one UNKNOWN-mapping edge per referenced endpoint. The dependency is
  recorded, the bit mapping is NOT guessed (an operator is not a wire).

Known gaps, reported as ``ConnNote`` (becomes a NOTE diagnostic), never silent:
dependencies through block-local variables, control-flow (if/case) conditions,
and interface-member accesses are not data edges.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from socrtl.frontends.base.export import (
    FrontendExport,
    RawAssignment,
    RawConnection,
    RawEndpoint,
    RawExpr,
    RawInstance,
)
from socrtl.model.schema import ids
from socrtl.model.schema.entities import (
    ConnectivityEdge,
    DataType,
    Endpoint,
    EndpointConnectivitySummary,
    Expression,
    ExpressionOperand,
    Instance,
    Port,
)
from socrtl.model.schema.enums import (
    EdgeKind,
    EdgeLayer,
    EndpointKind,
    ExprKind,
    MappingKind,
    PortDirection,
)

_EKIND = {
    "port": EndpointKind.PORT,
    "net": EndpointKind.NET,
    "variable": EndpointKind.VARIABLE,
    "interface_instance": EndpointKind.INTERFACE_INSTANCE,
    "interface_member": EndpointKind.INTERFACE_MEMBER,
}
_MAX_REPLICATION_EXPANSION = 256


@dataclass(frozen=True)
class ConnNote:
    code: str
    message: str
    region_id: str | None


@dataclass(frozen=True)
class Slice:
    endpoint_id: str
    lo: int
    width: int


@dataclass(frozen=True)
class Const:
    value: str
    width: int | None


@dataclass(frozen=True)
class Unresolved:
    deps: tuple[str, ...]  # endpoint ids this expression depends on
    reason: str


Resolved = Slice | Const | Unresolved


@dataclass(frozen=True)
class Piece:
    """``what`` occupies target bits [offset, offset + width) of the expression value."""

    offset: int
    width: int
    what: Resolved
    repeat: int = 1  # replication count; width == source width * repeat
    concat: bool = False


@dataclass
class EndpointSet:
    endpoints: dict[str, Endpoint] = field(default_factory=dict)  # id -> Endpoint
    data_types: dict[str, DataType] = field(default_factory=dict)
    alias_links: list[tuple[str, str]] = field(default_factory=list)  # (port ep id, internal ep id)

    def by_path(self, path: str) -> Endpoint | None:
        return self.endpoints.get(ids.endpoint_id(path))


class ConnectivityError(Exception):
    pass


# ----------------------------------------------------------------- endpoints
def build_endpoints(exports: list[FrontendExport], instances: dict[str, Instance],
                    ports: dict[str, Port], region_of: Callable) -> EndpointSet:
    out = EndpointSet()
    for exp in exports:
        for ri in exp.instances:
            inst = instances[ids.instance_id(ri.path)]
            for re_ in ri.endpoints:
                ep = _endpoint(re_, inst, ports, out, region_of)
                if ep.id in out.endpoints:
                    raise ConnectivityError(f"duplicate endpoint id {ep.id}")
                out.endpoints[ep.id] = ep
                if re_.alias_of:
                    out.alias_links.append((ep.id, ids.endpoint_id(re_.alias_of)))
    return out


def _endpoint(re_: RawEndpoint, inst: Instance, ports: dict[str, Port], out: EndpointSet,
              region_of: Callable) -> Endpoint:
    dt_id = None
    if re_.type_text is not None:
        dt_id = ids.datatype_id(re_.type_text, re_.width, re_.signed)
        if dt_id not in out.data_types:
            out.data_types[dt_id] = DataType(id=dt_id, text=re_.type_text, width=re_.width,
                                             signed=re_.signed)
    port_id = None
    if re_.kind == "port":
        cand = ids.port_id(inst.definition_id, re_.name)
        port_id = cand if cand in ports else None
    return Endpoint.model_construct(
        id=ids.endpoint_id(re_.path), instance_id=inst.id, kind=_EKIND[re_.kind], name=re_.name,
        path=re_.path, direction=PortDirection(re_.direction) if re_.direction else None,
        data_type_id=dt_id, width=re_.width, msb=re_.msb, lsb=re_.lsb,
        descending=bool(re_.descending), unpacked=bool(re_.unpacked), constant_value=None,
        port_id=port_id, modport=re_.modport, region_id=region_of(re_.location))


# --------------------------------------------------------------- assignments
def assignment_ids(ri: RawInstance) -> list[str]:
    """Deterministic id of each RawAssignment of an instance (aligned with ``ri.assignments``).
    Continuous: ``<inst>/assign:k``; procedural: ``<inst>/proc:p/assign:k`` - assignments
    of one process share the ``/proc:p`` prefix, which identifies one *driver*."""
    iid = ids.instance_id(ri.path)
    out: list[str] = []
    cont = 0
    per_proc: dict[int, int] = {}
    for a in ri.assignments:
        if a.kind == "continuous" or a.process is None:
            out.append(ids.continuous_assign_id(iid, cont))
            cont += 1
        else:
            k = per_proc.get(a.process, 0)
            per_proc[a.process] = k + 1
            out.append(ids.procedural_assign_id(iid, a.process, k))
    return out


def driver_group(binding_id: str | None) -> str | None:
    """Edges of the same process share a driver group; every other edge is its own."""
    if binding_id and "/proc:" in binding_id:
        return binding_id.split("/assign:")[0]
    return binding_id


# --------------------------------------------------------------- expressions
def build_expressions(exports: list[FrontendExport], eps: EndpointSet, region_of: Callable,
                      process_trees: dict | None = None
                      ) -> tuple[dict[str, Expression], dict[str, ExpressionOperand]]:
    """Expression trees of bindings and assignments. With ``process_trees`` (a dict, filled in place) the control
    structure of the procedural blocks is built too; its conditions are expression roots with role "condition"."""
    exprs: dict[str, Expression] = {}
    ops: dict[str, ExpressionOperand] = {}

    def walk(e: RawExpr, eid: str, owner: str, role: str | None) -> tuple[Expression, dict[str, None]]:
        """The node and the endpoints its subtree reads. Only a ROOT (``role`` set) stores them: a node inside the tree
        repeating its subtree's endpoints made the database grow with the depth of every expression (176 GB on a
        125k-instance design), and nothing reads them below the root."""
        endpoint = None
        if e.kind == ExprKind.ENDPOINT_REFERENCE and e.endpoint:
            ep = eps.by_path(e.endpoint)
            endpoint = ep.id if ep else None
        deps: dict[str, None] = {}
        if endpoint:
            deps[endpoint] = None
        for i, o in enumerate(e.operands):
            cid = ids.child_expression_id(eid, i)
            deps.update(walk(o, cid, owner, None)[1])
            oid = ids.operand_id(eid, i)
            ops[oid] = ExpressionOperand.model_construct(
                id=oid, expression_id=eid, ordinal=i, operand_id=cid)
        node = Expression.model_construct(
            id=eid, kind=e.kind.value, text=e.text, region_id=region_of(e.location),
            owner_id=owner, role=role, width=e.width, signed=bool(e.signed), op=e.op, const=e.const,
            endpoint_id=endpoint, index_lo=e.index_lo, sel_width=e.sel_width, count=e.count,
            implicit=bool(e.implicit), dependencies=tuple(deps) if role is not None else ())
        if eid in exprs:
            raise ConnectivityError(f"duplicate expression id {eid}")
        exprs[eid] = node
        return node, deps

    for exp in exports:
        for ri in exp.instances:
            iid = ids.instance_id(ri.path)
            for rc in ri.connections:
                if rc.expr is not None:
                    cid = ids.connection_id(iid, rc.port_name)
                    root = walk(rc.expr, ids.expression_id(cid), cid, "connection")[0]
                    if rc.expression_text is not None:  # keep the connection-level source text
                        exprs[root.id] = root.model_copy(update={"text": rc.expression_text})
            for aid, ra in zip(assignment_ids(ri), ri.assignments, strict=True):
                walk(ra.source, ids.expression_id(aid) + "/src", aid, "source")
                walk(ra.target, ids.expression_id(aid) + "/tgt", aid, "target")
            if process_trees is not None and ri.process_trees:
                _build_trees(ri, iid, assignment_ids(ri), eps, region_of, walk, process_trees)
    return exprs, ops


def _build_trees(ri, iid: str, aids: list[str], eps: EndpointSet, region_of: Callable, walk: Callable,
                 out: dict) -> None:
    from socrtl.model.schema.entities import ProcessCaseItem, ProcessEvent, ProcessTree, StmtNode

    for rt in ri.process_trees:
        tid = f"{iid}/proc:{rt.process}/tree"
        if tid in out:
            raise ConnectivityError(f"duplicate process tree id {tid}")
        count = {"s": 0, "c": 0}

        def nid(count=count, tid=tid) -> str:
            count["s"] += 1
            return f"{tid}/s{count['s']}"

        def cond(e, count=count, tid=tid) -> str:
            count["c"] += 1
            owner = f"{tid}/c{count['c']}"
            walk(e, ids.expression_id(owner), owner, "condition")
            return ids.expression_id(owner)

        def refs(paths) -> tuple[str, ...]:
            found = (eps.by_path(p) for p in paths)   # block-local variables are not endpoints
            return tuple(dict.fromkeys(e.id for e in found if e is not None))

        def conv(s):
            if s is None:
                return None
            if s.kind == "assign" and not (s.assignment is not None and 0 <= s.assignment < len(aids)):
                raise ConnectivityError(f"{tid}: assignment index {s.assignment} is not in the instance's assignments")
            return StmtNode(
                id=nid(), kind=s.kind, children=tuple(conv(c) for c in s.children),
                cond_expression_id=cond(s.cond) if s.cond is not None else None,
                then_=conv(s.then_), else_=conv(s.else_), case_kind=s.case_kind, check=s.check,
                items=tuple(ProcessCaseItem(label_expression_ids=tuple(cond(x) for x in it.labels), body=conv(it.body))
                            for it in s.items),
                default_=conv(s.default_),
                assignment_id=aids[s.assignment] if s.kind == "assign" else None,
                reason=s.reason, ref_endpoint_ids=refs(s.refs), region_id=region_of(s.location))

        events = tuple(ProcessEvent(edge=ev.edge, expression_id=cond(ev.expr) if ev.expr is not None else None,
                                    iff_expression_id=cond(ev.iff) if ev.iff is not None else None) for ev in rt.events)
        out[tid] = ProcessTree(id=tid, instance_id=iid, process=rt.process, kind=rt.kind, events=events,
                               implicit_events=rt.implicit_events, body=conv(rt.body), region_id=region_of(rt.location))


# --------------------------------------------------------------- resolution
def _strip_implicit(e: RawExpr) -> tuple[RawExpr, bool]:
    """Remove compiler-inserted conversions; return (inner, inner_is_signed)."""
    while e.kind == ExprKind.CAST and e.implicit and e.operands:
        e = e.operands[0]
    return e, e.signed


def _deps(e: RawExpr, eps: EndpointSet, acc: dict[str, None] | None = None) -> dict[str, None]:
    acc = {} if acc is None else acc
    if e.kind == ExprKind.ENDPOINT_REFERENCE and e.endpoint is not None:
        ep = eps.by_path(e.endpoint)
        if ep is not None:  # block-local variables are not endpoints
            acc[ep.id] = None
    for o in e.operands:
        _deps(o, eps, acc)
    return acc


def _local_refs(e: RawExpr, eps: EndpointSet, acc: set[str] | None = None) -> set[str]:
    """Names of the block-local variables (declared inside a process: no endpoint) read in ``e``."""
    acc = set() if acc is None else acc
    if e.kind == ExprKind.ENDPOINT_REFERENCE and e.endpoint and eps.by_path(e.endpoint) is None:
        acc.add(e.endpoint)
    for o in e.operands:
        _local_refs(o, eps, acc)
    return acc


def _local_deps(ri: RawInstance, eps: EndpointSet) -> dict[tuple[int, str], set[str]]:
    """(process, block-local variable) -> the endpoints its value comes from, followed through other block-local
    variables of the same process. Without this, ``net = local[...]`` had no driver at all (a false CONN003)."""
    direct: dict[tuple[int, str], tuple[set[str], set[str]]] = {}
    for ra in ri.assignments:
        if ra.kind == "continuous":
            continue
        tgt = resolve(ra.target, eps)
        if not isinstance(tgt, Unresolved) or tgt.deps:
            continue                                  # a real endpoint is assigned: handled by _assignment
        names = _local_refs(ra.target, eps)
        if not names:
            continue
        src_eps = set(_deps(ra.source, eps))
        src_loc = _local_refs(ra.source, eps)
        if ra.compound:
            src_loc |= names
        p = getattr(ra, "process", 0)
        for n in names:
            e_, l_ = direct.setdefault((p, n), (set(), set()))
            e_ |= src_eps
            l_ |= src_loc
    out = {k: set(v[0]) for k, v in direct.items()}
    for _ in range(64):                               # transitive closure through chains of locals
        changed = False
        for (p, n), (_e, locs) in direct.items():
            cur = out[(p, n)]
            before = len(cur)
            for m in locs:
                cur |= out.get((p, m), set())
            changed = changed or len(cur) != before
        if not changed:
            break
    return out


def resolve(e: RawExpr, eps: EndpointSet) -> Resolved:
    """Resolve a *non-compound* expression to an exact slice, a constant, or Unresolved."""
    K = ExprKind
    e, _ = _strip_implicit(e)
    if e.kind == K.CONSTANT:
        return Const(e.const or "", e.width)
    if e.kind == K.ENDPOINT_REFERENCE:
        ep = eps.by_path(e.endpoint or "")
        if ep is None:
            return Unresolved((), "reference to a block-local variable (not an endpoint)")
        if ep.width is None:
            return Unresolved((ep.id,), "endpoint has no fixed bit width")
        return Slice(ep.id, 0, ep.width)
    if e.kind in (K.BIT_SELECT, K.PART_SELECT, K.INDEXED_PART_SELECT) and e.operands:
        base, _ = _strip_implicit(e.operands[0])
        if base.kind == K.ENDPOINT_REFERENCE:
            ep = eps.by_path(base.endpoint or "")
            if ep is None:
                return Unresolved((), "select of a block-local variable")
            if e.index_lo is None or e.sel_width is None:
                return Unresolved((ep.id,), "non-constant select index")
            if ep.unpacked or ep.msb is None or ep.lsb is None or ep.width is None:
                return Unresolved((ep.id,), "select on a non-flat (aggregate) endpoint")
            if not ep.descending:
                return Unresolved((ep.id,), "select on an ascending-range vector")
            lo = e.index_lo - ep.lsb
            if lo < 0 or lo + e.sel_width > ep.width:
                return Unresolved((ep.id,), "select outside the declared range")
            return Slice(ep.id, lo, e.sel_width)
    deps = tuple(_deps(e, eps))
    return Unresolved(deps, f"{e.kind.value} not resolved to an exact range")


def pieces(e: RawExpr, eps: EndpointSet) -> list[Piece] | None:
    """Split an expression into positioned pieces covering [0, width). None if the
    expression width is unknown (then the caller falls back to dependency edges)."""
    K = ExprKind
    e, _ = _strip_implicit(e)
    if (e.kind == K.CONCATENATION and e.width is not None
            and all(o.width is not None for o in e.operands)):
        out: list[Piece] = []
        off = 0
        for op in reversed(e.operands):  # the last operand is the least significant
            sub = pieces(op, eps)
            if sub is None:
                return [Piece(0, e.width, Unresolved(tuple(_deps(e, eps)),
                                                     "concatenation operand width unknown"))]
            out.extend(Piece(p.offset + off, p.width, p.what, p.repeat, True) for p in sub)
            off += op.width  # type: ignore[operator]
        return sorted(out, key=lambda p: p.offset)
    if e.kind == K.REPLICATION and e.count and e.operands and e.operands[0].width is not None:
        inner = e.operands[0]
        win = inner.width or 0
        sub = pieces(inner, eps)
        if sub is None or win <= 0:
            return None
        if (len(sub) == 1 and sub[0].repeat == 1 and isinstance(sub[0].what, (Slice, Const))
                and sub[0].width == win):
            return [Piece(0, win * e.count, sub[0].what, e.count, True)]
        if e.count * len(sub) <= _MAX_REPLICATION_EXPANSION:
            return [Piece(k * win + p.offset, p.width, p.what, p.repeat, True)
                    for k in range(e.count) for p in sub]
        return [Piece(0, win * e.count, Unresolved(tuple(_deps(e, eps)),
                                                    "replication too large to expand"))]
    r = resolve(e, eps)
    if isinstance(r, Slice):
        return [Piece(0, r.width, r)]
    if e.width is None:
        return None
    return [Piece(0, e.width, r)]


def _mapping(src_w: int, dst_w: int, signed: bool) -> tuple[MappingKind, int]:
    if src_w == dst_w:
        return MappingKind.DIRECT, src_w
    if src_w > dst_w:
        return MappingKind.TRUNCATED, dst_w
    return (MappingKind.SIGN_EXTENDED if signed else MappingKind.ZERO_EXTENDED), src_w


# --------------------------------------------------------------------- edges
class _EdgeSink:
    def __init__(self, eps: EndpointSet, instances_by_path: dict[str, Instance]) -> None:
        self.eps = eps
        self.edges: dict[str, ConnectivityEdge] = {}
        self.notes: list[ConnNote] = []
        self.new_endpoints: dict[str, Endpoint] = {}
        self._inst = instances_by_path
        self.force_cast = False  # set while emitting edges of an explicit cast

    def add(self, kind: EdgeKind, src: str, slo: int | None, dst: str, dlo: int | None,
            width: int | None, mapping: MappingKind, via: str | None, region_id: str | None,
            detail: str | None = None, target_width: int | None = None) -> None:
        if self.force_cast and mapping != MappingKind.UNKNOWN:
            mapping = MappingKind.CAST
        if target_width == width:
            target_width = None
        eid = ids.edge_id(kind.value, src, slo, dst, dlo, width, f"{via}|{region_id}|{target_width}")
        if eid not in self.edges:
            self.edges[eid] = ConnectivityEdge.model_construct(
                id=eid, kind=kind, layer=EdgeLayer.HIERARCHICAL, source_id=src, source_lsb=slo,
                target_id=dst, target_lsb=dlo, width=width, target_width=target_width,
                mapping=mapping, binding_id=via, path_edges=(), detail=detail, region_id=region_id)

    def note(self, code: str, msg: str, region_id: str | None) -> None:
        self.notes.append(ConnNote(code, msg, region_id))

    def constant_endpoint(self, owner_path: str, via: str, tag: str, c: Const,
                          region_id: str | None) -> str:
        inst = self._inst[owner_path]
        cid = ids.constant_endpoint_id(f"{via}|{region_id}|{tag}")
        if cid not in self.new_endpoints:
            self.new_endpoints[cid] = Endpoint.model_construct(
                id=cid, instance_id=inst.id, kind=EndpointKind.CONSTANT, name=f"const:{c.value}",
                path=cid.removeprefix("ep:"), direction=None, data_type_id=None,
                width=c.width, msb=(c.width - 1) if c.width else None,
                lsb=0 if c.width else None, descending=True, unpacked=False,
                constant_value=c.value, port_id=None, modport=None, region_id=region_id)
        return cid

    # ------------------------------------------------------------ expression flow
    def flow_expr(self, kind: EdgeKind, src_expr: RawExpr, signed_hint: bool, dst: Resolved,
                  owner_path: str, via: str, region_id: str | None,
                  detail: str | None = None) -> None:
        """src_expr (any shape) flows into ``dst``."""
        inner, signed = _strip_implicit(src_expr)
        ps = pieces(inner, self.eps) if isinstance(dst, Slice) else None
        simple = ps is None or (len(ps) == 1 and not ps[0].concat and ps[0].repeat == 1)
        if simple:
            src = ps[0].what if ps else resolve(inner, self.eps)
            self.flow(kind, src, signed, dst, owner_path, via, region_id, detail)
            return
        assert isinstance(dst, Slice) and ps is not None
        wi, wd = inner.width or sum(p.width for p in ps), dst.width
        for p in ps:
            if p.offset >= wd:
                continue
            tw = min(p.width, wd - p.offset)
            self._piece(kind, p, tw, dst, owner_path, via, region_id, detail)
        if wi < wd:  # implicit extension of a multi-piece value
            self._extension(kind, ps, signed, wi, dst, owner_path, via, region_id, detail)

    def _piece(self, kind: EdgeKind, p: Piece, tw: int, dst: Slice, owner_path: str, via: str,
               region_id: str | None, detail: str | None) -> None:
        tlo = dst.lo + p.offset
        what = p.what
        if isinstance(what, Slice):
            if p.repeat > 1:
                self.add(kind, what.endpoint_id, what.lo, dst.endpoint_id, tlo, what.width,
                         MappingKind.REPLICATED, via, region_id, detail, target_width=tw)
            else:
                clipped = tw < p.width
                self.add(kind, what.endpoint_id, what.lo, dst.endpoint_id, tlo,
                         min(what.width, tw),
                         MappingKind.TRUNCATED if clipped else MappingKind.CONCATENATED,
                         via, region_id, detail)
        elif isinstance(what, Const):
            cid = self.constant_endpoint(owner_path, via, f"p{p.offset}", what, region_id)
            if what.width is None:
                self.add(EdgeKind.CONSTANT_DRIVE, cid, None, dst.endpoint_id, None, None,
                         MappingKind.UNKNOWN, via, region_id, detail)
            elif p.repeat > 1:
                self.add(EdgeKind.CONSTANT_DRIVE, cid, 0, dst.endpoint_id, tlo, what.width,
                         MappingKind.REPLICATED, via, region_id, detail, target_width=tw)
            else:
                self.add(EdgeKind.CONSTANT_DRIVE, cid, 0, dst.endpoint_id, tlo,
                         min(what.width, tw), MappingKind.CONCATENATED, via, region_id, detail)
        else:
            if not what.deps:
                self.note("conn-source-unresolved",
                          f"concatenation piece not resolved: {what.reason}", region_id)
            for d in what.deps:
                self.add(kind, d, None, dst.endpoint_id, None, None, MappingKind.UNKNOWN, via,
                         region_id, detail or what.reason)

    def _extension(self, kind: EdgeKind, ps: list[Piece], signed: bool, wi: int, dst: Slice,
                   owner_path: str, via: str, region_id: str | None, detail: str | None) -> None:
        n = dst.width - wi
        tlo = dst.lo + wi
        if signed:
            top = ps[-1]
            if isinstance(top.what, Slice) and top.repeat == 1:
                msb = top.what.lo + top.what.width - 1
                self.add(kind, top.what.endpoint_id, msb, dst.endpoint_id, tlo, 1,
                         MappingKind.SIGN_EXTENDED, via, region_id, detail, target_width=n)
            else:
                deps = top.what.deps if isinstance(top.what, Unresolved) else ()
                for d in deps:
                    self.add(kind, d, None, dst.endpoint_id, None, None, MappingKind.UNKNOWN,
                             via, region_id, detail or "sign extension of an unresolved piece")
        else:
            zero = Const(f"{n}'d0", n)
            cid = self.constant_endpoint(owner_path, via, "ext", zero, region_id)
            self.add(EdgeKind.CONSTANT_DRIVE, cid, 0, dst.endpoint_id, tlo, n,
                     MappingKind.ZERO_EXTENDED, via, region_id, detail)

    # One logical "source flows into destination" for already-resolved single values.
    def flow(self, kind: EdgeKind, src: Resolved, src_signed: bool, dst: Resolved,
             owner_path: str, via: str, region_id: str | None, detail: str | None = None) -> None:
        if isinstance(dst, Unresolved):
            targets = list(dst.deps)
            if not targets:
                self.note("conn-target-unresolved",
                          f"assignment target not resolved: {dst.reason}", region_id)
                return
            for t in targets:
                self._flow_unknown(kind, src, t, owner_path, via, region_id,
                                   detail or dst.reason)
            return
        if isinstance(dst, Const):
            self.note("conn-target-constant", "constant used as assignment target", region_id)
            return
        ext = (MappingKind.ZERO_EXTENDED, MappingKind.SIGN_EXTENDED)
        if isinstance(src, Slice):
            mp, w = _mapping(src.width, dst.width, src_signed)
            self.add(kind, src.endpoint_id, src.lo, dst.endpoint_id, dst.lo, w, mp, via,
                     region_id, detail, target_width=dst.width if mp in ext else None)
        elif isinstance(src, Const):
            cid = self.constant_endpoint(owner_path, via, "c", src, region_id)
            if src.width is None:
                self.add(EdgeKind.CONSTANT_DRIVE, cid, None, dst.endpoint_id, None, None,
                         MappingKind.UNKNOWN, via, region_id, detail)
            else:
                mp, w = _mapping(src.width, dst.width, src_signed)
                self.add(EdgeKind.CONSTANT_DRIVE, cid, 0, dst.endpoint_id, dst.lo, w, mp, via,
                         region_id, detail, target_width=dst.width if mp in ext else None)
        else:
            if not src.deps:
                self.note("conn-source-unresolved",
                          f"source expression not resolved: {src.reason}", region_id)
            for d in src.deps:
                self.add(kind, d, None, dst.endpoint_id, None, None, MappingKind.UNKNOWN, via,
                         region_id, detail or src.reason)

    def _flow_unknown(self, kind: EdgeKind, src: Resolved, target_id: str, owner_path: str,
                      via: str, region_id: str | None, detail: str) -> None:
        if isinstance(src, Slice):
            self.add(kind, src.endpoint_id, None, target_id, None, None, MappingKind.UNKNOWN,
                     via, region_id, detail)
        elif isinstance(src, Const):
            cid = self.constant_endpoint(owner_path, via, "c", src, region_id)
            self.add(EdgeKind.CONSTANT_DRIVE, cid, None, target_id, None, None,
                     MappingKind.UNKNOWN, via, region_id, detail)
        else:
            for d in src.deps:
                self.add(kind, d, None, target_id, None, None, MappingKind.UNKNOWN, via,
                         region_id, detail)


def build_edges(exports: list[FrontendExport], eps: EndpointSet,
                instances: dict[str, Instance], region_of: Callable) -> tuple[
                    list[ConnectivityEdge], dict[str, Endpoint], list[ConnNote]]:
    by_path = {i.path: i for i in instances.values()}
    sink = _EdgeSink(eps, by_path)

    # ALIAS: port <-> differently named internal object.
    for port_ep_id, internal_id in eps.alias_links:
        p, i = eps.endpoints[port_ep_id], eps.endpoints.get(internal_id)
        if i is None or p.width is None or i.width is None:
            continue
        w = min(p.width, i.width)
        if p.direction == PortDirection.OUTPUT:
            sink.add(EdgeKind.ALIAS, i.id, 0, p.id, 0, w, MappingKind.DIRECT, None, p.region_id)
        elif p.direction == PortDirection.INPUT:
            sink.add(EdgeKind.ALIAS, p.id, 0, i.id, 0, w, MappingKind.DIRECT, None, p.region_id)
        else:
            sink.add(EdgeKind.BIDIRECTIONAL, p.id, 0, i.id, 0, w, MappingKind.DIRECT, None,
                     p.region_id, "port alias")

    for exp in exports:
        for ri in exp.instances:
            iid = ids.instance_id(ri.path)
            for rc in ri.connections:
                _binding(sink, ri, iid, rc, region_of)
            locs = _local_deps(ri, sink.eps)
            for aid, ra in zip(assignment_ids(ri), ri.assignments, strict=True):
                _assignment(sink, ri, aid, ra, region_of, locs)
    edges = sorted(sink.edges.values(), key=lambda e: e.id)
    return edges, sink.new_endpoints, sink.notes


def _binding(sink: _EdgeSink, ri: RawInstance, iid: str, rc: RawConnection,
             region_of: Callable) -> None:
    child_path = f"{ri.path}.{rc.port_name}"
    port_ep = sink.eps.by_path(child_path)
    if port_ep is None:
        return
    via = ids.connection_id(iid, rc.port_name)
    region = region_of(rc.location)
    parent = ri.parent_path
    if rc.direction == "interface":
        if rc.iface_instance and sink.eps.by_path(rc.iface_instance) is not None:
            kind = EdgeKind.MODPORT_BINDING if rc.modport else EdgeKind.INTERFACE_BINDING
            sink.add(kind, ids.endpoint_id(rc.iface_instance), None, port_ep.id, None, None,
                     MappingKind.DIRECT, via, region, rc.modport)
        return
    if rc.expr is None or parent is None:
        return  # unconnected port: no edge (a check decides whether that is a problem)

    inner, signed = _strip_implicit(rc.expr)
    explicit_cast = inner.kind == ExprKind.CAST and not inner.implicit and bool(inner.operands)
    if explicit_cast:
        inner, signed = _strip_implicit(inner.operands[0])
    sink.force_cast = explicit_cast
    child = Slice(port_ep.id, 0, port_ep.width) if port_ep.width is not None else Unresolved(
        (port_ep.id,), "port has no fixed bit width")

    if rc.direction == "input":
        sink.flow_expr(EdgeKind.PORT_BINDING, inner, signed, child, parent, via, region)
    elif rc.direction == "output":
        child_signed = port_ep.data_type_id is not None and sink.eps.data_types[
            port_ep.data_type_id].signed
        other = resolve(inner, sink.eps)  # an lvalue: a slice, or unresolved
        sink.flow(EdgeKind.PORT_BINDING, child, child_signed, other, parent, via, region)
    else:  # inout / ref
        other = resolve(inner, sink.eps)
        if isinstance(other, Slice) and isinstance(child, Slice):
            w = min(other.width, child.width)
            sink.add(EdgeKind.BIDIRECTIONAL, other.endpoint_id, other.lo, child.endpoint_id,
                     0, w, MappingKind.DIRECT if other.width == child.width
                     else MappingKind.TRUNCATED, via, region)
        else:
            sink.flow(EdgeKind.BIDIRECTIONAL, other, signed, child, parent, via, region)
    sink.force_cast = False


def _assignment(sink: _EdgeSink, ri: RawInstance, aid: str, ra: RawAssignment,
                region_of: Callable, local_deps: dict[tuple[int, str], set[str]] | None = None) -> None:
    region = region_of(ra.location)
    kind = (EdgeKind.CONTINUOUS_ASSIGNMENT if ra.kind == "continuous"
            else EdgeKind.PROCEDURAL_ASSIGNMENT)
    detail = None if ra.kind == "continuous" else ra.kind
    dst = resolve(ra.target, sink.eps)
    src_inner, signed = _strip_implicit(ra.source)
    explicit_cast = (src_inner.kind == ExprKind.CAST and not src_inner.implicit
                     and bool(src_inner.operands) and not ra.compound)
    if explicit_cast:
        src_inner, signed = _strip_implicit(src_inner.operands[0])
    sink.force_cast = explicit_cast
    if ra.compound:  # a += b : the target is also an input of the operation
        deps = dict.fromkeys((*_deps(src_inner, sink.eps), *_deps(ra.target, sink.eps)))
        sink.flow(kind, Unresolved(tuple(deps), "compound assignment"), signed, dst, ri.path, aid,
                  region, detail)
    else:
        sink.flow_expr(kind, src_inner, signed, dst, ri.path, aid, region, detail)
    sink.force_cast = False
    # a value that reaches dst through block-local variables of this process: drivers with an unknown bit mapping
    if local_deps and ra.kind != "continuous":
        refs = _local_refs(ra.source, sink.eps)
        if ra.compound:
            refs |= _local_refs(ra.target, sink.eps)
        p = getattr(ra, "process", 0)
        via_locals: set[str] = set()
        for n in refs:
            via_locals |= local_deps.get((p, n), set())
        targets = ([dst.endpoint_id] if isinstance(dst, Slice)
                   else list(dst.deps) if isinstance(dst, Unresolved) else [])
        why = "through block-local " + ", ".join(sorted(refs))
        for t in targets:
            for d in sorted(via_locals):
                if d != t:
                    sink.add(kind, d, None, t, None, None, MappingKind.UNKNOWN, aid, region, why)


# ----------------------------------------------------------------- summaries
def _extent(e: ConnectivityEdge) -> tuple[int, int] | None:
    if e.mapping == MappingKind.UNKNOWN or e.target_lsb is None or e.width is None:
        return None
    return e.target_lsb, e.target_lsb + (e.target_width or e.width)


def summarize(endpoints: dict[str, Endpoint],
              edges: list[ConnectivityEdge]) -> list[EndpointConnectivitySummary]:
    ins: dict[str, list[ConnectivityEdge]] = {}
    outs: dict[str, int] = {}
    for e in edges:
        ins.setdefault(e.target_id, []).append(e)
        outs[e.source_id] = outs.get(e.source_id, 0) + 1
        if e.kind == EdgeKind.BIDIRECTIONAL:  # flows both ways
            ins.setdefault(e.source_id, []).append(e)
            outs[e.target_id] = outs.get(e.target_id, 0) + 1
    result = []
    for eid in sorted(endpoints):
        ep = endpoints[eid]
        incoming = ins.get(eid, [])
        known: list[tuple[int, int]] = []
        for e in incoming:
            if e.target_id == eid:
                x = _extent(e)
                if x:
                    known.append(x)
            elif (e.kind == EdgeKind.BIDIRECTIONAL and e.source_id == eid
                  and e.source_lsb is not None and e.width is not None):
                known.append((e.source_lsb, e.source_lsb + e.width))
        merged: list[list[int]] = []
        for lo, hi in sorted(known):
            if merged and lo <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        has_unknown = any(e.mapping == MappingKind.UNKNOWN for e in incoming)
        covered = sum(hi - lo for lo, hi in merged)
        if ep.width is not None and covered >= ep.width:
            fully: bool | None = True
        elif has_unknown:
            fully = None
        else:
            fully = False
        result.append(EndpointConnectivitySummary.model_construct(
            endpoint_id=eid, width=ep.width, in_edges=len(incoming), out_edges=outs.get(eid, 0),
            driven_ranges=tuple((lo, hi) for lo, hi in merged), has_unknown_in=has_unknown,
            has_const_in=any(e.kind == EdgeKind.CONSTANT_DRIVE for e in incoming),
            fully_driven=fully))
    return result
