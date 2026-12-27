"""extract_hierarchy: group sibling instances into a new module (a new hierarchy level).

    soc_top: u_gpu, u_dma, u_noc ...   --extract_hierarchy(u_gpu, u_dma -> accel_subsys / u_accel_subsys)-->
    soc_top: u_accel_subsys, u_noc ...     accel_subsys (NEW file): u_gpu, u_dma

The new module's ports come from the connectivity cut (the same derivation the export wrapper uses): nets only the moved
instances use stay inside, everything else becomes a port with the SAME name, so the parent's instantiation is
`accel_subsys u_accel_subsys (.clk(clk), ...)`. Instance statements are removed from the parent and rebuilt in the new module
(parameter overrides kept). Refused, with the reason: generate/array instances, instances of different parents, a parent module
used more than once, several instances in one statement, bindings that are not plain names / selects / constants, interface ports,
and hierarchical references into the moved instances (REQUIRES_REVIEW). Nets that move inside are removed from the parent's declarations when nothing else there uses them; the new file is
registered next to the parent's file in its .f (or in project.yaml).
The validation proves structure (every instance now exists under the new level, nothing else moved) and per-port connectivity
counts; it does NOT prove functional equivalence.
"""

from __future__ import annotations

from pathlib import Path

from socrtl.services.export_service.boundary import build_wrapper, extract_boundary
from socrtl.services.export_service.models import BoundaryAction

from .context import PlanContext, Reject
from .models import ExtractHierarchy
from .manifest_ops import register_source
from .textutil import line_end, line_start, only_ws_before, removal_span_for_list_item, rest_of_line_is_trivia, unit_indent


def plan_extract_hierarchy(ctx: PlanContext, op: ExtractHierarchy) -> None:
    ctx.check("has-instances", "at least one instance is named", bool(op.instances), "nothing to group")
    roots = []
    for p in op.instances:
        i = ctx.inst_by_path.get(p)
        ctx.check("instance-exists", f"instance '{p}' exists", i is not None, f"unknown instance '{p}'.{ctx.suggest(p, sorted(ctx.inst_by_path))}")
        assert i is not None
        ctx.check("instance-not-top", f"{p} is not the top", i.parent_id is not None, "the top cannot be moved")
        ctx.check("instance-plain", f"{p} is not in a generate/array scope", "[" not in p, "instances inside generate blocks or arrays cannot be moved")
        roots.append(i)
    parents = {r.parent_id for r in roots}
    ctx.check("same-parent", "all instances are children of the same module", len(parents) == 1,
              "they have different parents: group siblings only")
    parent = ctx.inst_by_id[roots[0].parent_id]  # type: ignore[index]
    pdef = ctx.definition(ctx.def_by_id[parent.definition_id].name)
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' of {parent.path} has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the change would apply to all of them")
    ctx.editable(pdef.id, f"module '{pdef.name}'")

    # ---- names
    taken = {c.name for c in ctx.model.instances if c.parent_id == parent.id} | {e.name for e in ctx.model.endpoints if e.instance_id == parent.id}
    ctx.valid_new_name(op.instance_name, taken, "instance")
    ctx.check("module-name-syntax", f"'{op.module}' is a legal module name", op.module.isidentifier(), "not a plain identifier")
    ctx.check("module-name-free", f"module '{op.module}' does not exist yet", op.module not in ctx.def_by_name, "a module with that name exists")
    rel_new = op.file or f"rtl/{op.module}.sv"
    ctx.check("file-free", f"{rel_new} does not exist yet", not ctx.exists(rel_new), "refusing to overwrite a file")

    # ---- statements and references
    prefixes = [r.path for r in roots]

    def under(path: str) -> bool:
        if path.startswith("const["):
            path = path.rsplit("@", 1)[-1]
        return any(path == q or path.startswith(q + ".") for q in prefixes)

    defs_in = {i.definition_id for i in ctx.model.instances if under(i.path)}
    refs = [f"{r.endpoint_path} is referenced hierarchically from module {ctx.def_by_id[r.definition_id].name}"
            for r in ctx.model.references if r.hierarchical and under(r.endpoint_path) and r.definition_id not in defs_in]
    ctx.check("no-hierarchical-references", "no hierarchical reference points into the moved instances", not refs,
              "REQUIRES_REVIEW: " + "; ".join(refs[:4]))
    syns = []
    for r in roots:
        sx = ctx.instance_syntax(r)
        ctx.check("one-instance-per-statement", f"{r.path} has its own instantiation statement", sx.instances_in_statement == 1,
                  "the statement declares several instances: splitting it is not supported")
        ctx.editable(r.id, f"instance '{r.path}'")
        syns.append(sx)

    # ---- the new module from the connectivity cut
    boundary = extract_boundary(ctx.model, roots, {n: {"expose": "1"} for n in op.expose})
    have = {b.net for b in boundary.items}
    missing = [n for n in op.expose if n not in have]
    ctx.check("expose-known", "every net to promote is a net of the group", not missing,
              f"not a net of {parent.path} that the group uses: {', '.join(missing)}")
    gen, problems = build_wrapper(ctx.model, boundary, op.module, rel_new)
    ctx.check("boundary", "the boundary is plain names, selects and constants", gen is not None, "; ".join(problems[:4]))
    assert gen is not None
    ports = [b for b in boundary.items if b.direction != "INTERNAL" and b.action == BoundaryAction.EXPOSE_AS_PORT]
    pins = ",\n".join(f"        .{b.port_name or b.net}({boundary.parent_binds.get(b.net, b.net)})" for b in ports)

    # ---- register the new file: next to the parent's file in its .f, or in project.yaml
    preg = ctx.regions.get(pdef.region_id) if pdef.region_id else None
    parent_file = ctx.files[preg.file_id].rel_path if preg else ""
    registered = register_source(ctx, rel_new, parent_file, f"add {rel_new}")
    lines = gen.content.split("\n")
    lines[0:2] = [f"// Created by SoC Builder (extract_hierarchy): groups {', '.join(r.path for r in roots)} of {parent.path}.",
                  "// Ports come from the connectivity cut; nothing was tied or invented. Compile does not prove functional equivalence."]
    ctx.add_create(rel_new, "\n".join(lines), f"new module {op.module} holding {', '.join(r.name for r in roots)}")

    # ---- the parent: remove the statements, instantiate the new module
    for r, sx in zip(roots, syns, strict=True):
        ctx.editable(sx.statement_region_id, f"the instantiation of {r.path}")
        rel, s, e = ctx.span(sx.statement_region_id, "the instantiation statement")
        data = ctx.read(rel)
        if only_ws_before(data, s) and rest_of_line_is_trivia(data, e):
            x, y = line_start(data, s), line_end(data, e)
            y = y + (2 if data[y:y + 2] == b"\r\n" else 1 if data[y:y + 1] == b"\n" else 0)
        else:
            x, y = s, e + (1 if data[e:e + 1] == b" " else 0)
        ctx.add_edit(rel, x, y, "", f"moved into {op.module}")
    pds = ctx.dsyntax[pdef.id]
    ctx.editable(pds.endmodule_region_id, f"the end of module '{pdef.name}'")
    rel, s, _ = ctx.span(pds.endmodule_region_id, "the parent's endmodule")
    data = ctx.read(rel)
    unit = unit_indent(data).decode()
    head = f"{op.module} {op.instance_name}"
    body = f"{unit}{head} (\n{pins.replace('        ', unit * 2)}\n{unit});\n" if pins else f"{unit}{head} ();\n"
    at = line_start(data, s) if only_ws_before(data, s) else s
    ctx.add_edit(rel, at, at, body, f"instantiate {op.module} as {op.instance_name}")

    unused = [b.net for b in boundary.items if b.direction == "INTERNAL"]
    removed, kept = _remove_moved_nets(ctx, pdef, unused, [s.statement_region_id for s in syns])
    ctx.expectations.append({"kind": "hierarchy_extracted", "parent": parent.path, "instance": op.instance_name, "module": op.module,
                             "moved": [r.path for r in roots], "ports": [b.port_name or b.net for b in ports], "file": rel_new})
    ctx.affected += [parent.id, *[r.id for r in roots]]
    ctx.notes.append(f"group {', '.join(r.name for r in roots)} of {parent.path} into new module {op.module} ({rel_new}) as {op.instance_name}")
    ctx.report_extra.setdefault("hierarchy_extracted", []).append({
        "parent": parent.path, "module": op.module, "instance": op.instance_name, "file": rel_new,
        "moved": [r.path for r in roots], "new_paths": [f"{parent.path}.{op.instance_name}.{r.name}" for r in roots],
        "ports": [{"name": b.port_name or b.net, "direction": b.direction, "width": b.width, "kind": b.kind} for b in ports],
        "internal_nets_removed_from_parent": removed, "internal_nets_left_in_parent": kept, "registered_in": registered,
        "warnings": boundary.warnings,
        "interface_summary": {k: sum(1 for b in ports if b.kind == k) for k in sorted({b.kind for b in ports})}})


def _remove_moved_nets(ctx: PlanContext, pdef, nets: list[str], moved_statements: list[str | None]) -> tuple[list[str], list[str]]:
    """Delete the parent's declarations of nets that now live inside the new module. A net is removed only if every textual
    reference to it in the parent is inside one of the moved instantiation statements; declarations that also declare a net
    that stays keep their type and the remaining names, verbatim."""
    ds = ctx.dsyntax.get(pdef.id)
    if ds is None or not nets:
        return [], list(nets)
    spans = []
    for sid in moved_statements:
        r = ctx.regions.get(sid) if sid else None
        if r is not None:
            spans.append((r.file_id, r.start_byte, r.end_byte))

    def inside(rid: str | None) -> bool:
        r = ctx.regions.get(rid) if rid else None
        return r is not None and any(r.file_id == f and a <= r.start_byte and r.end_byte <= b for f, a, b in spans)

    ok = []
    for n in nets:
        refs = [x for x in ctx.model.references if x.target_definition_id == pdef.id and x.target_name == n]
        if all(inside(x.region_id) for x in refs):
            ok.append(n)
    removed: list[str] = []
    for decl in ds.declarations:
        names = [y.name for y in decl.declarators]
        gone = [n for n in names if n in ok]
        if not gone or decl.statement_region_id is None:
            continue
        rel, s, e = ctx.span(decl.statement_region_id, "a declaration")
        data = ctx.read(rel)
        if len(gone) == len(names):
            for a, b in removal_span_for_list_item(data, [(s, e)], 0):
                ctx.add_edit(rel, a, b, "", f"remove {', '.join(gone)} (moved inside)")
            removed += gone
        else:
            # some names go, some stay: the declaration keeps its type text and the remaining declarators, verbatim
            ds_ = [ctx.span(y.region_id, "a declarator") for y in decl.declarators]
            if any(r != rel for r, _, _ in ds_):
                continue
            keep = [data[a:b].decode("utf-8") for (_, a, b), n in zip(ds_, names, strict=True) if n not in gone]
            text = data[s:ds_[0][1]].decode("utf-8") + ", ".join(keep) + data[ds_[-1][2]:e].decode("utf-8")
            ctx.add_edit(rel, s, e, text, f"remove {', '.join(gone)} (moved inside)")
            removed += gone
    return removed, [n for n in nets if n not in removed]
