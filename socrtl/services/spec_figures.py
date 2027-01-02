"""Figures written as short text in a section file: ```fsm (state machine) and ```timing (waveforms).

fsm:     one transition per line, ``FROM -> TO : condition``. The first state named is the reset state.
timing:  one signal per line, ``name : clock 6`` or ``name : 0 1 1 . x A0``  ('.' = as before, x = unknown,
         any other word = a bus value). ``#`` starts a comment line in both."""

from __future__ import annotations

import html
import math
import re

from socrtl.services.spec_drawing import drawing

_INK, _LINE, _FILL = "#1a1a1a", "#475569", "#d8e8fb"      # the palette of the block and logic diagrams


class FigureError(ValueError):
    pass


def _text(x: float, y: float, s: str, anchor: str = "middle", size: int = 11, fill: str = _INK) -> str:
    return (f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}">'
            f"{html.escape(s)}</text>")


def _lines(source: str) -> list[str]:
    return [x.strip() for x in source.splitlines() if x.strip() and not x.strip().startswith("#")]


def _heads(body: str) -> str:
    """An arrowhead in the colour of each coloured arrow."""
    used = sorted(set(re.findall(r"url\(#fa-([0-9a-f]{6})\)", body)))
    return "".join(f'<marker id="fa-{c}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
                   f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="#{c}"/></marker>' for c in used)


def _svg(width: float, height: float, label: str, body: str) -> str:
    marker = ('<defs><marker id="fa" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
              f'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="{_LINE}"/></marker></defs>')
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" '
            f'style="max-width:100%;height:auto" role="img" aria-label="{label}">{marker}<defs>{_heads(body)}</defs>{body}</svg></div>')


def fsm(source: str) -> str:
    states: dict[str, None] = {}
    moves: dict[tuple[str, str], list[str]] = {}
    looks: dict[str, tuple[str, str, str]] = {}   # state -> colour, dash, outputs
    styles: dict[tuple[str, str], tuple[str, str]] = {}
    for line in _lines(source):
        if s := re.fullmatch(r'state\s+(\w+)((?:\s+[a-z]+)*)(?:\s+"([^"]*)")?', line):
            words = s[2].split()
            if any(w not in _WAVE and w != "dashed" for w in words):
                raise FigureError(f"not 'state NAME [colour] [dashed] \"outputs\"': {line}")
            looks[s[1]] = (next((w for w in words if w in _WAVE), ""), "dashed" if "dashed" in words else "", s[3] or "")
            states[s[1]] = None
            continue
        style = re.search(r"\s*\[([a-z ]+)\]\s*$", line)
        if style and all(w in _WAVE or w in ("dashed", "dotted") for w in style[1].split()):
            line = line[:style.start()]
        else:
            style = None
        m = re.fullmatch(r"(\w+)\s*->\s*(\w+)\s*(?::\s*(.*))?", line)
        if not m:
            raise FigureError(f"not 'FROM -> TO : condition': {line}")
        a, b, cond = m.group(1), m.group(2), (m.group(3) or "").strip()
        states.update({a: None, b: None})
        if style:
            words = style[1].split()
            styles[(a, b)] = (next((w for w in words if w in _WAVE), ""), next((w for w in words if w in ("dashed", "dotted")), ""))
        moves.setdefault((a, b), []).append(cond)
    if not moves:
        raise FigureError("no transitions")
    names = list(states)
    first = next(iter(moves))[0]   # the reset state: From of the first transition
    names = [first] + [x for x in names if x != first]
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
        colour, dash = styles.get((a, b), ("", ""))
        dashes = {"dashed": ' stroke-dasharray="7 4"', "dotted": ' stroke-dasharray="2 3"', "": ""}[dash]
        out.append(f'<path d="{d}" fill="none" stroke="{_WAVE[colour][0] if colour else _LINE}" stroke-width="1.2"{dashes} marker-end="url(#{"fa-" + _WAVE[colour][0][1:] if colour else "fa"})"/>')
        if cond:
            labels.append(f'<g style="paint-order:stroke" stroke="#fff" stroke-width="3">{_text(lx, ly + 4, cond, size=11)}</g>')
    for i, s in enumerate(names):
        x, y = at[s]
        colour, dash, outputs = looks.get(s, ("", "", ""))
        dashes = ' stroke-dasharray="7 4"' if dash else ""
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{radius}" fill="{_WAVE[colour][1] if colour else _FILL}" stroke="#334155" stroke-width="1.2"{dashes}/>')
        if outputs:
            out.append(_text(x, y + radius + 12, outputs, size=10, fill=_LINE))
        if i == 0:   # reset state
            out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{radius - 4}" fill="none" stroke="#334155"/>')
            out.append(f'<path d="M{x - radius - 46:.0f} {y:.0f}H{x - radius:.0f}" stroke="{_LINE}" stroke-width="1.2" marker-end="url(#fa)"/>'
                       + _text(x - radius - 26, y - 5, "reset", size=10, fill=_LINE))
        out.append(_text(x, y + 4, s, size=12))
    return _svg(2 * cx, 2 * cy, "state machine", "".join(out + labels))


# line colour and cycle shading
_WAVE = {"red": ("#c62828", "#fbdcdc"), "green": ("#2e7d32", "#dcefd9"), "blue": ("#1565c0", "#d8e8fb"),
         "orange": ("#e65100", "#fde9d9"), "purple": ("#6a1b9a", "#e7dcf5"), "gray": ("#6b7280", "#e5e7eb"),
         "yellow": ("#a16207", "#fff3b0")}


_MARKS = re.compile(r'(arrow|gap|span|mark|note)\s+(.*)')
_BADGES = [chr(0x2460 + i) for i in range(20)]


def _extra(kind: str, rest: str, line: str) -> tuple:
    """(kind, cycle or ends, colour, dash, text) of an arrow / gap / span / mark / note line."""
    quoted = re.search(r'"([^"]*)"', rest)
    words = (rest[:quoted.start()] if quoted else rest).split()
    colour = next((w for w in words if w in _WAVE), "")
    dash = next((w for w in words if w in ("dashed", "dotted")), "")
    words = [w for w in words if w != colour and w != dash]
    shape = {"arrow": r"(\w[\w.]*)@(\d+) -> (\w[\w.]*)@(\d+)", "span": r"(\d+)\.\.(\d+)"}.get(kind, r"(\d+)")
    m = re.fullmatch(shape, " ".join(words))
    if not m or any(int(x) > 400 for x in m.groups() if x.isdigit()):
        raise FigureError(f"not read: {line}")
    return kind, m.groups(), colour, dash, quoted[1] if quoted else ""


def timing(source: str) -> str:
    rows: list[tuple[str, str, str, list[str], list[str]]] = []   # name, frequency, colour, values, cycle colours
    extras: list[tuple] = []
    for line in _lines(source):
        if found := _MARKS.fullmatch(line):
            if not re.match(r"\s*(\[\w+\])?\s*:", found[2]):   # a signal may be called gap, mark, ...
                extras.append(_extra(found[1], found[2], line))
                continue
        name, sep, rest = line.partition(":")
        words = rest.split()
        if not sep or not words:
            raise FigureError(f"not 'name : values': {line}")
        colour, frequency = "", ""
        if m := re.fullmatch(r"(.*?)\s*\[(\w+)\]\s*", name):
            name, colour = m[1], m[2]
        if words[0] in ("clock", "clock_inv"):
            if len(words) < 2 or not words[1].isdigit() or not 0 < int(words[1]) <= 200:
                raise FigureError(f"not 'name : clock CYCLES [/DIVIDE] [frequency]': {line}")
            shaded = dict(w.split("@", 1) for w in words[2:] if re.fullmatch(r"\d+@\w+", w))
            divide = next((int(w[1:]) for w in words[2:] if re.fullmatch(r"/[1-9]\d?", w)), 1)
            frequency = " ".join(w for w in words[2:] if not re.fullmatch(r"\d+@\w+|/[1-9]\d?", w))
            kind = f"{words[0]}/{divide}"
            words = [f"{kind}@{shaded[str(k)]}" if str(k) in shaded else kind for k in range(int(words[1]))]
        pairs = [w.partition("@") for w in words]
        rows.append((name.strip(), frequency, colour, [v or "." for v, _a, _c in pairs], [c for _v, _a, c in pairs]))
    if not rows:
        raise FigureError("no signals")
    for name, _f, colour, _v, marks in rows:
        unknown_colours = [c for c in [colour, *marks] if c and c not in _WAVE]
        if unknown_colours:
            raise FigureError(f"{name}: unknown colour {unknown_colours[0]} (use {', '.join(_WAVE)})")
    left, cycle, step = (170 if any(r[1] for r in rows) else 130), 44, 34
    cycles = max(len(r[3]) for r in rows)
    cycles = max([cycles] + [int(x) for e in extras if e[0] == "arrow" for x in (e[1][1], e[1][3])])
    head = 16 if any(e[0] == "span" for e in extras) else 0
    width, height = left + cycles * cycle + 20, 30 + head + len(rows) * step
    out = [f'<path d="M{left + i * cycle} {14 + head}V{height - 8}" stroke="#d5dbe3" stroke-dasharray="2 3"/>'
           for i in range(cycles + 1)]
    out += [_text(left + i * cycle + cycle / 2, 11 + head, str(i), size=9, fill=_LINE) for i in range(cycles)]
    middle: dict[str, float] = {}
    for n, (name, frequency, colour, words, marks) in enumerate(rows):
        top, bot = 22 + head + n * step, 22 + head + n * step + 20
        mid = (top + bot) / 2
        middle[name] = mid
        ink = _WAVE[colour][0] if colour else _INK
        pen = f'fill="none" stroke="{ink}" stroke-width="1.3"'
        for k, mark in enumerate(marks):   # shade the chosen cycles behind the wave
            if mark:
                out.append(f'<rect x="{left + k * cycle}" y="{top - 4}" width="{cycle}" height="{bot - top + 8}" fill="{_WAVE[mark][1]}"/>')
        out.append(_text(left - 10, mid + 4, f"{name} ({frequency})" if frequency else name, "end", fill=ink))
        values = []
        for w in words:
            values.append(values[-1] if w == "." and values else w)
        i = 0
        level = None
        while i < len(values):
            v, j = values[i], i + 1
            while j < len(values) and values[j] == v:
                j += 1
            x1, x2 = left + i * cycle, left + j * cycle
            if v.startswith("clock"):
                kind, _s, divide = v.partition("/")
                half = int(divide or 1) * cycle / 2
                high, low = (bot, top) if kind == "clock_inv" else (top, bot)
                d, x, first = f"M{x1} {low}", x1, True
                while x < x2:
                    y = high if first else low
                    x = min(x2, x + half)
                    d += f"V{y}H{x:.0f}"
                    first = not first
                out.append(f'<path d="{d}" {pen}/>')
                level = None
            elif v in ("0", "1"):
                y = top if v == "1" else bot
                edge = f"M{x1} {level}V{y}" if level is not None and level != y else f"M{x1} {y}"
                out.append(f'<path d="{edge}H{x2}" {pen}/>')
                level = y
            elif v in ("z", "Z"):   # not driven
                out.append(f'<path d="M{x1} {mid}H{x2}" {pen} stroke-dasharray="5 3"/>')
                level = None
            else:
                unknown = v in ("x", "X")
                out.append(f'<path d="M{x1} {mid}L{x1 + 4} {top}H{x2 - 4}L{x2} {mid}L{x2 - 4} {bot}H{x1 + 4}Z" '
                           f'fill="{"#e5e7eb" if unknown else (_WAVE[colour][1] if colour else _FILL)}" stroke="{ink}"/>')
                if not unknown:
                    out.append(_text((x1 + x2) / 2, mid + 4, v, size=10))
                level = None
            i = j
    notes: list[str] = []
    for kind, at, colour, dash, text in extras:
        ink = _WAVE[colour][0] if colour else _LINE
        dashes = {"dashed": ' stroke-dasharray="7 4"', "dotted": ' stroke-dasharray="2 3"', "": ""}[dash]
        if kind == "arrow":
            a, i, b, j = at
            if a not in middle or b not in middle:
                raise FigureError(f"arrow: no signal named {a if a not in middle else b}")
            x1, y1, x2, y2 = left + int(i) * cycle, middle[a], left + int(j) * cycle, middle[b]
            out.append(f'<path d="M{x1} {y1}C{x1 + 22} {y1} {x2 - 22} {y2} {x2} {y2}" fill="none" stroke="{ink}" stroke-width="1.4"{dashes} marker-end="url(#{"fa-" + ink[1:] if colour else "fa"})"/>')
            if text:
                out.append(f'<g style="paint-order:stroke" stroke="#fff" stroke-width="3">{_text((x1 + x2) / 2, (y1 + y2) / 2 - 3, text, size=10, fill=ink)}</g>')
        elif kind == "span":
            x1, x2 = left + int(at[0]) * cycle, left + (int(at[1]) + 1) * cycle
            out.append(f'<path d="M{x1 + 2} 18V13H{x2 - 2}V18" fill="none" stroke="{ink}"/>' + _text((x1 + x2) / 2, 10, text, size=10, fill=ink))
        elif kind == "gap":
            x = left + int(at[0]) * cycle
            zig = "".join(f"L{x + (5 if k % 2 else -5)} {y}" for k, y in enumerate(range(18 + head, height - 6, 10)))
            out.append(f'<path d="M{x} {14 + head}{zig}" fill="none" stroke="#fff" stroke-width="7"/><path d="M{x} {14 + head}{zig}" fill="none" stroke="{ink}"/>')
            if text:
                out.append(_text(x, height - 1, text, size=9, fill=ink))
        else:
            x = left + int(at[0]) * cycle
            if kind == "mark":
                out.append(f'<path d="M{x} {14 + head}V{height - 8}" stroke="{ink}" stroke-width="1.5"{dashes}/>')
                if text:
                    out.append(_text(x + 3, height - 1, text, size=9, anchor="start", fill=ink))
            else:
                out.append(_text(x + 8, 20 + head, _BADGES[len(notes) % 20], size=13, fill="#a16207"))
                notes.append(text)
    listed = "".join(f'<div style="font-size:12px">{_BADGES[n % 20]} {html.escape(t)}</div>' for n, t in enumerate(notes))
    return _svg(width, height + 8 if extras else height, "timing diagram", "".join(out)) + listed


def bits(source: str) -> str:
    """Register picture: one field per line, ``15:8 NAME RW 0`` ; ``# title`` lines are comments."""
    fields = []
    for line in _lines(source):
        m = re.fullmatch(r"(\d{1,3})(?::(\d{1,3}))?\s+(\w+)(?:\s+(\w+))?(?:\s+([\w']+))?", line)
        if not m or not 0 <= int(m[2] or m[1]) <= int(m[1]) < 128:
            raise FigureError(f"not 'MSB:LSB NAME ACCESS RESET': {line}")
        fields.append((int(m[1]), int(m[2] or m[1]), m[3], m[4] or "", m[5] or ""))
    if not fields:
        raise FigureError("no fields")
    top = max(f[0] for f in fields)
    size = 32 if top < 32 else 64 if top < 64 else 128
    step = 640 / size
    out = [f'<rect x="1" y="16" width="640" height="30" fill="#f1f5f9" stroke="{_LINE}"/>']
    for msb, lsb, name, access, reset in fields:
        x, w = 1 + (size - 1 - msb) * step, (msb - lsb + 1) * step
        out.append(f'<rect x="{x:.1f}" y="16" width="{w:.1f}" height="30" fill="{_FILL}" stroke="{_LINE}"><title>'
                   f"{html.escape(f'{name} [{msb}:{lsb}] {access} {reset}')}</title></rect>")
        if len(name) * 6 <= w:
            out.append(_text(x + w / 2, 35, name, size=10))
        out.append(_text(x + 1, 12, str(msb), "start", size=9))
        if msb != lsb:
            out.append(_text(x + w - 1, 12, str(lsb), "end", size=9))
        below = " ".join(t for t in (access, reset) if t)
        if len(below) * 5 <= w:
            out.append(_text(x + w / 2, 58, below, size=9, fill=_LINE))
    return _svg(642, 64, "register bits", "".join(out))


def _drawing(source: str) -> str:
    try:
        return drawing(source)
    except ValueError as exc:
        raise FigureError(str(exc)) from exc


KINDS = {"fsm": fsm, "timing": timing, "drawing": _drawing, "bits": bits}


def figure(kind: str, source: str) -> str:
    """The drawing for a fenced block; a line that cannot be read is said, and the text stays visible."""
    try:
        return KINDS[kind](source)
    except FigureError as exc:
        return (f'<div class="note warn">{kind} figure not drawn: {html.escape(str(exc))}</div>'
                f'<pre class="code">{html.escape(source)}</pre>')