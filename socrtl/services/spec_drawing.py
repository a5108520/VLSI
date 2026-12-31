"""The ```drawing figure: shapes and connections listed in tables; the layout is made here, left to right.

    shape <id> <kind> <colour> "label"
    wire <id> <id> [arrow|line|bus] [pin N] "label"       (N: which input of the target, counted from the top)
    direction down                                        (workflow: top to bottom instead of left to right)
"""

from __future__ import annotations

import html
import re

_INK, _LINE = "#1a1a1a", "#475569"
COLOURS = {"white": "#ffffff", "blue": "#d8e8fb", "green": "#dcefd9", "orange": "#fde9d9", "purple": "#e7dcf5",
           "red": "#fbdcdc", "yellow": "#fff3b0", "gray": "#e5e7eb"}
_SHAPE = re.compile(r'shape\s+(\w+)\s+([a-z0-9]+)\s+(\w+)\s+"(.*)"')
_WIRE = re.compile(r'wire\s+(\w+)\s+(\w+)(?:\s+(arrow|line|bus))?(?:\s+pin\s+([1-9]\d?))?(?:\s+"(.*)")?')
GATES = ("and", "nand", "or", "nor", "xor", "xnor", "not", "buffer")


def _path(d: str, fill: str) -> str:
    return f'<path d="{d}" fill="{fill}" stroke="{_LINE}" stroke-width="1.5"/>'


def _poly(points: list[tuple[float, float]], fill: str) -> str:
    return _path("M" + "L".join(f"{x:.0f} {y:.0f}" for x, y in points) + "Z", fill)


def _bubble(x: float, y: float) -> str:
    return f'<circle cx="{x:.0f}" cy="{y:.0f}" r="5" fill="#ffffff" stroke="{_LINE}" stroke-width="1.5"/>'


def _gate(kind: str, x: float, y: float, w: float, h: float, fill: str) -> str:
    inverted = kind in ("nand", "nor", "xnor", "not")
    r = x + w - (10 if inverted else 0)
    cy = y + h / 2
    if kind in ("not", "buffer"):
        out = _poly([(x, y), (r, cy), (x, y + h)], fill)
    elif kind in ("and", "nand"):
        rad = min(h / 2, (r - x) / 2)
        out = _path(f"M{x} {y}H{r - rad}C{r} {y} {r} {y + h} {r - rad} {y + h}H{x}Z", fill)
    else:
        back = x + (8 if kind in ("xor", "xnor") else 0)
        out = _path(f"M{back} {y}Q{back + (r - back) * 0.65} {y} {r} {cy}Q{back + (r - back) * 0.65} {y + h} {back} {y + h}"
                    f"Q{back + w * 0.22} {cy} {back} {y}Z", fill)
        if back != x:
            out += f'<path d="M{x} {y}Q{x + w * 0.22} {cy} {x} {y + h}" fill="none" stroke="{_LINE}" stroke-width="1.5"/>'
    return out + (_bubble(r + 5, cy) if inverted else "")


def _shape(kind: str, x: float, y: float, w: float, h: float, fill: str) -> str:
    box = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{0 if kind != "rounded" else 10}" fill="{fill}" stroke="{_LINE}" stroke-width="1.5"/>'
    cx, cy = x + w / 2, y + h / 2
    if kind in GATES:
        return _gate(kind, x, y, w, h, fill)
    if kind == "terminator":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" fill="{fill}" stroke="{_LINE}" stroke-width="1.5"/>'
    if kind in ("box", "rounded"):
        return box
    if kind == "text":
        return ""
    if kind == "ellipse":
        return f'<ellipse cx="{cx}" cy="{cy}" rx="{w / 2}" ry="{h / 2}" fill="{fill}" stroke="{_LINE}" stroke-width="1.5"/>'
    if kind == "diamond":
        return _poly([(cx, y), (x + w, cy), (cx, y + h), (x, cy)], fill)
    if kind == "triangle":
        return _poly([(cx, y), (x + w, y + h), (x, y + h)], fill)
    if kind == "parallelogram":
        return _poly([(x + w * 0.2, y), (x + w, y), (x + w * 0.8, y + h), (x, y + h)], fill)
    if kind == "hexagon":
        return _poly([(x + w * 0.2, y), (x + w * 0.8, y), (x + w, cy), (x + w * 0.8, y + h), (x + w * 0.2, y + h), (x, cy)], fill)
    if kind == "arrow":
        return _poly([(x, y + h * 0.3), (x + w * 0.65, y + h * 0.3), (x + w * 0.65, y), (x + w, cy), (x + w * 0.65, y + h),
                      (x + w * 0.65, y + h * 0.7), (x, y + h * 0.7)], fill)
    if kind == "cylinder":
        e = min(10, h / 4)
        return (_path(f"M{x} {y + e}V{y + h - e}A{w / 2} {e} 0 0 0 {x + w} {y + h - e}V{y + e}", fill)
                + f'<ellipse cx="{cx}" cy="{y + e}" rx="{w / 2}" ry="{e}" fill="{fill}" stroke="{_LINE}" stroke-width="1.5"/>')
    if kind == "mux":
        return _poly([(x, y), (x + w, y + h * 0.2), (x + w, y + h * 0.8), (x, y + h)], fill)
    if kind == "demux":
        return _poly([(x, y + h * 0.2), (x + w, y), (x + w, y + h), (x, y + h * 0.8)], fill)
    if kind in ("dff", "latch"):
        pins = f'<text x="{x + 5}" y="{y + 16}" font-size="11">D</text><text x="{x + w - 5}" y="{y + 16}" font-size="11" text-anchor="end">Q</text>'
        clock = (f'<path d="M{x} {y + h - 18}L{x + 10} {y + h - 12}L{x} {y + h - 6}" fill="none" stroke="{_LINE}"/>' if kind == "dff"
                 else f'<text x="{x + 5}" y="{y + h - 8}" font-size="11">EN</text>')
        return box + pins + clock
    raise ValueError(f"unknown shape '{kind}'")


def _size(kind: str, inputs: int) -> tuple[int, int]:
    if kind in GATES:
        return 60, max(40, inputs * 18)
    if kind in ("mux", "demux"):
        return 36, max(80, inputs * 18)
    if kind in ("dff", "latch"):
        return 60, max(70, inputs * 24)
    return 130, max(50, inputs * 18)


def _layers(ids: list[str], wires: list[tuple]) -> tuple[dict[str, int], set[int]]:
    """Column of each shape (longest path from a source) and the wires that go back (feedback)."""
    out: dict[str, list[tuple[int, str]]] = {i: [] for i in ids}
    for n, (a, b, *_rest) in enumerate(wires):
        out[a].append((n, b))
    back: set[int] = set()
    state: dict[str, int] = {}
    order: list[str] = []
    targets = {w[1] for w in wires}
    for start in [i for i in ids if i not in targets] + ids:
        if start in state:
            continue
        state[start] = 1
        stack = [(start, iter(out[start]))]
        while stack:
            node, rest = stack[-1]
            for n, b in rest:
                if state.get(b) == 1:
                    back.add(n)
                elif b not in state:
                    state[b] = 1
                    stack.append((b, iter(out[b])))
                    break
            else:
                state[node] = 2
                order.append(node)
                stack.pop()
    layer = {i: 0 for i in ids}
    for a in reversed(order):
        for n, b in out[a]:
            if n not in back:
                layer[b] = max(layer[b], layer[a] + 1)
    return layer, back


def drawing(source: str) -> str:
    kinds: dict[str, tuple[str, str, str]] = {}
    wires: list[tuple[str, str, str, int, str]] = []
    down = False
    for line in (x.strip() for x in source.splitlines()):
        if not line or line.startswith("#"):
            continue
        if line == "direction down":
            down = True
        elif m := _SHAPE.fullmatch(line):
            if m[1] in kinds:
                raise ValueError(f"two shapes are named {m[1]}")
            kinds[m[1]] = (m[2], m[3], m[4])
        elif m := _WIRE.fullmatch(line):
            wires.append((m[1], m[2], m[3] or "arrow", int(m[4] or 0), m[5] or ""))
        else:
            raise ValueError(f"not a shape or wire line: {line}")
    if not kinds:
        raise ValueError("no shapes")
    for a, b, *_rest in wires:
        if a not in kinds or b not in kinds:
            raise ValueError(f"wire {a} {b}: no shape with that name")
    ids = list(kinds)
    layer, back = _layers(ids, wires)
    # input slots of every shape: the typed pin number, else the free ones in order
    slot: dict[int, int] = {}
    count: dict[str, int] = {}
    for sid in ids:
        into = [n for n, w in enumerate(wires) if w[1] == sid]
        taken = {wires[n][3] for n in into if wires[n][3]}
        free = (k for k in range(1, 200) if k not in taken)
        for n in into:
            slot[n] = wires[n][3] or next(free)
        count[sid] = max([slot[n] for n in into], default=0)
    boxes: dict[str, tuple[float, float, int, int]] = {}
    x = 20
    for column in range(max(layer.values()) + 1):
        members = [i for i in ids if layer[i] == column]
        y = 20
        for sid in members:
            w, h = _size(kinds[sid][0], count[sid])
            boxes[sid] = (x, y, w, h)
            y += h + 40
        x += max((boxes[i][2] for i in members), default=0) + 90
    if down:
        return _down(kinds, wires, layer, back)
    shapes = []
    for sid, (kind, colour, label) in kinds.items():
        bx, by, w, h = boxes[sid]
        body = _shape(kind, bx, by, w, h, COLOURS.get(colour, "#ffffff"))
        under = kind in GATES
        text = (f'<text x="{bx + w / 2}" y="{by + h + 14 if under else by + h / 2 + 4}" font-size="12" '
                f'text-anchor="middle" fill="{_INK}">{html.escape(label)}</text>') if label else ""
        shapes.append(f"<g>{body}{text}</g>")
    lines = []
    bottom = max(by + h for _x, by, _w, h in boxes.values()) + 20
    loops = 0
    for n, (a, b, style, _pin, label) in enumerate(wires):
        ax, ay, aw, ah = boxes[a]
        bx, by, _bw, bh = boxes[b]
        x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh * slot[n] / (count[b] + 1)
        if n in back or layer[b] <= layer[a]:   # feedback runs under the drawing
            low = bottom + loops * 12
            loops += 1
            points = [(x1, y1), (x1 + 20, y1), (x1 + 20, low), (x2 - 20, low), (x2 - 20, y2), (x2, y2)]
            tx, ty = (x1 + x2) / 2, low - 4
        else:
            mid = x2 - 30 - (slot[n] % 5) * 8
            points = [(x1, y1), (mid, y1), (mid, y2), (x2, y2)]
            tx, ty = (mid + x2) / 2, y2 - 4
        d = "M" + "L".join(f"{px:.0f} {py:.0f}" for px, py in points)
        end = ' marker-end="url(#da)"' if style != "line" else ""
        lines.append(f'<path d="{d}" fill="none" stroke="{_LINE}" stroke-width="{3.5 if style == "bus" else 1.5}"{end}/>')
        if label:
            lines.append(f'<text x="{tx:.0f}" y="{ty:.0f}" font-size="11" text-anchor="middle" fill="{_INK}">{html.escape(label)}</text>')
    width = max(bx + w for bx, _y, w, _h in boxes.values()) + 30
    height = bottom + loops * 12 + 10
    marker = ('<defs><marker id="da" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
              f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="{_LINE}"/></marker></defs>')
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width} {height}" width="{width}" style="max-width:100%;height:auto" '
            f'role="img" aria-label="drawing">{marker}{"".join(lines)}{"".join(shapes)}</svg></div>')


def _down(kinds: dict, wires: list, layer: dict[str, int], back: set[int]) -> str:
    """Workflow: one row per step, top to bottom; a loop back runs up the right side."""
    rows = [[i for i in kinds if layer[i] == n] for n in range(max(layer.values()) + 1)]
    size = {i: ((150, 70) if kinds[i][0] == "diamond" else (150, 46)) for i in kinds}
    span = max(sum(size[i][0] + 60 for i in row) for row in rows)
    boxes: dict[str, tuple[float, float, int, int]] = {}
    y = 20
    for row in rows:
        x = 20 + (span - sum(size[i][0] + 60 for i in row)) / 2
        for i in row:
            w, h = size[i]
            boxes[i] = (x, y, w, h)
            x += w + 60
        y += max(size[i][1] for i in row) + 50
    out = []
    loops = 0
    for n, (a, b, style, _pin, label) in enumerate(wires):
        ax, ay, aw, ah = boxes[a]
        bx, by, bw, bh = boxes[b]
        if n in back or layer[b] <= layer[a]:
            side = span + 40 + loops * 14
            loops += 1
            points = [(ax + aw, ay + ah / 2), (side, ay + ah / 2), (side, by + bh / 2), (bx + bw, by + bh / 2)]
            tx, ty = side - 4, (ay + by) / 2
        else:
            x1, y1, x2 = ax + aw / 2, ay + ah, bx + bw / 2
            mid = by - 25
            points = [(x1, y1), (x1, mid), (x2, mid), (x2, by)]
            tx, ty = x2 + 6, by - 8
        d = "M" + "L".join(f"{px:.0f} {py:.0f}" for px, py in points)
        end = ' marker-end="url(#da)"' if style != "line" else ""
        out.append(f'<path d="{d}" fill="none" stroke="{_LINE}" stroke-width="{3.5 if style == "bus" else 1.5}"{end}/>')
        if label:
            out.append(f'<text x="{tx:.0f}" y="{ty:.0f}" font-size="11" fill="{_INK}">{html.escape(label)}</text>')
    for sid, (kind, colour, label) in kinds.items():
        x, y_, w, h = boxes[sid]
        text = f'<text x="{x + w / 2:.0f}" y="{y_ + h / 2 + 4:.0f}" font-size="12" text-anchor="middle" fill="{_INK}">{html.escape(label)}</text>' if label else ""
        out.append(f"<g>{_shape(kind, x, y_, w, h, COLOURS.get(colour, '#ffffff'))}{text}</g>")
    width, height = span + 60 + loops * 14, max(y_ + h for _x, y_, _w, h in boxes.values()) + 20
    marker = ('<defs><marker id="da" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
              f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="{_LINE}"/></marker></defs>')
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" style="max-width:100%;height:auto" '
            f'role="img" aria-label="drawing">{marker}{"".join(out)}</svg></div>')
