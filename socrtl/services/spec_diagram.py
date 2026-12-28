"""Block diagrams for the spec, drawn the way a designer would: one arrow per pair of blocks (thick = bus), numbered
repeats stacked, colour by function, inputs left and outputs right, clock / reset wiring left out."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from socrtl.model.schema import DesignModel
from socrtl.services.query_service.schematic import SchGraph, scope_graph

_W, _H, _GAPX, _GAPY = 190, 64, 120, 34
_COLORS = (("#fde9d9", r"fifo|mem|ram|cache|buf|store"), ("#e7dcf5", r"arb|sched|ctrl|ctl|seq|fsm|pm"),
           ("#dcefd9", r"reg|csr|cfg|apb|host"), ("#fbdcdc", r"axi|bus|noc|bif|ifc|interface|bridge"))
_DEFAULT = "#d8e8fb"
_CLKRST = re.compile(r"(^|[._])(a?rst|reset|clk|clock)[a-z0-9_]*(\[[^\]]*\])?$", re.I)


@dataclass
class Box:
    id: str
    title: str
    sub: str
    kind: str
    copies: int = 1
    layer: int = 0
    x: float = 0
    y: float = 0
    ids: list[str] = field(default_factory=list)


def _boxes(g: SchGraph) -> tuple[list[Box], dict[str, str]]:
    """Blocks of one level; siblings that differ only in a trailing number become one stacked box."""
    out: dict[str, Box] = {}
    of: dict[str, str] = {}
    for n in g.nodes:
        if n.kind in ("boundary", "const", "logic"):
            continue
        label = n.group_label or n.label
        base = re.sub(r"(_\d+|\[[^\]]*\])$", "", label)
        key = f"b:{base}"
        b = out.get(key)
        if b is None:
            out[key] = b = Box(key, label, n.definition or "", "instance", copies=0)
        else:
            b.title = base
        b.copies += max(1, n.group_size)
        b.ids.append(n.id)
        of[n.id] = key
    return list(out.values()), of


def _links(g: SchGraph, of: dict[str, str]) -> dict[tuple[str, str], list]:
    """(from, to) -> [signals, interface?, names]. The scope's own ports are split into an input and an output side;
    glue logic and constants are not drawn."""
    kinds = {n.id: n.kind for n in g.nodes}
    links: dict[tuple[str, str], list] = {}
    for e in g.edges:
        if kinds.get(e.source) in ("logic", "const") or kinds.get(e.target) in ("logic", "const"):
            continue
        a = "in" if kinds.get(e.source) == "boundary" else of.get(e.source)
        b = "out" if kinds.get(e.target) == "boundary" else of.get(e.target)
        if not a or not b or a == b:
            continue
        real = [s for s in e.signals if not _CLKRST.search(s.name)]
        if e.signals and not real:
            continue
        item = links.setdefault((a, b), [0, False, []])
        item[0] += len(real) or e.signal_count
        item[1] = item[1] or e.kind == "interface"
        item[2] += [s.name.rsplit(".", 1)[-1] for s in real[:3]]
    return links


def _layers(boxes: list[Box], links: dict) -> int:
    """Column of each block: longest path from the inputs; a link that would close a loop is ignored."""
    nxt: dict[str, list[str]] = {}
    for a, b in links:
        if a not in ("in", "out") and b not in ("in", "out"):
            nxt.setdefault(a, []).append(b)
    state: dict[str, int] = {}
    order: list[str] = []
    back: set[tuple[str, str]] = set()

    def visit(v: str) -> None:
        state[v] = 1
        for w in nxt.get(v, ()):
            if state.get(w) == 1:
                back.add((v, w))
            elif w not in state:
                visit(w)
        state[v] = 2
        order.append(v)

    for b in sorted(boxes, key=lambda b: ("in", b.id) not in links):
        if b.id not in state:
            visit(b.id)
    layer = {v: 1 for v in order}
    for v in reversed(order):
        for w in nxt.get(v, ()):
            if (v, w) not in back:
                layer[w] = max(layer[w], layer[v] + 1)
    for b in boxes:
        b.layer = layer.get(b.id, 1)
    return max((b.layer for b in boxes), default=1)


def _text(x: float, y: float, s: str, size: int = 13, weight: str = "400", fill: str = "#1a1a1a") -> str:
    s = s if len(s) <= 26 else s[:25] + "…"
    return (f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="middle">{html.escape(s)}</text>')


def draw(g: SchGraph, title: str) -> str:
    """One inline SVG for one level."""
    boxes, of = _boxes(g)
    if not boxes:
        return '<div class="empty">No sub-blocks at this level.</div>'
    links = _links(g, of)
    last = _layers(boxes, links) + 1
    columns: dict[int, list[Box]] = {}
    for b in boxes:
        columns.setdefault(b.layer, []).append(b)
    tallest = max(len(c) for c in columns.values())
    height = tallest * (_H + _GAPY) + 90
    for col, items in columns.items():
        items.sort(key=lambda b: (b.title, b.id))
        top = 40 + (tallest - len(items)) * (_H + _GAPY) / 2
        for n, b in enumerate(items):
            b.x, b.y = 70 + _GAPX + (col - 1) * (_W + _GAPX), top + n * (_H + _GAPY)
    width = 70 + _GAPX + (last - 1) * (_W + _GAPX) + 70
    by_id = {b.id: b for b in boxes}

    def side(key: str, x: float) -> Box:
        return Box(key, "Inputs" if key == "in" else "Outputs", "", "port", x=x, y=30)

    ends = {"in": side("in", 20), "out": side("out", width - 70)}
    out = [f'<svg viewBox="0 0 {width:.0f} {height:.0f}" style="width:100%;max-width:{width:.0f}px;height:auto" '
           f'role="img" aria-label="{html.escape(title)}"><defs><marker id="sa" viewBox="0 0 10 10" refX="9" refY="5" '
           'markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" '
           'fill="#475569"/></marker></defs>']
    for key, e in ends.items():
        out.append(f'<rect x="{e.x:.0f}" y="30" width="50" height="{height - 60:.0f}" rx="4" fill="#eef2f7" stroke="#64748b"/>')
        out.append(f'<text transform="translate({e.x + 30:.0f} {height / 2:.0f}) rotate(-90)" font-size="13" '
                   f'text-anchor="middle">{e.title}</text>')
    used: dict[tuple[str, str], int] = {}

    def port(box: str, way: str) -> int:
        used[(box, way)] = used.get((box, way), 0) + 1
        return used[(box, way)]

    total: dict[tuple[str, str], int] = {}
    for a, b in links:
        total[(a, "o")] = total.get((a, "o"), 0) + 1
        total[(b, "i")] = total.get((b, "i"), 0) + 1
    lanes: dict[int, int] = {}
    bottom = 0
    for (a, b), (count, iface, names) in sorted(links.items()):
        s, t = by_id.get(a) or ends[a], by_id.get(b) or ends[b]
        ys = (s.y + _H * port(a, "o") / (total[(a, "o")] + 1)) if s.kind != "port" else None
        yt = (t.y + _H * port(b, "i") / (total[(b, "i")] + 1)) if t.kind != "port" else None
        ys = yt if ys is None else ys
        yt = ys if yt is None else yt
        x1, x2 = s.x + (50 if s.kind == "port" else _W), t.x
        gap = s.layer if s.kind != "port" else 0
        lanes[gap] = lanes.get(gap, 0) + 1
        mid = x1 + 14 + (lanes[gap] * 11) % (_GAPX - 34)
        if t.kind != "port" and s.kind != "port" and t.layer != s.layer + 1:   # skips a column or goes back
            bottom += 1
            low = height - 34 + bottom * 9
            d = f"M{x1:.0f} {ys:.0f}H{mid:.0f}V{low:.0f}H{x2 - 18:.0f}V{yt:.0f}H{x2:.0f}"
        else:
            d = f"M{x1:.0f} {ys:.0f}H{mid:.0f}V{yt:.0f}H{x2:.0f}"
        wide = 5 if iface or count >= 16 else 3 if count >= 4 else 1.4
        tip = html.escape(f"{count} signal(s): " + ", ".join(names[:8]))
        out.append(f'<path d="{d}" fill="none" stroke="#64748b" stroke-width="{wide}" marker-end="url(#sa)">'
                   f'<title>{tip}</title></path>')
        if count > 1:
            out.append(_text(x2 - 24, yt - 4, str(count), 10, fill="#475569"))
    for b in boxes:
        color = next((c for c, pat in _COLORS if re.search(pat, f"{b.title} {b.sub}", re.I)), _DEFAULT)
        for n in range(min(b.copies, 3) - 1, 0, -1):
            out.append(f'<rect x="{b.x + n * 6:.0f}" y="{b.y - n * 6:.0f}" width="{_W}" height="{_H}" rx="6" '
                       f'fill="{color}" stroke="#334155" stroke-dasharray="4 3"/>')
        out.append(f'<rect x="{b.x:.0f}" y="{b.y:.0f}" width="{_W}" height="{_H}" rx="6" fill="{color}" stroke="#334155"/>')
        name = re.sub(r"^(u|i)_", "", b.title) + (f"  ×{b.copies}" if b.copies > 1 else "")
        out.append(_text(b.x + _W / 2, b.y + 28, name, 14, "600"))
        out.append(_text(b.x + _W / 2, b.y + 48, b.sub, 11, fill="#475569"))
    extra = bottom * 9
    out[0] = out[0].replace(f'viewBox="0 0 {width:.0f} {height:.0f}"', f'viewBox="0 0 {width:.0f} {height + extra:.0f}"')
    return "".join(out) + "</svg>"


def diagrams(model: DesignModel, scope: str, max_sub: int = 12) -> str:
    """The block itself, then one diagram for each direct sub-block that has blocks of its own."""
    parents = {i.parent_id for i in model.instances}
    top = next((i for i in model.instances if i.path == scope), None)
    if top is None:
        return '<div class="empty">The instance of this spec is not in the design.</div>'
    kids = [i for i in model.instances if i.parent_id == top.id and i.id in parents]
    out, seen = [], set()
    for inst in [top, *kids]:
        if inst.definition_id in seen or len(seen) > max_sub:
            continue
        seen.add(inst.definition_id)
        g = scope_graph(model, inst.path, (), 400, True, False, active_findings=())
        out.append(f"<h3>{html.escape(inst.name)} ({html.escape(inst.definition_name)})</h3>"
                   + draw(g, inst.path))
    return "".join(out) + ('<p class="empty">Line width shows bus size, the number is the signal count, stacked boxes are '
                           "repeated blocks. Clock, reset, constants and glue logic are not drawn.</p>")