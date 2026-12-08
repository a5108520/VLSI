"""VHDL planners: the same semantic operations as for SystemVerilog, written as VHDL text.

The anchors come from the GHDL frontend (its extended locations and scanner tokens, see ``frontends/ghdl``): the port
clause and each port declaration, the architecture's ``begin`` and each signal declaration, each association of a port
map, and every use of a port / signal. Nothing here parses VHDL: the planners only insert or delete text at those anchors,
and the result is re-compiled and checked like any other plan.

Supported: add / remove port (entity port clause; the associations of VHDL and SystemVerilog instances), add / remove /
rename signal (architecture declarative part), connect / reconnect / disconnect (``p => x`` / ``p => open`` in a port map).
Refused, with the reason: other types than the std_logic / numeric_std / integer family, ports declared together
(``a, b : in std_logic``) when one of them is removed, positional or partial associations, an instantiation without a port
map, and every other operation (generic maps, statements, ...).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .context import PlanContext
from .textutil import (
    indent_of,
    item_append_edits,
    line_start,
    only_ws_before,
    removal_span_for_list_item,
    unit_indent,
)

_MODE = {"input": "in", "output": "out", "inout": "inout"}
_SCALAR = {"std_logic": "std_logic_vector", "std_ulogic": "std_ulogic_vector", "bit": "bit_vector"}
_VECTOR = {"std_logic_vector", "std_ulogic_vector", "bit_vector", "signed", "unsigned"}
_INTS = {"integer": "0", "natural": "0", "positive": "1"}
TYPES_HELP = ("std_logic / std_ulogic / bit (a width > 1 makes the vector), std_logic_vector, std_ulogic_vector, "
              "bit_vector, signed, unsigned, integer, natural, positive, boolean (or logic = std_logic)")


@dataclass
class VType:
    text: str          # the subtype indication, e.g. std_logic_vector(7 downto 0)
    base: str          # what the compiled port / signal type starts with (the validation compares it)
    width: int         # the width the compiled model will show
    default: str | None  # a default value (input ports get one, so existing instances stay legal)


def vhdl_type(ctx: PlanContext, type_: str, width: int) -> VType:
    parts = type_.strip().lower().split()
    base = parts[0] if parts else "logic"
    sign = parts[1] if len(parts) > 1 else None
    if base in ("logic", "wire", "reg"):          # the SystemVerilog defaults of the operation models
        if sign in ("signed", "unsigned"):
            return VType(f"{sign}({width - 1} downto 0)", sign, width, "(others => '0')")
        ctx.check("type-syntax", f"type '{type_}' maps to a VHDL type", sign is None, f"use one of: {TYPES_HELP}")
        base = "std_logic"
    else:
        ctx.check("type-syntax", f"type '{type_}' is a supported VHDL type", sign is None and (
            base in _SCALAR or base in _VECTOR or base in _INTS or base == "boolean"), f"use one of: {TYPES_HELP}")
    if base in _SCALAR:
        if width == 1:
            return VType(base, base, 1, "'0'")
        return VType(f"{_SCALAR[base]}({width - 1} downto 0)", _SCALAR[base], width, "(others => '0')")
    if base in _VECTOR:
        return VType(f"{base}({width - 1} downto 0)", base, width, "(others => '0')")
    ctx.check("type-width", f"'{base}' takes no width", width == 1, f"{base} has its own range: leave the width at 1")
    if base == "boolean":
        return VType("boolean", "boolean", 1, "false")
    return VType(base, base, 32, _INTS[base])


_IEEE = "ieee.std_logic_1164"
_NEEDS = {"std_logic": [_IEEE], "std_logic_vector": [_IEEE], "std_ulogic": [_IEEE], "std_ulogic_vector": [_IEEE],
          "signed": [_IEEE, "ieee.numeric_std"], "unsigned": [_IEEE, "ieee.numeric_std"]}


def ensure_context(ctx: PlanContext, d, ds, t: VType) -> None:
    """The package of the new type must be visible: add the missing `library ieee;` / `use ieee.<pkg>.all;` lines just
    before the entity (the architecture sees the entity's context)."""
    have = set(ds.context) | ctx.vhdl_context.get(d.id, set())
    if "ieee.ieee_std_context" in have:
        have |= {_IEEE, "ieee.numeric_std"}
    missing = [p for p in _NEEDS.get(t.base, []) if p not in have]
    if not missing:
        return
    ctx.check("context-anchor", f"the context clause of '{d.name}' can be extended", ds.context_region_id is not None,
              f"{', '.join(missing)} is not visible and the entity's position is unknown: add `use {missing[0]}.all;`")
    ctx.editable(ds.context_region_id, f"the context clause of '{d.name}'")
    rel, s, _ = ctx.span(ds.context_region_id, "the entity keyword")
    data = ctx.read(rel)
    lines = ([] if "ieee" in have else ["library ieee;"]) + [f"use {p}.all;" for p in missing]
    at, sep = (line_start(data, s), "\n") if only_ws_before(data, s) else (s, " ")
    ctx.add_edit(rel, at, at, "".join(x + sep for x in lines), f"make {', '.join(missing)} visible in {d.name} (type {t.text})")
    ctx.vhdl_context.setdefault(d.id, set()).update(missing + ["ieee"])
    ctx.notes.append(f"add `{' '.join(lines)}` before entity {d.name}: {t.base} needs it")


def _taken(ctx: PlanContext, d) -> set[str]:
    from .operations import _taken_names

    return _taken_names(ctx, d)


# ----------------------------------------------------------------------------- ports
def plan_add_port(ctx: PlanContext, d, ds, op) -> None:
    ctx.valid_new_name(op.name, _taken(ctx, d), "port", vhdl=True)
    t = vhdl_type(ctx, op.type, op.width)
    ensure_context(ctx, d, ds, t)
    decl = f"{op.name} : {_MODE[op.direction]} {t.text}" + (f" := {t.default}" if op.direction == "input" and t.default else "")
    reason = f"add {op.direction} port '{op.name}' to {d.name}"
    ctx.pending_names.setdefault(d.id, set()).add(op.name)
    ctx.pending_ports.setdefault(d.id, {})[op.name] = (op.direction, t.width)
    prev = ctx.port_appends.get(d.id)
    if prev is not None:  # a second port for the same entity in this plan: extend the first insertion
        i = prev["index"]
        prev["decls"].append(decl)
        if prev["mode"] == "vhdl-none":
            ctx.replace_edit_text(i, _port_clause(prev["decls"], prev["ind"], prev["unit"]))
        elif prev["mode"] == "vhdl-inline":
            ctx.replace_edit_text(i, ctx.edits[i].replacement + f"; {decl}")
        else:
            ctx.replace_edit_text(i, ctx.edits[i].replacement + f";\n{prev['ind']}{decl}")
        ctx.edits[i] = ctx.edits[i].model_copy(update={"reason": ctx.edits[i].reason + f", '{op.name}'"})
    elif ds.ports_style == "none" or not ds.port_items:  # no port clause yet: one goes after the generics (or `is`)
        ctx.editable(ds.semi_region_id, f"the header of entity '{d.name}'")
        rel, _, at = ctx.span(ds.semi_region_id, "the end of the entity header")
        data = ctx.read(rel)
        _, ns, _ = ctx.span(ds.name_region_id, "the entity name")
        unit = unit_indent(data, b"  ").decode()
        ind = indent_of(data, ns).decode() + unit
        ctx.add_edit(rel, at, at, _port_clause([decl], ind, unit), reason)
        ctx.port_appends[d.id] = {"mode": "vhdl-none", "index": len(ctx.edits) - 1, "decls": [decl], "ind": ind, "unit": unit}
    else:
        last = ds.port_items[-1]
        ctx.editable(last.item_region_id, f"the last port of '{d.name}'")
        rel, s, e = ctx.span(last.item_region_id, "the last port")
        _, cs, _ = ctx.span(ds.close_paren_region_id, "the port clause")
        data = ctx.read(rel)
        ind = indent_of(data, s) if only_ws_before(data, s) else unit_indent(data)
        for a, b, text in item_append_edits(data, e, cs, decl, ind, sep=";"):
            ctx.add_edit(rel, a, b, text, reason)
        inline = ctx.edits[-1].replacement.startswith("; ")
        ctx.port_appends[d.id] = {"mode": "vhdl-inline" if inline else "vhdl-multiline", "index": len(ctx.edits) - 1,
                                  "decls": [decl], "ind": ind.decode()}
    insts = ctx.instances_of(d)
    ctx.affected += [d.id, *[i.id for i in insts]]
    ctx.expectations.append({"kind": "port_added", "module": d.name, "name": op.name.lower(),
                             "direction": op.direction, "width": t.width, "type": t.base})
    extra = f" (default {t.default}: the {len(insts)} existing instance(s) stay legal)" if op.direction == "input" and t.default and insts else ""
    ctx.notes.append(f"add port `{decl}` to entity {d.name}{extra}")


def _port_clause(decls: list[str], ind: str, unit: str) -> str:
    body = f";\n{ind}{unit}".join(decls)
    return f"\n{ind}port (\n{ind}{unit}{body}\n{ind});"


def plan_remove_port(ctx: PlanContext, d, ds, op) -> None:
    from .operations import _check_no_refs, _remove_port_bindings

    name = op.name.lower()
    names = [p.name for p in ds.port_items]
    ctx.check("port-exists", f"port '{op.name}' exists in '{d.name}'", name in names,
              f"no port '{op.name}'.{ctx.suggest(name, names)}")
    _check_no_refs(ctx, d, ds, name, "port")
    item = ds.port_items[names.index(name)]
    together = [p.name for p in ds.port_items if p.item_region_id == item.item_region_id]
    ctx.check("port-own-declaration", f"port '{op.name}' has its own declaration", len(together) == 1,
              f"'{op.name}' is declared together with {', '.join(x for x in together if x != name)} "
              f"(`{', '.join(together)} : ...`): split that declaration first")
    ctx.editable(item.item_region_id, f"port '{op.name}'")
    regions = list(dict.fromkeys(p.item_region_id for p in ds.port_items))
    spans = [ctx.span(r, "a port") for r in regions]
    rel = spans[0][0]
    data = ctx.read(rel)
    if len(regions) == 1:  # the only port: the whole `port ( ... );` clause goes
        ctx.editable(ds.header_region_id, f"the port clause of '{d.name}'")
        _, s, e = ctx.span(ds.header_region_id, "the port clause")
        cut = removal_span_for_list_item(data, [(s, e)], 0, sep=b";", vhdl=True)
    else:
        cut = removal_span_for_list_item(data, [(s, e) for _, s, e in spans], regions.index(item.item_region_id),
                                         sep=b";", vhdl=True)
    for a, b in cut:
        ctx.add_edit(rel, a, b, "", f"remove port '{op.name}' of {d.name}")
    _remove_port_bindings(ctx, d, op)


# ----------------------------------------------------------------------------- signals
def plan_add_signal(ctx: PlanContext, d, ds, op) -> None:
    ctx.valid_new_name(op.name, _taken(ctx, d), "signal", vhdl=True)
    t = vhdl_type(ctx, op.type, op.width)
    ensure_context(ctx, d, ds, t)
    ctx.pending_names.setdefault(d.id, set()).add(op.name)
    ctx.pending_signals.setdefault(d.id, {})[op.name] = t.width
    ctx.check("architecture", f"entity '{d.name}' has an architecture body", ds.begin_region_id is not None,
              "no architecture (or its `begin` is unknown): there is no place for a signal")
    ctx.editable(ds.begin_region_id, f"the architecture of '{d.name}'")
    rel, b, _ = ctx.span(ds.begin_region_id, "the architecture's begin")
    data = ctx.read(rel)
    decl = f"signal {op.name} : {t.text};"
    first = next((x for x in ds.declarations if x.statement_region_id), None)
    ind = None
    if first is not None:
        frel, fs, _ = ctx.span(first.statement_region_id, "a declaration")
        if frel == rel and only_ws_before(data, fs):
            ind = indent_of(data, fs)
    if ind is None:
        ind = indent_of(data, b) + unit_indent(data, b"  ")
    if only_ws_before(data, b):
        at, text = line_start(data, b), f"{ind.decode()}{decl}\n"
    else:  # `... is begin` on one line
        at, text = b, f"{decl} "
    ctx.add_edit(rel, at, at, text, f"add signal '{op.name}' to {d.name}")
    ctx.affected.append(d.id)
    ctx.expectations.append({"kind": "signal_added", "module": d.name, "name": op.name.lower(), "width": t.width,
                             "type": t.base})
    ctx.notes.append(f"declare `{decl}` in the architecture of {d.name}")


def plan_remove_signal(ctx: PlanContext, d, ds, op) -> None:
    from .operations import _check_no_refs

    name = op.name.lower()
    port_names = {p.name for p in ctx.model.ports if p.definition_id == d.id}
    ctx.check("not-a-port", f"'{op.name}' is a local signal, not a port", name not in port_names,
              f"'{op.name}' is a port; use remove_port")
    decl = next((x for x in ds.declarations if any(y.name == name for y in x.declarators)), None)
    local = sorted({y.name for x in ds.declarations for y in x.declarators})
    ctx.check("signal-exists", f"signal '{op.name}' is declared in the architecture of '{d.name}'", decl is not None,
              f"no signal declaration of '{op.name}' in the architecture's declarative part.{ctx.suggest(name, local)}")
    assert decl is not None
    _check_no_refs(ctx, d, ds, name, "signal")
    ctx.editable(decl.statement_region_id, f"the declaration of '{op.name}'")
    rel, s, e = ctx.span(decl.statement_region_id, "the declaration")
    data = ctx.read(rel)
    if len(decl.declarators) == 1:
        cut = removal_span_for_list_item(data, [(s, e)], 0, vhdl=True)
    else:  # `signal a, b : t;`: only the name and one comma
        dsp = [ctx.span(y.region_id, "a declarator") for y in decl.declarators]
        idx = next(i for i, y in enumerate(decl.declarators) if y.name == name)
        cut = removal_span_for_list_item(data, [(a, b) for _, a, b in dsp], idx, vhdl=True)
    for a, b in cut:
        ctx.add_edit(rel, a, b, "", f"remove signal '{op.name}' from {d.name}")
    ctx.affected.append(d.id)
    ctx.expectations.append({"kind": "signal_removed", "module": d.name, "name": name})
    ctx.notes.append(f"remove unused signal '{op.name}' from the architecture of {d.name}")


# ----------------------------------------------------------------------------- connection values
_SV_SIZED = re.compile(r"^(\d+)'[sS]?([bBoOdDhH])([0-9a-fA-F_]+)$")
_SV_FILL = re.compile(r"^'([01])$")
_V_CHAR = re.compile(r"^'([01])'$")
_V_STR = re.compile(r'^([bBxXoO]?)"([0-9a-fA-F_]+)"$')
_V_OTHERS = re.compile(r"^\(\s*others\s*=>\s*'([01])'\s*\)$", re.I)
VHDL_CONST = re.compile(r"""^(?:'[01]'|[bBxXoO]?"[0-9a-fA-F_]+"|\(\s*others\s*=>\s*'[01]'\s*\))$""", re.I)


def parse_constant(src: str) -> tuple[str | None, str | None, int | None]:
    """A constant written the SystemVerilog or the VHDL way -> (bits, fill bit, integer value): exactly one is set.
    None for all three = not a 0/1 constant this planner can write."""
    s = src.strip()
    m = _SV_SIZED.match(s)
    if m:
        w, base, digits = int(m.group(1)), m.group(2).lower(), m.group(3).replace("_", "")
        try:
            v = int(digits, {"b": 2, "o": 8, "d": 10, "h": 16}[base])
        except ValueError:
            return None, None, None
        return (format(v, f"0{w}b") if v < (1 << w) else None), None, None
    if _SV_FILL.match(s):
        return None, s[1], None
    if _V_CHAR.match(s):
        return s[1], None, None
    m = _V_STR.match(s)
    if m:
        base, digits = m.group(1).lower(), m.group(2).replace("_", "")
        try:
            if base == "x":
                return "".join(format(int(c, 16), "04b") for c in digits), None, None
            if base == "o":
                return "".join(format(int(c, 8), "03b") for c in digits), None, None
            return (digits if set(digits) <= {"0", "1"} else None), None, None
        except ValueError:
            return None, None, None
    m = _V_OTHERS.match(s)
    if m:
        return None, m.group(1), None
    if s.isdigit():
        return None, None, int(s)
    return None, None, None


def constant_text(ctx: PlanContext, src: str, width: int | None, type_text: str | None) -> tuple[str, int | None]:
    """The VHDL literal for ``src`` driving a port of ``width`` / ``type_text``: `'0'` for a std_logic, `"0101"` for a
    vector, a decimal for an integer port. Returns (text, width)."""
    bits, fill, value = parse_constant(src)
    ctx.check("constant-syntax", f"'{src}' is a 0/1 constant", (bits, fill, value) != (None, None, None),
              "write a constant as '0' / '1', \"0101\", x\"FF\", (others => '0'), or 8'hFF / 1'b0 / a decimal")
    tt = (type_text or "").lower()
    if tt.split("(")[0] in _INTS or tt.split("(")[0] == "integer":
        v = value if value is not None else int(bits, 2) if bits else (0 if fill == "0" else None)
        ctx.check("constant-integer", f"'{src}' is an integer value", v is not None, "an integer port takes a decimal value")
        return str(v), width
    w = width or (len(bits) if bits else None)
    ctx.check("constant-width", f"the width of '{src}' is known", w is not None,
              "the port's width is unknown: write the constant with all its bits (\"0101\")")
    assert w is not None
    if bits is None and fill is not None:
        bits = fill * w
    elif bits is None:
        ctx.check("constant-fits", f"{value} fits in {w} bit(s)", value is not None and value < (1 << w), f"{value} needs more than {w} bit(s)")
        bits = format(value, f"0{w}b")
    scalar = tt in ("std_logic", "std_ulogic", "bit") or (not tt and len(bits) == 1)  # no type yet: a port this plan adds
    if scalar and len(bits) == 1:
        return f"'{bits}'", 1
    return f'"{bits}"', len(bits)
