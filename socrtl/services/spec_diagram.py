"""Block diagrams for the spec, drawn the way a designer would: one arrow per pair of blocks (thick = bus), numbered
repeats stacked, colour by function, inputs left and outputs right, clock / reset wiring left out."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from socrtl.model.schema import DesignModel
from socrtl.services.logic_service.ir import Op
from socrtl.services.logic_service.service import logic_graph
from socrtl.services.query_service.schematic import SchGraph, scope_graph
from socrtl.services.spec_logic import anchor, drawn_instances, module_logic
from socrtl.services.spec_wires import wires

_W, _H, _GAPX, _GAPY = 190, 64, 210, 34
_COLORS = (("#fde9d9", r"fifo|mem|ram|cache|buf|store"), ("#e7dcf5", r"arb|sched|ctrl|ctl|seq|fsm|pm"),
           ("#dcefd9", r"reg|csr|cfg|apb|host"), ("#fbdcdc", r"axi|bus|noc|bif|ifc|interface|bridge"))
_DEFAULT = "#d8e8fb"
_MEANING = ("memory / buffer", "control / arbitration", "registers / configuration", "bus / interface")   # as _COLORS
MAX_BOXES = 16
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
    if len(out) > MAX_BOXES:   # too many to read: one stacked box per module
        merged: dict[str, Box] = {}
        for key, b in out.items():
            name = b.sub or b.title
            m = merged.get(name)
            if m is None:
                merged[name] = m = Box(f"m:{name}", name, b.sub, b.kind, copies=0)
            m.copies += b.copies
            m.ids += b.ids
            of.update({i: m.id for i in b.ids})
        return list(merged.values()), of
    return list(out.values()), of


def _links(g: SchGraph, of: dict[str, str], clocks: bool = False) -> dict[tuple[str, str], list]:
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
        real = [s for s in e.signals if clocks or not _CLKRST.search(s.name)]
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


def draw(g: SchGraph, title: str, linked: frozenset[str] = frozenset(), clocks: bool = False,
         colors: dict[str, str] | None = None) -> str:
    """One inline SVG for one level."""
    boxes, of = _boxes(g)
    if not boxes:
        return '<div class="empty">No sub-blocks at this level.</div>'
    links = _links(g, of, clocks)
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
    routes = []
    labels: dict[str, str] = {}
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
            turn = x2 - 14 - (bottom * 7) % 40   # its own vertical track into the target
            points = [(x1, ys), (mid, ys), (mid, low), (turn, low), (turn, yt), (x2, yt)]
        else:
            points = [(x1, ys), (mid, ys), (mid, yt), (x2, yt)]
        tip = html.escape(f"{count} signal(s): " + ", ".join(names[:8]))
        shown = list(dict.fromkeys(n for n in names if n))
        if shown:
            labels[f"{a}>{b}"] = ", ".join(shown[:3]) + (f" +{len(shown) - 3}" if len(shown) > 3 else "")
        routes.append((f"{a}>{b}", points, iface or count >= 4, str(count) if count > 1 else "", tip))
    out.append(wires(routes, "sa", labels))
    meant: dict[str, str] = {}                # fill -> what it stands for, of the colours used here
    by_hand: dict[str, list[str]] = {}
    for b in boxes:
        if b.sub in linked:   # click to open the logic schematic of the module
            out.append(f'<a href="#{html.escape(anchor(b.sub))}">')
        color = next((c for c, pat in _COLORS if re.search(pat, f"{b.title} {b.sub}", re.I)), _DEFAULT)
        picked = next(((colors or {})[i] for i in b.ids if i in (colors or {})), None)
        if picked:
            color = picked
            by_hand.setdefault(color, []).append(b.title)
        else:
            meant[color] = next((m for (c, _p), m in zip(_COLORS, _MEANING) if c == color), "other logic")
        for n in range(min(b.copies, 3) - 1, 0, -1):
            out.append(f'<rect x="{b.x + n * 6:.0f}" y="{b.y - n * 6:.0f}" width="{_W}" height="{_H}" rx="6" '
                       f'fill="{color}" stroke="#334155" stroke-dasharray="4 3"/>')
        out.append(f'<rect x="{b.x:.0f}" y="{b.y:.0f}" width="{_W}" height="{_H}" rx="6" fill="{color}" stroke="#334155"/>')
        name = b.title + (f"  ×{b.copies}" if b.copies > 1 else "")
        out.append(_text(b.x + _W / 2, b.y + 28, name, 14, "600"))
        out.append(_text(b.x + _W / 2, b.y + 48, b.sub, 11, fill="#475569"))
        if b.sub in linked:
            out.append("</a>")
    extra = bottom * 9
    keys = list(meant.items()) + [(c, "set by hand: " + ", ".join(n[:3]) + (" ..." if len(n) > 3 else "")) for c, n in by_hand.items()]
    x, y = 20.0, height + extra
    out.append('<g aria-label="colour legend">')
    for color, text in keys:
        step = 34 + len(text) * 6.2
        if x > 20 and x + step > width:
            x, y = 20.0, y + 20
        out.append(f'<rect x="{x:.0f}" y="{y:.0f}" width="14" height="12" fill="{color}" stroke="#334155"/>'
                   f'<text x="{x + 19:.0f}" y="{y + 10:.0f}" font-size="11">{html.escape(text)}</text>')
        x += step
    out.append("</g>")
    extra = y + 20 - height
    out[0] = out[0].replace(f'viewBox="0 0 {width:.0f} {height:.0f}"', f'viewBox="0 0 {width:.0f} {height + extra:.0f}"')
    return "".join(out) + "</svg>"


LEGEND = ('<p class="empty">A thick line is a bus, the number is the signal count, stacked boxes are repeated blocks. '
          "A dot joins wires, a hop only crosses. Clock and reset are not wired.</p>")


def _level(model: DesignModel, inst, linked: frozenset[str]) -> str:
    return draw(scope_graph(model, inst.path, (), 400, True, False, active_findings=()), inst.path, linked)


def architecture(model: DesignModel, scope: str) -> str:
    """The block itself: its sub-blocks and how they connect. A box links to its detailed design."""
    todo, _rest = drawn_instances(model, scope)
    if not todo:
        return '<div class="empty">The instance of this spec is not in the design.</div>'
    top = todo[0]
    if any(i.parent_id == top.id for i in model.instances):
        return _level(model, top, frozenset(i.definition_name for i in todo)) + LEGEND
    return overview_box(model, top)   # no sub-blocks: what it is, from its ports, registers and outputs


def overview_box(model: DesignModel, inst) -> str:
    """A block without sub-blocks: one box with its inputs and outputs, and a short list of what is inside."""
    ends = [e for e in model.endpoints if e.instance_id == inst.id and str(getattr(e.kind, "value", e.kind)).lower() == "port"]
    sides: dict[str, list[str]] = {"input": [], "output": []}
    for e in ends:
        way = str(getattr(e.direction, "value", e.direction)).lower()
        width = e.width or 1
        sides["input" if way == "input" else "output"].append(e.name + (f" [{width - 1}:0]" if width > 1 else ""))
    rows = max(len(sides["input"]), len(sides["output"]), 1)
    shown = min(rows, 24)
    height = 60 + shown * 20
    out = [f'<svg viewBox="0 0 640 {height + 10}" style="width:100%;max-width:640px;height:auto" role="img" '
           f'aria-label="{html.escape(inst.path)}">'
           f'<rect x="200" y="10" width="240" height="{height - 10}" rx="6" fill="{_DEFAULT}" stroke="#334155"/>',
           _text(320, 34, inst.name, 14, "600"), _text(320, 52, inst.definition_name, 11, fill="#475569")]
    for side, names in sides.items():
        x1, x2, tx, anchor = (120, 200, 114, "end") if side == "input" else (440, 520, 526, "start")
        more = len(names) - shown
        for n, name in enumerate(names[:shown]):
            y = 70 + n * 20 - 4
            label = f"+{more + 1} more" if more > 0 and n == shown - 1 else name
            out.append(f'<path d="M{x1} {y}H{x2}" stroke="#64748b"/><text x="{tx}" y="{y + 4}" font-size="11" '
                       f'text-anchor="{anchor}">{html.escape(label)}</text>')
    graph, _info = logic_graph(model, inst.path, max_ops=1000)
    regs = [n.label for n in graph.nodes if n.op == Op.SIGNAL and any(
        p.src and graph.by_id()[p.src].op == Op.DFF for p in n.pins)]
    driven = [n.label for n in graph.nodes if n.op == Op.SIGNAL and n.pins and n.label not in regs]
    facts = []
    if regs:
        facts.append(f"Registers: {', '.join(regs[:12])}{' …' if len(regs) > 12 else ''}")
    if driven:
        facts.append(f"Combinational signals: {', '.join(driven[:12])}{' …' if len(driven) > 12 else ''}")
    note = "".join(f"<p>{html.escape(x)}</p>" for x in facts) or '<p class="empty">No logic of its own.</p>'
    return "".join(out) + "</svg><p>This block has no sub-blocks; its logic is drawn under Design description.</p>" + note


def module_details(model: DesignModel, scope: str, notes: dict[str, str] | None = None, max_sub: int = 12) -> str:
    """Per module, under one heading: block diagram (sub-modules with blocks of their own), RTL logic, written text."""
    todo, rest = drawn_instances(model, scope, max_sub)
    parents = {i.parent_id for i in model.instances}
    linked = frozenset(i.definition_name for i in todo)
    left = dict(notes or {})
    out = []
    for inst in todo:
        out.append(f'<h3><span id="{html.escape(anchor(inst.definition_name))}"></span>{html.escape(inst.name)} '
                   f"({html.escape(inst.definition_name)})</h3>")
        written = left.pop(inst.definition_name, "")
        if written:
            out.append(written)
        if inst.id in parents and inst.path != scope:   # the top one is in the architecture chapter
            out.append("<h4>Block diagram</h4>" + _level(model, inst, linked))
        out.append("<h4>RTL logic</h4>" + module_logic(model, inst))
    if left:   # text of blocks that have no diagram here is never dropped
        out.append("<h3>Other blocks</h3>" + "".join(left.values()))
    if rest:
        names = ", ".join(i.definition_name for i in rest)
        out.append(f'<p class="empty">Modules not drawn: {html.escape(names)}</p>')
    return "".join(out)


def diagrams(model: DesignModel, scope: str) -> str:
    """Architecture and module details together (for a template without a detailed design section)."""
    return architecture(model, scope) + module_details(model, scope)
