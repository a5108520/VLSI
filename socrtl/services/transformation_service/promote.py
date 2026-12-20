"""Cross-hierarchy connection: ``connect`` with strategy PROMOTE_THROUGH_PORTS.

A signal that lives in one module is routed to an input port of an instance elsewhere in the
hierarchy. Hierarchy rules forbid reaching across scopes, so the route goes *through ports*:

    S  = the instance that owns the source signal
    P  = the parent of the destination instance D
    L  = the lowest common ancestor of S and P

    up   (S ... child of L):  every module gets a new OUTPUT port ``name``; S drives it with
                              ``assign name = <source>;``; each instance binds ``.name(...)`` in
                              its parent; L declares the wire ``name`` that receives it
    down (child of L ... P):  every module gets a new INPUT port ``name``; each instance binds
                              ``.name(...)`` in its parent from the wire / the parent's port
    D.<port> is bound to ``name`` (or to the source itself when S is L)

The whole route is ONE atomic plan built from the same primitives as the single-scope
operations; if any module on the route cannot be edited safely nothing is generated.

Not supported (rejected, never guessed): output/inout destinations, constants (use SAME_SCOPE),
generate/array instances on the route (the DESTINATION may be the copies of one generate statement: ``copies``; the route
ends at their common parent and the shared statement is edited once), ordered port connections, interface ports.
A module on the route that has OTHER instances: its new port appears on all of them. That is allowed only with
``shared_tie`` (a constant the off-route instances of an input get; new outputs on them stay open); the ties are planned
and validated like any connection.
"""

from __future__ import annotations

from typing import Any

from socrtl.model.schema import Endpoint, Instance, PortDirection

from .context import PlanContext
from .models import AddPort, AddSignal, Connect, Reconnect
from .operations import (
    _append_item,
    _dest,
    _explicit_item,
    _resolve_source,
    plan_add_port,
    plan_add_signal,
    plan_connect,
)
from .textutil import line_start, only_ws_before, unit_indent


def _chain(ctx: PlanContext, inst: Instance) -> list[Instance]:
    out: list[Instance] = []
    cur: Instance | None = inst
    while cur is not None:
        out.append(cur)
        cur = ctx.inst_by_id.get(cur.parent_id) if cur.parent_id else None
    return out[::-1]


def _base(path: str) -> str:
    return path.rsplit(".", 1)[-1]


def _add_assign(ctx: PlanContext, d, lhs: str, rhs: str, reason: str) -> None:
    ds = ctx.def_syntax(d)
    ctx.editable(ds.endmodule_region_id, f"the end of module '{d.name}'")
    rel, s, _ = ctx.span(ds.endmodule_region_id, "the module's endmodule")
    data = ctx.read(rel)
    if only_ws_before(data, s):
        at = line_start(data, s)
        text = f"{unit_indent(data).decode()}assign {lhs} = {rhs};\n"
    else:  # `... endmodule` on one line
        at = s
        text = f"assign {lhs} = {rhs}; "
    ctx.add_edit(rel, at, at, text, reason)


def _bind(ctx: PlanContext, inst: Instance, port: str, text: str, reason: str) -> None:
    """Bind ``.port(text)`` on ``inst``: replace an explicit empty/implicit item, else append."""
    sx = ctx.instance_syntax(inst)
    ctx.editable(inst.id, f"instance '{inst.path}'")
    ctx.check("instance-style", f"{inst.path} uses named port connections",
              not any(i.kind == "ordered" for i in sx.items),
              "ordered (positional) connections are not supported; convert to named connections first (convert_named)")
    item = _explicit_item(sx, port)
    if item is not None and item.kind == "named":
        ctx.editable(item.item_region_id, f"the '.{port}(...)' connection")
        rel, _, oe = ctx.span(item.open_region_id, "the connection")
        _, cs, _ = ctx.span(item.close_region_id, "the connection")
        ctx.add_edit(rel, oe, cs, text, reason)
    elif item is not None:
        ctx.editable(item.item_region_id, f"the '.{port}' connection")
        rel, s, e = ctx.span(item.item_region_id, "the connection")
        ctx.add_edit(rel, s, e, f".{port}({text})", reason)
    else:
        _append_item(ctx, inst, sx, f".{port}({text})", reason)


def plan_promote(ctx: PlanContext, op: Connect, copies: list[Instance] | None = None) -> None:
    """``copies``: D is one copy of a shared generate/array statement and these are ALL its copies (bulk_connect)."""
    dest, D, P = _dest(ctx, op.destination)
    copies = copies or [D]
    copy_ids = {c.id for c in copies}
    src = _resolve_source(ctx, op.source, op.bits, P, same_scope=False)
    if src.endpoint is None or src.endpoint.instance_id == P.id:
        # nothing to promote: a constant, or a signal already visible at the destination
        if op.replace_existing:
            plan_connect(ctx, Reconnect(source=op.source, destination=op.destination, bits=op.bits,
                                        allow_width_mismatch=op.allow_width_mismatch), "reconnect")
        else:
            plan_connect(ctx, op.model_copy(update={"strategy": "SAME_SCOPE"}), "connect")
        return
    ep: Endpoint = src.endpoint
    port = dest.name
    cd, cs = _chain(ctx, D), _chain(ctx, ctx.inst_by_id[ep.instance_id])
    k = next((n for n, (a, b) in enumerate(zip(cd, cs)) if a.id != b.id), min(len(cd), len(cs)))
    edited = cd[k - 1:k] + cd[k:-1] + cs[k:]  # the common parent, the levels down to D's parent, the source side
    vh = sorted({ctx.def_by_id[i.definition_id].name for i in edited if ctx.is_vhdl(ctx.def_by_id[i.definition_id])})
    ctx.check("promote-language", "the route goes through SystemVerilog modules only", not vh,
              f"it crosses VHDL ({', '.join(vh)}): PROMOTE_THROUGH_PORTS is SystemVerilog only - add the ports "
              "(add_port) and connect each level (connect)")

    ctx.check("promote-direction", f"'{dest.path}' is an input port", dest.direction == PortDirection.INPUT,
              f"{dest.path} is {dest.direction.value if dest.direction else '?'}: PROMOTE_THROUGH_PORTS "
              "only routes a signal TO an input port (output/inout destinations are not supported)")
    driven_by: dict[str, list[Any]] = {}
    for e_ in ctx.model.resolved_edges:
        driven_by.setdefault(e_.target_id, []).append(e_)

    def _already_from_source(c) -> bool:
        """The port of ``c`` is already driven by the requested source (same endpoint, same bits): a replay finds it done."""
        cep = ctx.ep_by_path.get(f"{c.path}.{port}")
        if cep is None:
            return False
        return any(e_.source_id == ep.id and (src.bits is None or e_.source_lsb == src.bits[0]) for e_ in driven_by.get(cep.id, ()))

    for c in copies:
        conn = ctx.conn.get(f"{c.id}/conn:{port}")
        busy = bool(conn and conn.expression_id)
        same = busy and not op.replace_existing and _already_from_source(c)
        ctx.check("port-unconnected", f"port '{port}' of {c.path} is not connected (or replace_existing is set)",
                  op.replace_existing or not busy,
                  "already connected to the requested source: nothing to change" if same else
                  "already connected: set replace_existing (bulk_connect mode=reconnect) to re-bind it across the hierarchy")
        ctx.check("copies-one-parent", f"{c.path} has the same parent as {D.path}", c.parent_id == D.parent_id,
                  "the copies of a shared statement must sit in one parent instance")
    ctx.check("promote-width", f"source width {src.width} equals port width {dest.width}",
              op.allow_width_mismatch or src.width is None or dest.width is None or src.width == dest.width,
              f"{src.text} is {src.width} bit(s) but {D.path}.{port} is {dest.width}: select the right bits")
    ctx.check("promote-width-known", "the source has a known width", src.width is not None,
              "the width of the source is unknown")

    S = ctx.inst_by_id[ep.instance_id]
    cs, cp = _chain(ctx, S), _chain(ctx, P)
    k = 0
    while k < min(len(cs), len(cp)) and cs[k].id == cp[k].id:
        k += 1
    ctx.check("common-ancestor", f"{S.path} and {P.path} share a root", k >= 1,
              "the source and the destination are in different design trees")
    L = cs[k - 1]
    up, down = cs[k:], cp[k:]  # up: child-of-L ... S ; down: child-of-L ... P

    for i in [*up, *down, L, P, *([D] if len(copies) == 1 else [])]:
        ctx.check("route-plain-instances", f"{i.path} is not a generate/array instance",
                  "[" not in i.path, "instances inside generate blocks or arrays cannot be routed through")
    defs = {}
    for i in [*up, *down, L, P]:
        defs[i.definition_id] = i
    from .operations import _CONST

    route_ids = {i.id for i in [*up, *down, L, P, D]} | copy_ids
    off_route: list[tuple[Instance, str, Instance]] = []  # (off-route instance, "in"/"out", the route instance of that module)
    for did, i in defs.items():
        d = ctx.definition(ctx.def_by_id[did].name)
        others = [x for x in ctx.instances_of(d) if x.id not in route_ids]
        if others and i.id in {x.id for x in [*up, *down]}:
            ctx.check("route-shared-module", f"module '{d.name}' (on the route at {i.path}) has {len(others)} other instance(s)",
                      op.shared_tie is not None and bool(_CONST.match(op.shared_tie.strip())),
                      f"module '{d.name}' is also instantiated at {', '.join(x.path for x in others[:3])}: the new port appears there "
                      "too. Give shared_tie (a constant such as 1'b0) for those instances, or choose another route")
            for x in others:
                ctx.check("route-shared-plain", f"{x.path} is not a generate/array instance", "[" not in x.path,
                          "an off-route generate/array instance cannot be bound")
                off_route.append((x, "out" if i.id in {u.id for u in up} else "in", i))
        elif others:
            n = len(ctx.instances_of(d))
            ctx.check("route-single-instance", f"module '{d.name}' (on the route at {i.path}) has one instance",
                      n == 1, f"module '{d.name}' is instantiated {n} times: editing it would change the other instances as well")
        ctx.editable(d.id, f"module '{d.name}'")
    # statements inside a shared route module are edited for ALL its instances: that is the intent once shared_tie is given
    for x, _, _ in off_route:
        ctx.shared_ok |= {y.id for y in ctx.model.instances if y.path == x.path or y.path.startswith(x.path + ".")}
    ctx.shared_ok |= route_ids

    width = int(src.width)  # type: ignore[arg-type]
    name = op.promoted_name or (f"{_base(S.path)}_{ep.name}" if up else ep.name)
    n0 = len(ctx.notes)
    bindings: list[dict] = []
    ports_added: list[dict] = []
    crossed: list[str] = []

    def dname(i: Instance) -> str:
        return ctx.def_by_id[i.definition_id].name

    # a route segment that an EARLIER destination of this plan (bulk_connect) already built is reused, not duplicated
    rkey = f"{ep.id}|{src.text}"
    upkey = (rkey, S.id, "up", name)
    if up and upkey not in ctx.routes:
        ctx.routes.add(upkey)
        wire_def = dname(L)
        for X in reversed(up):  # S first
            plan_add_port(ctx, AddPort(module=dname(X), name=name, direction="output", width=width))
            ports_added.append({"module": dname(X), "name": name, "direction": "output", "width": width})
            crossed.append(f"{X.path} (out)")
        plan_add_signal(ctx, AddSignal(module=wire_def, name=name, width=width))
        _add_assign(ctx, ctx.def_by_id[S.definition_id], name, src.text,
                    f"drive output port '{name}' of {dname(S)} from {src.text}")
        for X in reversed(up):
            _bind(ctx, X, name, name, f"promote '{ep.path}': bind {X.path}.{name}")
            bindings.append({"instance": X.path, "port": name, "expression": name, "direction": "output"})
            ctx.expectations.append({
                "kind": "connected", "instance": X.path, "port": name, "destination": f"{X.path}.{name}",
                "source": None, "constant": None, "text": name, "source_bits": None, "width": width,
                "direction": "output"})

    # ---- down: child of L ... P
    new_down = [X for X in down if (rkey, X.id, "down", name) not in ctx.routes]
    ctx.routes.update((rkey, X.id, "down", name) for X in new_down)
    for X in new_down:
        plan_add_port(ctx, AddPort(module=dname(X), name=name, direction="input", width=width))
        ports_added.append({"module": dname(X), "name": name, "direction": "input", "width": width})
        crossed.append(f"{X.path} (in)")
    for X in new_down:
        Y = ctx.inst_by_id[X.parent_id]  # type: ignore[index]
        if Y.id == L.id:
            text = name if up else src.text
            source_path = f"{L.path}.{name}" if up else ep.path
            bits = None if up or not src.bits else list(src.bits)
        else:
            text, source_path, bits = name, f"{Y.path}.{name}", None
        _bind(ctx, X, name, text, f"promote '{ep.path}': bind {X.path}.{name}")
        bindings.append({"instance": X.path, "port": name, "expression": text, "direction": "input"})
        ctx.expectations.append({
            "kind": "connected", "instance": X.path, "port": name, "destination": f"{X.path}.{name}",
            "source": source_path, "constant": None, "text": text, "source_bits": bits, "width": width,
            "direction": "input"})

    # ---- the other instances of shared route modules: inputs get the engineer's constant, outputs stay open
    for x, kind, xr in off_route:
        if kind == "in":
            _bind(ctx, x, name, op.shared_tie.strip(), f"promote '{ep.path}': tie {x.path}.{name} (shared module, off the route)")  # type: ignore[union-attr]
            ctx.expectations.append({
                "kind": "connected", "instance": x.path, "port": name, "destination": f"{x.path}.{name}", "source": None,
                "constant": op.shared_tie.strip(), "text": op.shared_tie.strip(), "source_bits": None, "width": width,  # type: ignore[union-attr]
                "direction": "input"})
            bindings.append({"instance": x.path, "port": name, "expression": op.shared_tie.strip(), "direction": "input"})  # type: ignore[union-attr]

    # ---- what the shared statements mirror in the off-route instances: below x, the same bindings to x's tied port
    for x, kind, xr in off_route:
        if kind != "in":
            continue
        chain = [y for y in [*down, *copies] if y.path.startswith(xr.path + ".")]
        for y in chain:
            twin = x.path + y.path[len(xr.path):]
            tp = twin.rsplit(".", 1)[0]
            port_name = port if y.id in copy_ids else name
            tp = x.path + (P.path[len(xr.path):] if y.id in copy_ids else y.path.rsplit(".", 1)[0][len(xr.path):])
            ctx.expectations.append({
                "kind": "connected", "instance": twin, "port": port_name, "destination": f"{twin}.{port_name}",
                "source": f"{tp}.{name}", "constant": None, "text": name, "source_bits": None,
                "width": dest.width if y.id in copy_ids else width, "direction": "input"})

    # ---- the destination port itself
    if P.id == L.id:
        text = name if up else src.text
        source_path = f"{L.path}.{name}" if up else ep.path
        bits = None if up or not src.bits else list(src.bits)
    else:
        text, source_path, bits = name, f"{P.path}.{name}", None
    _bind(ctx, D, port, text, f"promote '{ep.path}': connect {D.path}.{port}"
          + (f" (ONE shared statement: all {len(copies)} copies)" if len(copies) > 1 else ""))
    for c in copies:
        bindings.append({"instance": c.path, "port": port, "expression": text, "direction": "input"})
        ctx.expectations.append({
            "kind": "connected", "instance": c.path, "port": port, "destination": f"{c.path}.{port}",
            "source": source_path, "constant": None, "text": text, "source_bits": bits,
            "width": dest.width, "direction": "input"})
        ctx.expectations.append({"kind": "reachable", "source": ep.path, "destination": f"{c.path}.{port}"})

    ctx.affected += [dest.id, ep.id, D.id, *copy_ids, *[i.id for i in [*up, *down]]]
    crossed_n = len(up) + len(down)
    ctx.notes[n0:] = [f"connect {dest.path} <= {ep.path}{'' if not src.bits else ' (' + src.text + ')'} "
                      f"through {crossed_n} module boundar{'y' if crossed_n == 1 else 'ies'} "
                      + (f"(new ports '{name}' in {', '.join(sorted({p['module'] for p in ports_added}))})"
                         if ports_added else f"(reusing the route '{name}' built for an earlier destination of this plan)")]
    ctx.promotions.append({
        "source": ep.path, "destination": dest.path, "name": name, "width": width,
        "scope_source": S.path, "scope_common": L.path, "scope_destination": P.path,
        "boundaries_crossed": crossed, "ports_added": ports_added, "bindings_added": bindings,
        "signal_added": ({"module": dname(L), "name": name, "width": width} if up else None),
        "assign_added": ({"module": dname(S), "text": f"assign {name} = {src.text};"} if up else None)})
