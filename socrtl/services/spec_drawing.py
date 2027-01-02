"""The ```drawing figure: shapes and connections listed in tables; the layout is made here, left to right.


The lines of the figure and their layout: spec_drawing_layout.
"""

from __future__ import annotations

import html

_INK, _LINE = "#1a1a1a", "#475569"
COLOURS = {"white": "#ffffff", "blue": "#d8e8fb", "green": "#dcefd9", "orange": "#fde9d9", "purple": "#e7dcf5",
           "red": "#fbdcdc", "yellow": "#fff3b0", "gray": "#e5e7eb"}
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
    from socrtl.services.spec_drawing_layout import draw   # it imports the shapes from here

    return draw(source)
