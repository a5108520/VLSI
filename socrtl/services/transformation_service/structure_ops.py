"""clone_instance and create_module: build new structure in the CURRENT design (planned, validated by a recompile, applied like any edit).

clone_instance  a copy of an instance (same module, parameters copied unless told otherwise) placed in a module of the design.
                Connections are never guessed: only the ones given in ``connections`` (port -> net / select / constant of the
                parent) and, with ``inherit_inputs``, the original's INPUT bindings (same parent only). Everything else stays open.
create_module   a new module file (ports and an optional body) listed in project.yaml; instantiate it afterwards (add_ip needs a
                catalog, clone_instance / extract_hierarchy build structure around existing modules).
"""

from __future__ import annotations

import re

from socrtl.model.schema import PortDirection

from .context import PlanContext
from .models import AddSources, CloneInstance, CreateFile, CreateModule
from .operations import _CONST, _taken_names
from .textutil import line_start, only_ws_before, unit_indent
from .workspace_ops import norm_rel, plan_add_sources, plan_create_file

_NET = re.compile(r"^[A-Za-z_][\w$]*\s*(\[[^\]]*\])?$")


def plan_clone_instance(ctx: PlanContext, op: CloneInstance) -> None:
    X = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", X is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert X is not None
    ctx.check("instance-not-top", f"{X.path} is not the top", X.parent_id is not None, "the top cannot be cloned")
    ctx.check("instance-plain", f"{X.path} is not in a generate/array scope", "[" not in X.path, "generate / array instances cannot be cloned")
    xdef = ctx.def_by_id[X.definition_id]
    ctx.check("clone-language", f"module '{xdef.name}' is not VHDL", not ctx.is_vhdl(xdef), "cloning VHDL instances is NOT IMPLEMENTED")
    own_parent = ctx.inst_by_id[X.parent_id].path  # type: ignore[index]
    ppath = op.parent or own_parent
    pinst = ctx.inst_by_path.get(ppath)
    ctx.check("parent-exists", f"parent instance '{ppath}' exists", pinst is not None,
              f"unknown instance '{ppath}'.{ctx.suggest(ppath, sorted(ctx.inst_by_path))}")
    assert pinst is not None
    ctx.check("parent-plain", f"{ppath} is not inside a generate/array scope", "[" not in ppath, "instances cannot be added inside generate scopes")
    ctx.check("parent-not-inside", f"{ppath} is not inside {X.path}", not (ppath == X.path or ppath.startswith(X.path + ".")),
              "a module cannot contain a copy of itself")
    pdef = ctx.definition(ctx.def_by_id[pinst.definition_id].name)
    ctx.check("parent-not-same-module", f"the parent module is not '{xdef.name}'", pdef.id != xdef.id, "a module cannot instantiate itself")
    ctx.check("parent-language", f"module '{pdef.name}' is not VHDL", not ctx.is_vhdl(pdef), "adding to a VHDL module is NOT IMPLEMENTED here")
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' of {ppath} has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the new instance would appear in all of them")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    pds = ctx.def_syntax(pdef)
    ctx.valid_new_name(op.instance_name, _taken_names(ctx, pdef), "instance")
    ctx.pending_names.setdefault(pdef.id, set()).add(op.instance_name)

    pnames = [p.name for p in ctx.model.parameters if p.definition_id == xdef.id and not p.is_local]
    unknown = [k for k in op.parameters if k not in pnames]
    ctx.check("clone-parameter-known", f"the parameters named are parameters of {xdef.name}", not unknown,
              f"unknown parameter(s) {unknown} of {xdef.name}; known: {pnames}")
    vals = {k: v for k, v in X.parameter_values.items() if k in pnames} if op.inherit_parameters else {}
    vals.update({k: str(v) for k, v in op.parameters.items()})
    plist = [f".{k}({vals[k]})" for k in pnames if k in vals]

    ports = sorted((p for p in ctx.model.ports if p.definition_id == xdef.id), key=lambda p: p.index)
    known = {p.name for p in ports}
    bad = [c for c in op.connections if c not in known]
    ctx.check("clone-port-known", f"the ports named are ports of {xdef.name}", not bad, f"unknown port(s) {bad} of {xdef.name}")
    for c, v in op.connections.items():
        v = v.strip()
        ctx.check("clone-connection-form", f"'{c}' <- '{v}' is a net, a select or a constant",
                  not v or bool(_NET.match(v)) or bool(_CONST.match(v)), f"'{v}' is not a net name, a select or a constant")
    inherited: dict[str, str] = {}
    if op.inherit_inputs:
        ctx.check("inherit-same-parent", "inherited inputs need the original's own parent", ppath == own_parent,
                  f"the copy goes to {ppath}, the original sits in {own_parent}: its nets are not visible there; give the connections")
        for p in ports:
            if p.direction == PortDirection.INPUT:
                c = ctx.conn.get(f"{X.id}/conn:{p.name}")
                e = ctx.expr.get(c.expression_id) if c is not None and c.expression_id else None
                if e is not None and (e.text or "").strip():
                    inherited[p.name] = e.text.strip()
    items = [(p.name, op.connections.get(p.name, inherited.get(p.name, "")).strip()) for p in ports]

    ctx.editable(pds.endmodule_region_id, f"the end of module '{pdef.name}'")
    rel, s, _ = ctx.span(pds.endmodule_region_id, "the parent's endmodule")
    data = ctx.read(rel)
    unit = unit_indent(data).decode()
    head = f"{xdef.name}" + (f" #({', '.join(plist)})" if plist else "") + f" {op.instance_name}"
    if only_ws_before(data, s):
        at = line_start(data, s)
        prev_blank = at == 0 or data[:at].rstrip(b" \t").endswith((b"\n\n", b"\r\n\r\n")) or data[:at].strip() == b""
        body = ",\n".join(f"{unit}{unit}.{nm}({t})" for nm, t in items)
        text_i = f"{'' if prev_blank else chr(10)}{unit}{head} (\n{body}\n{unit});\n"
    else:
        at = s
        text_i = f"{head} (" + ", ".join(f".{nm}({t})" for nm, t in items) + "); "
    ctx.add_edit(rel, at, at, text_i, f"clone {X.path} as {op.instance_name}")
    inst_path = f"{ppath}.{op.instance_name}"
    ctx.expectations.append({"kind": "instance_added", "instance": inst_path, "module": xdef.name, "parent": ppath})
    ctx.affected += [pinst.id, pdef.id]
    open_ = [nm for nm, t in items if not t]
    ctx.notes.append(f"clone {X.path} ({xdef.name}) as {inst_path}; open: {len(open_)} of {len(items)} port(s)")
    ctx.report_extra.setdefault("instances_cloned", []).append({
        "of": X.path, "instance": inst_path, "module": xdef.name, "parameters": {k: vals[k] for k in pnames if k in vals},
        "connections": {nm: t for nm, t in items if t}, "open_ports": open_})


def plan_create_module(ctx: PlanContext, op: CreateModule) -> None:
    ctx.check("module-free", f"module '{op.module}' does not exist yet", op.module not in ctx.def_by_name,
              f"module '{op.module}' already exists in the design")
    names = [p.name for p in op.ports]
    ctx.check("module-ports-unique", "the port names are unique", len(set(names)) == len(names), "two ports have the same name")
    rel = norm_rel(op.file or f"rtl/{op.module}.sv")
    ctx.check("module-file-sv", f"{rel} is a SystemVerilog / Verilog file", rel.lower().endswith((".sv", ".v")), "create_module writes SystemVerilog")
    decl = [f"    {p.direction:<6} logic" + (f" [{p.width - 1}:0]" if p.width > 1 else "") + f" {p.name}" for p in op.ports]
    lines = [f"// Created by SoC Builder (create_module)", f"module {op.module}" + (" (" if decl else " ();")]
    lines += [d + ("," if i < len(decl) - 1 else "") for i, d in enumerate(decl)]
    if decl:
        lines.append(");")
    if op.body.strip():
        lines += ["    " + ln if ln.strip() else ln for ln in op.body.strip("\n").split("\n")]
    lines.append("endmodule")
    plan_create_file(ctx, CreateFile(file=rel, text="\n".join(lines) + "\n"))
    if op.add_to_project:
        plan_add_sources(ctx, AddSources(files=[rel], language="systemverilog"))
    if op.parent or op.instance_name:
        ctx.check("module-instance-both", "parent and instance_name are given together", bool(op.parent and op.instance_name),
                  "to also instantiate the new module give BOTH parent (an instance path) and instance_name")
        ppath = op.parent or ""
        pinst = ctx.inst_by_path.get(ppath)
        ctx.check("parent-exists", f"parent instance '{ppath}' exists", pinst is not None,
                  f"unknown instance '{ppath}'.{ctx.suggest(ppath, sorted(ctx.inst_by_path))}")
        assert pinst is not None
        ctx.check("parent-plain", f"{ppath} is not inside a generate/array scope", "[" not in ppath, "instances cannot be added inside generate scopes")
        pdef = ctx.definition(ctx.def_by_id[pinst.definition_id].name)
        ctx.check("parent-language", f"module '{pdef.name}' is not VHDL", not ctx.is_vhdl(pdef), "adding to a VHDL module is NOT IMPLEMENTED here")
        n = len(ctx.instances_of(pdef))
        ctx.check("parent-single-instance", f"module '{pdef.name}' of {ppath} has one instance", n == 1,
                  f"module '{pdef.name}' is instantiated {n} times: the new instance would appear in all of them")
        ctx.editable(pdef.id, f"module '{pdef.name}'")
        pds = ctx.def_syntax(pdef)
        ctx.valid_new_name(op.instance_name or "", _taken_names(ctx, pdef), "instance")
        ctx.pending_names.setdefault(pdef.id, set()).add(op.instance_name or "")
        ctx.editable(pds.endmodule_region_id, f"the end of module '{pdef.name}'")
        rel2, s, _ = ctx.span(pds.endmodule_region_id, "the parent's endmodule")
        data = ctx.read(rel2)
        unit = unit_indent(data).decode()
        head = f"{op.module} {op.instance_name}"
        if only_ws_before(data, s):
            at = line_start(data, s)
            body = ",\n".join(f"{unit}{unit}.{p.name}()" for p in op.ports)
            text_i = f"\n{unit}{head} (\n{body}\n{unit});\n" if op.ports else f"\n{unit}{head} ();\n"
        else:
            at = s
            text_i = f"{head} (" + ", ".join(f".{p.name}()" for p in op.ports) + "); "
        ctx.add_edit(rel2, at, at, text_i, f"instantiate the new module {op.module} as {op.instance_name}")
        ctx.expectations.append({"kind": "instance_added", "instance": f"{ppath}.{op.instance_name}", "module": op.module, "parent": ppath})
        ctx.affected += [pinst.id, pdef.id]
        ctx.notes.append(f"instance {ppath}.{op.instance_name} of the new module (all ports open)")
    ctx.notes.append(f"new module {op.module} in {rel} ({len(op.ports)} port(s))" + ("" if op.add_to_project else "; not listed in project.yaml"))
