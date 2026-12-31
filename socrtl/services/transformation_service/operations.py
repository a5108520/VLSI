"""Planners: one function per semantic operation.

Each planner (1) resolves its targets in the model, (2) records/validates preconditions,
(3) emits minimal ``TextEdit``s anchored on exact syntax locations, and (4) states what the
*validation* must later confirm (``expectations``). It never writes anything: edits are applied
only in a temporary workspace and only after the whole plan is consistent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from socrtl.model.schema import Endpoint, EndpointKind, Instance, PortDirection

from . import vhdl_ops
from .context import PlanContext
from .models import (
    AddPort,
    AddSignal,
    Connect,
    Disconnect,
    Reconnect,
    RemovePort,
    RemoveSignal,
    RenameLocalSignal,
)
from .textutil import (
    indent_of,
    item_append_edits,
    line_end,
    line_start,
    only_ws_before,
    removal_span_for_list_item,
    rest_of_line_is_trivia,
    unit_indent,
)

_CONST = re.compile(r"^(\d+)?'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+$|^'[01xXzZ]$|^\d+$")


def _decl(direction: str | None, type_: str, width: int, name: str) -> str:
    rng = f" [{width - 1}:0]" if width > 1 else ""
    return f"{direction + ' ' if direction else ''}{type_.strip()}{rng} {name}"


def _taken_names(ctx: PlanContext, d) -> set[str]:
    taken = {p.name for p in ctx.model.ports if p.definition_id == d.id}
    taken |= ctx.pending_names.get(d.id, set())
    taken |= {s.name.split(".")[0].split("[")[0] for s in ctx.model.signals if s.definition_id == d.id}
    taken |= {p.name for p in ctx.model.parameters if p.definition_id == d.id}
    rep = d.representative_instance
    if rep:
        for i in ctx.model.instances:
            if i.path.startswith(rep + "."):
                taken.add(i.path[len(rep) + 1:].split(".")[0].split("[")[0])
    return taken


def _items_spans(ctx: PlanContext, regions: list[str | None], what: str) -> list[tuple[str, int, int]]:
    return [ctx.span(r, what) for r in regions]


# ----------------------------------------------------------------------------- add_port
def plan_add_port(ctx: PlanContext, op: AddPort) -> None:
    d = ctx.definition(op.module, vhdl=True)
    ds = ctx.def_syntax(d)
    ctx.editable(d.id, f"module '{d.name}'")
    if ctx.is_vhdl(d):
        vhdl_ops.plan_add_port(ctx, d, ds, op)
        return
    if ds.ports_style == "nonansi":
        _add_port_nonansi(ctx, d, ds, op)
        return
    ctx.valid_new_name(op.name, _taken_names(ctx, d), "port")
    ctx.valid_type(op.type)
    decl = _decl(op.direction, op.type, op.width, op.name)
    reason = f"add {op.direction} port '{op.name}' to {d.name}"
    ctx.pending_names.setdefault(d.id, set()).add(op.name)
    ctx.pending_ports.setdefault(d.id, {})[op.name] = (op.direction, op.width)
    prev = ctx.port_appends.get(d.id)

    if prev is not None:
        # a second port for the same module in this plan: extend the first insertion (inserting
        # a second comma/port at the same anchor would produce `,,` or a missing comma)
        mode, i = prev["mode"], prev["index"]
        text = ctx.edits[i].replacement
        if mode == "none":
            ctx.replace_edit_text(i, text[:-2] + f",\n    {decl}\n)")
        elif mode in ("empty-inline", "inline-last"):
            ctx.replace_edit_text(i, text + f", {decl}")
        elif mode == "empty-multiline":
            ctx.replace_edit_text(i, text[:-1] + f",\n{prev['ind']}{decl}\n")
        else:  # "multiline-last": the new port goes after the previous one's line
            ctx.replace_edit_text(i, text + f",\n{prev['ind']}{decl}")
        ctx.edits[i] = ctx.edits[i].model_copy(update={"reason": ctx.edits[i].reason + f", '{op.name}'"})
    elif ds.ports_style == "none":
        rel, s, _ = ctx.span(ds.semi_region_id, "the module header terminator")
        ctx.editable(ds.semi_region_id, "the module header")
        ctx.add_edit(rel, s, s, f" (\n    {decl}\n)", reason)
        ctx.port_appends[d.id] = {"mode": "none", "index": len(ctx.edits) - 1}
    elif not ds.port_items:  # `module m ();`
        rel, _, oe = ctx.span(ds.open_paren_region_id, "the port list")
        _, cs, _ = ctx.span(ds.close_paren_region_id, "the port list")
        ctx.editable(ds.open_paren_region_id, "the port list")
        data = ctx.read(rel)
        if b"\n" not in data[oe:cs]:
            ctx.add_edit(rel, oe, oe, decl, reason)
            ctx.port_appends[d.id] = {"mode": "empty-inline", "index": len(ctx.edits) - 1}
        else:  # `(\n);` : put the port on its own line, just before the closing parenthesis' line
            at = line_start(data, cs) if only_ws_before(data, cs) else cs
            ind = indent_of(data, cs) + unit_indent(data)
            ctx.add_edit(rel, at, at, f"{ind.decode()}{decl}\n", reason)
            ctx.port_appends[d.id] = {"mode": "empty-multiline", "index": len(ctx.edits) - 1,
                                      "ind": ind.decode()}
    else:
        last = ds.port_items[-1]
        ctx.editable(last.item_region_id, f"the last port of '{d.name}'")
        rel, s, e = ctx.span(last.item_region_id, "the last port")
        _, cs, _ = ctx.span(ds.close_paren_region_id, "the port list")
        data = ctx.read(rel)
        ind = indent_of(data, s) if only_ws_before(data, s) else unit_indent(data)
        for a, b, text in item_append_edits(data, e, cs, decl, ind):
            ctx.add_edit(rel, a, b, text, reason)
        inline = ctx.edits[-1].replacement.startswith(", ")
        ctx.port_appends[d.id] = {"mode": "inline-last" if inline else "multiline-last",
                                  "index": len(ctx.edits) - 1, "ind": ind.decode()}

    insts = ctx.instances_of(d)
    ctx.affected += [d.id, *[i.id for i in insts]]
    ctx.expectations.append({"kind": "port_added", "module": d.name, "name": op.name,
                             "direction": op.direction, "width": op.width, "type": op.type.split()[0]})
    if insts:
        ctx.notes.append(f"add {decl} to {d.name}: {len(insts)} instance(s) get a new "
                         f"{'unconnected input' if op.direction == 'input' else 'unconnected port'}")
    else:
        ctx.notes.append(f"add {decl} to {d.name}")


# -------------------------------------------------------------------------- remove_port
def plan_remove_port(ctx: PlanContext, op: RemovePort) -> None:
    d = ctx.definition(op.module, vhdl=True)
    ds = ctx.def_syntax(d)
    ctx.editable(d.id, f"module '{d.name}'")
    if ctx.is_vhdl(d):
        vhdl_ops.plan_remove_port(ctx, d, ds, op)
        return
    if ds.ports_style == "nonansi":
        _remove_port_nonansi(ctx, d, ds, op)
        _remove_port_bindings(ctx, d, op)
        return
    names = [p.name for p in ds.port_items]
    ctx.check("port-exists", f"port '{op.name}' exists in '{d.name}'", op.name in names,
              f"no port '{op.name}'.{ctx.suggest(op.name, names)}")
    _check_no_refs(ctx, d, ds, op.name, "port")
    idx = names.index(op.name)
    spans = _items_spans(ctx, [p.item_region_id for p in ds.port_items], "a port")
    rel = spans[0][0]
    ctx.editable(ds.port_items[idx].item_region_id, f"port '{op.name}'")
    data = ctx.read(rel)
    for a, b in removal_span_for_list_item(data, [(s, e) for _, s, e in spans], idx):
        ctx.add_edit(rel, a, b, "", f"remove port '{op.name}' of {d.name}")

    _remove_port_bindings(ctx, d, op)


def _remove_port_bindings(ctx: PlanContext, d, op: RemovePort) -> None:
    insts = ctx.instances_of(d)
    for inst in insts:
        vh = ctx.vhdl_inst(inst)
        sx = ctx.instance_syntax(inst, vhdl=True)
        ctx.check("instance-style", f"{inst.path} uses named port connections",
                  not any(i.kind == "ordered" for i in sx.items),
                  "positional associations: removing a port would shift the others (name them: p => x)" if vh else
                  "ordered (positional) connections: removing a port would shift the others (convert_named first)")
        ctx.editable(inst.id, f"instance '{inst.path}'")
        its = [(n, i) for n, i in enumerate(sx.items)]
        nocase = vh or ctx.is_vhdl(d)  # a VHDL port name ignores case
        mine = [n for n, i in its if i.kind in ("named", "implicit_named")
                and (i.name == op.name or (nocase and (i.name or "").lower() == op.name.lower()))]
        if not mine:
            continue  # unconnected or covered by `.*`: nothing to delete
        ctx.check("port-map-not-empty", f"the port map of {inst.path} keeps other associations", not vh or len(sx.items) > 1,
                  "it is the only association: an empty `port map ()` is not VHDL (edit the file)")
        ispans = _items_spans(ctx, [i.item_region_id for i in sx.items], "a connection")
        irel = ispans[0][0]
        idata = ctx.read(irel)
        for a, b in removal_span_for_list_item(idata, [(s, e) for _, s, e in ispans], mine[0], vhdl=vh):
            ctx.add_edit(irel, a, b, "", f"remove connection of '{op.name}' at {inst.path}")
    ctx.affected += [d.id, *[i.id for i in insts]]
    ctx.expectations.append({"kind": "port_removed", "module": d.name, "name": op.name.lower() if ctx.is_vhdl(d) else op.name})
    ctx.notes.append(f"remove port '{op.name}' from {d.name} and its binding in {len(insts)} instance(s)")


# ------------------------------------------------------------------ signals: add / remove
def plan_add_signal(ctx: PlanContext, op: AddSignal) -> None:
    d = ctx.definition(op.module, vhdl=True)
    ds = ctx.def_syntax(d)
    ctx.editable(d.id, f"module '{d.name}'")
    if ctx.is_vhdl(d):
        vhdl_ops.plan_add_signal(ctx, d, ds, op)
        return
    ctx.valid_new_name(op.name, _taken_names(ctx, d), "signal")
    ctx.pending_names.setdefault(d.id, set()).add(op.name)
    ctx.pending_signals.setdefault(d.id, {})[op.name] = op.width
    ctx.valid_type(op.type)
    rel, _, se = ctx.span(ds.semi_region_id, "the module header terminator")
    ctx.editable(ds.semi_region_id, "the module header")
    data = ctx.read(rel)
    # Normally the declaration goes after the header's line (and any trailing comment). If code
    # follows the `;` on the SAME line (a one-line module), the end of the line is outside the
    # module: insert directly after the semicolon instead.
    at = line_end(data, se) if rest_of_line_is_trivia(data, se) else se
    # indent like the existing body: first non-blank line after the header
    nxt = data[at:].lstrip(b"\r\n")
    if at == se or not nxt.strip() or nxt.lstrip().startswith(b"endmodule"):
        ind = unit_indent(data)  # one-line module / empty body: the file's own indent unit
    else:
        ind = indent_of(data, at + (len(data[at:]) - len(nxt)))  # indent like the existing body
    text = f"\n{ind.decode()}{_decl(None, op.type, op.width, op.name)};"
    ctx.add_edit(rel, at, at, text, f"add signal '{op.name}' to {d.name}")
    ctx.affected.append(d.id)
    ctx.expectations.append({"kind": "signal_added", "module": d.name, "name": op.name,
                             "width": op.width, "type": op.type.split()[0]})
    ctx.notes.append(f"declare {_decl(None, op.type, op.width, op.name)} in {d.name}")


def _check_no_refs(ctx: PlanContext, d, ds, name: str, what: str) -> None:
    ctx.check("no-uninstantiated-generate", f"every generate branch of '{d.name}' is elaborated",
              not ds.has_uninstantiated_generate,
              "some generate branch is not elaborated, so references in it are invisible")
    ctx.check("references-complete", f"all references in '{d.name}' are known",
              not any(r.endpoint_path == "<unvisitable>" and r.definition_id == d.id for r in ctx.model.references),
              "a part of the module could not be scanned for references")
    refs = [r for r in ctx.model.references if r.target_definition_id == d.id and r.target_name == name]
    where = ", ".join(sorted({_loc(ctx, r.region_id) for r in refs}))[:200]
    ctx.check("unused", f"{what} '{name}' is not referenced", not refs,
              f"{what} '{name}' is still used by {len(refs)} reference(s): {where}")


def _loc(ctx: PlanContext, region_id: str | None) -> str:
    r = ctx.regions.get(region_id) if region_id else None
    return f"{ctx.files[r.file_id].rel_path}:{r.start_line}" if r else "?"


def plan_remove_signal(ctx: PlanContext, op: RemoveSignal) -> None:
    d = ctx.definition(op.module, vhdl=True)
    ds = ctx.def_syntax(d)
    ctx.editable(d.id, f"module '{d.name}'")
    if ctx.is_vhdl(d):
        vhdl_ops.plan_remove_signal(ctx, d, ds, op)
        return
    port_names = {p.name for p in ctx.model.ports if p.definition_id == d.id}
    ctx.check("not-a-port", f"'{op.name}' is a local signal, not a port", op.name not in port_names,
              f"'{op.name}' is a port; use remove_port")
    decl = next((x for x in ds.declarations if any(y.name == op.name for y in x.declarators)), None)
    local = sorted({y.name for x in ds.declarations for y in x.declarators})
    ctx.check("signal-exists", f"local signal '{op.name}' is declared in '{d.name}'", decl is not None,
              f"no local declaration of '{op.name}'.{ctx.suggest(op.name, local)}")
    assert decl is not None
    _check_no_refs(ctx, d, ds, op.name, "signal")
    ctx.editable(decl.statement_region_id, f"the declaration of '{op.name}'")
    rel, s, e = ctx.span(decl.statement_region_id, "the declaration")
    data = ctx.read(rel)
    if len(decl.declarators) == 1:
        spans = removal_span_for_list_item(data, [(s, e)], 0)
    else:
        ds_ = [ctx.span(y.region_id, "a declarator") for y in decl.declarators]
        idx = next(i for i, y in enumerate(decl.declarators) if y.name == op.name)
        spans = removal_span_for_list_item(data, [(a, b) for _, a, b in ds_], idx)
    for a, b in spans:
        ctx.add_edit(rel, a, b, "", f"remove signal '{op.name}' from {d.name}")
    ctx.affected.append(d.id)
    ctx.expectations.append({"kind": "signal_removed", "module": d.name, "name": op.name})
    ctx.notes.append(f"remove unused signal '{op.name}' from {d.name}")


# ------------------------------------------------------------------------ rename signal
def plan_rename(ctx: PlanContext, op: RenameLocalSignal) -> None:
    d = ctx.definition(op.module, vhdl=True)
    ds = ctx.def_syntax(d)
    ctx.editable(d.id, f"module '{d.name}'")
    vh = ctx.is_vhdl(d)
    if vh:  # VHDL names ignore case: the model holds them in lower case
        op = op.model_copy(update={"old_name": op.old_name.lower()})
    port_names = {p.name for p in ctx.model.ports if p.definition_id == d.id}
    ctx.check("not-a-port", f"'{op.old_name}' is a local signal, not a port", op.old_name not in port_names,
              f"'{op.old_name}' is a port; renaming ports changes the module interface")
    decl = next((x for x in ds.declarations if any(y.name == op.old_name for y in x.declarators)), None)
    ctx.check("signal-exists", f"local signal '{op.old_name}' is declared in '{d.name}'", decl is not None,
              f"no local declaration of '{op.old_name}'")
    assert decl is not None
    ctx.valid_new_name(op.new_name, _taken_names(ctx, d), "signal", vhdl=vh)
    ctx.check("no-uninstantiated-generate", f"every generate branch of '{d.name}' is elaborated",
              not ds.has_uninstantiated_generate,
              "a generate branch is not elaborated: references there cannot be found, rename refuses")
    ctx.check("references-complete", f"all references in '{d.name}' are known",
              not any(r.endpoint_path == "<unvisitable>" for r in ctx.model.references),
              "a part of the design could not be scanned for references")
    refs = [r for r in ctx.model.references if r.target_definition_id == d.id and r.target_name == op.old_name]
    hier = [r for r in refs if r.hierarchical]
    ctx.check("no-hierarchical-references", f"'{op.old_name}' is not reached by hierarchical name",
              not hier, f"{len(hier)} hierarchical reference(s) from other modules, e.g. "
                        f"{_loc(ctx, hier[0].region_id) if hier else ''}")
    # implicit name-based connections would silently change meaning
    for inst in ctx.model.instances:
        parent = ctx.inst_by_id.get(inst.parent_id or "")
        if parent is None or parent.definition_id != d.id:
            continue
        sx = ctx.isyntax.get(inst.id)
        if sx is None:
            continue
        child_ports = {p.name for p in ctx.model.ports if p.definition_id == inst.definition_id}
        ctx.check("no-implicit-connection", f"no `.{op.old_name}` implicit connection at {inst.path}",
                  not any(i.kind == "implicit_named" and i.name == op.old_name for i in sx.items),
                  f".{op.old_name} connects by name; renaming would break it")
        ctx.check("no-wildcard-connection", f"no `.*` at {inst.path} would capture '{op.old_name}'",
                  not (any(i.kind == "wildcard" for i in sx.items) and op.old_name in child_ports),
                  f"`.*` at {inst.path} connects child port '{op.old_name}' to this signal by name")
    # the declaration itself
    dd = next(y for y in decl.declarators if y.name == op.old_name)
    ctx.editable(dd.region_id, f"the declaration of '{op.old_name}'")
    rel, s, _ = ctx.span(dd.region_id, "the declarator")
    data = ctx.read(rel)
    ctx.check("declarator-text", "the declarator starts with the signal name",
              _same(data[s:s + len(op.old_name)].decode(), op.old_name, vh), "source text differs from the model")
    ctx.add_edit(rel, s, s + len(op.old_name), op.new_name, f"rename declaration of '{op.old_name}'")
    seen: set[tuple[str, int]] = set()
    for r in refs:
        ctx.editable(r.region_id, "a reference")
        rrel, rs, re_ = ctx.span(r.region_id, "a reference")
        ctx.check("reference-text", f"reference at {_loc(ctx, r.region_id)} is the plain identifier",
                  _same(ctx.read(rrel)[rs:re_].decode("utf-8", "replace"), op.old_name, vh),
                  f"text at {_loc(ctx, r.region_id)} is not just '{op.old_name}'")
        if (rrel, rs) in seen:
            continue
        seen.add((rrel, rs))
        ctx.add_edit(rrel, rs, re_, op.new_name, f"rename reference of '{op.old_name}'")
    ctx.affected.append(d.id)
    ctx.expectations.append({"kind": "signal_renamed", "module": d.name, "old": op.old_name,
                             "new": op.new_name})
    ctx.notes.append(f"rename '{op.old_name}' -> '{op.new_name}' in {d.name} ({len(seen) + 1} location(s))")


def data_eq(data: bytes, s: int, e: int, text: str) -> bool:
    return data[s:e].decode("utf-8", "replace") == text


def _same(text: str, name: str, vhdl: bool) -> bool:
    return text.lower() == name.lower() if vhdl else text == name


# ---------------------------------------------------------------------------- connections
@dataclass
class _Src:
    text: str
    width: int | None
    endpoint: Endpoint | None
    constant: bool
    bits: tuple[int, int] | None = None  # (lo_offset, width)
    parts: tuple[str, ...] = ()          # concatenation: the endpoint paths it names


def _parse_bits(bits: str | None) -> tuple[int, int] | None:
    if not bits:
        return None
    m = re.fullmatch(r"(\d+)(?::(\d+))?", bits.strip())
    if not m:
        raise ValueError(f"bits must be 'msb:lsb' or 'bit', got '{bits}'")
    hi = int(m.group(1))
    lo = int(m.group(2)) if m.group(2) is not None else hi
    if hi < lo:
        raise ValueError(f"bits '{bits}': msb < lsb")
    return hi, lo


def _resolve_source(ctx: PlanContext, source: str, bits: str | None, parent: Instance,
                    same_scope: bool = True) -> _Src:
    src = source.strip()
    vh = ctx.is_vhdl(ctx.def_by_id[parent.definition_id])
    if src.startswith("{") and src.endswith("}") and not bits:
        return _concat_source(ctx, src, parent, same_scope)
    if vh and (_CONST.match(src) or vhdl_ops.VHDL_CONST.match(src)):
        # written as VHDL by bind_one, once the port's width / type is known
        return _Src(text=src, width=None, endpoint=None, constant=True)
    if vh:
        src = src.lower() if not ctx.lookup_endpoint(src) and not ctx.lookup_endpoint(f"{parent.path}.{src}") else src
    if _CONST.match(src):
        m = re.match(r"^(\d+)'", src)
        return _Src(text=src, width=int(m.group(1)) if m else None, endpoint=None, constant=True)
    ep = ctx.lookup_endpoint(src) or ctx.lookup_endpoint(f"{parent.path}.{src}")
    ctx.check("source-exists", f"source '{src}' exists", ep is not None,
              f"unknown source '{src}' (an endpoint path, a name in {parent.path}, or a constant)."
              f"{ctx.suggest(src, sorted(ctx.ep_by_path))}")
    assert ep is not None
    ctx.check("source-kind", f"'{ep.path}' is a net, variable or port",
              ep.kind in (EndpointKind.NET, EndpointKind.VARIABLE, EndpointKind.PORT),
              f"'{ep.path}' is a {ep.kind.value}")
    if same_scope:
        ctx.check("source-scope", f"'{ep.path}' is visible in {parent.path}", ep.instance_id == parent.id,
                  f"'{ep.path}' lives in {ctx.inst_by_id[ep.instance_id].path}, not in {parent.path}: "
                  "it is in another hierarchy scope (use strategy PROMOTE_THROUGH_PORTS)")
    ctx.check("source-simple-name", f"'{ep.name}' is a plain (non-generate-scoped) name",
              "." not in ep.name and "[" not in ep.name, "generate-scoped signals are not supported as sources")
    ctx.check("source-flat", f"'{ep.path}' is a flat bit vector", not ep.unpacked and ep.width is not None,
              "aggregate sources are not supported")
    sel = _parse_bits(bits)
    if sel is None:
        return _Src(text=ep.name, width=ep.width, endpoint=ep, constant=False)
    hi, lo = sel
    ctx.check("bits-descending", f"'{ep.path}' has a descending range", ep.descending,
              "bit selects of ascending-range vectors are not supported")
    ctx.check("bits-range", f"bits [{hi}:{lo}] lie inside '{ep.path}' [{ep.msb}:{ep.lsb}]",
              ep.msb is not None and ep.lsb is not None and lo >= ep.lsb and hi <= ep.msb,
              f"declared range is [{ep.msb}:{ep.lsb}]")
    if vh:
        text = f"{ep.name}({hi} downto {lo})" if hi != lo else f"{ep.name}({hi})"
    else:
        text = f"{ep.name}[{hi}:{lo}]" if hi != lo else f"{ep.name}[{hi}]"
    return _Src(text=text, width=hi - lo + 1, endpoint=ep, constant=False, bits=(lo - (ep.lsb or 0), hi - lo + 1))


def _concat_source(ctx: PlanContext, src: str, parent: Instance, same_scope: bool) -> _Src:
    """``{hi_part, ..., lo_part}``: each part is a signal or port of the parent (optionally [msb:lsb]) or a sized
    constant. The port then has one source per bit range; only input ports. VHDL-2008 writes it as ``a & b``."""
    vh = ctx.is_vhdl(ctx.def_by_id[parent.definition_id])
    std = str(((ctx.model.project.config.get("compiler") or {}).get("ghdl") or {}).get("std", "08"))
    ctx.check("concat-language", f"{parent.path} can take a concatenation", not vh or std == "08",
              f"split sources in VHDL need VHDL-2008 (project.yaml compiler: ghdl: std: {std})")
    inner = src[1:-1]
    ctx.check("concat-flat", "no nested braces", "{" not in inner and "}" not in inner,
              "nested concatenations and replications are not supported")
    texts, total, paths = [], 0, []
    for part in (x.strip() for x in inner.split(",")):
        want = re.fullmatch(r"(\d+)\s*=\s*(.+)", part)   # "8=status[7:0]": the part must be that wide
        part = want[2] if want else part
        m = re.fullmatch(r"(.+?)\s*\[(\d+(?::\d+)?)\]", part)
        one = _resolve_source(ctx, m[1], m[2], parent, same_scope) if m else _resolve_source(ctx, part, None, parent, same_scope)
        ctx.check("concat-width", f"the width of '{part}' is known", one.width is not None,
                  f"give a sized constant instead of '{part}', e.g. 8'h00")
        if want:
            ctx.check("concat-part-width", f"'{part}' is {want[1]} bit(s)", one.width == int(want[1]),
                      f"'{part}' is {one.width} bit(s) but its bit range is {want[1]}")
        texts.append(one.text)
        total += one.width or 0
        if one.endpoint is not None:
            paths.append(one.endpoint.path)
    joined = " & ".join(texts) if vh else "{" + ", ".join(texts) + "}"
    return _Src(text=joined, width=total, endpoint=None, constant=False, parts=tuple(paths))


def _dest(ctx: PlanContext, path: str) -> tuple[Endpoint, Instance, Instance]:
    ep = ctx.endpoint(path, "destination port")
    ctx.check("destination-is-port", f"'{path}' is an instance port", ep.kind == EndpointKind.PORT,
              f"'{path}' is a {ep.kind.value}, not a port")
    ctx.check("destination-not-interface", f"'{path}' is not an interface port",
              ep.direction != PortDirection.INTERFACE, "interface ports are not supported")
    inst = ctx.inst_by_id[ep.instance_id]
    ctx.check("destination-has-parent", f"{inst.path} is instantiated by another module",
              inst.parent_id is not None, f"{inst.path} is the top: its ports are the design boundary")
    return ep, inst, ctx.inst_by_id[inst.parent_id]  # type: ignore[index]


def _explicit_item(sx, port: str):
    return next((i for i in sx.items if i.name == port and i.kind in ("named", "implicit_named")), None)


def _append_item(ctx: PlanContext, inst: Instance, sx, text: str, reason: str) -> None:
    vh = ctx.vhdl_inst(inst)
    if vh:
        ctx.check("port-map", f"{inst.path} has a port map", sx.close_paren_region_id is not None and bool(sx.items),
                  "the instantiation has no port map: add one in the file first")
    ctx.editable(sx.close_paren_region_id or sx.statement_region_id, f"the instantiation of {inst.path}")
    prev = ctx.inst_appends.get(inst.id)
    if prev is not None:
        # a second new connection on the same instance in this plan: extend the first insertion
        i = prev["index"]
        if prev["mode"] == "multiline":
            ctx.replace_edit_text(i, ctx.edits[i].replacement + f",\n{prev['ind']}{text}")
        else:  # inline / empty parentheses
            ctx.replace_edit_text(i, ctx.edits[i].replacement + f", {text}")
        ctx.edits[i] = ctx.edits[i].model_copy(update={"reason": ctx.edits[i].reason + "; " + reason})
        return
    if sx.items:
        last = sx.items[-1]
        rel, s, e = ctx.span(last.item_region_id, "the last connection")
        _, cs, _ = ctx.span(sx.close_paren_region_id, "the connection list")
        data = ctx.read(rel)
        ind = indent_of(data, s) if only_ws_before(data, s) else unit_indent(data)
        for a, b, t in item_append_edits(data, e, cs, text, ind):
            ctx.add_edit(rel, a, b, t, reason)
        inline = ctx.edits[-1].replacement.startswith(", ")
        ctx.inst_appends[inst.id] = {"mode": "inline" if inline else "multiline",
                                     "index": len(ctx.edits) - 1, "ind": ind.decode()}
    else:  # `inst ();`
        rel, _, oe = ctx.span(sx.open_paren_region_id, "the connection list")
        ctx.add_edit(rel, oe, oe, text, reason)
        ctx.inst_appends[inst.id] = {"mode": "empty", "index": len(ctx.edits) - 1, "ind": ""}


def plan_replace_ip(ctx: PlanContext, op) -> None:
    from .replaceip import plan_replace_ip as _plan
    _plan(ctx, op)


def plan_change_ip_version(ctx: PlanContext, op) -> None:
    from .replaceip import plan_change_ip_version as _plan
    _plan(ctx, op)


def plan_set_parameter(ctx: PlanContext, op) -> None:
    from .setparam import plan_set_parameter as _plan
    _plan(ctx, op)


def plan_remove_ip(ctx: PlanContext, op) -> None:
    from .removeip import plan_remove_ip as _plan
    _plan(ctx, op)


def plan_add_ip(ctx: PlanContext, op) -> None:
    from .addip import plan_add_ip as _plan  # lazy: the IP service is only needed by this operation
    _plan(ctx, op)


def plan_connect(ctx: PlanContext, op: Connect | Reconnect, mode: str) -> None:
    if isinstance(op, Connect) and op.strategy == "PROMOTE_THROUGH_PORTS":
        from .promote import plan_promote
        plan_promote(ctx, op)
        return
    dest, inst, parent = _dest(ctx, op.destination)
    src = _resolve_source(ctx, op.source, op.bits, parent)
    bind_one(ctx, dest, inst, src, mode, op.allow_width_mismatch)


def bind_one(ctx: PlanContext, dest: Endpoint, inst: Instance, src: _Src, mode: str,
             allow_width_mismatch: bool, edit: bool = True) -> None:
    """Checks + (``edit``) the text edit that bind ``inst.<dest>`` to ``src``; expectations always.
    ``edit=False`` is for the other instances of a shared template whose single text edit is made once."""
    parent = ctx.inst_by_id[inst.parent_id]  # type: ignore[index]
    vh = ctx.vhdl_inst(inst)
    sx = ctx.instance_syntax(inst, vhdl=True)
    port = dest.name
    if edit:
        ctx.editable(inst.id, f"instance '{inst.path}'")
    ctx.check("instance-style", f"{inst.path} uses named port connections",
              not any(i.kind == "ordered" for i in sx.items),
              "positional associations are not supported: name them first (p => x)" if vh else
              "ordered (positional) connections are not supported; convert to named connections first (convert_named)")
    if vh and src.constant:
        tt = next((p.type_text for p in ctx.model.ports if p.id == dest.port_id), None) if dest.port_id else None
        text, w = vhdl_ops.constant_text(ctx, src.text, dest.width, tt)
        src = _Src(text=text, width=w, endpoint=None, constant=True)

    conn = ctx.conn.get(f"{inst.id}/conn:{port}")
    connected = bool(conn and conn.expression_id)
    if mode == "connect":
        cur = ctx.expr.get(conn.expression_id).text if connected and conn else ""  # type: ignore[union-attr]
        ctx.check("port-unconnected", f"port '{port}' of {inst.path} is not connected", not connected,
                  f"already connected to '{cur}'; use reconnect to replace it")

    # direction
    d = dest.direction
    if src.endpoint is not None:
        if d == PortDirection.OUTPUT:
            ctx.check("output-target-assignable", f"'{src.endpoint.path}' can be driven by an output",
                      src.endpoint.kind in (EndpointKind.NET, EndpointKind.VARIABLE) or (
                          src.endpoint.kind == EndpointKind.PORT
                          and src.endpoint.direction in (PortDirection.OUTPUT, PortDirection.INOUT)),
                      f"'{src.endpoint.path}' is an input port of {parent.path}: a child output cannot drive it")
            s = ctx.summary.get(src.endpoint.id)
            ctx.check("no-multiple-drivers", f"'{src.endpoint.path}' has no other driver",
                      not (s and s.in_edges), f"'{src.endpoint.path}' is already driven "
                                              f"({s.in_edges if s else 0} driver(s)): this would create multiple drivers")
        if d == PortDirection.INOUT:
            ctx.check("inout-source", "an inout port connects to a net or inout port",
                      src.endpoint.kind == EndpointKind.NET or src.endpoint.direction == PortDirection.INOUT,
                      "inout ports must connect to nets")
    elif src.parts or src.text.startswith("{"):
        ctx.check("concat-to-input", "a concatenation can only drive an input port", d == PortDirection.INPUT,
                  f"port '{port}' is {d.value if d else '?'}; split sources are supported for inputs only")
    else:
        ctx.check("constant-to-input", "a constant can only drive an input port", d == PortDirection.INPUT,
                  f"port '{port}' is {d.value if d else '?'}; constants may only connect to inputs")
    # width
    if src.width is not None and dest.width is not None and not allow_width_mismatch:
        ctx.check("width-match", f"source width {src.width} equals port width {dest.width}",
                  src.width == dest.width,
                  f"{src.text} is {src.width} bit(s) but {inst.path}.{port} is {dest.width}: "
                  "select the right bits or pass allow_width_mismatch")

    item = _explicit_item(sx, port)
    reason = f"{'connect' if mode == 'connect' else 'reconnect'} {inst.path}.{port} to {src.text}"
    if not edit:
        pass
    elif vh and item is not None:  # `p => x`: everything after the arrow
        ctx.editable(item.item_region_id, f"the '{port} => ...' association")
        rel, _, ae = ctx.span(item.open_region_id, "the association")
        _, ie, _ = ctx.span(item.close_region_id, "the association")
        ctx.add_edit(rel, ae, ie, f" {src.text}", reason)
    elif vh:
        _append_item(ctx, inst, sx, f"{port} => {src.text}", reason)
    elif item is not None and item.kind == "named":
        ctx.editable(item.item_region_id, f"the '.{port}(...)' connection")
        rel, _, oe = ctx.span(item.open_region_id, "the connection")
        _, cs, _ = ctx.span(item.close_region_id, "the connection")
        ctx.add_edit(rel, oe, cs, src.text, reason)
    elif item is not None:  # `.port` (implicit name connection)
        ctx.editable(item.item_region_id, f"the '.{port}' connection")
        rel, s, e = ctx.span(item.item_region_id, "the connection")
        ctx.add_edit(rel, s, e, f".{port}({src.text})", reason)
    else:
        _append_item(ctx, inst, sx, f".{port}({src.text})", reason)

    ctx.affected += [inst.id, dest.id, *( [src.endpoint.id] if src.endpoint else [])]
    ctx.expectations.append({
        "kind": "connected", "instance": inst.path, "port": port, "destination": dest.path,
        "source": src.endpoint.path if src.endpoint else None, "constant": src.text if src.constant else None,
        "parts": list(src.parts), "text": src.text, "source_bits": list(src.bits) if src.bits else None,
        "width": src.width if src.width is not None else dest.width, "direction": d.value if d else None})
    ctx.notes.append(f"{'connect' if mode == 'connect' else 'reconnect'} {inst.path}.{port} <= {src.text}")


def plan_disconnect(ctx: PlanContext, op: Disconnect) -> None:
    dest, inst, _ = _dest(ctx, op.port)
    unbind_one(ctx, dest, inst)


def unbind_one(ctx: PlanContext, dest: Endpoint, inst: Instance, edit: bool = True) -> None:
    """Checks + (``edit``) the edit that disconnects ``inst.<dest>``; expectations always (``edit=False``: another copy of
    a shared template whose single edit is made once)."""
    vh = ctx.vhdl_inst(inst)
    sx = ctx.instance_syntax(inst, vhdl=True)
    port = dest.name
    if edit:
        ctx.editable(inst.id, f"instance '{inst.path}'")
    ctx.check("instance-style", f"{inst.path} uses named port connections",
              not any(i.kind == "ordered" for i in sx.items),
              "positional associations are not supported: name them first (p => x)" if vh else
              "ordered connections are not supported: convert them to named connections first (convert_named)")
    conn = ctx.conn.get(f"{inst.id}/conn:{port}")
    ctx.check("port-connected", f"port '{port}' of {inst.path} is connected",
              bool(conn and conn.expression_id), "already unconnected")
    item = _explicit_item(sx, port)
    reason = f"disconnect {inst.path}.{port}"
    if not edit:
        pass
    elif vh:  # `p => open` (an input needs a default value: the compile of the result says so if it has none)
        ctx.check("association-explicit", f"{inst.path}.{port} has an association to change", item is not None,
                  "the port is not in the port map")
        assert item is not None
        ctx.editable(item.item_region_id, f"the '{port} => ...' association")
        rel, _, ae = ctx.span(item.open_region_id, "the association")
        _, ie, _ = ctx.span(item.close_region_id, "the association")
        ctx.add_edit(rel, ae, ie, " open", reason)
    elif item is not None and item.kind == "named":
        ctx.editable(item.item_region_id, f"the '.{port}(...)' connection")
        rel, _, oe = ctx.span(item.open_region_id, "the connection")
        _, cs, _ = ctx.span(item.close_region_id, "the connection")
        ctx.add_edit(rel, oe, cs, "", reason)
    elif item is not None:
        ctx.editable(item.item_region_id, f"the '.{port}' connection")
        rel, s, e = ctx.span(item.item_region_id, "the connection")
        ctx.add_edit(rel, s, e, f".{port}()", reason)
    else:  # connected implicitly by `.*`: an explicit empty item overrides it
        _append_item(ctx, inst, sx, f".{port}()", reason)
    ctx.affected += [inst.id, dest.id]
    ctx.expectations.append({"kind": "disconnected", "instance": inst.path, "port": port,
                             "destination": dest.path})
    ctx.notes.append(f"disconnect {inst.path}.{port}")



# ------------------------------------------------------------------ non-ANSI port lists
def _add_port_nonansi(ctx: PlanContext, d, ds, op: AddPort) -> None:
    """`module m(a, b);` + body `input a;`: the name joins the header list and a direction declaration follows the header."""
    ctx.valid_new_name(op.name, _taken_names(ctx, d), "port")
    ctx.valid_type(op.type)
    ctx.check("nonansi-header", "the header port list is a list of plain names", bool(ds.port_items) and all(p.name for p in ds.port_items),
              "the non-ANSI header has port expressions (.ext(int) / concatenations): edit it by hand")
    ctx.check("one-port-per-module", f"no other operation of this plan adds a port to '{d.name}'", d.id not in ctx.port_appends,
              "plan one non-ANSI port addition per module at a time")
    ctx.pending_names.setdefault(d.id, set()).add(op.name)
    ctx.pending_ports.setdefault(d.id, {})[op.name] = (op.direction, op.width)
    reason = f"add {op.direction} port '{op.name}' to {d.name} (non-ANSI)"
    last = ds.port_items[-1]
    ctx.editable(last.item_region_id, f"the port list of '{d.name}'")
    rel, s, e = ctx.span(last.item_region_id, "the last port")
    _, cs, _ = ctx.span(ds.close_paren_region_id, "the port list")
    data = ctx.read(rel)
    ind = indent_of(data, s) if only_ws_before(data, s) else unit_indent(data)
    for a, b, text in item_append_edits(data, e, cs, op.name, ind):
        ctx.add_edit(rel, a, b, text, reason)
    ctx.port_appends[d.id] = {"mode": "nonansi", "index": len(ctx.edits) - 1}
    # the direction declaration: right after the header, like a new signal
    srel, _, se = ctx.span(ds.semi_region_id, "the module header terminator")
    sdata = ctx.read(srel)
    at = line_end(sdata, se) if rest_of_line_is_trivia(sdata, se) else se
    first = next((x for x in ds.declarations if x.statement_region_id), None)
    ind2 = unit_indent(sdata)
    if first is not None:
        _, fs, _ = ctx.span(first.statement_region_id, "a declaration")
        if only_ws_before(sdata, fs):
            ind2 = indent_of(sdata, fs)
    ctx.add_edit(srel, at, at, f"\n{ind2.decode()}{_decl(op.direction, op.type, op.width, op.name)};", reason)
    insts = ctx.instances_of(d)
    ctx.affected += [d.id, *[i.id for i in insts]]
    ctx.expectations.append({"kind": "port_added", "module": d.name, "name": op.name,
                             "direction": op.direction, "width": op.width, "type": op.type.split()[0]})
    ctx.notes.append(f"add {_decl(op.direction, op.type, op.width, op.name)} to {d.name} (non-ANSI: header list + declaration)")


def _remove_port_nonansi(ctx: PlanContext, d, ds, op: RemovePort) -> None:
    names = [p.name for p in ds.port_items]
    ctx.check("port-exists", f"port '{op.name}' exists in '{d.name}'", op.name in names, f"no port '{op.name}'.{ctx.suggest(op.name, names)}")
    _check_no_refs(ctx, d, ds, op.name, "port")
    idx = names.index(op.name)
    spans = _items_spans(ctx, [p.item_region_id for p in ds.port_items], "a port")
    rel = spans[0][0]
    ctx.editable(ds.port_items[idx].item_region_id, f"port '{op.name}'")
    data = ctx.read(rel)
    for a, b in removal_span_for_list_item(data, [(s, e) for _, s, e in spans], idx):
        ctx.add_edit(rel, a, b, "", f"remove port '{op.name}' of {d.name} from the header")
    # every body declaration of the name (`input a;` and a possible `logic a;`)
    hit = False
    for decl in ds.declarations:
        dn = [y.name for y in decl.declarators]
        if op.name not in dn or decl.statement_region_id is None:
            continue
        hit = True
        drel, s, e = ctx.span(decl.statement_region_id, "a declaration")
        ddata = ctx.read(drel)
        if len(dn) == 1:
            sp = removal_span_for_list_item(ddata, [(s, e)], 0)
        else:
            dsp = [ctx.span(y.region_id, "a declarator") for y in decl.declarators]
            sp = removal_span_for_list_item(ddata, [(a, b) for _, a, b in dsp], dn.index(op.name))
        for a, b in sp:
            ctx.add_edit(drel, a, b, "", f"remove the declaration of '{op.name}'")
    ctx.check("port-declared", f"the body declares port '{op.name}'", hit, "no direction declaration found for the port")
    ctx.affected += [d.id]
    ctx.expectations.append({"kind": "port_removed", "module": d.name, "name": op.name})
    ctx.notes.append(f"remove port '{op.name}' from {d.name} (non-ANSI: header list + declaration) and its bindings")
