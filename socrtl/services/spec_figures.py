"""Figures written as short text in a section file: ```fsm (state machine) and ```timing (waveforms).

fsm:     one transition per line, ``FROM -> TO : condition``. The first state named is the reset state.
timing:  one signal per line, ``name : clock 6`` or ``name : 0 1 1 . x A0``  ('.' = as before, x = unknown,
         any other word = a bus value). ``#`` starts a comment line in both."""

from __future__ import annotations

import html
import math
import re

_INK, _LINE, _FILL = "#1a1a1a", "#475569", "#d8e8fb"      # the palette of the block and logic diagrams


class FigureError(ValueError):
    pass


def _text(x: float, y: float, s: str, anchor: str = "middle", size: int = 11, fill: str = _INK) -> str:
    return (f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}">'
            f"{html.escape(s)}</text>")


def _lines(source: str) -> list[str]:
    return [x.strip() for x in source.splitlines() if x.strip() and not x.strip().startswith("#")]


def _svg(width: float, height: float, label: str, body: str) -> str:
    marker = ('<defs><marker id="fa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
              f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="{_LINE}"/></marker></defs>')
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" '
            f'style="max-width:100%;height:auto" role="img" aria-label="{label}">{marker}{body}</svg></div>')


def fsm(source: str) -> str:
    states: dict[str, None] = {}
    moves: dict[tuple[str, str], list[str]] = {}
    for line in _lines(source):
        m = re.fullmatch(r"(\w+)\s*->\s*(\w+)\s*(?::\s*(.*))?", line)
        if not m:
            raise FigureError(f"not 'FROM -> TO : condition': {line}")
        a, b, cond = m.group(1), m.group(2), (m.group(3) or "").strip()
        states.update({a: None, b: None})
        moves.setdefault((a, b), []).append(cond)
    if not states:
        raise FigureError("no transitions")
    names = list(states)
    radius = 34
    ring = max(120, len(names) * 34)
    cx, cy = ring + 130, ring + 90
    at = {s: (cx + ring * math.cos(2 * math.pi * i / len(names) - math.pi / 2),
              cy + ring * math.sin(2 * math.pi * i / len(names) - math.pi / 2)) for i, s in enumerate(names)}
    out, labels = [], []
    for (a, b), conds in moves.items():
        (x1, y1), (x2, y2) = at[a], at[b]
        cond = " | ".join(c for c in conds if c)
        if a == b:   # a loop on the outer side of the state
            ux, uy = (x1 - cx) / ring, (y1 - cy) / ring
            angle = math.atan2(uy, ux)
            p = [(x1 + radius * math.cos(angle + d), y1 + radius * math.sin(angle + d)) for d in (-0.5, 0.5)]
            q = [(x1 + 85 * math.cos(angle + d), y1 + 85 * math.sin(angle + d)) for d in (-0.6, 0.6)]
            d = (f"M{p[0][0]:.0f} {p[0][1]:.0f}C{q[0][0]:.0f} {q[0][1]:.0f} {q[1][0]:.0f} {q[1][1]:.0f} "
                 f"{p[1][0]:.0f} {p[1][1]:.0f}")
            lx, ly = x1 + 78 * ux, y1 + 78 * uy
        else:
            length = math.hypot(x2 - x1, y2 - y1)
            nx, ny = -(y2 - y1) / length, (x2 - x1) / length
            bend = 34 if (b, a) in moves else 14   # there and back never share a line
            mx, my = (x1 + x2) / 2 + nx * bend, (y1 + y2) / 2 + ny * bend

            def edge(x: float, y: float) -> tuple[float, float]:
                k = radius / math.hypot(mx - x, my - y)
                return x + (mx - x) * k, y + (my - y) * k

            (sx, sy), (tx, ty) = edge(x1, y1), edge(x2, y2)
            d = f"M{sx:.0f} {sy:.0f}Q{mx:.0f} {my:.0f} {tx:.0f} {ty:.0f}"
            lx, ly = (x1 + x2) / 2 + nx * (bend / 2 + 9), (y1 + y2) / 2 + ny * (bend / 2 + 9)
        out.append(f'<path d="{d}" fill="none" stroke="{_LINE}" stroke-width="1.2" marker-end="url(#fa)"/>')
        if cond:
            labels.append(f'<g style="paint-order:stroke" stroke="#fff" stroke-width="3">{_text(lx, ly + 4, cond, size=11)}</g>')
    for i, s in enumerate(names):
        x, y = at[s]
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{radius}" fill="{_FILL}" stroke="#334155" stroke-width="1.2"/>')
        if i == 0:   # reset state
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{radius - 4}" fill="none" stroke="#334155"/>')
        out.append(_text(x, y + 4, s, size=12))
    return _svg(2 * cx, 2 * cy, "state machine", "".join(out + labels))


def timing(source: str) -> str:
    rows: list[tuple[str, list[str]]] = []
    for line in _lines(source):
        name, sep, rest = line.partition(":")
        words = rest.split()
        if not sep or not words:
            raise FigureError(f"not 'name : values': {line}")
        if words[0] == "clock":
            if len(words) != 2 or not words[1].isdigit() or not 0 < int(words[1]) <= 200:
                raise FigureError(f"not 'name : clock CYCLES': {line}")
            words = ["clock"] * int(words[1])
        rows.append((name.strip(), words))
    if not rows:
        raise FigureError("no signals")
    left, cycle, step = 130, 44, 34
    cycles = max(len(w) for _n, w in rows)
    width, height = left + cycles * cycle + 20, 30 + len(rows) * step
    out = [f'<path d="M{left + i * cycle} 14V{height - 8}" stroke="#d5dbe3" stroke-dasharray="2 3"/>'
           for i in range(cycles + 1)]
    out += [_text(left + i * cycle + cycle / 2, 11, str(i), size=9, fill=_LINE) for i in range(cycles)]
    pen = f'fill="none" stroke="{_INK}" stroke-width="1.3"'
    for n, (name, words) in enumerate(rows):
        top, bot = 22 + n * step, 22 + n * step + 20
        mid = (top + bot) / 2
        out.append(_text(left - 10, mid + 4, name, "end"))
        values = []
        for w in words:
            values.append(values[-1] if w == "." and values else w)
        i = 0
        level = None
        while i < len(values):
            v, j = values[i], i + 1
            while j < len(values) and values[j] == v and v != "clock":
                j += 1
            x1, x2 = left + i * cycle, left + j * cycle
            if v == "clock":
                out.append(f'<path d="M{x1} {bot}V{top}H{x1 + cycle / 2:.0f}V{bot}H{x2}" {pen}/>')
                level = None
            elif v in ("0", "1"):
                y = top if v == "1" else bot
                edge = f"M{x1} {level}V{y}" if level is not None and level != y else f"M{x1} {y}"
                out.append(f'<path d="{edge}H{x2}" {pen}/>')
                level = y
            else:
                unknown = v in ("x", "X")
                out.append(f'<path d="M{x1} {mid}L{x1 + 4} {top}H{x2 - 4}L{x2} {mid}L{x2 - 4} {bot}H{x1 + 4}Z" '
                           f'fill="{"#e5e7eb" if unknown else _FILL}" stroke="{_INK}"/>')
                if not unknown:
                    out.append(_text((x1 + x2) / 2, mid + 4, v, size=10))
                level = None
            i = j
    return _svg(width, height, "timing diagram", "".join(out))


KINDS = {"fsm": fsm, "timing": timing}


def figure(kind: str, source: str) -> str:
    """The drawing for a fenced block; a line that cannot be read is said, and the text stays visible."""
    try:
        return KINDS[kind](source)
    except FigureError as exc:
        return (f'<div class="note warn">{kind} figure not drawn: {html.escape(str(exc))}</div>'
                f'<pre class="code">{html.escape(source)}</pre>')