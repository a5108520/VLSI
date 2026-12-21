"""bulk_connect: many destination ports, one source, ONE atomic plan.

* Destinations in different places of the hierarchy: each is planned like ``connect`` (SAME_SCOPE: the source must be
  visible in the destination's parent) or ``connect`` with PROMOTE_THROUGH_PORTS, where a route segment that an earlier
  destination of the same plan already built (same source, same bits, same name) is reused, not duplicated.
* Destinations that are the elaborated copies of ONE shared statement (generate-for / instance array): the template text is
  edited ONCE, and only when the destinations cover EVERY instance that shares it. A partial selection is refused with the
  list of what is missing: the selection is never broadened silently. The source must be a plain signal (or constant) of
  the template's own scope (same text for every copy), or - with PROMOTE_THROUGH_PORTS - any signal elsewhere: it is routed
  through new ports down to the copies' common parent and the statement binds that port. ``per_copy`` maps copy k to
  source[k] / source[k*W +: W] (same scope only).

Never supported (rejected): more than one OUTPUT destination with one shared source (multiple drivers; per_copy gives each
copy its own bits), a shared template that would make several outputs drive one net.
"""

from __future__ import annotations

from socrtl.model.schema import EndpointKind, PortDirection

from .context import PlanContext
from .models import BulkConnect, BulkDisconnect, BulkSetParameter, Connect, Disconnect, Reconnect, SetParameter
from .operations import _dest, _loc, _resolve_source, bind_one, plan_connect, plan_disconnect, unbind_one
from .promote import plan_promote
from .setparam import plan_set_parameter


def _targets(ctx: PlanContext, select: str | None, given: list[str], kind: str) -> list[str]:
    """The objects of a bulk operation: the Pattern Search query ``select`` resolved on THIS design (so a recipe replayed on
    a new delivery finds the new matches), else the explicit list. Never widened: a shared generate statement still needs
    every copy, which a pattern matching all of them gives."""
    if not select:
        return given
    from socrtl.services.search_service import SearchError, run_search

    try:
        hits = run_search(ctx.model, select, limit=1_000_000)["hits"]
    except SearchError as exc:
        ctx.check("select-valid", f"the selection '{select}' is a valid search", False, str(exc))
        return []
    paths = [h["path"] for h in hits if h["kind"] == kind]
    other = len(hits) - len(paths)
    ctx.check("select-kind", f"the selection '{select}' matches {kind}s", not other,
              f"{other} of {len(hits)} match(es) are not {kind}s: add kind:{kind} to the query")
    ctx.check("select-matches", f"the selection '{select}' matches something now", bool(paths),
              "nothing matches on this design: check the pattern (Pattern Search shows what it finds)")
    ctx.notes.append(f"selection '{select}': {len(paths)} {kind}(s) matched now")
    return paths


def plan_bulk_connect(ctx: PlanContext, op: BulkConnect) -> None:
    dests_in = list(dict.fromkeys(_targets(ctx, op.select, op.destinations, "port")))
    ctx.check("bulk-nonempty", "at least one destination port is given", bool(dests_in), "no destinations")
    # an output port of the TOP as destination, a child's output pin as source: the top has no parent to bind it from, so the
    # child's pin is bound to the top's port instead (what drawing the wire does); the chosen bits apply to the top's port
    src_ep = ctx.lookup_endpoint(op.source.strip())
    for p in list(dests_in):
        ep = ctx.lookup_endpoint(p)
        top = ctx.inst_by_id.get(ep.instance_id) if ep is not None else None
        if (ep is None or top is None or top.parent_id is not None or ep.kind != EndpointKind.PORT
                or ep.direction != PortDirection.OUTPUT or src_ep is None or src_ep.kind != EndpointKind.PORT
                or src_ep.direction != PortDirection.OUTPUT):
            continue
        child = ctx.inst_by_id.get(src_ep.instance_id)
        if child is None or child.parent_id != top.id:
            continue
        plan_connect(ctx, Connect(source=ep.name, destination=src_ep.path, bits=op.bits, strategy="SAME_SCOPE",
                                  allow_width_mismatch=op.allow_width_mismatch), "reconnect" if op.mode == "reconnect" else "connect")
        ctx.notes.append(f"{src_ep.path} drives the top's output port {ep.name}"
                         + (f"[{op.bits}]" if op.bits else ""))
        dests_in.remove(p)
    resolved = [_dest(ctx, p) for p in dests_in]
    selected = set(dests_in)
    outs = [d.path for d, _, _ in resolved if d.direction == PortDirection.OUTPUT]
    ctx.check("bulk-single-driver", "at most one destination is an output (no multiple drivers)",
              len(outs) <= 1 or op.per_copy != "none",
              f"{len(outs)} outputs would drive the same source net: {outs[:3]} (use per_copy to give each its own bits)")
    if op.per_copy != "none":
        ctx.check("per-copy-genvar", "per-copy mapping names the loop variable (genvar)", bool(op.genvar),
                  "give genvar: the name of the generate loop variable, as written in the RTL (e.g. i)")
        ctx.check("per-copy-plain-source", "per-copy mapping uses a whole signal as the source", not op.bits,
                  "do not give bits: the bits of each copy come from the mapping")
        ctx.check("per-copy-same-scope", "per-copy mapping uses a signal of the template's scope", op.strategy == "SAME_SCOPE",
                  "routing through new ports is not combined with per-copy mapping")

    groups: dict[tuple[str, str], list] = {}
    for d, inst, parent in resolved:
        sx = ctx.instance_syntax(inst, vhdl=True)
        groups.setdefault((sx.close_paren_region_id or f"inst:{inst.id}", d.name), []).append((d, inst, parent))

    report: list[dict] = []
    for (key, port), items in groups.items():
        _, first, _ = items[0]
        sx = ctx.instance_syntax(first, vhdl=True)
        members = sorted((i for i in ctx.model.instances
                          if (s := ctx.isyntax.get(i.id)) is not None and sx.close_paren_region_id is not None
                          and s.close_paren_region_id == sx.close_paren_region_id), key=lambda i: i.path) or [first]
        where = _loc(ctx, sx.statement_region_id)
        if len(members) == 1 and op.per_copy != "none":
            ctx.check("per-copy-template", f"{items[0][0].path} is a copy of a shared generate statement", False,
                      "per-copy mapping applies to the copies of ONE generate statement; this port has its own statement")
        if len(members) == 1:
            d, inst, parent = items[0]
            if op.strategy == "PROMOTE_THROUGH_PORTS":
                plan_promote(ctx, Connect(source=op.source, destination=d.path, bits=op.bits,
                                          allow_width_mismatch=op.allow_width_mismatch, shared_tie=op.shared_tie,
                                          replace_existing=op.mode == "reconnect",
                                          strategy="PROMOTE_THROUGH_PORTS", promoted_name=op.promoted_name))
            elif op.mode == "reconnect":
                plan_connect(ctx, Reconnect(source=op.source, destination=d.path, bits=op.bits,
                                            allow_width_mismatch=op.allow_width_mismatch), "reconnect")
            else:
                plan_connect(ctx, Connect(source=op.source, destination=d.path, bits=op.bits,
                                          allow_width_mismatch=op.allow_width_mismatch), "connect")
            report.append({"kind": "single", "destinations": [d.path], "statement": where, "shared_by": 1})
            continue

        # ---- a shared template: all copies or nothing
        required = [f"{m.path}.{port}" for m in members]
        missing = [p for p in required if p not in selected]
        ctx.check("template-fully-selected",
                  f"all {len(members)} instances sharing the statement at {where} are selected for '.{port}'",
                  not missing,
                  f"{len(members) - len(missing)} of {len(members)} selected; the statement at {where} drives all of them, "
                  f"so a partial change is not possible. Missing: {', '.join(missing[:4])}"
                  f"{' ...' if len(missing) > 4 else ''}. Select all of them (nothing is added automatically).")
        if op.strategy == "PROMOTE_THROUGH_PORTS" and op.per_copy == "none":
            parent0 = ctx.inst_by_id[members[0].parent_id]  # type: ignore[index]
            s0 = _resolve_source(ctx, op.source, op.bits, parent0, same_scope=False)
            if s0.endpoint is not None and s0.endpoint.instance_id != parent0.id:
                ctx.check("template-input", f"'.{port}' is an input of the copies", items[0][0].direction == PortDirection.INPUT,
                          "routing through ports into a shared statement only feeds INPUT ports")
                plan_promote(ctx, Connect(source=op.source, destination=f"{members[0].path}.{port}", bits=op.bits,
                                          allow_width_mismatch=op.allow_width_mismatch, shared_tie=op.shared_tie,
                                          replace_existing=op.mode == "reconnect",
                                          strategy="PROMOTE_THROUGH_PORTS", promoted_name=op.promoted_name), copies=members)
                ctx.notes.append(f"shared template at {where}: ONE edit binds '.{port}' of {len(members)} instances")
                report.append({"kind": "template", "destinations": required, "statement": where, "shared_by": len(members),
                               "per_copy": None, "routed": True})
                continue
        ctx.check("template-single-driver", "a shared template does not make several outputs drive one net",
                  items[0][0].direction != PortDirection.OUTPUT or op.per_copy != "none",
                  f"'.{port}' is an output of every copy: all {len(members)} would drive the same net (use per_copy)")
        rep = members[0]
        ctx.shared_ok |= {m.id for m in members}
        for m in members:
            dm = ctx.endpoint(f"{m.path}.{port}", "destination port")
            parent_m = ctx.inst_by_id[m.parent_id]  # type: ignore[index]
            src_m = _resolve_source(ctx, op.source, op.bits, parent_m)
            if op.per_copy != "none":
                src_m = _per_copy_source(ctx, op, src_m, m, parent_m, dm)
            bind_one(ctx, dm, m, src_m, op.mode, op.allow_width_mismatch, edit=(m.id == rep.id))
        ctx.shared_ok -= {m.id for m in members}
        ctx.notes.append(f"shared template at {where}: ONE edit binds '.{port}' of {len(members)} instances")
        report.append({"kind": "template", "destinations": required, "statement": where, "shared_by": len(members),
                       "per_copy": op.per_copy if op.per_copy != "none" else None})

    ctx.report_extra.setdefault("bulk_connect", []).extend(report)


def _copy_index(m, parent) -> int | None:
    """The loop index of a generate copy: the single [k] between its parent's path and its own name."""
    import re as _re

    rest = m.path[len(parent.path) + 1:]
    ks = _re.findall(r"\[(\d+)\]", rest)
    return int(ks[0]) if len(ks) == 1 else None


def _per_copy_source(ctx: PlanContext, op: BulkConnect, src, m, parent, dest):
    """Copy k of the template gets source[k] / source[k*W +: W]; the template text uses the genvar, the expectation of each
    copy carries ITS bits, so the validation proves that copy k really reads (or drives) those bits."""
    from .operations import _Src

    ep = src.endpoint
    ctx.check("per-copy-source-signal", f"'{op.source}' is a signal (not a constant)", ep is not None, "per-copy mapping needs a signal")
    assert ep is not None
    k = _copy_index(m, parent)
    ctx.check("per-copy-index", f"{m.path} has one generate index", k is not None,
              f"{m.path}: nested / missing generate indices are not supported for per-copy mapping")
    assert k is not None
    w = 1 if op.per_copy == "bit" else (op.slice_width or dest.width or 0)
    ctx.check("per-copy-width", f"each copy takes {w} bit(s)", w >= 1, "the slice width is unknown: give slice_width")
    ctx.check("per-copy-descending", f"'{ep.path}' has a descending range", ep.descending and ep.msb is not None and ep.lsb is not None,
              "per-copy mapping needs a descending vector [msb:lsb]")
    lo = k * w
    ctx.check("per-copy-range", f"copy {k}: bits [{lo + w - 1}:{lo}] lie inside {ep.path} [{ep.msb}:{ep.lsb}]",
              lo >= (ep.lsb or 0) and lo + w - 1 <= (ep.msb or 0), f"{ep.path} is [{ep.msb}:{ep.lsb}]: too narrow for copy {k}")
    g = op.genvar
    text = f"{ep.name}[{g}]" if op.per_copy == "bit" else f"{ep.name}[{g}*{w} +: {w}]"
    return _Src(text=text, width=w, endpoint=ep, constant=False, bits=(lo - (ep.lsb or 0), w))


def _template_members(ctx: PlanContext, inst) -> list:
    """Every elaborated instance that shares the instantiation text of ``inst`` (itself only when it is not replicated)."""
    sx = ctx.instance_syntax(inst, vhdl=True)
    if sx.close_paren_region_id is None:
        return [inst]
    return sorted((i for i in ctx.model.instances
                   if (x := ctx.isyntax.get(i.id)) is not None and x.close_paren_region_id == sx.close_paren_region_id),
                  key=lambda i: i.path) or [inst]


def plan_bulk_disconnect(ctx: PlanContext, op: BulkDisconnect) -> None:
    ports = list(dict.fromkeys(_targets(ctx, op.select, op.ports, "port")))
    ctx.check("bulk-nonempty", "at least one port is given", bool(ports), "no ports")
    resolved = [_dest(ctx, p) for p in ports]
    selected = set(ports)
    groups: dict[tuple[str, str], list] = {}
    for d, inst, _ in resolved:
        sx = ctx.instance_syntax(inst, vhdl=True)
        groups.setdefault((sx.close_paren_region_id or f"inst:{inst.id}", d.name), []).append((d, inst))
    report: list[dict] = []
    for (key, port), items in groups.items():
        first = items[0][1]
        members = _template_members(ctx, first)
        where = _loc(ctx, ctx.instance_syntax(first, vhdl=True).statement_region_id)
        if len(members) == 1:
            plan_disconnect(ctx, Disconnect(port=items[0][0].path))
            report.append({"kind": "single", "destinations": [items[0][0].path], "statement": where, "shared_by": 1})
            continue
        required = [f"{m.path}.{port}" for m in members]
        missing = [p for p in required if p not in selected]
        ctx.check("template-fully-selected",
                  f"all {len(members)} instances sharing the statement at {where} are selected for '.{port}'", not missing,
                  f"{len(members) - len(missing)} of {len(members)} selected; the statement at {where} drives all of them. "
                  f"Missing: {', '.join(missing[:4])}{' ...' if len(missing) > 4 else ''}. Select all of them (nothing is added automatically).")
        rep = members[0]
        ctx.shared_ok |= {m.id for m in members}
        for m in members:
            unbind_one(ctx, ctx.endpoint(f"{m.path}.{port}", "port"), m, edit=(m.id == rep.id))
        ctx.shared_ok -= {m.id for m in members}
        ctx.notes.append(f"shared template at {where}: ONE edit disconnects '.{port}' of {len(members)} instances")
        report.append({"kind": "template", "destinations": required, "statement": where, "shared_by": len(members)})
    ctx.report_extra.setdefault("bulk_disconnect", []).extend(report)


def plan_bulk_set_parameter(ctx: PlanContext, op: BulkSetParameter) -> None:
    names = list(dict.fromkeys(_targets(ctx, op.select, op.instances, "instance")))
    ctx.check("bulk-nonempty", "at least one instance is given", bool(names), "no instances")
    insts = []
    for n in names:
        i = ctx.inst_by_path.get(n)
        ctx.check("instance-exists", f"instance '{n}' exists", i is not None,
                  f"unknown instance '{n}'.{ctx.suggest(n, sorted(ctx.inst_by_path))}")
        insts.append(i)
    selected = set(names)
    seen: set[str] = set()
    report: list[dict] = []
    for inst in insts:
        if inst.id in seen:
            continue
        members = _template_members(ctx, inst)
        where = _loc(ctx, ctx.instance_syntax(inst, vhdl=True).statement_region_id)
        seen |= {m.id for m in members}
        if len(members) == 1:
            plan_set_parameter(ctx, SetParameter(instance=inst.path, name=op.name, value=op.value))
            report.append({"kind": "single", "destinations": [inst.path], "statement": where, "shared_by": 1})
            continue
        missing = [m.path for m in members if m.path not in selected]
        ctx.check("template-fully-selected",
                  f"all {len(members)} instances sharing the statement at {where} are selected", not missing,
                  f"{len(members) - len(missing)} of {len(members)} selected; the statement at {where} carries one override "
                  f"list for all of them. Missing: {', '.join(missing[:4])}{' ...' if len(missing) > 4 else ''}. "
                  "Select all of them (nothing is added automatically).")
        rep = members[0]
        ctx.shared_ok |= {m.id for m in members}
        plan_set_parameter(ctx, SetParameter(instance=rep.path, name=op.name, value=op.value))
        ctx.shared_ok -= {m.id for m in members}
        base = next(e for e in reversed(ctx.expectations) if e["kind"] == "parameter_set")
        for m in members[1:]:
            ctx.expectations.append({**base, "instance": m.path})
            ctx.affected.append(m.id)
        ctx.notes.append(f"shared template at {where}: ONE edit sets {op.name} on {len(members)} instances")
        report.append({"kind": "template", "destinations": [m.path for m in members], "statement": where,
                       "shared_by": len(members)})
    ctx.report_extra.setdefault("bulk_set_parameter", []).extend(report)
