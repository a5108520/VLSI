"""External boundary of a selected set of sibling instances, and the generated wrapper around them.

The boundary is DERIVED from the semantic connectivity cut, never invented:

  INTERNAL   a net only the selected instances use           -> a wire inside the wrapper
  INBOUND    a net that comes from outside / is a parent input -> an input port of the wrapper
  OUTBOUND   a net a selected output drives that others use    -> an output port of the wrapper

External inputs are never tied automatically: the engineer decides per net (EXPOSE_AS_PORT is the default,
EXPLICIT_TIE needs a constant, EXCLUDE leaves the pins open). A binding that is an expression (`{a, b}`, `a & b`,
`{4{en}}`, `{1'b0, sig}`, `bus[i +: 8]`) is kept VERBATIM inside the wrapper: every signal of the parent it names becomes
a boundary net of its own (a port with the same name, or an internal wire), so the text stays valid. Pure constant
expressions (`{4{1'b0}}`, `~1'b0`, `{2'b01, 2'b10}`) stay verbatim with no boundary net. When a selected output drives a
constant slice of a bus that external logic also drives, a dedicated slice port carries only the selected slice so no
multi-driver contention is introduced.
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field

from socrtl.model.schema import DesignModel, Endpoint, EndpointKind, Instance, PortDirection
from socrtl.services.query_service.portgroups import port_group

from .models import BoundaryAction, BoundaryItem, GeneratedSource

_NAME = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*(\[[^\]]*\])?\s*$")
_NAME_SELS = re.compile(r"^\s*([A-Za-z_][\w$]*)((?:\s*\[[^\]]*\])*)\s*$")
_MULTI_SELECT = re.compile(r"^\s*[A-Za-z_][\w$]*(?:\s*\[[^\]]*\])+\s*$")
_CONST = re.compile(r"^\s*(\d+)?'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+\s*$|^\s*'[01xXzZ]\s*$|^\s*\d+\s*$")
_SV_COMMENT = re.compile(r"/\*[\s\S]*?\*/|//[^\r\n]*")
_SV_TRIVIA = re.compile(r"(?:\s+|/\*[\s\S]*?\*/|//[^\r\n]*)*")
_SV_CAST_KEYWORDS = frozenset({
    "signed", "unsigned", "logic", "bit", "reg", "wire",
    "int", "integer", "byte", "shortint", "longint", "shortreal", "real",
})
_SV_EXPR_TOK = re.compile(
    r"(?P<bcomment>/\*[\s\S]*?\*/)"
    r"|(?P<lcomment>//[^\r\n]*)"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\")"
    r"|(?P<num>\d[\d_]*\s*'[sS]?[bBoOdDhH]\s*[0-9a-fA-FxXzZ_?]+"
    r"|'[sS]?[bBoOdDhH]\s*[0-9a-fA-FxXzZ_?]+"
    r"|'[01xXzZ]"
    r"|\d[\d_]*(?:\.\d[\d_]*)?[eE][+-]?\d[\d_]*"
    r"|\d[\d_]*\.\d[\d_]*"
    r"|\d[\d_]*)"
    r"|(?P<escaped>\\[^\s]+)"
    r"|(?P<macro>`[A-Za-z_][\w$]*)"
    r"|(?P<sysfn>\$[A-Za-z_][\w$]*)"
    r"|(?P<scoped>[A-Za-z_][\w$]*(?:\s*::\s*[A-Za-z_][\w$]*)+)"
    r"|(?P<hier>[A-Za-z_][\w$]*(?:\s*\.\s*[A-Za-z_][\w$]*)+|\.\s*[A-Za-z_][\w$]*)"
    r"|(?P<ident>[A-Za-z_][\w$]*)"
)
_SV_INT_LIT = re.compile(r"(\d[\d_]*)?\s*'[sS]?([bBoOdDhH])\s*([0-9a-fA-F_]+)")


def _strip_comments(text: str) -> str:
    return _SV_COMMENT.sub(" ", text)


def _drop_line_comments(text: str) -> str:
    if "//" not in text:
        return text
    out: list[str] = []
    pos = 0
    for mo in _SV_EXPR_TOK.finditer(text):
        out.append(text[pos:mo.start()])
        pos = mo.end()
        if mo.lastgroup != "lcomment":
            out.append(mo.group(0))
    out.append(text[pos:])
    return "".join(out).strip()


def _next_non_trivia(text: str, pos: int) -> str:
    m = _SV_TRIVIA.match(text, pos)
    idx = m.end() if m else pos
    return text[idx] if idx < len(text) else ""


def _extract_bracket_span(text: str, pos: int) -> tuple[int, int] | None:
    """Starting at ``pos`` (after an identifier), return ``(start, end_exclusive)`` of the immediate ``[...]``."""
    m = _SV_TRIVIA.match(text, pos)
    start = m.end() if m else pos
    if start >= len(text) or text[start] != "[":
        return None
    depth = 0
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end_c = text.find("*/", i + 2)
            i = n if end_c < 0 else end_c + 2
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl < 0 else nl + 1
            continue
        if ch == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                else:
                    i += 1
            i += 1
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return start, i + 1
        i += 1
    return None


def _balanced_wrap(text: str, open_ch: str, close_ch: str) -> bool:
    """True when ``text`` (ignoring comments) starts with ``open_ch``, ends with ``close_ch``,
    and the opening delimiter matches the final closing delimiter."""
    s = _strip_comments(text).strip()
    if len(s) < 2 or s[0] != open_ch or s[-1] != close_ch:
        return False
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0 and i != len(s) - 1:
                return False
            if depth < 0:
                return False
    return depth == 0


def _is_atomic_sv_expr(text: str) -> bool:
    """True when ``text`` needs no extra parentheses when substituted inside an enclosing SV expression."""
    s = _strip_comments(text).strip()
    return (bool(_NAME.match(s)) or bool(_MULTI_SELECT.match(s)) or bool(_CONST.match(s))
            or _balanced_wrap(s, "(", ")") or _balanced_wrap(s, "{", "}"))


def _is_lvalue_sv_expr(text: str) -> bool:
    """True when ``text`` is a net-lvalue binding shape (empty, name/select, or concatenation)."""
    s = _strip_comments(text).strip()
    return s == "" or bool(_NAME.match(s)) or bool(_MULTI_SELECT.match(s)) or _balanced_wrap(s, "{", "}")


def _is_pure_const_expr(text: str) -> bool:
    """True when ``text`` is a non-empty constant expression containing no signal/parameter identifiers."""
    s = _strip_comments(text).strip()
    if not s:
        return False
    if _CONST.match(s):
        return True
    has_token = False
    for mo in _SV_EXPR_TOK.finditer(text):
        kind = mo.lastgroup
        if kind in ("bcomment", "lcomment"):
            continue
        if kind in ("num", "string", "sysfn", "scoped"):
            has_token = True
            continue
        if kind == "ident":
            nm = mo.group(0)
            nxt = _next_non_trivia(text, mo.end())
            if (nm in _SV_CAST_KEYWORDS and nxt == "'") or (nm == "default" and nxt == ":"):
                continue
            return False
        # hier, escaped, macro -> not a pure constant expression
        return False
    return has_token


def _eval_const_int(expr: str) -> int | None:
    """Safely evaluate a constant integer expression (e.g. ``15``, ``(8)-1``, ``(8)/2-1``)."""
    s = _strip_comments(expr).strip()
    if not s:
        return None
    bases = {"b": 2, "o": 8, "d": 10, "h": 16}

    def _lit(mo: re.Match[str]) -> str:
        val = int(mo.group(3).replace("_", ""), bases[mo.group(2).lower()])
        return str(val)

    s = _SV_INT_LIT.sub(_lit, s)
    s = re.sub(r"(?<!/)/(?!/)", "//", s)
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None

    def _ev(node: ast.AST) -> int | None:
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return int(node.value)
        if isinstance(node, ast.UnaryOp):
            v = _ev(node.operand)
            if v is None:
                return None
            if isinstance(node.op, ast.UAdd):
                return +v
            if isinstance(node.op, ast.USub):
                return -v
            return None
        if isinstance(node, ast.BinOp):
            l_, r_ = _ev(node.left), _ev(node.right)
            if l_ is None or r_ is None:
                return None
            if isinstance(node.op, ast.Add):
                return l_ + r_
            if isinstance(node.op, ast.Sub):
                return l_ - r_
            if isinstance(node.op, ast.Mult):
                return l_ * r_
            if isinstance(node.op, ast.FloorDiv) and r_ != 0:
                return l_ // r_
            return None
        return None

    return _ev(tree)


def _split_top_level(text: str, sep: str) -> tuple[str, str] | None:
    """Split ``text`` on the first occurrence of ``sep`` at parenthesis/bracket/brace depth 0."""
    depth = 0
    i = 0
    n = len(text)
    k = len(sep)
    while i <= n - k:
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and text[i:i + k] == sep:
            return text[:i], text[i + k:]
        i += 1
    return None


def _parse_const_slice(inner_bracket: str) -> tuple[int, int, bool] | None:
    """Parse ``3:0``, ``5``, ``2 +: 4``, or ``7 -: 4`` into ``(hi, lo, is_single_bit)`` with ``hi >= lo``."""
    s = _strip_comments(inner_bracket).strip()
    if not s:
        return None
    if (parts := _split_top_level(s, "+:")) is not None:
        b, w = _eval_const_int(parts[0]), _eval_const_int(parts[1])
        if b is not None and w is not None and w > 0:
            return b + w - 1, b, False
        return None
    if (parts := _split_top_level(s, "-:")) is not None:
        b, w = _eval_const_int(parts[0]), _eval_const_int(parts[1])
        if b is not None and w is not None and w > 0:
            return b, b - w + 1, False
        return None
    if (parts := _split_top_level(s, ":")) is not None:
        hi, lo = _eval_const_int(parts[0]), _eval_const_int(parts[1])
        if hi is not None and lo is not None and hi >= lo:
            return hi, lo, False
        return None
    k = _eval_const_int(s)
    if k is not None:
        return k, k, True
    return None


def _fold_const_slice(outer_expr: str, port_ep: Endpoint | None, parent_base_ep: Endpoint | None,
                      child_bracket: str) -> str | None:
    """Fold ``outer_expr`` (e.g. ``bus[15:8]``) + ``child_bracket`` (e.g. ``[3:0]`` or ``[2 +: 4]``) -> ``bus[11:8]``.
    Returns ``None`` whenever folding cannot be proven bit-exact (e.g. dynamic, 2D, ascending, or width-mismatched)."""
    om = _NAME.match(outer_expr)
    if om is None or not om.group(2):
        return None
    if parent_base_ep is None or parent_base_ep.descending is not True or parent_base_ep.unpacked:
        return None
    if (port_ep is None or port_ep.descending is not True or port_ep.unpacked
            or port_ep.msb is None or port_ep.lsb is None or port_ep.msb < port_ep.lsb):
        return None
    oslice = _parse_const_slice(om.group(2)[1:-1])
    if oslice is None or oslice[2]:  # single element select (e.g. arr[0]) may be 2D; do not fold
        return None
    b_hi, b_lo, _ = oslice
    if (b_hi - b_lo + 1) != (port_ep.msb - port_ep.lsb + 1):
        return None
    if not (child_bracket.startswith("[") and child_bracket.endswith("]")):
        return None
    cslice = _parse_const_slice(child_bracket[1:-1])
    if cslice is None:
        return None
    c_hi, c_lo, is_bit = cslice
    if not (port_ep.lsb <= c_lo <= c_hi <= port_ep.msb):
        return None
    new_hi = b_lo + (c_hi - port_ep.lsb)
    new_lo = b_lo + (c_lo - port_ep.lsb)
    if not (b_lo <= new_lo <= new_hi <= b_hi):
        return None
    base = om.group(1)
    return f"{base}[{new_lo}]" if is_bit else f"{base}[{new_hi}:{new_lo}]"


def _expr_signal_names(text: str, parent_path: str, ep_by_path: dict[str, Endpoint]) -> tuple[list[str], list[str]]:
    """Return ``(parent_signals, unknown_refs)`` referenced by SV expression ``text``."""
    sigs: list[str] = []
    seen_s: set[str] = set()
    unknowns: list[str] = []
    seen_u: set[str] = set()
    for mo in _SV_EXPR_TOK.finditer(text):
        kind = mo.lastgroup
        if kind in ("bcomment", "lcomment", "string", "num", "macro", "sysfn", "scoped"):
            continue
        tok = mo.group(0)
        if kind in ("hier", "escaped"):
            if tok not in seen_u:
                seen_u.add(tok)
                unknowns.append(tok)
            continue
        assert kind == "ident"
        nxt = _next_non_trivia(text, mo.end())
        if (tok in _SV_CAST_KEYWORDS and nxt == "'") or (tok == "default" and nxt == ":"):
            continue
        if f"{parent_path}.{tok}" in ep_by_path:
            if tok not in seen_s:
                seen_s.add(tok)
                sigs.append(tok)
        elif tok not in seen_u:
            seen_u.add(tok)
            unknowns.append(tok)
    return sigs, unknowns


@dataclass
class Boundary:
    items: list[BoundaryItem]
    blockers: list[str]
    warnings: list[str]
    instances: list[Instance]
    parent: Instance | None
    parent_binds: dict[str, str] = field(default_factory=dict)  # port_name -> parent expr when != net (e.g. bus[3:0])
    pin_rewrites: dict[str, str] = field(default_factory=dict)  # ep.path -> rewritten binding text inside wrapper/moved inst


def _kind(name: str, direction: str) -> str:
    g = port_group(name, direction)
    return {"Clock/Reset": "reset" if re.search(r"rst|reset", name.lower()) else "clock", "DFT": "dft",
            "Interrupts": "interrupt", "Interfaces": "interface"}.get(g, "signal")


def extract_boundary(model: DesignModel, roots: list[Instance],
                     actions: dict[str, dict[str, str]] | None = None) -> Boundary:
    actions = actions or {}
    blockers: list[str] = []
    warnings: list[str] = []
    insts = {i.id: i for i in model.instances}
    parents = {i.parent_id for i in roots}
    if len(parents) != 1 or None in parents:
        blockers.append("the selected instances must all be children of the same module to be wrapped "
                        f"(found parents: {sorted(str(insts[p].path) if p else 'none' for p in parents)})")
        return Boundary([], blockers, warnings, roots, None)
    P = insts[next(iter(parents))]  # type: ignore[arg-type]
    ep_by_path = {e.path: e for e in model.endpoints}
    ep_by_id = {e.id: e for e in model.endpoints}
    expr = {x.id: x.text for x in model.expressions}
    conns = {c.id: c for c in model.port_connections}
    sel_ids = {r.id for r in roots}

    # every other instance of the parent: which nets (by name) do their bindings mention?
    other_users: dict[str, list[str]] = {}
    for i in model.instances:
        if i.parent_id == P.id and i.id not in sel_ids:
            for c in model.port_connections:
                if c.instance_id == i.id and c.expression_id:
                    sig_names, _ = _expr_signal_names(expr[c.expression_id], P.path, ep_by_path)
                    for name in sig_names:
                        other_users.setdefault(name, []).append(f"{i.path}.{c.port_name}")
    # logic inside the parent (assignments / procedures) that touches a net, plus any external drivers of a net
    logic_users: dict[str, list[str]] = {}
    ext_driven_nets: set[str] = set()
    for e in model.edges:
        tgt = ep_by_id.get(e.target_id)
        if tgt is not None and tgt.instance_id == P.id and tgt.kind != EndpointKind.CONSTANT:
            if e.binding_id and "/conn:" in e.binding_id:
                if e.binding_id.split("/conn:", 1)[0] not in sel_ids:
                    ext_driven_nets.add(tgt.name)
            else:
                ext_driven_nets.add(tgt.name)
        if e.binding_id and not ("/conn:" in e.binding_id) and e.binding_id.split("/")[0] == P.id:
            for end in (e.source_id, e.target_id):
                ep = ep_by_id.get(end)
                if ep is not None and ep.instance_id == P.id and ep.kind != EndpointKind.CONSTANT:
                    logic_users.setdefault(ep.name, []).append(f"logic in {P.path}")

    nets: dict[str, dict] = {}
    pin_bind: dict[str, str] = {}
    expr_bound: set[str] = set()  # nets named inside an expression binding: kept verbatim, so never renamed / tied
    for r in roots:
        for ep in sorted((e for e in model.endpoints if e.instance_id == r.id and e.kind == EndpointKind.PORT), key=lambda e: e.path):
            c = conns.get(f"{r.id}/conn:{ep.name}")
            text = expr.get(c.expression_id) if c and c.expression_id else None
            if text is None:
                continue
            if ep.direction in (PortDirection.INTERFACE,):
                blockers.append(f"{ep.path} is an interface port: interface boundaries are NOT IMPLEMENTED")
                continue
            if _is_pure_const_expr(text):
                continue  # a constant tie / pure constant expression is part of the original instantiation: it stays
            names, unknowns = _expr_signal_names(text, P.path, ep_by_path)
            if not names:
                blockers.append(f"{ep.path} is bound to '{text}', which names no signal of {P.path}")
                continue
            # Plain single-signal reference (including constant 1D/multi-D selects like bus[3:0], arr[0][3:0], bus[7 -: 4])
            ms = _NAME_SELS.match(_strip_comments(text))
            is_simple_ref = (ms is not None and len(names) == 1 and names[0] == ms.group(1) and not unknowns)
            if not is_simple_ref:
                expr_bound.update(names)
            for name in names:
                net = ep_by_path.get(f"{P.path}.{name}")
                if net is None:
                    blockers.append(f"{ep.path} is bound to '{name}', which is not a signal of {P.path}")
                    continue
                d = nets.setdefault(name, {"pins": [], "out_pins": [], "in_pins": [], "dirs": set(),
                                           "width": net.width or 1, "is_port": net.kind == EndpointKind.PORT,
                                           "port_dir": net.direction})
                d["pins"].append(ep.path)
                pdir_val = ep.direction.value if ep.direction else "inout"
                d["dirs"].add(pdir_val)
                if pdir_val == "output":
                    d["out_pins"].append((ep.path, text))
                elif pdir_val == "input":
                    d["in_pins"].append(ep.path)
            pin_bind[ep.path] = text

    parent_binds: dict[str, str] = {}
    pin_rewrites: dict[str, str] = {}
    used_port_names: set[str] = set(nets) | {e.name for e in model.endpoints if e.instance_id == P.id}

    def _alloc_slice_port(base: str, hi: int, lo: int, is_bit: bool) -> str:
        cand = f"{base}_{lo}" if is_bit else f"{base}_{hi}_{lo}"
        if cand not in used_port_names:
            used_port_names.add(cand)
            return cand
        idx = 1
        while f"{cand}_o{idx}" in used_port_names:
            idx += 1
        out = f"{cand}_o{idx}"
        used_port_names.add(out)
        return out

    def _try_split_bus(name: str, out_pins: list[tuple[str, str]]) -> tuple[dict[str, dict], dict[str, str]] | None:
        """Split constant slices of ``name`` driven by selected outputs into dedicated slice ports."""
        slice_ports: dict[tuple[int, int, bool], str] = {}
        port_info: dict[str, dict] = {}
        rewrites: dict[str, str] = {}
        for ep_path, text in out_pins:
            out_parts: list[str] = []
            pos = 0
            matched_any = False
            for mo in _SV_EXPR_TOK.finditer(text):
                if mo.lastgroup != "ident" or mo.group(0) != name:
                    continue
                span = _extract_bracket_span(text, mo.end())
                if span is None or _next_non_trivia(text, span[1]) == "[":
                    return None
                bs, be = span
                parsed = _parse_const_slice(text[bs + 1:be - 1])
                if parsed is None:
                    return None
                hi, lo, is_bit = parsed
                key = (hi, lo, is_bit)
                sp = slice_ports.get(key)
                if sp is None:
                    sp = _alloc_slice_port(name, hi, lo, is_bit)
                    slice_ports[key] = sp
                    pexpr = f"{name}[{lo}]" if is_bit else f"{name}[{hi}:{lo}]"
                    port_info[sp] = {"width": hi - lo + 1, "pins": [], "parent_expr": pexpr}
                port_info[sp]["pins"].append(ep_path)
                out_parts.append(text[pos:mo.start()])
                out_parts.append(sp)
                pos = be
                matched_any = True
            if not matched_any:
                return None
            out_parts.append(text[pos:])
            rewrites[ep_path] = "".join(out_parts).strip()
        return port_info, rewrites

    items: list[BoundaryItem] = []

    def _add_item(name: str, direction: str, width: int, pins: list[str], users: list[str], is_expr_bound: bool) -> None:
        a = actions.get(name, {})
        if direction == "INTERNAL" and a.get("expose"):
            direction = "OUTBOUND"      # a net only the group uses, promoted to an output port of the new module
        action = BoundaryAction(a["action"]) if a.get("action") else BoundaryAction.EXPOSE_AS_PORT
        item = BoundaryItem(net=name, direction=direction, width=width, pins=sorted(set(pins)), external_users=users,
                            port_name=a.get("port") or (None if direction == "INTERNAL" else name), action=action,
                            tie_value=a.get("tie"), kind=_kind(name, "input" if direction == "INBOUND" else "output"))
        if direction == "INTERNAL" and action != BoundaryAction.EXPOSE_AS_PORT:
            blockers.append(f"net '{name}' is internal: there is nothing to {action.value.lower()}")
        if is_expr_bound and (action != BoundaryAction.EXPOSE_AS_PORT or (item.port_name not in (None, name))):
            blockers.append(f"net '{name}' is used inside an expression binding: it can only be exposed under its own name")
        if action in (BoundaryAction.KEEP_INTERFACE, BoundaryAction.BLACKBOX_BOUNDARY):
            blockers.append(f"boundary action {action.value} for '{name}' is NOT IMPLEMENTED")
        if action == BoundaryAction.EXPLICIT_TIE:
            if direction != "INBOUND":
                blockers.append(f"EXPLICIT_TIE applies to inbound nets only ('{name}' is {direction})")
            elif not item.tie_value or not _is_pure_const_expr(item.tie_value):
                blockers.append(f"EXPLICIT_TIE of '{name}' needs a constant (e.g. 1'b0), got {item.tie_value!r}")
        items.append(item)

    for name in sorted(nets):
        d = nets[name]
        users = sorted({*other_users.get(name, []), *logic_users.get(name, [])})
        if d["is_port"]:
            users = sorted({*users, f"port {name} of {P.path}"})
        outs = "output" in d["dirs"]
        # Split-slice bus: selected output(s) drive constant slice(s) while external logic also drives other bits of the bus
        if outs and name in ext_driven_nets and "inout" not in d["dirs"] and d["out_pins"]:
            split = _try_split_bus(name, d["out_pins"])
            if split is not None:
                port_info, rewrites = split
                pin_rewrites.update(rewrites)
                for sp, info in sorted(port_info.items()):
                    parent_binds[sp] = info["parent_expr"]
                    _add_item(sp, "OUTBOUND", info["width"], info["pins"], users, False)
                if d["in_pins"]:
                    _add_item(name, "INBOUND", d["width"], d["in_pins"], users, name in expr_bound)
                continue
        if "inout" in d["dirs"]:
            direction = "BIDIRECTIONAL"
        elif d["is_port"]:
            direction = "INBOUND" if d["port_dir"] == PortDirection.INPUT else "OUTBOUND"
        elif not users:
            direction = "INTERNAL" if outs else "INBOUND"
            if not outs:
                warnings.append(f"net '{name}' feeds the selected inputs but nothing drives it in {P.path}: exposed as an input")
        else:
            direction = "OUTBOUND" if outs else "INBOUND"
        _add_item(name, direction, d["width"], d["pins"], users, name in expr_bound)

    # two different nets must not claim one port name
    ports = [i.port_name for i in items if i.port_name and i.action == BoundaryAction.EXPOSE_AS_PORT and i.direction != "INTERNAL"]
    for dup in sorted({p for p in ports if ports.count(p) > 1}):
        blockers.append(f"two boundary nets map to the port name '{dup}'")
    return Boundary(items, blockers, warnings, roots, P, parent_binds=parent_binds, pin_rewrites=pin_rewrites)


def wrapper_name_for(roots: list[Instance]) -> str:
    return "_".join(r.name.split("[")[0] for r in sorted(roots, key=lambda r: r.path)) + "_export_top"


def build_wrapper(model: DesignModel, boundary: Boundary, name: str, rel_path: str) -> tuple[GeneratedSource | None, list[str]]:
    """The wrapper module text, or (None, blockers)."""
    if boundary.blockers or boundary.parent is None:
        return None, list(boundary.blockers)
    conns = {c.id: c for c in model.port_connections}
    expr = {x.id: x.text for x in model.expressions}
    syntax = {s.instance_id: s for s in model.instance_syntax}
    by_net = {b.net: b for b in boundary.items}
    ports: list[str] = []
    wires: list[str] = []
    ties: dict[str, str] = {}
    exclude: set[str] = set()
    for b in boundary.items:
        rng = f"[{b.width - 1}:0] " if b.width > 1 else ""
        if b.direction == "INTERNAL":
            wires.append(f"    logic {rng}{b.net};")
        elif b.action == BoundaryAction.EXPOSE_AS_PORT:
            d = "output" if b.direction == "OUTBOUND" else "input" if b.direction == "INBOUND" else "inout"
            ports.append(f"    {d} logic {rng}{b.port_name or b.net}")
        elif b.action == BoundaryAction.EXPLICIT_TIE:
            ties[b.net] = b.tie_value or ""
        elif b.action == BoundaryAction.EXCLUDE:
            exclude.add(b.net)
    body: list[str] = []
    problems: list[str] = []
    for r in sorted(boundary.instances, key=lambda r: r.path):
        sx = syntax.get(r.id)
        overridden = [p.name for p in (sx.param_items if sx else ()) if p.name]
        params = ", ".join(f".{n}({r.parameter_values[n]})" for n in overridden if n in r.parameter_values)
        head = f"{r.definition_name}{' #(' + params + ')' if params else ''} {r.name.split('[')[0]}"
        pins = []
        for ep in sorted((e for e in model.endpoints if e.instance_id == r.id and e.kind == EndpointKind.PORT), key=lambda e: e.path):
            c = conns.get(f"{r.id}/conn:{ep.name}")
            text = expr.get(c.expression_id) if c and c.expression_id else None
            if text is None:
                pins.append(f"        .{ep.name}()")
                continue
            text = boundary.pin_rewrites.get(ep.path, text)
            m = _NAME_SELS.match(_strip_comments(text))
            net = m.group(1) if m and not _is_pure_const_expr(text) else None
            if net in exclude:
                text = ""
            elif net in ties:
                if m and m.group(2):
                    problems.append(f"{ep.path}: EXPLICIT_TIE of a bit-select ('{text}') is not supported")
                text = ties[net]
            elif net and net in by_net and by_net[net].port_name not in (None, net) and by_net[net].direction != "INTERNAL":
                text = text.replace(net, by_net[net].port_name, 1)  # renamed port
            pins.append(f"        .{ep.name}({text})")
        body.append(f"    {head} (\n" + ",\n".join(pins) + "\n    );")
    if problems:
        return None, problems
    lines = [f"// Generated by SoC Builder: wrapper around {', '.join(r.path for r in sorted(boundary.instances, key=lambda r: r.path))}",
             "// The boundary was derived from the connectivity cut and reviewed; nothing was tied automatically."]
    head = f"module {name}" + (" (\n" + ",\n".join(ports) + "\n);" if ports else ";")
    text = "\n".join([*lines, head, *wires, "", *body, "endmodule", ""])
    h = hashlib.sha256(text.encode()).hexdigest()
    return GeneratedSource(generated_id=f"gen:{name}", kind="SUBSYSTEM_WRAPPER", module=name, rel_path=rel_path,
                           content=text, content_hash=h, semantic_object_ids=[r.id for r in boundary.instances]), []


def summarize(items: list[BoundaryItem]) -> dict[str, int]:
    out: dict[str, int] = {}
    for b in items:
        if b.direction != "INTERNAL":
            key = f"{b.kind}_{'in' if b.direction == 'INBOUND' else 'out'}"
            out[key] = out.get(key, 0) + 1
    return out
