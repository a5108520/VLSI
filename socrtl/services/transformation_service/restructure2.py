"""flatten_instance and move_instance: the other two hierarchy moves (extract_hierarchy is in restructure.py).

flatten_instance  soc_top.u_sub (module sub: u_a, u_b)  ->  soc_top: u_a, u_b      the level disappears
    The instance statement in the parent is replaced by the children's statements (copied from the module's text) and the
    module's internal nets (renamed <inst>_<net> so they cannot clash). Each child binding maps ports of the module -> the
    expression the parent bound to that port, internal nets -> their renamed `<inst>_<net>`, and parameters (plus any localparams
    whose elaborated value is present in `parameter_values`) -> the values this instance elaborated with. Named (`.p(x)`) and
    implicit named (`.p`) connections are supported on both sides. Expression bindings are supported on both sides (concatenations
    `{a, b}`, `{1'b0, sig}`, replications `{N{a}}`, `{4{1'b0}}`, single/multi-dimensional selects `arr[0][3:0]`, indexed
    part-selects `bus[i +: 8]` / `bus[7 -: 4]`, unary/binary/ternary operators `~en`, `a & b`, and parent input/lvalue expressions).
    When a child slices a port bound to a constant slice (`bus[15:8]` -> `p[3:0]`), the slice is folded directly (`bus[11:8]`);
    when a child slices a port bound to a non-foldable expression/concat/constant (`{a, b}` -> `p[3:0]`), an intermediate net and
    `assign` are materialized in the parent. Refused: processes/assigns in the module, generate/array scopes, unresolved
    localparams, open ports inside expressions, bit-selected parameters, non-foldable inout slices, and unknown/hierarchical names.
    The module itself is left untouched (other instances may still use it).

move_instance     soc_top.u_x  into  soc_top.u_q   ->  soc_top.u_q.u_x               a sibling becomes the new parent
    The statement moves verbatim into u_q's module (bindings keep their names, or use dedicated slice ports for split-driven
    buses): every net of the parent the instance uses becomes a new port of u_q's module with the same name (bound `.net(net)` or
    `.slice_port(bus[hi:lo])` at u_q), or moves inside when only u_x used it. u_q's module must have one instance; generate/array
    instances and hierarchical references into u_x are refused.

move_instance_out soc_top.u_q.u_x  ->  soc_top.u_x                                   one level up (inverse of move)
    The statement moves from u_q's module into the grandparent; every net it names is mapped:
      * an input port of u_q            -> what the grandparent binds to that port (name / select / constant / expression / open)
      * an output port of u_q it drives -> the port is removed (only when nothing else in u_q reads it); the instance now
                                           drives the grandparent's net / slice / concatenation lvalue directly
      * an output port of u_q it reads  -> the grandparent's net / slice / concatenation bound to that port (a new net when open)
      * a net only it uses              -> moves up (renamed <q>_<net> if the name is taken)
      * a net shared with u_q's others  -> u_q gets port <net>_i (it drove it) or <net>_o (it read it) + one assign (targeting
                                           only the driven slice when split-driven), and the grandparent a net <q>_<net>
    Parameters (and resolved localparams) of u_q in the statement are replaced by the values u_q elaborated with. Supports named
    and implicit named (`.sig`) connections, multi-dimensional selects, indexed part-selects, pure constant expressions, constant
    slice folding, and intermediate proxy nets when slicing a port bound to an expression/constant. Refused: generate/array scopes,
    modules with several instances, ordered / .* bindings, inout nets, unresolved localparams, hierarchical references.
      A binding that is a non-constant expression (`{a, b}`, `a & b`, ...) becomes a NEW net of the grandparent driven by `assign`
      (its operands renamed like any other binding) and the port binds to that net; pure constant expressions (`{4{1'b0}}`, `~1'b0`)
      stay verbatim.

Validation proves the new structure and per-port driver / load counts (NOT functional equivalence).
"""

from __future__ import annotations

import re

from socrtl.services.export_service.boundary import (
    _CONST,
    _NAME,
    _NAME_SELS,
    _SV_CAST_KEYWORDS,
    _SV_EXPR_TOK,
    _drop_line_comments,
    _extract_bracket_span,
    _fold_const_slice,
    _is_atomic_sv_expr,
    _is_lvalue_sv_expr,
    _is_pure_const_expr,
    _next_non_trivia,
    _strip_comments,
    extract_boundary,
)

from .context import PlanContext
from .models import AddPort, AddSignal, FlattenInstance, MoveInstance, MoveInstanceOut
from .textutil import line_end, line_start, only_ws_before, rest_of_line_is_trivia, unit_indent


def _statement_cut(ctx: PlanContext, region_id: str | None, what: str) -> tuple[str, int, int]:
    """The byte span that removes a whole statement (and its line when it is alone on it)."""
    rel, s, e = ctx.span(region_id, what)
    data = ctx.read(rel)
    if only_ws_before(data, s) and rest_of_line_is_trivia(data, e):
        x, y = line_start(data, s), line_end(data, e)
        y = y + (2 if data[y:y + 2] == b"\r\n" else 1 if data[y:y + 1] == b"\n" else 0)
        return rel, x, y
    return rel, s, e + (1 if data[e:e + 1] == b" " else 0)


def _hier_refs(ctx: PlanContext, prefix: str) -> list[str]:
    def under(p: str) -> bool:
        return p == prefix or p.startswith(prefix + ".")
    defs_in = {i.definition_id for i in ctx.model.instances if under(i.path)}
    return [f"{r.endpoint_path} is referenced hierarchically from module {ctx.def_by_id[r.definition_id].name}"
            for r in ctx.model.references if r.hierarchical and under(r.endpoint_path) and r.definition_id not in defs_in]


def _is_plain_ident(text: str) -> bool:
    om = _NAME.match(text) if text else None
    return om is not None and not om.group(2)


def _is_outer_expr(text: str) -> bool:
    return bool(text) and not _NAME.match(text) and not _CONST.match(text)


def _iter_conn_items(ctx: PlanContext, sx, data: bytes, stmt_start: int):
    """Yield ``(item, inner_text, edit_start, edit_end, is_implicit)`` for named and implicit_named connections."""
    for it in sx.items:
        if it.kind == "implicit_named" and it.name and it.item_region_id is not None:
            _, ia, ib = ctx.span(it.item_region_id, "an implicit connection")
            yield it, it.name, ia - stmt_start, ib - stmt_start, True
        elif it.open_region_id is not None and it.close_region_id is not None:
            _, a, _ = ctx.span(it.open_region_id, "(")
            _, b, _ = ctx.span(it.close_region_id, ")")
            yield it, data[a + 1:b].decode("utf-8"), a + 1 - stmt_start, b - stmt_start, False


def _sub_params_in_text(text: str, pvals: dict[str, str]) -> str:
    """Substitute only known parameter values inside ``text`` (ignoring literals, comments, scoped/hier names)."""
    if not pvals:
        return text
    out: list[str] = []
    pos = 0
    for mo in _SV_EXPR_TOK.finditer(text):
        out.append(text[pos:mo.start()])
        pos = mo.end()
        if mo.lastgroup == "ident" and mo.group(0) in pvals:
            out.append(f"({pvals[mo.group(0)]})")
        else:
            out.append(mo.group(0))
    out.append(text[pos:])
    return "".join(out)


def _port_decl_range(ep) -> str:
    if ep is not None and ep.width and ep.width > 1:
        if ep.msb is not None and ep.lsb is not None:
            return f"[{ep.msb}:{ep.lsb}] "
        return f"[{ep.width - 1}:0] "
    return ""


# ================================================================================================ flatten
def plan_flatten_instance(ctx: PlanContext, op: FlattenInstance) -> None:
    from socrtl.model.schema import PortDirection

    X = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", X is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert X is not None
    ctx.check("instance-not-top", f"{X.path} is not the top", X.parent_id is not None, "the top cannot be flattened")
    ctx.check("instance-plain", f"{X.path} is not in a generate/array scope", "[" not in X.path, "generate / array instances cannot be flattened")
    P = ctx.inst_by_id[X.parent_id]  # type: ignore[index]
    pdef = ctx.definition(ctx.def_by_id[P.definition_id].name)
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the change would apply to all of them")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    M = ctx.definition(ctx.def_by_id[X.definition_id].name)
    mds = ctx.def_syntax(M)

    # ---- the module must be structural
    procs = [p for p in ctx.model.processes if p.definition_id == M.id]
    ctx.check("module-structural", f"module '{M.name}' only instantiates (no logic of its own)", not procs,
              f"module '{M.name}' has {len(procs)} process(es) / assignment(s): flattening logic is NOT IMPLEMENTED")
    # parameters (and localparams whose elaborated value is already known in parameter_values)
    all_params = [p for p in ctx.model.parameters if p.definition_id == M.id]
    params = [p.name for p in all_params if not p.is_local]
    resolved_locals = {p.name: X.parameter_values[p.name] for p in all_params if p.is_local and p.name in X.parameter_values}
    locals_ = [p.name for p in all_params if p.is_local and p.name not in X.parameter_values]
    locals_set = set(locals_)
    missing_p = [n for n in params if n not in X.parameter_values]
    ctx.check("parameter-values", f"the parameter values of {X.path} are known", not missing_p, f"no resolved value for {missing_p[:4]}")
    pvals = {**{n: X.parameter_values[n] for n in params}, **resolved_locals}
    pre = re.compile(r"(?<![:.\w$`])(" + "|".join(map(re.escape, sorted(pvals, key=len, reverse=True))) + r")(?![\w$])") if pvals else None
    lre = re.compile(r"(?<![:.\w$`])(" + "|".join(map(re.escape, locals_)) + r")(?![\w$])") if locals_ else None

    def sub(t: str) -> str:
        if lre is not None and lre.search(t):
            ctx.check("no-localparams", f"the copied text of {M.name} uses no localparam", False,
                      f"'{t.strip()[:60]}' uses a localparam of {M.name}: flattening it is NOT IMPLEMENTED")
        return pre.sub(lambda m: f"({pvals[m.group(1)]})", t) if pre else t

    ctx.check("module-no-initializers", f"the nets of '{M.name}' have no initializers",
              not any(y.has_initializer for d in mds.declarations for y in d.declarators), "declarations with initializers are not moved")
    kids = sorted((i for i in ctx.model.instances if i.parent_id == X.id), key=lambda i: i.path)
    ctx.check("has-children", f"{X.path} has child instances", bool(kids), "nothing to flatten (a leaf)")
    ctx.check("children-plain", "no generate / array children", all("[" not in k.name for k in kids),
              "generate / array children cannot be flattened")
    refs = _hier_refs(ctx, X.path)
    ctx.check("no-hierarchical-references", f"no hierarchical reference points into {X.path}", not refs, "REQUIRES_REVIEW: " + "; ".join(refs[:4]))

    # ---- what the parent binds to each port of the module
    sx = ctx.instance_syntax(X)
    ctx.check("one-instance-per-statement", f"{X.path} has its own statement", sx.instances_in_statement == 1, "several instances in one statement")
    ctx.check("instance-named", f"{X.path} uses named connections", all(i.kind in ("named", "implicit_named") for i in sx.items),
              "ordered or .* connections: convert them to named connections first (convert_named)")
    mport_dir = {p.name: p.direction for p in ctx.model.ports if p.definition_id == M.id}
    mports = set(mport_dir)
    expr = {x.id: x.text for x in ctx.model.expressions}
    outer: dict[str, str] = {}
    for c in ctx.model.port_connections:
        if c.instance_id == X.id:
            t = _drop_line_comments(((expr.get(c.expression_id) or "") if c.expression_id else "").strip())
            pdir = mport_dir.get(c.port_name)
            if pdir in (PortDirection.OUTPUT, PortDirection.INOUT):
                ctx.check("outer-binding-simple", f"{X.path}.{c.port_name} is bound to an lvalue expression",
                          _is_lvalue_sv_expr(t),
                          f"bound to '{t}': output/inout port must be open, a name/select, or a concatenation")
            elif pdir != PortDirection.INPUT:
                ctx.check("outer-binding-simple", f"{X.path}.{c.port_name} is bound to a name, select or constant",
                          t == "" or bool(_NAME.match(t)) or bool(_CONST.match(t)),
                          f"bound to '{t}': only names, bit/part selects and constants can be substituted")
            outer[c.port_name] = t
    internal = sorted({y.name for d in mds.declarations for y in d.declarators} - mports)
    internal_set = set(internal)
    prefix = f"{X.name}_"
    taken = {i.name for i in ctx.model.instances if i.parent_id == P.id} | {e.name for e in ctx.model.endpoints if e.instance_id == P.id}
    for nname in internal:
        ctx.valid_new_name(prefix + nname, taken, "net")
        taken.add(prefix + nname)

    ep_by_path = {e.path: e for e in ctx.model.endpoints}
    expr_ports: dict[str, str] = {}

    def _try_fold(nm: str, bracket_text: str) -> str | None:
        o = outer.get(nm, "")
        om = _NAME.match(o)
        if om is None or not om.group(2):
            return None
        sub_b = _sub_params_in_text(bracket_text, pvals)
        return _fold_const_slice(o, ep_by_path.get(f"{X.path}.{nm}"), ep_by_path.get(f"{P.path}.{om.group(1)}"), sub_b)

    # ---- Pass 1: validate child syntax & find ports needing a materialized proxy wire (unfoldable slice of non-plain outer)
    kid_info = []
    ports_needing_proxy: list[str] = []
    seen_proxy: set[str] = set()
    for k in kids:
        kx = ctx.instance_syntax(k)
        ctx.check("child-named", f"{k.path} uses named connections", all(i.kind in ("named", "implicit_named") for i in kx.items),
                  "ordered or .* connections in the module: convert them first")
        ctx.check("child-one-per-statement", f"{k.path} has its own statement", kx.instances_in_statement == 1, "several instances in one statement")
        rel, s, e = ctx.span(kx.statement_region_id, "a child statement")
        data = ctx.read(rel)
        kid_info.append((k, kx, rel, s, e, data))
        for _, inner, _, _, _ in _iter_conn_items(ctx, kx, data, s):
            if _is_pure_const_expr(inner):
                continue
            for mo in _SV_EXPR_TOK.finditer(inner):
                if mo.lastgroup != "ident":
                    continue
                nm = mo.group(0)
                if nm not in mports or nm in seen_proxy:
                    continue
                o = outer.get(nm, "")
                if not o or _is_plain_ident(o):
                    continue
                span = _extract_bracket_span(inner, mo.end())
                if span is None:
                    continue
                bs, be = span
                has_more = (_next_non_trivia(inner, be) == "[")
                if not has_more and _try_fold(nm, inner[bs:be]) is not None:
                    continue
                # Needs a proxy net unless this is an inout port (which cannot use directional assign)
                if mport_dir.get(nm) in (PortDirection.INPUT, PortDirection.OUTPUT):
                    seen_proxy.add(nm)
                    ports_needing_proxy.append(nm)

    data_p_rel, _, _ = ctx.span(sx.statement_region_id, "the statement")
    unit = unit_indent(ctx.read(data_p_rel)).decode()
    eff_outer = dict(outer)
    proxy_decls: list[str] = []
    proxy_assigns: list[str] = []
    for nm in ports_needing_proxy:
        base = f"{prefix}{nm}"
        pname = base if base not in taken else f"{base}_w"
        idx = 2
        while pname in taken:
            pname = f"{base}_w{idx}"
            idx += 1
        ctx.valid_new_name(pname, taken, "net")
        taken.add(pname)
        rng = _port_decl_range(ep_by_path.get(f"{X.path}.{nm}"))
        proxy_decls.append(f"{unit}logic {rng}{pname};")
        if mport_dir[nm] == PortDirection.INPUT:
            proxy_assigns.append(f"{unit}assign {pname} = {outer[nm]};")
        else:
            proxy_assigns.append(f"{unit}assign {outer[nm]} = {pname};")
        eff_outer[nm] = pname

    def _sub_expr(text: str, child_path: str, port_name: str, child_dir: PortDirection | None,
                  in_index: bool = False) -> tuple[str, bool]:
        """Substitute module ports, internal nets, and parameters inside an SV expression."""
        out_parts: list[str] = []
        pos = 0
        skip_until = 0
        bdepth = 1 if in_index else 0
        bad: list[str] = []
        used_outer_expr = False
        for mo in _SV_EXPR_TOK.finditer(text):
            if mo.start() < skip_until:
                continue
            gap = text[pos:mo.start()]
            out_parts.append(gap)
            bdepth += gap.count("[") - gap.count("]")
            pos = mo.end()
            kind = mo.lastgroup
            tok = mo.group(0)
            if kind in ("bcomment", "lcomment", "string", "num", "macro", "sysfn", "scoped"):
                out_parts.append(tok)
                continue
            if kind in ("hier", "escaped"):
                bad.append(f"'{tok}' is a hierarchical or unsupported reference")
                out_parts.append(tok)
                continue
            assert kind == "ident"
            nm = tok
            nxt = _next_non_trivia(text, mo.end())
            is_sel = (nxt == "[")
            if nm in mports:
                o = eff_outer.get(nm, "")
                if o == "":
                    bad.append(f"'{nm}' is an open port of {X.name} and cannot be substituted inside an expression")
                    out_parts.append(tok)
                    continue
                if _is_outer_expr(o):
                    used_outer_expr = True
                if is_sel:
                    if _is_plain_ident(o):
                        out_parts.append(o)
                    else:
                        span = _extract_bracket_span(text, mo.end())
                        folded = None
                        if span is not None and _next_non_trivia(text, span[1]) != "[":
                            folded = _try_fold(nm, text[span[0]:span[1]])
                        if folded is not None and span is not None:
                            out_parts.append(folded)
                            pos = span[1]
                            skip_until = span[1]
                        else:
                            bad.append(f"selects bits of port '{nm}', which {X.path} binds to '{o}' (cannot fold or proxy)")
                            out_parts.append(tok)
                elif _is_atomic_sv_expr(o):
                    out_parts.append(o)
                elif bdepth == 0 and child_dir in (PortDirection.OUTPUT, PortDirection.INOUT):
                    bad.append(f"port '{nm}' is bound to non-lvalue expression '{o}'")
                    out_parts.append(tok)
                else:
                    out_parts.append(f"({o})")
            elif nm in internal_set:
                out_parts.append(prefix + nm)
            elif nm in pvals:
                if is_sel:
                    bad.append(f"parameter '{nm}' of {M.name} is bit-selected")
                    out_parts.append(tok)
                else:
                    out_parts.append(f"({pvals[nm]})")
            elif nm in locals_set:
                ctx.check("no-localparams", f"the copied text of {M.name} uses no localparam", False,
                          f"'{nm}' at {child_path}.{port_name} is a localparam of {M.name}: flattening it is NOT IMPLEMENTED")
            elif (nm in _SV_CAST_KEYWORDS and nxt == "'") or (nm == "default" and nxt == ":"):
                out_parts.append(tok)
            else:
                bad.append(f"'{nm}' is not a port, net, or parameter of {M.name} (a function, localparam, or hierarchical name?)")
                out_parts.append(tok)
        out_parts.append(text[pos:])
        ctx.check("child-binding-substitutable", f"{child_path}.{port_name} expression '{text.strip()[:40]}' can be substituted",
                  not bad, "; ".join(bad[:3]))
        return "".join(out_parts), used_outer_expr

    # ---- Pass 2: rebuild the children's statements with the substituted bindings
    stmts: list[str] = []
    new_names: dict[str, str] = {}
    for k, kx, rel, s, e, data in kid_info:
        edits: list[tuple[int, int, str]] = []
        for it, inner, es, ee, is_imp in _iter_conn_items(ctx, kx, data, s):
            stripped_nc = _strip_comments(inner).strip()
            if not stripped_nc or _is_pure_const_expr(stripped_nc):
                continue
            ke = ep_by_path.get(f"{k.path}.{it.name}")
            kdir = ke.direction if ke is not None else None
            m = _NAME_SELS.match(inner)
            is_expr = False
            used_outer_expr = False
            if m is not None:
                nm, sels = m.group(1), m.group(2) or ""
                if nm in mports:
                    o = eff_outer.get(nm, "")
                    if o == "":
                        rep = ""
                    elif sels:
                        if _is_plain_ident(o):
                            sub_sels, sel_oexpr = _sub_expr(sels, k.path, it.name, kdir, in_index=True)
                            used_outer_expr = used_outer_expr or sel_oexpr
                            rep = o + sub_sels
                        else:
                            span = _extract_bracket_span(inner, m.end(1))
                            folded = _try_fold(nm, inner[span[0]:span[1]]) if span is not None and _next_non_trivia(inner, span[1]) != "[" else None
                            ctx.check("port-substitution", f"'{nm}' of {M.name} can be substituted at {k.path}.{it.name}",
                                      folded is not None,
                                      f"{k.path}.{it.name} selects bits of port '{nm}', which {X.path} binds to '{o}' (cannot fold or proxy)")
                            assert folded is not None
                            rep = folded
                    else:
                        used_outer_expr = _is_outer_expr(o)
                        rep = o
                elif nm in internal_set:
                    if sels:
                        sub_sels, sel_oexpr = _sub_expr(sels, k.path, it.name, kdir, in_index=True)
                        used_outer_expr = used_outer_expr or sel_oexpr
                        rep = prefix + nm + sub_sels
                    else:
                        rep = prefix + nm
                elif nm in pvals:
                    ctx.check("port-substitution", f"parameter '{nm}' of {M.name} is not bit-selected at {k.path}.{it.name}",
                              not sels, f"{k.path}.{it.name} selects bits of parameter '{nm}'")
                    rep = f"({pvals[nm]})"
                elif nm in locals_set:
                    rep = ""
                    ctx.check("no-localparams", f"the copied text of {M.name} uses no localparam", False,
                              f"'{nm}' at {k.path}.{it.name} is a localparam of {M.name}: flattening it is NOT IMPLEMENTED")
                else:
                    rep = ""
                    ctx.check("child-binding-known", f"'{nm}' is a port, net, or parameter of {M.name}", False,
                              f"'{nm}' is not a port, net, or parameter of {M.name} (a function, localparam, or hierarchical name?)")
            else:
                is_expr = True
                rep, used_outer_expr = _sub_expr(inner.strip(), k.path, it.name, kdir)
            if (is_expr or used_outer_expr) and kdir in (PortDirection.INPUT, PortDirection.OUTPUT, PortDirection.INOUT):
                expr_ports[f"{k.path}.{it.name}"] = (
                    "input" if kdir == PortDirection.INPUT
                    else "output" if kdir == PortDirection.OUTPUT
                    else "inout"
                )
            edits.append((es, ee, f".{it.name}({rep})" if is_imp else rep))
        orig = data[s:e].decode("utf-8")
        # instance name: keep it when free in the parent
        new = k.name if k.name not in taken else prefix + k.name
        ctx.valid_new_name(new, taken, "instance")
        taken.add(new)
        new_names[k.path] = f"{P.path}.{new}"
        if new != k.name:
            _, na, nb = ctx.span(kx.name_region_id, "the instance name")
            edits.append((na - s, nb - s, new))
        # parameter values are substituted in the module's own text only, never in what was inserted from the parent
        text, pos = "", 0
        for a, b, r_ in sorted(edits):
            text += sub(orig[pos:a]) + r_
            pos = b
        text += sub(orig[pos:])
        stmts.append(unit + text.strip())

    decls: list[str] = []
    for d in mds.declarations:
        rel, s, e = ctx.span(d.statement_region_id, "a declaration")
        data = ctx.read(rel)
        first = ctx.span(d.declarators[0].region_id, "a declarator")[1]
        tprefix = data[s:first].decode("utf-8").strip()
        for y in d.declarators:
            if y.name in internal:
                decls.append(f"{unit}{sub(tprefix)} {prefix}{y.name};")
    body = "\n".join([f"{unit}// flattened from {X.name} ({M.name})", *decls, *proxy_decls, *proxy_assigns, *stmts]) + "\n"
    rel, a, b = _statement_cut(ctx, sx.statement_region_id, "the instance statement")
    ctx.editable(sx.statement_region_id, f"the instantiation of {X.path}")
    data = ctx.read(rel)
    if not (a == line_start(data, a)):
        body = "\n" + body
    ctx.add_edit(rel, a, b, body, f"flatten {X.path}")
    exp_entry: dict[str, object] = {"kind": "hierarchy_flattened", "parent": P.path, "instance": X.path, "module": M.name, "renamed": new_names}
    if expr_ports:
        exp_entry["expression_ports"] = expr_ports
    ctx.expectations.append(exp_entry)
    ctx.affected += [P.id, X.id]
    ctx.notes.append(f"flatten {X.path} ({M.name}): {len(kids)} instance(s) and {len(internal)} net(s) move up into {P.path}")
    ctx.report_extra.setdefault("hierarchy_flattened", []).append({
        "parent": P.path, "instance": X.path, "module": M.name, "moved": new_names,
        "nets": {n: prefix + n for n in internal}, "module_still_used": len(ctx.instances_of(M)) > 1})


# ================================================================================================ move
def plan_move_instance(ctx: PlanContext, op: MoveInstance) -> None:
    from .operations import plan_add_port, plan_add_signal
    from .promote import _bind
    from .restructure import _remove_moved_nets

    X = ctx.inst_by_path.get(op.instance)
    Q = ctx.inst_by_path.get(op.into)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", X is not None, f"unknown instance '{op.instance}'")
    ctx.check("target-exists", f"instance '{op.into}' exists", Q is not None, f"unknown instance '{op.into}'")
    assert X is not None and Q is not None
    ctx.check("siblings", f"{X.path} and {Q.path} are siblings", X.parent_id is not None and X.parent_id == Q.parent_id and X.id != Q.id,
              "move into a sibling instance only (same parent); use flatten_instance to move a level up")
    for i in (X, Q):
        ctx.check("instance-plain", f"{i.path} is not in a generate/array scope", "[" not in i.path, "generate / array instances cannot be moved")
    P = ctx.inst_by_id[X.parent_id]  # type: ignore[index]
    pdef = ctx.definition(ctx.def_by_id[P.definition_id].name)
    ctx.check("parent-single-instance", f"module '{pdef.name}' has one instance", len(ctx.instances_of(pdef)) == 1,
              f"module '{pdef.name}' is instantiated several times")
    qdef = ctx.definition(ctx.def_by_id[Q.definition_id].name)
    nq = len(ctx.instances_of(qdef))
    ctx.check("target-single-instance", f"module '{qdef.name}' (of {Q.path}) has one instance", nq == 1,
              f"module '{qdef.name}' is instantiated {nq} times: every instance would get {X.name}")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    ctx.editable(qdef.id, f"module '{qdef.name}'")
    refs = _hier_refs(ctx, X.path)
    ctx.check("no-hierarchical-references", f"no hierarchical reference points into {X.path}", not refs, "REQUIRES_REVIEW: " + "; ".join(refs[:4]))
    sx = ctx.instance_syntax(X)
    ctx.check("one-instance-per-statement", f"{X.path} has its own statement", sx.instances_in_statement == 1, "several instances in one statement")
    ctx.editable(sx.statement_region_id, f"the instantiation of {X.path}")
    qtaken = {i.name for i in ctx.model.instances if i.parent_id == Q.id} | {e.name for e in ctx.model.endpoints if e.instance_id == Q.id}
    ctx.check("name-free", f"'{X.name}' is free in {qdef.name}", X.name not in qtaken, f"{qdef.name} already has '{X.name}'")

    b = extract_boundary(ctx.model, [X], {})
    ctx.check("boundary", "the instance's connections can be carried through ports", not b.blockers, "; ".join(b.blockers[:4]))
    qconn = {c.port_name: (ctx.expr.get(c.expression_id).text if c.expression_id and ctx.expr.get(c.expression_id) else None)
             for c in ctx.model.port_connections if c.instance_id == Q.id}
    new_ports, inner = [], []
    pend_p = ctx.pending_ports.get(qdef.id, {})
    pend_s = ctx.pending_signals.get(qdef.id, {})
    for item in b.items:
        pbind = b.parent_binds.get(item.net, item.net)
        # an earlier move of THIS plan into the same module already carries the net: reuse it
        if item.net in pend_s:
            continue
        if item.net in pend_p:
            want = "output" if item.direction == "OUTBOUND" else "inout" if item.direction == "BIDIRECTIONAL" else "input"
            ctx.check("shared-port-direction", f"'{item.net}' is carried by one port of {qdef.name}",
                      pend_p[item.net][0] == want or (pend_p[item.net][0] == "output" and want == "input"),
                      f"'{item.net}' enters {qdef.name} as {pend_p[item.net][0]} for an earlier move but {X.name} drives it: "
                      "list the instance that drives it first")
            continue
        if item.direction == "INTERNAL":
            ctx.check("net-free", f"'{item.net}' is free in {qdef.name}", item.net not in qtaken, f"{qdef.name} already has a '{item.net}'")
            plan_add_signal(ctx, AddSignal(module=qdef.name, name=item.net, width=item.width))
            inner.append(item.net)
        elif qconn.get(item.net, None) is not None and qconn[item.net].strip() == pbind:  # type: ignore[union-attr]
            continue  # Q already has a port of that name bound to that net: reuse it
        else:
            ctx.check("port-free", f"'{item.net}' is free in {qdef.name}", item.net not in qtaken, f"{qdef.name} already has a '{item.net}'")
            d = "output" if item.direction == "OUTBOUND" else "inout" if item.direction == "BIDIRECTIONAL" else "input"
            plan_add_port(ctx, AddPort(module=qdef.name, name=item.net, direction=d, width=item.width))  # type: ignore[arg-type]
            _bind(ctx, Q, item.net, pbind, f"move {X.name} into {Q.name}: bind {Q.path}.{item.net}")
            new_ports.append(f"{d} {item.net}")
    # the statement: out of the parent, into Q's module before endmodule (applying any split-slice pin rewrites)
    rel, s, e = ctx.span(sx.statement_region_id, "the instance statement")
    pdata = ctx.read(rel)
    stmt = pdata[s:e].decode("utf-8")
    if b.pin_rewrites:
        edits: list[tuple[int, int, str]] = []
        for it, _, es, ee, is_imp in _iter_conn_items(ctx, sx, pdata, s):
            rw = b.pin_rewrites.get(f"{X.path}.{it.name}")
            if rw is not None:
                edits.append((es, ee, f".{it.name}({rw})" if is_imp else rw))
        if edits:
            out_s, pos = "", 0
            for a, bb, r_ in sorted(edits):
                out_s += stmt[pos:a] + r_
                pos = bb
            stmt = out_s + stmt[pos:]
    crel, ca, cb = _statement_cut(ctx, sx.statement_region_id, "the instance statement")
    ctx.add_edit(crel, ca, cb, "", f"move {X.name} into {Q.name}")
    qds = ctx.dsyntax[qdef.id]
    ctx.editable(qds.endmodule_region_id, f"the end of module '{qdef.name}'")
    qrel, qs, _ = ctx.span(qds.endmodule_region_id, "endmodule")
    qdata = ctx.read(qrel)
    at = line_start(qdata, qs) if only_ws_before(qdata, qs) else qs
    ctx.add_edit(qrel, at, at, f"{unit_indent(qdata).decode()}{stmt.strip()}\n", f"{X.name} moved here from {P.path}")
    removed, _ = _remove_moved_nets(ctx, pdef, inner, [sx.statement_region_id])
    ctx.expectations.append({"kind": "hierarchy_moved", "parent": P.path, "instance": X.path, "into": Q.path})
    ctx.affected += [P.id, Q.id, X.id]
    ctx.notes.append(f"move {X.path} into {Q.path} ({qdef.name}): {len(new_ports)} new port(s), {len(inner)} net(s) move inside")
    ctx.report_extra.setdefault("hierarchy_moved", []).append({
        "instance": X.path, "into": Q.path, "new_path": f"{Q.path}.{X.name}", "ports_added": new_ports, "nets_moved": inner,
        "nets_removed_from_parent": removed})


# ================================================================================================ move out (one level up)
def plan_move_instance_out(ctx: PlanContext, op: MoveInstanceOut) -> None:
    from socrtl.model.schema import PortDirection

    from .operations import plan_add_port, plan_add_signal
    from .promote import _add_assign, _bind
    from .restructure import _remove_moved_nets

    X = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", X is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert X is not None
    Q = ctx.inst_by_id.get(X.parent_id) if X.parent_id else None
    ctx.check("has-parent", f"{X.path} has a parent instance", Q is not None, "the top cannot be moved")
    assert Q is not None
    ctx.check("parent-not-top", f"{Q.path} is not the top", Q.parent_id is not None,
              f"{X.path} is already a child of the top: there is no level above")
    G = ctx.inst_by_id[Q.parent_id]  # type: ignore[index]
    for i in (X, Q):
        ctx.check("instance-plain", f"{i.path} is not in a generate/array scope", "[" not in i.path[len(G.path):],
                  "generate / array instances cannot be moved")
    qdef = ctx.definition(ctx.def_by_id[Q.definition_id].name)
    gdef = ctx.definition(ctx.def_by_id[G.definition_id].name)
    for d in (qdef, gdef):
        n = len(ctx.instances_of(d))
        ctx.check("single-instance", f"module '{d.name}' has one instance", n == 1,
                  f"module '{d.name}' is instantiated {n} times: the change would apply to all of them")
        ctx.editable(d.id, f"module '{d.name}'")
    refs = _hier_refs(ctx, X.path)
    ctx.check("no-hierarchical-references", f"no hierarchical reference points into {X.path}", not refs, "REQUIRES_REVIEW: " + "; ".join(refs[:4]))
    sx = ctx.instance_syntax(X)
    ctx.check("one-instance-per-statement", f"{X.path} has its own statement", sx.instances_in_statement == 1, "several instances in one statement")
    ctx.check("instance-named", f"{X.path} uses named connections", all(i.kind in ("named", "implicit_named") for i in sx.items),
              "ordered or .* connections: convert them to named connections first (convert_named)")
    ctx.editable(sx.statement_region_id, f"the instantiation of {X.path}")
    gtaken = {i.name for i in ctx.model.instances if i.parent_id == G.id} | {e.name for e in ctx.model.endpoints if e.instance_id == G.id}
    ctx.check("name-free", f"'{X.name}' is free in {gdef.name}", X.name not in gtaken, f"{gdef.name} already has '{X.name}'")

    b = extract_boundary(ctx.model, [X], {})
    ctx.check("boundary", "the instance's connections can be mapped", not b.blockers, "; ".join(b.blockers[:4]))
    ep_by_path = {e.path: e for e in ctx.model.endpoints}
    outer = {c.port_name: _drop_line_comments(((ctx.expr.get(c.expression_id).text or "").strip() if c.expression_id and ctx.expr.get(c.expression_id) else ""))
             for c in ctx.model.port_connections if c.instance_id == Q.id}
    qports = {p.name: p for p in ctx.model.ports if p.definition_id == qdef.id}
    qds = ctx.def_syntax(qdef)
    rename: dict[str, str] = {}
    rename_dir: dict[str, str] = {}   # net in Q -> "input" | "output" (for proxy assign direction if sliced)
    rename_width: dict[str, int] = {}
    moved: list[str] = []
    new_ports: list[str] = []
    removed_ports: list[str] = []
    new_nets: list[str] = []
    port_rm: list[int] = []   # header port items of Q that go (removed together: adjacent items share commas)
    bind_rm: list[int] = []   # their bindings at Q

    def g_net(base: str, width: int) -> str:
        name = base if base not in gtaken else f"{Q.name}_{base}"
        idx = 2
        while name in gtaken:
            name = f"{Q.name}_{base}_{idx}"
            idx += 1
        ctx.valid_new_name(name, gtaken, "net")
        gtaken.add(name)
        plan_add_signal(ctx, AddSignal(module=gdef.name, name=name, width=width))
        new_nets.append(name)
        return name

    for item in b.items:
        n = item.net
        users = [u for u in item.external_users if not u.startswith("port ")]
        drives = any((ep_by_path.get(p) is not None and ep_by_path[p].direction == PortDirection.OUTPUT) for p in item.pins)
        ctx.check("not-inout", f"'{n}' is not an inout connection", item.direction != "BIDIRECTIONAL", "inout nets are NOT IMPLEMENTED for move out")
        rename_width[n] = item.width
        if n in qports:
            o = outer.get(n, "")
            pdir = qports[n].direction
            if pdir == PortDirection.INPUT:
                rename[n] = o
                rename_dir[n] = "input"
            elif pdir == PortDirection.OUTPUT and drives:
                ctx.check("port-only-driver", f"nothing else in {qdef.name} reads output port '{n}'", not users,
                          f"{', '.join(users[:3])} also read{'s' if len(users) == 1 else ''} '{n}': move them too, or keep {X.name} inside")
                ctx.check("ansi-ports", f"module '{qdef.name}' has an ANSI port list", qds.ports_style == "ansi", "non-ANSI port lists: NOT IMPLEMENTED here")
                ctx.check("outer-lvalue", f"{Q.path}.{n} is bound to an lvalue (or open)",
                          o == "" or _is_lvalue_sv_expr(o),
                          f"bound to '{o}': {X.name} cannot drive a constant or non-lvalue expression directly")
                rename[n] = o if o else g_net(n, item.width)
                rename_dir[n] = "output"
                names = [p.name for p in qds.port_items]
                ctx.editable(qds.port_items[names.index(n)].item_region_id, f"port '{n}' of {qdef.name}")
                port_rm.append(names.index(n))
                qsx = ctx.instance_syntax(Q)
                bind_rm += [k for k, it in enumerate(qsx.items) if it.name == n and it.kind in ("named", "implicit_named")]
                removed_ports.append(n)
            elif pdir == PortDirection.OUTPUT:  # driven inside Q, X reads it
                if o and _is_lvalue_sv_expr(o):
                    rename[n] = o
                else:
                    ctx.check("outer-open-or-lvalue", f"{Q.path}.{n} is open or an lvalue", o == "", f"bound to '{o}'")
                    net = g_net(n, item.width)
                    _bind(ctx, Q, n, net, f"move {X.name} out: bind {Q.path}.{n} to new net {net}")
                    rename[n] = net
                rename_dir[n] = "input"
            else:
                ctx.check("port-direction", f"port '{n}' is an input or output", False, "inout / interface ports are NOT IMPLEMENTED")
        elif not users:  # only X uses the net: it moves up
            rename[n] = g_net(n, item.width)
            rename_dir[n] = "output" if drives else "input"
            moved.append(n)
        else:  # shared with the rest of Q: a port on Q carries it
            net = g_net(f"{Q.name}_{n}" if f"{Q.name}_{n}" not in gtaken else n, item.width)
            q_target = b.parent_binds.get(n, n)
            if drives:
                pn = f"{n}_i"
                plan_add_port(ctx, AddPort(module=qdef.name, name=pn, direction="input", width=item.width))
                _add_assign(ctx, qdef, q_target, pn, f"{q_target} is now driven from outside {qdef.name} (by {X.name})")
            else:
                pn = f"{n}_o"
                plan_add_port(ctx, AddPort(module=qdef.name, name=pn, direction="output", width=item.width))
                _add_assign(ctx, qdef, pn, q_target, f"{X.name} reads {q_target} from outside {qdef.name}")
            _bind(ctx, Q, pn, net, f"move {X.name} out: bind {Q.path}.{pn}")
            new_ports.append(f"{'input' if drives else 'output'} {pn}")
            rename[n] = net
            rename_dir[n] = "output" if drives else "input"

    if port_rm:
        _remove_items(ctx, [p.item_region_id for p in qds.port_items], port_rm, f"remove port(s) of {qdef.name}: {X.name} drives them from {gdef.name}")
    if bind_rm:
        ctx.editable(Q.id, f"instance '{Q.path}'")
        _remove_items(ctx, [it.item_region_id for it in ctx.instance_syntax(Q).items], bind_rm, f"remove the matching connections at {Q.path}")

    # ---- parameters (and resolved localparams) of Q used in the statement: Q's elaborated values
    all_params = [p for p in ctx.model.parameters if p.definition_id == qdef.id]
    params = [p.name for p in all_params if not p.is_local]
    resolved_locals = {p.name: Q.parameter_values[p.name] for p in all_params if p.is_local and p.name in Q.parameter_values}
    locals_ = [p.name for p in all_params if p.is_local and p.name not in Q.parameter_values]
    locals_set = set(locals_)
    pvals = {**{k: Q.parameter_values[k] for k in params if k in Q.parameter_values}, **resolved_locals}
    pre = re.compile(r"(?<![:.\w$`])(" + "|".join(map(re.escape, sorted(pvals, key=len, reverse=True))) + r")(?![\w$])") if pvals else None
    lre = re.compile(r"(?<![:.\w$`])(" + "|".join(map(re.escape, locals_)) + r")(?![\w$])") if locals_ else None

    def sub(t: str) -> str:
        if lre is not None and lre.search(t):
            ctx.check("no-localparams", f"the statement of {X.name} uses no localparam of {qdef.name}", False,
                      f"'{t.strip()[:60]}' uses a localparam of {qdef.name}: NOT IMPLEMENTED")
        return pre.sub(lambda m: f"({pvals[m.group(1)]})", t) if pre else t

    rel, s, e = ctx.span(sx.statement_region_id, "the instance statement")
    data = ctx.read(rel)
    assigns: list[str] = []
    expr_nets: dict[str, str] = {}
    expr_ports: dict[str, str] = {}   # old endpoint path -> "input" / "output": its driver / load count legitimately changes

    def _try_fold_q(nm: str, bracket_text: str) -> str | None:
        r = rename.get(nm, "")
        om = _NAME.match(r)
        if om is None or not om.group(2):
            return None
        sub_b = _sub_params_in_text(bracket_text, pvals)
        return _fold_const_slice(r, ep_by_path.get(f"{Q.path}.{nm}"), ep_by_path.get(f"{G.path}.{om.group(1)}"), sub_b)

    # Pre-scan X's connections to materialize proxy wires in G for any non-foldable slice of a non-plain outer binding
    conn_items = list(_iter_conn_items(ctx, sx, data, s))
    eff_rename = dict(rename)
    proxied: set[str] = set()
    for it, raw_inner, _, _, _ in conn_items:
        inner = b.pin_rewrites.get(f"{X.path}.{it.name}", raw_inner)
        if _is_pure_const_expr(inner):
            continue
        for mo in _SV_EXPR_TOK.finditer(inner):
            if mo.lastgroup != "ident":
                continue
            nm = mo.group(0)
            if nm not in rename or nm in proxied:
                continue
            r = rename[nm]
            if not r or _is_plain_ident(r):
                continue
            span = _extract_bracket_span(inner, mo.end())
            if span is None:
                continue
            bs, be = span
            has_more = (_next_non_trivia(inner, be) == "[")
            if not has_more and _try_fold_q(nm, inner[bs:be]) is not None:
                continue
            proxied.add(nm)
            pnet = g_net(f"{Q.name}_{nm}", rename_width.get(nm, 1))
            if rename_dir.get(nm) == "output":
                assigns.append(f"assign {r} = {pnet};")
            else:
                assigns.append(f"assign {pnet} = {r};")
            eff_rename[nm] = pnet

    def _sub_q_expr(text: str, port_name: str, pdir: PortDirection | None, in_index: bool = False) -> tuple[str, list[str]]:
        """Substitute Q's nets/ports/parameters inside an SV expression of X."""
        out_parts: list[str] = []
        pos = 0
        skip_until = 0
        bdepth = 1 if in_index else 0
        bad: list[str] = []
        for mo in _SV_EXPR_TOK.finditer(text):
            if mo.start() < skip_until:
                continue
            gap = text[pos:mo.start()]
            out_parts.append(gap)
            bdepth += gap.count("[") - gap.count("]")
            pos = mo.end()
            kind = mo.lastgroup
            tok = mo.group(0)
            if kind in ("bcomment", "lcomment", "string", "num", "macro", "sysfn", "scoped"):
                out_parts.append(tok)
                continue
            if kind in ("hier", "escaped"):
                bad.append(f"'{tok}' is a hierarchical or unsupported reference")
                out_parts.append(tok)
                continue
            assert kind == "ident"
            nm = tok
            nxt = _next_non_trivia(text, mo.end())
            is_sel = (nxt == "[")
            if nm in eff_rename:
                r = eff_rename[nm]
                if r == "":
                    bad.append(f"'{nm}' is an open port of {Q.name}: there is nothing to carry")
                    out_parts.append(tok)
                elif is_sel:
                    if _is_plain_ident(r):
                        out_parts.append(r)
                    else:
                        span = _extract_bracket_span(text, mo.end())
                        folded = None
                        if span is not None and _next_non_trivia(text, span[1]) != "[":
                            folded = _try_fold_q(nm, text[span[0]:span[1]])
                        if folded is not None and span is not None:
                            out_parts.append(folded)
                            pos = span[1]
                            skip_until = span[1]
                        else:
                            bad.append(f"'{nm}' is selected but maps to '{r}' (a select or a constant)")
                            out_parts.append(tok)
                elif _is_atomic_sv_expr(r):
                    out_parts.append(r)
                elif bdepth == 0 and pdir in (PortDirection.OUTPUT, PortDirection.INOUT):
                    bad.append(f"'{nm}' maps to non-lvalue expression '{r}'")
                    out_parts.append(tok)
                else:
                    out_parts.append(f"({r})")
            elif nm in pvals:
                if is_sel:
                    bad.append(f"parameter '{nm}' is selected")
                    out_parts.append(tok)
                else:
                    out_parts.append(f"({pvals[nm]})")
            elif nm in locals_set:
                bad.append(f"'{nm}' is a localparam of {qdef.name}: NOT IMPLEMENTED")
                out_parts.append(tok)
            elif (nm in _SV_CAST_KEYWORDS and nxt == "'") or (nm == "default" and nxt == ":"):
                out_parts.append(tok)
            else:
                bad.append(f"'{nm}' is not a net, port or parameter of {qdef.name} (a function, localparam or hierarchical name?)")
                out_parts.append(tok)
        out_parts.append(text[pos:])
        return "".join(out_parts), bad

    def expr_net(port: str, text: str) -> str | None:
        """An expression binding (concatenation, operator, ...): a new net of G driven by `assign`, the port binds to the net."""
        xe = ep_by_path.get(f"{X.path}.{port}")
        pdir = xe.direction if xe is not None else None
        ctx.check("expression-port-direction", f"{X.path}.{port} is an input or output port",
                  pdir in (PortDirection.INPUT, PortDirection.OUTPUT),
                  f"{X.path}.{port} is bound to '{text}' and is not a plain input / output: NOT IMPLEMENTED")
        new, bad = _sub_q_expr(text, port, pdir)
        ctx.check("expression-operands", f"the operands of '{text[:40]}' at {X.path}.{port} can be carried to {gdef.name}",
                  not bad, "; ".join(bad[:3]))
        if bad or pdir not in (PortDirection.INPUT, PortDirection.OUTPUT):
            return None
        net = g_net(f"{X.name}_{port}", xe.width if xe is not None and xe.width else 1)
        assigns.append(f"assign {net} = {new};" if pdir == PortDirection.INPUT else f"assign {new} = {net};")
        expr_nets[f"{X.name}.{port}"] = net
        expr_ports[f"{X.path}.{port}"] = "input" if pdir == PortDirection.INPUT else "output"
        return net

    edits: list[tuple[int, int, str]] = []
    for it, raw_inner, es, ee, is_imp in conn_items:
        inner = b.pin_rewrites.get(f"{X.path}.{it.name}", raw_inner)
        stripped_nc = _strip_comments(inner).strip()
        if not stripped_nc or _is_pure_const_expr(stripped_nc):
            continue
        xe = ep_by_path.get(f"{X.path}.{it.name}")
        pdir = xe.direction if xe is not None else None
        m = _NAME_SELS.match(inner)
        if m is None:   # an expression: materialised as a net + assign in G, the port binds to the net
            enet = expr_net(it.name, inner.strip())
            if enet is not None:
                edits.append((es, ee, f".{it.name}({enet})" if is_imp else enet))
            continue
        nm, sels = m.group(1), m.group(2) or ""
        if nm not in eff_rename:
            if nm in locals_set:
                ctx.check("no-localparams", f"the statement of {X.name} uses no localparam of {qdef.name}", False,
                          f"'{nm}' is a localparam of {qdef.name}: NOT IMPLEMENTED")
            ctx.check("binding-known", f"'{nm}' is a net or port of {qdef.name}", nm in pvals, f"'{nm}' is unknown here")
            ctx.check("select-carry", f"parameter '{nm}' is not bit-selected", not sels, f"parameter '{nm}' is selected")
            rep = f"({pvals[nm]})"
            edits.append((es, ee, f".{it.name}({rep})" if is_imp else rep))
            continue
        rep = eff_rename[nm]
        if rep == "":
            final = ""
        elif sels:
            if _is_plain_ident(rep):
                sub_sels, bad = _sub_q_expr(sels, it.name, pdir, in_index=True)
                ctx.check("expression-operands", f"the select '{sels}' at {X.path}.{it.name} can be carried", not bad, "; ".join(bad[:3]))
                final = rep + sub_sels
            else:
                span = _extract_bracket_span(inner, m.end(1))
                folded = _try_fold_q(nm, inner[span[0]:span[1]]) if span is not None and _next_non_trivia(inner, span[1]) != "[" else None
                ctx.check("select-carry", f"{X.path}.{it.name}: the selected bits can be carried",
                          folded is not None,
                          f"selects bits of '{nm}', which maps to '{rep}' (a select or a constant)")
                assert folded is not None
                final = folded
        else:
            final = rep
            if _is_outer_expr(rep) and pdir in (PortDirection.INPUT, PortDirection.OUTPUT):
                expr_ports[f"{X.path}.{it.name}"] = "input" if pdir == PortDirection.INPUT else "output"
        edits.append((es, ee, f".{it.name}({final})" if is_imp else final))
    orig = data[s:e].decode("utf-8")
    text, pos = "", 0
    for a, bb, r_ in sorted(edits):
        text += sub(orig[pos:a]) + r_
        pos = bb
    text += sub(orig[pos:])

    crel, ca, cb = _statement_cut(ctx, sx.statement_region_id, "the instance statement")
    ctx.add_edit(crel, ca, cb, "", f"move {X.name} out of {Q.name}")
    gds = ctx.dsyntax[gdef.id]
    ctx.editable(gds.endmodule_region_id, f"the end of module '{gdef.name}'")
    grel, gs, _ = ctx.span(gds.endmodule_region_id, "endmodule")
    gdata = ctx.read(grel)
    at = line_start(gdata, gs) if only_ws_before(gdata, gs) else gs
    ctx.add_edit(grel, at, at, "".join(f"{unit_indent(gdata).decode()}{x_}\n" for x_ in assigns) + f"{unit_indent(gdata).decode()}{text.strip()}\n", f"{X.name} moved here from {Q.path}")
    removed, _ = _remove_moved_nets(ctx, qdef, moved, [sx.statement_region_id])
    ctx.expectations.append({"kind": "hierarchy_moved", "parent": Q.path, "instance": X.path, "into": G.path,
                             "expression_ports": expr_ports})
    ctx.affected += [G.id, Q.id, X.id]
    ctx.notes.append(f"move {X.path} out of {Q.path} into {G.path}: {len(new_ports)} new port(s) on {qdef.name}, "
                     f"{len(removed_ports)} port(s) removed, {len(new_nets)} new net(s) in {gdef.name}")
    ctx.report_extra.setdefault("hierarchy_moved", []).append({
        "instance": X.path, "into": G.path, "new_path": f"{G.path}.{X.name}", "ports_added": new_ports,
        "ports_removed": removed_ports, "nets_added": new_nets, "expression_nets": expr_nets, "nets_moved": moved, "nets_removed_from_parent": removed})


def _remove_items(ctx: PlanContext, regions: list[str | None], idxs: list[int], reason: str) -> None:
    """Remove several items of one comma-separated list (ports of a header, connections of an instance) in ONE pass:
    each run of adjacent removed items is cut together with its commas, so the edits never overlap."""
    from .operations import _items_spans

    spans = _items_spans(ctx, regions, "a list item")
    rel = spans[0][0]
    rm = sorted(set(idxs))
    keep = [k for k in range(len(spans)) if k not in rm]
    if not keep:
        ctx.add_edit(rel, spans[0][1], spans[-1][2], "", reason)
        return
    runs: list[list[int]] = []
    for k in rm:
        if runs and runs[-1][-1] == k - 1:
            runs[-1].append(k)
        else:
            runs.append([k])
    for run in runs:
        nxt = run[-1] + 1
        if nxt < len(spans):          # cut up to the next kept item: the items, their commas and the line breaks go
            ctx.add_edit(rel, spans[run[0]][1], spans[nxt][1], "", reason)
        else:                         # a run at the end: the comma after the last kept item goes instead
            ctx.add_edit(rel, spans[run[0] - 1][2], spans[run[-1]][2], "", reason)
