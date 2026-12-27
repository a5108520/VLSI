"""CONN001..CONN012: connectivity checks.

Policy shared by every check: a result is only reported when it is *decidable* from
the model. Where a bit mapping is UNKNOWN (operators, dynamic selects) the check
stays silent or says so in the evidence; it never guesses. Each check documents
what it deliberately does NOT cover.
"""

from __future__ import annotations

from socrtl.model.connectivity.builder import driver_group
from socrtl.model.schema import (
    CheckFinding,
    ConnectivityEdge,
    DefinitionKind,
    EdgeKind,
    EndpointKind,
    MappingKind,
    PortDirection,
    Severity,
)

from .base import CheckContext, DesignCheck, register

_DRIVING = (EdgeKind.PORT_BINDING, EdgeKind.CONTINUOUS_ASSIGNMENT,
            EdgeKind.PROCEDURAL_ASSIGNMENT, EdgeKind.CONSTANT_DRIVE, EdgeKind.ALIAS)


def _extent(e: ConnectivityEdge) -> tuple[int, int] | None:
    if e.mapping == MappingKind.UNKNOWN or e.target_lsb is None or e.width is None:
        return None
    return e.target_lsb, e.target_lsb + (e.target_width or e.width)


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int] | None:
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return (lo, hi) if lo < hi else None


def _rng(x: tuple[int, int]) -> str:
    return f"[{x[1] - 1}:{x[0]}]" if x[1] - x[0] > 1 else f"[{x[0]}]"


def _conn_of(ctx: CheckContext, e: ConnectivityEdge):
    return ctx.conn_by_id.get(e.binding_id) if e.binding_id else None


def _is_unsized_literal(inner) -> bool:
    return inner.kind == "CONSTANT"  # constants adapt to context; truncation is value-dependent


@register
class UnconnectedInput(DesignCheck):
    """An input or inout port of an instance with no connected expression. Not covered: inputs
    left to a default value, or inputs bound only to block-local variables."""
    check_id, title = "CONN001", "Unconnected input"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for c in ctx.model.port_connections:
            if c.direction not in (PortDirection.INPUT, PortDirection.INOUT) or c.expression_id is not None:
                continue
            inst = ctx.inst_by_id[c.instance_id]
            if c.direction == PortDirection.INOUT:
                d = ctx.def_by_id.get(inst.definition_id)
                if d is not None and d.kind == DefinitionKind.BLACKBOX and d.language.value != "vhdl":
                    continue  # SV blackbox ports have unknown direction (represented as inout)
            ep = ctx.ep_by_id.get(c.port_endpoint_id or "")
            label = "Inout" if c.direction == PortDirection.INOUT else "Input"
            out.append(ctx.finding(
                self, Severity.ERROR, "Unconnected input",
                f"{label} port '{c.port_name}' of {inst.path} ({inst.definition_name}) has no driver.",
                instance=inst, endpoint=ep, region_id=ctx.connection_region(c),
                evidence={"port": c.port_name, "width": ep.width if ep else None,
                          "direction": c.direction.value, "definition": inst.definition_name},
                actions=(f"connect_port: bind {inst.path}.{c.port_name} to a signal",
                         "tie it to a constant if it is intentionally unused"),
                key=c.port_name))
        return out


@register
class UnloadedOutput(DesignCheck):
    """An output port left unconnected, or driving a plain net that nothing reads."""
    check_id, title = "CONN002", "Unloaded output"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for c in ctx.model.port_connections:
            if c.direction != PortDirection.OUTPUT:
                continue
            inst = ctx.inst_by_id[c.instance_id]
            ep = ctx.ep_by_id.get(c.port_endpoint_id or "")
            if c.expression_id is None:
                out.append(ctx.finding(
                    self, Severity.WARNING, "Unloaded output",
                    f"Output port '{c.port_name}' of {inst.path} is not connected.",
                    instance=inst, endpoint=ep, region_id=ctx.connection_region(c),
                    evidence={"port": c.port_name, "reason": "unconnected"},
                    actions=("connect_port: bind it to a signal", "confirm it is unused"),
                    key=f"{c.port_name}:unconnected"))
                continue
            for e in ctx.out_edges.get(c.port_endpoint_id or "", ()):
                if e.kind != EdgeKind.PORT_BINDING or e.binding_id != c.id:
                    continue
                tgt = ctx.ep_by_id[e.target_id]
                s = ctx.summary.get(tgt.id)
                if (tgt.kind in (EndpointKind.NET, EndpointKind.VARIABLE) and s is not None
                        and s.out_edges == 0):
                    out.append(ctx.finding(
                        self, Severity.NOTE, "Unloaded output",
                        f"Output '{c.port_name}' of {inst.path} drives {tgt.path}, which has no loads.",
                        instance=inst, endpoint=ep, region_id=ctx.connection_region(c),
                        evidence={"port": c.port_name, "net": tgt.path, "reason": "dead net"},
                        key=f"{c.port_name}:dead:{tgt.path}"))
        return out


@register
class UndrivenNet(DesignCheck):
    """A net/variable that is read but has no driver, or an output port never driven.
    Not covered: variables with declaration initializers; endpoints reached only through
    UNKNOWN-mapping edges are *driven* (an operator drives them), hence not reported."""
    check_id, title = "CONN003", "Undriven net"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for ep in ctx.model.endpoints:
            s = ctx.summary.get(ep.id)
            if s is None or s.in_edges != 0:
                continue
            inst = ctx.inst_by_id[ep.instance_id]
            if ep.kind in (EndpointKind.NET, EndpointKind.VARIABLE):
                if s.out_edges == 0:
                    continue  # unused declaration: not this check's concern
                out.append(ctx.finding(
                    self, Severity.ERROR, "Undriven net",
                    f"{ep.path} is read by {s.out_edges} load(s) but has no driver.",
                    endpoint=ep, region_id=ep.region_id,
                    evidence={"width": ep.width, "loads": s.out_edges},
                    actions=("add_signal driver / connect_port", "remove the unused logic")))
            elif ep.kind == EndpointKind.PORT and ep.direction == PortDirection.OUTPUT:
                if ctx.def_by_id[inst.definition_id].kind == DefinitionKind.BLACKBOX:
                    continue
                out.append(ctx.finding(
                    self, Severity.ERROR, "Undriven output port",
                    f"Output port {ep.path} is never driven inside {inst.definition_name}.",
                    endpoint=ep, region_id=ep.region_id,
                    evidence={"width": ep.width},
                    actions=("drive the output inside the module",)))
        return out


@register
class MultipleDrivers(DesignCheck):
    """Overlapping *known* bit ranges driven by more than one driver. A driver is one port
    binding, one continuous assignment, or one procedural block (all assignments of one
    always block are a single driver). UNKNOWN-mapped drivers are not compared, and
    output-to-output conflicts are reported as CONN009 instead."""
    check_id, title = "CONN004", "Multiple drivers"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for ep in ctx.model.endpoints:
            edges = [e for e in ctx.in_edges.get(ep.id, ()) if e.kind in _DRIVING and _extent(e)]
            groups: dict[str, list[ConnectivityEdge]] = {}
            for e in edges:
                groups.setdefault(driver_group(e.binding_id) or e.id, []).append(e)
            if len(groups) < 2:
                continue
            names = sorted(groups)
            hits: list[tuple[str, str, tuple[int, int]]] = []
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    for ea in groups[a]:
                        for eb in groups[b]:
                            ov = _overlap(_extent(ea), _extent(eb))  # type: ignore[arg-type]
                            if ov:
                                hits.append((a, b, ov))
            if not hits:
                continue
            if all(self._is_output_binding(ctx, groups[g]) for ab in hits for g in ab[:2]):
                continue  # CONN009's territory
            bits = sorted({h[2] for h in hits})
            drivers = []
            for g in sorted({x for h in hits for x in h[:2]}):
                e0 = groups[g][0]
                drivers.append({"driver": g, "source": e0.source_id.removeprefix("ep:"),
                                "kind": e0.kind.value, "at": ctx.loc_text(e0.region_id)})
            first = groups[hits[0][0]][0]
            out.append(ctx.finding(
                self, Severity.ERROR, "Multiple drivers",
                f"{ep.path}{_rng(bits[0])} is driven by {len(drivers)} drivers.",
                endpoint=ep, region_id=first.region_id,
                evidence={"overlap": [list(b) for b in bits], "drivers": drivers},
                actions=("keep a single driver", "use separate bits or a mux"),
                key="|".join(sorted(f"{d['source']}:{d['kind']}" for d in drivers))))
        return out

    @staticmethod
    def _is_output_binding(ctx: CheckContext, edges: list[ConnectivityEdge]) -> bool:
        return all(e.kind == EdgeKind.PORT_BINDING and (c := _conn_of(ctx, e)) is not None
                   and c.direction == PortDirection.OUTPUT for e in edges)


@register
class WidthMismatch(DesignCheck):
    """A port connection whose connected expression and port differ in width (the compiler
    inserted an implicit conversion). Truncation is an ERROR, extension a WARNING.
    Not covered: constants (value-dependent), assignments (CONN012)."""
    check_id, title = "CONN005", "Width mismatch"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for c in ctx.model.port_connections:
            if c.direction not in (PortDirection.INPUT, PortDirection.OUTPUT, PortDirection.INOUT) or c.expression_id is None:
                continue
            ep = ctx.ep_by_id.get(c.port_endpoint_id or "")
            root = ctx.expr.get(c.expression_id)
            if ep is None or ep.width is None or root is None:
                continue
            conv = ctx.conversion(root)
            if c.direction == PortDirection.INPUT:
                if conv is None:
                    continue
                inner, src_w, dst_w = conv
                if _is_unsized_literal(inner) or src_w is None or dst_w is None or src_w == dst_w:
                    continue
            elif c.direction == PortDirection.INOUT:
                inst_d = ctx.def_by_id.get(ctx.inst_by_id[c.instance_id].definition_id)
                if inst_d is not None and inst_d.kind == DefinitionKind.BLACKBOX and inst_d.language.value != "vhdl":
                    continue  # SV blackbox port widths/directions are unknown
                if conv is not None:
                    inner, src_w, dst_w = conv
                    if _is_unsized_literal(inner) or src_w is None or dst_w is None or src_w == dst_w:
                        continue
                else:
                    src_w, dst_w = root.width, ep.width
                    if root.kind == "CONSTANT" or src_w is None or dst_w is None or src_w == dst_w:
                        continue
            else:  # output: the lvalue is the destination of the port's value
                src_w, dst_w = ep.width, root.width
                if root.kind == "CONSTANT" or dst_w is None or src_w == dst_w:
                    continue
            inst = ctx.inst_by_id[c.instance_id]
            trunc = src_w > dst_w
            sev = Severity.ERROR if (trunc or c.direction == PortDirection.INOUT) else Severity.WARNING
            out.append(ctx.finding(
                self, sev, "Width mismatch",
                f"{'Truncation' if trunc else 'Extension'} on {inst.path}.{c.port_name}: "
                f"source is {src_w} bit(s), destination is {dst_w}.",
                instance=inst, endpoint=ep, region_id=root.region_id or ctx.connection_region(c),
                evidence={"source_width": src_w, "destination_width": dst_w,
                          "direction": c.direction.value, "expression": root.text,
                          "effect": "truncation" if trunc else "extension"},
                actions=("resize the connected signal", "select a slice of the right width",
                         "add an explicit cast if intentional"),
                key=f"{c.port_name}:{src_w}>{dst_w}"))
        return out


@register
class PartialBus(DesignCheck):
    """A loaded net/port that is only partly driven (some bits have drivers, others none).
    Reported only when every incoming edge has a known range."""
    check_id, title = "CONN006", "Partial bus connection"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for ep in ctx.model.endpoints:
            s = ctx.summary.get(ep.id)
            if (s is None or ep.width is None or s.in_edges == 0 or s.has_unknown_in
                    or s.fully_driven is not False or ep.kind in (EndpointKind.CONSTANT,)):
                continue
            if ep.kind in (EndpointKind.NET, EndpointKind.VARIABLE) and s.out_edges == 0:
                continue
            missing, cur = [], 0
            for lo, hi in s.driven_ranges:
                if lo > cur:
                    missing.append((cur, lo))
                cur = max(cur, hi)
            if cur < ep.width:
                missing.append((cur, ep.width))
            out.append(ctx.finding(
                self, Severity.WARNING, "Partial bus connection",
                f"{ep.path} is driven on {[_rng(r) for r in s.driven_ranges]} only; "
                f"{[_rng(r) for r in missing]} undriven.",
                endpoint=ep, region_id=ep.region_id,
                evidence={"width": ep.width, "driven": [list(r) for r in s.driven_ranges],
                          "undriven": [list(r) for r in missing]},
                actions=("drive the remaining bits", "narrow the declaration"),
                key=f"{ep.width}:{missing}"))
        return out


@register
class ConstantInput(DesignCheck):
    """An instance input (fully or partly) tied to a constant. Informational: tie-offs are
    normal, but they are worth a review in an integration check-list."""
    check_id, title = "CONN007", "Constant-connected input"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for ep in ctx.model.endpoints:
            if ep.kind != EndpointKind.PORT or ep.direction != PortDirection.INPUT:
                continue
            consts = [e for e in ctx.in_edges.get(ep.id, ()) if e.kind == EdgeKind.CONSTANT_DRIVE
                      and e.binding_id and "/conn:" in e.binding_id]
            if not consts:
                continue
            vals = sorted({ctx.ep_by_id[e.source_id].constant_value or "?" for e in consts})
            inst = ctx.inst_by_id[ep.instance_id]
            out.append(ctx.finding(
                self, Severity.NOTE, "Constant-connected input",
                f"Input {ep.path} is tied to {', '.join(vals)}.",
                endpoint=ep, region_id=consts[0].region_id,
                evidence={"values": vals, "instance": inst.path},
                key=",".join(vals)))
        return out


@register
class DirectionConflict(DesignCheck):
    """(a) a module assigns one of its own input ports; (b) a child's output drives the
    parent's input port."""
    check_id, title = "CONN008", "Direction conflict"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for e in ctx.model.edges:
            if e.kind not in (EdgeKind.CONTINUOUS_ASSIGNMENT, EdgeKind.PROCEDURAL_ASSIGNMENT,
                              EdgeKind.PORT_BINDING, EdgeKind.CONSTANT_DRIVE) or not e.binding_id:
                continue
            tgt = ctx.ep_by_id[e.target_id]
            if tgt.kind != EndpointKind.PORT or tgt.direction != PortDirection.INPUT:
                continue
            owner = e.binding_id.split("/")[0]
            conn = _conn_of(ctx, e)
            if conn is not None:  # a port binding
                if conn.direction != PortDirection.OUTPUT:
                    continue  # input binding into the child's input: normal
                why = "a child output drives an input port of the enclosing module"
            else:  # an assignment inside `owner`
                if tgt.instance_id != owner:
                    continue
                why = "the module assigns its own input port"
            out.append(ctx.finding(
                self, Severity.ERROR, "Direction conflict",
                f"{tgt.path} is an input port but is driven: {why}.",
                endpoint=tgt, region_id=e.region_id,
                evidence={"driver": e.source_id.removeprefix("ep:"), "kind": e.kind.value,
                          "at": ctx.loc_text(e.region_id)},
                actions=("drive the signal from outside the module",),
                key=f"{e.source_id}:{e.kind.value}"))
        return out


@register
class OutputToOutput(DesignCheck):
    """Two or more child output ports bound to overlapping bits of the same net."""
    check_id, title = "CONN009", "Output-to-output conflict"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for ep in ctx.model.endpoints:
            outs = []
            for e in ctx.in_edges.get(ep.id, ()):
                c = _conn_of(ctx, e)
                if (e.kind == EdgeKind.PORT_BINDING and c is not None
                        and c.direction == PortDirection.OUTPUT and _extent(e)):
                    outs.append(e)
            if len(outs) < 2:
                continue
            clash = [(a, b) for i, a in enumerate(outs) for b in outs[i + 1:]
                     if _overlap(_extent(a), _extent(b))]  # type: ignore[arg-type]
            if not clash:
                continue
            members = sorted({x.source_id.removeprefix("ep:") for p in clash for x in p})
            out.append(ctx.finding(
                self, Severity.ERROR, "Output-to-output conflict",
                f"{ep.path} is driven by {len(members)} output ports: {', '.join(members)}.",
                endpoint=ep, region_id=clash[0][0].region_id,
                evidence={"outputs": members,
                          "at": [ctx.loc_text(x.region_id) for p in clash for x in p][:6]},
                actions=("give each output its own net", "add a mux/arbiter"),
                key="|".join(members)))
        return out


@register
class UnresolvedInstance(DesignCheck):
    """An instance of a black-boxed definition (no compiled body). Mixed SV / VHDL designs are elaborated across the
    language boundary, so a black box is a definition with no source, or one the other compiler could not elaborate
    (the build says why). Its internals - and anything beyond its ports - are not analysed."""
    check_id, title = "CONN010", "Unresolved instance"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for inst in ctx.model.instances:
            d = ctx.def_by_id[inst.definition_id]
            if d.kind != DefinitionKind.BLACKBOX:
                continue
            vhdl = d.language.value == "vhdl"
            out.append(ctx.finding(
                self, Severity.WARNING, "Unresolved instance",
                (f"{inst.path} instantiates the VHDL entity '{d.name}': GHDL analysed it (its ports are checked) but "
                 "could not elaborate it under this instance, so its internals are not checked (black box; the build "
                 "warning says why)." if vhdl else
                 f"{inst.path} instantiates '{d.name}', which has no compiled body (black box)."),
                instance=inst, region_id=inst.region_id,
                evidence={"definition": d.name, "language": d.language.value},
                actions=(("fix what the 'mixed-vhdl-not-elaborated' build warning names, then Build & Check",) if vhdl
                         else ("provide the RTL for the definition",)),
                key=d.name))
        return out


@register
class UnresolvedPort(DesignCheck):
    """A connection naming a port the definition does not declare (only possible against
    black boxes; the compiler rejects it for compiled definitions)."""
    check_id, title = "CONN011", "Unresolved port"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for c in ctx.model.port_connections:
            if c.port_id is not None:
                continue
            inst = ctx.inst_by_id[c.instance_id]
            out.append(ctx.finding(
                self, Severity.ERROR, "Unresolved port",
                f"{inst.path} connects port '{c.port_name}', which {inst.definition_name} does not declare.",
                instance=inst, region_id=ctx.connection_region(c),
                evidence={"port": c.port_name, "definition": inst.definition_name},
                actions=("fix the port name", "update the definition"), key=c.port_name))
        return out


@register
class ImplicitResize(DesignCheck):
    """Assignments (continuous or procedural) whose source is implicitly truncated or extended
    to the target width. Port connections are CONN005. Not covered: constants and 1-bit
    results of logical/relational/reduction operators."""
    check_id, title = "CONN012", "Implicit truncation/extension"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for x in ctx.model.expressions:
            if x.role != "source" or "/assign:" not in x.owner_id:  # type: ignore[operator]
                continue
            conv = ctx.conversion(x)
            if conv is None:
                continue
            inner, src_w, dst_w = conv
            if (_is_unsized_literal(inner) or src_w is None or dst_w is None or src_w == dst_w
                    or (src_w == 1 and inner.kind in ("BINARY_OPERATOR", "UNARY_OPERATOR"))):
                continue
            tgt = ctx.expr.get(x.owner_id + "/expr/tgt")  # type: ignore[operator]
            tep = ctx.ep_by_id.get(tgt.endpoint_id or "") if tgt else None
            owner_inst = ctx.inst_by_id[x.owner_id.split("/")[0]]  # type: ignore[union-attr]
            trunc = src_w > dst_w
            out.append(ctx.finding(
                self, Severity.WARNING, "Implicit truncation/extension",
                f"{'Truncation' if trunc else 'Extension'} in assignment in {owner_inst.path}: "
                f"{src_w} -> {dst_w} bit(s).",
                instance=owner_inst, endpoint=tep, region_id=x.region_id,
                evidence={"source_width": src_w, "destination_width": dst_w,
                          "effect": "truncation" if trunc else "extension",
                          "expression": inner.text},
                actions=("make the widths match", "add an explicit cast if intentional"),
                key=f"{inner.text}:{src_w}>{dst_w}"))
        return out
