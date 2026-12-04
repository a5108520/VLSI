"""set_parameter: change (or add) one parameter override of one instance.

    leaf #(.W(8)) u (...)     set W=16  ->  leaf #(.W(16)) u (...)       replace the value text
    leaf #(.A(1)) u (...)     set W=16  ->  leaf #(.A(1), .W(16)) u (...) append to the override list
    leaf u (...)              set W=16  ->  leaf #(.W(16)) u (...)       create the override list

Only the override text of THAT instance statement changes (a replicated / generated instance whose
statement is shared is refused as ambiguous). A parameter change can reshape the design below
the instance (widths, generate loops): validation recompiles and reports the resulting hierarchy
and connectivity delta; anything outside the instance's subtree that changes (a width mismatch
that appears in the parent, a new finding) fails the validation.
"""

from __future__ import annotations

import re

from .context import PlanContext, Reject
from .models import SetParameter
from .textutil import indent_of, item_append_edits, only_ws_before, unit_indent

_SAFE_EXPR = re.compile(r"^[A-Za-z0-9_$'\s+\-*/%()<>=!&|^~?:,{}\"]+$")


def _check_value(ctx: PlanContext, name: str, value: int | str) -> str:
    if isinstance(value, bool):
        raise Reject(f"{name}: a boolean is not a parameter value (use 0/1)")
    text = str(value).strip()
    ctx.check("value-nonempty", f"the value of {name} is not empty", bool(text), "empty value")
    ctx.check("value-constant", f"'{text}' looks like a constant expression", bool(_SAFE_EXPR.match(text))
              and "//" not in text and "/*" not in text and text.count("(") == text.count(")"),
              "the value must be a constant expression (digits, names, operators, parentheses): "
              "no comments, semicolons or unbalanced parentheses")
    return text


def plan_set_parameter(ctx: PlanContext, op: SetParameter) -> None:
    inst = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", inst is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert inst is not None
    ctx.check("instance-not-top", f"{op.instance} is instantiated by another module", inst.parent_id is not None,
              "the top module has no instantiation to carry an override: use the project parameters")
    d = ctx.definition(ctx.def_by_id[inst.definition_id].name)
    params = {p.name: p for p in ctx.model.parameters if p.definition_id == d.id}
    p = params.get(op.name)
    ctx.check("parameter-exists", f"'{op.name}' is a parameter of module '{d.name}'", p is not None,
              f"module '{d.name}' has no parameter '{op.name}'.{ctx.suggest(op.name, sorted(params))}")
    assert p is not None
    ctx.check("parameter-overridable", f"'{op.name}' can be overridden", not p.is_local and p.is_port,
              f"'{op.name}' is a localparam (or a body parameter): it cannot be overridden from outside")
    text = _check_value(ctx, op.name, op.value)

    # an IP manifest registered in the project adds constraints (range / allowed values)
    constraint = _manifest_constraint(ctx, d.name, op.name)
    if constraint is not None:
        lo, hi, allowed, key = constraint
        if re.fullmatch(r"-?\d+", text):
            v = int(text)
            ctx.check("manifest-range", f"{op.name}={v} is inside [{lo}, {hi}] of {key}",
                      (lo is None or v >= lo) and (hi is None or v <= hi),
                      f"{key} allows {op.name} in [{lo}, {hi}]")
        if allowed is not None:
            ctx.check("manifest-allowed", f"{op.name}={text} is one of {allowed} of {key}",
                      text in [str(a) for a in allowed] or text.strip('"') in [str(a) for a in allowed],
                      f"{key} allows only {allowed}")

    ctx.editable(inst.id, f"instance '{op.instance}'")
    sx = ctx.instance_syntax(inst)
    ctx.check("one-instance-per-statement", f"{op.instance} has its own instantiation statement",
              sx.instances_in_statement == 1, "the statement declares several instances sharing one override list")
    ctx.check("override-style", f"{op.instance} uses named parameter overrides",
              not any(i.kind == "ordered" for i in sx.param_items),
              "ordered (positional) parameter overrides are not supported")
    reason = f"set {op.name}={text} on {op.instance}"
    named = next((i for i in sx.param_items if i.name == op.name), None)
    old_text = None
    if named is not None:
        ctx.editable(named.item_region_id, f"the '.{op.name}(...)' override")
        rel, _, oe = ctx.span(named.open_region_id, "the override")
        _, cs, _ = ctx.span(named.close_region_id, "the override")
        data = ctx.read(rel)
        old_text = data[oe:cs].decode("utf-8", "replace").strip()
        ctx.check("value-changes", f"{op.name} on {op.instance} changes", re.sub(r"\s+", "", old_text) != re.sub(r"\s+", "", text),
                  f"{op.name} is already {old_text} on {op.instance}: nothing to change")
        ctx.add_edit(rel, oe, cs, text, reason)
    elif sx.param_items:
        ctx.editable(sx.param_block_region_id, f"the parameter list of {op.instance}")
        last = sx.param_items[-1]
        rel, s, e = ctx.span(last.item_region_id, "the last override")
        _, _, block_end = ctx.span(sx.param_block_region_id, "the parameter list")
        data = ctx.read(rel)
        close = data.rfind(b")", e, block_end)
        ind = indent_of(data, s) if only_ws_before(data, s) else unit_indent(data)
        for a, b, t in item_append_edits(data, e, close, f".{op.name}({text})", ind):
            ctx.add_edit(rel, a, b, t, reason)
    elif sx.param_block_region_id is not None:  # `#()`
        ctx.editable(sx.param_block_region_id, f"the parameter list of {op.instance}")
        rel, s, e = ctx.span(sx.param_block_region_id, "the parameter list")
        data = ctx.read(rel)
        close = data.rfind(b")", s, e)
        ctx.add_edit(rel, close, close, f".{op.name}({text})", reason)
    else:
        ctx.editable(sx.module_name_region_id, f"the module name of {op.instance}")
        rel, _, e = ctx.span(sx.module_name_region_id, "the module name")
        ctx.add_edit(rel, e, e, f" #(.{op.name}({text}))", reason)

    ctx.affected += [inst.id]
    ctx.expectations.append({"kind": "parameter_set", "instance": op.instance, "name": op.name, "value": text,
                             "module": d.name})
    ctx.notes.append(f"set {op.name}={text} on {op.instance}" + (f" (was {old_text})" if old_text else ""))
    ctx.report_extra.setdefault("parameters_set", []).append(
        {"instance": op.instance, "name": op.name, "value": text, "previous_override": old_text})


def _manifest_constraint(ctx: PlanContext, module: str, name: str):
    project = ctx.project
    for path, _ in getattr(project, "ip_manifests", ()) or ():
        try:
            from socrtl.services.ip_service.manifest import load_manifest
            lm = load_manifest(path, check_files=False)
        except Exception:  # noqa: BLE001 - an unreadable manifest adds no constraint
            continue
        if lm.manifest.module != module:
            continue
        for q in lm.manifest.parameters:
            if q.name == name:
                return q.min, q.max, q.allowed, lm.manifest.key
    return None
