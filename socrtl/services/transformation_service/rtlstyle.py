"""convert_named: rewrite an instance's port connections into explicit named form, without changing what they connect.

    leaf u (a, b[3:0], );        ->  leaf u (.clk(a), .d(b[3:0]), .q());          positional -> names from the port order
    leaf u (.clk, .d(x));        ->  leaf u (.clk(clk), .d(x));                     .name -> .name(name)
    leaf u (.clk(c), .*);        ->  leaf u (.clk(c), .d(d), .q(q));                .* -> what it actually connects

The expressions are the compiler's (the connection text of each port, the port order of the definition); only the item
text changes. Copies of a shared generate / array statement are converted together (the text is the same for all of them).
The validation is STRICT: connectivity must be identical afterwards, and every item must be named.
"""

from __future__ import annotations

from .context import PlanContext
from .models import ConvertNamed
from .textutil import removal_span_for_list_item


def plan_convert_named(ctx: PlanContext, op: ConvertNamed) -> None:
    inst = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", inst is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert inst is not None
    ctx.check("instance-not-top", f"{inst.path} is instantiated by another module", inst.parent_id is not None, "the top has no instantiation")
    sx = ctx.instance_syntax(inst)
    ctx.check("needs-conversion", f"{inst.path} has positional, .name or .* connections",
              any(i.kind != "named" for i in sx.items), "every connection is already named: nothing to convert")
    ports = sorted((p for p in ctx.model.ports if p.definition_id == inst.definition_id), key=lambda p: p.index)
    names = [p.name for p in ports]
    ctx.check("ports-known", f"the ports of {inst.definition_name} are known", bool(names), "the definition has no known ports (a black box?)")
    # the copies of one generate / array statement share this text: they are converted together
    members = [i for i in ctx.model.instances
               if (x := ctx.isyntax.get(i.id)) is not None and x.close_paren_region_id is not None and x.close_paren_region_id == sx.close_paren_region_id]
    ctx.shared_ok |= {m.id for m in members} | {inst.id}
    ctx.editable(inst.id, f"instance '{inst.path}'")
    conn_text = {c.port_name: (ctx.expr[c.expression_id].text if c.expression_id and c.expression_id in ctx.expr else None)
                 for c in ctx.model.port_connections if c.instance_id == inst.id}
    explicit = {i.name for i in sx.items if i.kind in ("named", "implicit_named") and i.name}
    ordered = [i for i in sx.items if i.kind == "ordered"]
    ctx.check("positional-count", "no more positional connections than ports", len(ordered) <= len(names),
              f"{len(ordered)} positional connections for {len(names)} ports")
    pos = 0
    for it in sx.items:
        ctx.editable(it.item_region_id, f"a connection of {inst.path}")
        rel, s, e = ctx.span(it.item_region_id, "a connection")
        text = ctx.read(rel)[s:e].decode("utf-8")
        if it.kind == "ordered":
            new = f".{names[pos]}({text.strip()})"
            pos += 1
        elif it.kind == "implicit_named":
            new = f".{it.name}({it.name})"
        elif it.kind == "wildcard":
            rest = [n for n in names if n not in explicit and n not in names[:len(ordered)] and conn_text.get(n)]
            if not rest:  # `.*` connects nothing more: drop it together with its comma
                spans = [ctx.span(x.item_region_id, "a connection") for x in sx.items]
                data = ctx.read(rel)
                for a, b in removal_span_for_list_item(data, [(x, y) for _, x, y in spans], sx.items.index(it)):
                    ctx.add_edit(rel, a, b, "", f"drop the empty `.*` of {inst.path}")
                continue
            new = ", ".join(f".{n}({conn_text[n]})" for n in rest)
        else:
            continue
        ctx.add_edit(rel, s, e, new, f"name the connections of {inst.path}")
    ctx.affected += [m.id for m in members] or [inst.id]
    ctx.expectations.append({"kind": "connections_named", "instances": sorted(m.path for m in members) or [inst.path]})
    ctx.notes.append(f"convert the connections of {inst.path}"
                     + (f" (and the {len(members) - 1} other copies of its statement)" if len(members) > 1 else "") + " to named form")
