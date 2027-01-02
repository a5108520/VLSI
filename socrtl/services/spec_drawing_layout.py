"""Layout of the ```drawing figure (the shapes themselves are in spec_drawing).

    shape <id> <kind> <colour> [dashed|dotted] "label\\nsecond line" [in <parent>]
    wire <id> <id> [arrow|both|line] [bus] [dashed|dotted] [<colour>] [pin N] [top|bottom] "label" [note "text"]
    group <id> <colour> [dashed|dotted] "title" : <id> <id> ...
    note [<id>] "text"        legend "text"        same <id> <id>        direction down

Every group (and every shape with children) has a band of its own, so a frame never surrounds an outside shape."""

from __future__ import annotations

import html
import re

from socrtl.services.spec_drawing import COLOURS, GATES, _layers, _shape, _size

_INK, _LINE = "#1a1a1a", "#475569"
_STROKES = {"red": "#c62828", "green": "#2e7d32", "blue": "#1565c0", "orange": "#e65100", "purple": "#6a1b9a",
            "gray": "#6b7280", "yellow": "#a16207"}
_DASH = {"dashed": ' stroke-dasharray="7 4"', "dotted": ' stroke-dasharray="2 3"', "solid": ""}
_QUOTED = r'"([^"]*)"'


def _badge(n: int) -> str:
    return chr(0x2460 + n) if n < 20 else f"({n + 1})"


def _words(rest: str, line: str) -> tuple[list[str], str, str]:
    """(plain words, label, note) of what follows the names of a shape or wire line."""
    found = re.search(rf"\bnote\s+{_QUOTED}", rest)
    note = found[1] if found else ""
    rest = rest[:found.start()] + rest[found.end():] if found else rest
    labels = re.findall(_QUOTED, rest)
    if len(labels) > 1 or rest.count('"') % 2:
        raise ValueError(f"one quoted label per line: {line}")
    return re.sub(_QUOTED, " ", rest).split(), labels[0] if labels else "", note


def _parse(source: str) -> dict:
    d: dict = {"shapes": {}, "wires": [], "groups": {}, "parent": {}, "notes": [], "legend": [], "same": [], "down": False}
    for line in (x.strip() for x in source.splitlines()):
        if not line or line.startswith("#"):
            continue
        if line == "direction down":
            d["down"] = True
        elif m := re.fullmatch(r"shape\s+(\w+)\s+([a-z0-9]+)\s+(\w+)\s+(.*)", line):
            if m[1] in d["shapes"]:
                raise ValueError(f"two shapes are named {m[1]}")
            words, label, _note = _words(m[4], line)
            if "in" in words:
                at = words.index("in")
                if at + 1 >= len(words):
                    raise ValueError(f"'in' needs a parent name: {line}")
                d["parent"][m[1]] = words[at + 1]
                del words[at:at + 2]
            if any(w not in _DASH for w in words) or '"' not in m[4]:
                raise ValueError(f"not a shape or wire line: {line}")
            d["shapes"][m[1]] = (m[2], m[3], label, words[0] if words else "solid")
        elif m := re.fullmatch(r"wire\s+(\w+)\s+(\w+)\b(.*)", line):
            words, label, note = _words(m[3], line)
            wire = {"a": m[1], "b": m[2], "end": "arrow", "bus": False, "dash": "solid", "colour": "", "pin": 0,
                    "side": "", "label": label, "note": note}
            while words:
                w = words.pop(0)
                if w in ("arrow", "both", "line"):
                    wire["end"] = w
                elif w == "bus":
                    wire["bus"] = True
                elif w in _DASH:
                    wire["dash"] = w
                elif w in _STROKES:
                    wire["colour"] = w
                elif w in ("top", "bottom"):
                    wire["side"] = w
                elif w == "pin" and words and re.fullmatch(r"[1-9]\d?", words[0]):
                    wire["pin"] = int(words.pop(0))
                else:
                    raise ValueError(f"not a shape or wire line: {line}")
            d["wires"].append(wire)
        elif m := re.fullmatch(rf"group\s+(\w+)\s+(\w+)(?:\s+(dashed|dotted|solid))?\s+{_QUOTED}\s*:\s*([\w ]+)", line):
            d["groups"][m[1]] = (m[2], m[3] or "solid", m[4], m[5].split())
        elif m := re.fullmatch(rf"note(?:\s+(\w+))?\s+{_QUOTED}", line):
            d["notes"].append((m[1] or "", m[2]))
        elif m := re.fullmatch(r'legend\s+"?([^"]*)"?', line):
            d["legend"].append(m[1])
        elif m := re.fullmatch(r"same\s+((?:\w+\s*){2,})", line):
            d["same"].append(m[1].split())
        else:
            raise ValueError(f"not a shape or wire line: {line}")
    _check(d)
    return d


def _check(d: dict) -> None:
    shapes = d["shapes"]
    if not shapes:
        raise ValueError("no shapes")
    for w in d["wires"]:
        if w["a"] not in shapes or w["b"] not in shapes:
            raise ValueError(f"wire {w['a']} {w['b']}: no shape with that name")
    names = [n for n, _t in d["notes"] if n] + [x for row in d["same"] for x in row] + list(d["parent"].values())
    for g, (_c, _s, _t, members) in d["groups"].items():
        if g in shapes:
            raise ValueError(f"group {g}: a shape has that name")
        for m in members:
            if m in d["parent"]:
                raise ValueError(f"group {g}: {m} is already inside {d['parent'][m]}")
            if m not in shapes:
                raise ValueError(f"group {g}: no shape named {m}")
            d["parent"][m] = g
    for name in names:
        if name not in shapes:
            raise ValueError(f"no shape named {name}")
    for start in d["parent"]:
        seen, at = set(), start
        while at in d["parent"]:
            if at in seen:
                raise ValueError(f"{at} is inside itself")
            seen.add(at)
            at = d["parent"][at]


def _marker(colour: str) -> str:
    return "da" + (f"-{colour}" if colour else "")


def _defs(wires: list[dict]) -> str:
    out = ""
    for colour in sorted({w["colour"] for w in wires} | {""}):
        out += (f'<marker id="{_marker(colour)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" '
                f'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{_STROKES.get(colour, _LINE)}"/></marker>')
    return f"<defs>{out}</defs>"


def _wire(points: list[tuple[float, float]], w: dict) -> str:
    d = "M" + "L".join(f"{px:.0f} {py:.0f}" for px, py in points)
    end = f' marker-end="url(#{_marker(w["colour"])})"' if w["end"] != "line" else ""
    start = f' marker-start="url(#{_marker(w["colour"])})"' if w["end"] == "both" else ""
    return (f'<path d="{d}" fill="none" stroke="{_STROKES.get(w["colour"], _LINE)}" stroke-width="{3.5 if w["bus"] else 1.5}"'
            f'{_DASH[w["dash"]]}{start}{end}/>')


def _text(x: float, y: float, label: str, size: int = 12, anchor: str = "middle", fill: str = _INK) -> str:
    rows = label.split("\\n")
    spans = html.escape(label) if len(rows) == 1 else "".join(f'<tspan x="{x:.0f}" dy="{0 if n == 0 else size + 2}">{html.escape(r)}</tspan>' for n, r in enumerate(rows))
    return f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}">{spans}</text>'


def _body(d: dict, sid: str, box: tuple[float, float, float, float]) -> str:
    kind, colour, label, dash = d["shapes"][sid]
    x, y, w, h = box
    drawn = _shape(kind, x, y, w, h, COLOURS.get(colour, "#ffffff"))
    if dash != "solid":
        drawn = drawn.replace('stroke-width="1.5"', f'stroke-width="1.5"{_DASH[dash]}')
    lines = label.count("\\n")
    text = _text(x + w / 2, y + h + 14 if kind in GATES else y + h / 2 + 4 - lines * 7, label) if label else ""
    hover = "".join(f"<title>{html.escape(t)}</title>" for n, t in d["notes"] if n == sid)
    return f"<g>{hover}{drawn}{text}</g>"


def _sized(d: dict, sid: str, inputs: int) -> tuple[int, int]:
    kind, _c, label, _s = d["shapes"][sid]
    w, h = _size(kind, inputs)
    rows = label.split("\\n")
    if kind not in GATES and kind not in ("mux", "demux"):
        w, h = max(w, 7 * max(len(r) for r in rows) + 20), max(h, 16 * len(rows) + 20)
    return w, h


def _svg(width: float, height: float, body: str, below: str) -> str:
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" '
            f'style="max-width:100%;height:auto" role="img" aria-label="drawing">{body}</svg></div>{below}')


def _below(d: dict, notes: list[tuple[str, str]]) -> str:
    rows = "".join(f"<div>{_badge(n)} {html.escape(where)}{html.escape(text)}</div>" for n, (where, text) in enumerate(notes))
    rows += "".join(f"<div><i>{html.escape(t)}</i></div>" for t in d["legend"])
    return f'<div style="font-size:12px;margin:2px 0 8px">{rows}</div>' if rows else ""


def _notes(d: dict) -> tuple[list[tuple[str, str]], dict[str, list[int]], dict[int, int]]:
    """The numbered list under the drawing, the badges of each shape and of each wire."""
    listed, shapes, wires = [], {}, {}
    for name, text in d["notes"]:
        if name:
            shapes.setdefault(name, []).append(len(listed))
        label = d["shapes"][name][2].replace("\\n", " ") if name else ""
        listed.append((f"{label or name}: " if name else "", text))
    for n, w in enumerate(d["wires"]):
        if w["note"]:
            wires[n] = len(listed)
            listed.append(("", w["note"]))
    return listed, shapes, wires


def draw(source: str) -> str:
    d = _parse(source)
    if d["down"]:
        if d["groups"] or d["parent"] or d["same"] or any(w["side"] for w in d["wires"]):
            raise ValueError("groups, parent blocks, same and top / bottom need the left to right layout")
        return _down(d)
    parent, shapes = d["parent"], d["shapes"]
    containers = set(parent.values())
    ids = [i for i in shapes if i not in containers]   # a shape with children is drawn as their frame
    if not ids:
        raise ValueError("no shapes")

    def leaf(name: str) -> str:
        while name in containers:
            name = next(i for i in [*shapes, *d["groups"]] if parent.get(i) == name)
        return name

    ends = [(leaf(w["a"]), leaf(w["b"])) for w in d["wires"]]
    layer, back = _layers(ids, [(a, b) for a, b in ends])
    for row in d["same"]:
        column = max(layer[leaf(x)] for x in row)
        for x in row:
            layer[leaf(x)] = column
    slot: dict[int, int] = {}
    count: dict[str, int] = {}
    for sid in ids:
        into = [n for n, (_a, b) in enumerate(ends) if b == sid and not d["wires"][n]["side"]]
        taken = {d["wires"][n]["pin"] for n in into if d["wires"][n]["pin"]}
        free = (k for k in range(1, 200) if k not in taken)
        for n in into:
            slot[n] = d["wires"][n]["pin"] or next(free)
        count[sid] = max([slot[n] for n in into], default=0)
    size = {i: _sized(d, i, count[i]) for i in ids}
    columns = max(layer.values()) + 1
    xs, x = [], 30
    for c in range(columns):
        xs.append(x)
        x += max((size[i][0] for i in ids if layer[i] == c), default=0) + 90
    boxes: dict[str, tuple[float, float, float, float]] = {}
    frames: dict[str, tuple[float, float, float, float]] = {}
    top = 40 if any(w["side"] == "top" for w in d["wires"]) else 20
    if top == 40 and containers:
        top = 64

    def band(owner: str | None, y: float) -> float:
        """Place what is directly in ``owner``; returns the bottom of the band."""
        mine = [i for i in ids if parent.get(i) == owner]
        at = [y] * columns
        for sid in mine:
            c = layer[sid]
            boxes[sid] = (xs[c], at[c], *size[sid])
            at[c] += size[sid][1] + 40
        bottom = max(at) if mine else y
        for child in [i for i in [*shapes, *d["groups"]] if i in containers and parent.get(i) == owner]:
            end = band(child, bottom + 24)
            inside = [boxes[i] for i in ids if _within(parent, i, child)] + [frames[i] for i in frames if _within(parent, i, child)]
            left, right = min(b[0] for b in inside) - 14, max(b[0] + b[2] for b in inside) + 14
            frames[child] = (left, bottom, right - left, end - 24 - bottom)
            bottom = end
        return bottom

    band(None, top)
    boxes.update(frames)
    listed, shape_badges, wire_badges = _notes(d)
    frame_svg = ""
    for name in sorted(frames, key=lambda n: -frames[n][2] * frames[n][3]):
        fx, fy, fw, fh = frames[name]
        colour, dash, title = (d["groups"][name][:3] if name in d["groups"]
                               else (shapes[name][1], shapes[name][3], shapes[name][2]))
        hover = "".join(f"<title>{html.escape(t)}</title>" for n, t in d["notes"] if n == name)
        frame_svg += (hover and f"<g>{hover}") + (f'<rect x="{fx:.0f}" y="{fy:.0f}" width="{fw:.0f}" height="{fh:.0f}" rx="8" fill="{COLOURS.get(colour, "#ffffff")}" '
                      f'fill-opacity="0.35" stroke="{_LINE}"{_DASH[dash]}/>'
                      + _text(fx + 8, fy + 15, title.replace("\\n", " "), 12, "start")) + ("</g>" if hover else "")
    lines = ""
    low = max(b[1] + b[3] for b in boxes.values()) + 20
    loops = 0
    for n, w in enumerate(d["wires"]):
        a, b = w["a"], w["b"]
        ax, ay, aw, ah = boxes[a]
        bx, by, bw, bh = boxes[b]
        x1, y1 = ax + aw, ay + ah / 2
        if w["side"]:
            cx, y2 = bx + bw / 2, by if w["side"] == "top" else by + bh
            turn = by - 14 if w["side"] == "top" else by + bh + 14
            if w["side"] == "top":
                turn = min([turn] + [frames[f][1] - 6 for f in frames if _within(parent, b, f)])
            points = [(x1, y1), (x1 + 16, y1), (x1 + 16, turn), (cx, turn), (cx, y2)]
            tx, ty = cx, turn - 4
        else:
            x2, y2 = bx, by + bh * slot[n] / (count[leaf(b)] + 1)
            if n in back or layer[leaf(b)] <= layer[leaf(a)]:   # feedback runs under the drawing
                y = low + loops * 12
                loops += 1
                points = [(x1, y1), (x1 + 20, y1), (x1 + 20, y), (x2 - 20, y), (x2 - 20, y2), (x2, y2)]
                tx, ty = (x1 + x2) / 2, y - 4
            else:
                mid = x2 - 30 - (slot[n] % 5) * 8
                points = [(x1, y1), (mid, y1), (mid, y2), (x2, y2)]
                tx, ty = (mid + x2) / 2, y2 - 4
        lines += _wire(points, w)
        label = " ".join(t for t in (w["label"].replace("\\n", " "), _badge(wire_badges[n]) if n in wire_badges else "") if t)
        if label:
            hover = f"<title>{html.escape(w['note'])}</title>" if w["note"] else ""
            lines += f"<g>{hover}{_text(tx, ty, label, 11)}</g>"
    drawn = "".join(_body(d, s, boxes[s]) for s in ids)
    for name, numbers in shape_badges.items():
        bx, by, bw, _bh = boxes[name]
        drawn += _text(bx + bw - 2, by - 3, "".join(_badge(k) for k in numbers), 13, "end", "#a16207")
    width = max(b[0] + b[2] for b in boxes.values()) + 30
    height = low + loops * 12 + 10
    return _svg(width, height, _defs(d["wires"]) + frame_svg + lines + drawn, _below(d, listed))


def _within(parent: dict[str, str], name: str, owner: str) -> bool:
    while name in parent:
        name = parent[name]
        if name == owner:
            return True
    return False


def _down(d: dict) -> str:
    """Workflow: one row per step, top to bottom; a loop back runs up the right side."""
    shapes, ids = d["shapes"], list(d["shapes"])
    layer, back = _layers(ids, [(w["a"], w["b"]) for w in d["wires"]])
    rows = [[i for i in ids if layer[i] == n] for n in range(max(layer.values()) + 1)]
    size = {i: (max(150, _sized(d, i, 0)[0]), 70 if shapes[i][0] == "diamond" else max(46, 16 * (shapes[i][2].count("\\n") + 1) + 20))
            for i in ids}
    span = max(sum(size[i][0] + 60 for i in row) for row in rows)
    boxes: dict[str, tuple[float, float, float, float]] = {}
    y = 20
    for row in rows:
        x = 20 + (span - sum(size[i][0] + 60 for i in row)) / 2
        for i in row:
            boxes[i] = (x, y, *size[i])
            x += size[i][0] + 60
        y += max(size[i][1] for i in row) + 50
    listed, shape_badges, wire_badges = _notes(d)
    lines, loops = "", 0
    for n, w in enumerate(d["wires"]):
        a, b = w["a"], w["b"]
        ax, ay, aw, ah = boxes[a]
        bx, by, bw, bh = boxes[b]
        if n in back or layer[b] <= layer[a]:
            side = span + 40 + loops * 14
            loops += 1
            points = [(ax + aw, ay + ah / 2), (side, ay + ah / 2), (side, by + bh / 2), (bx + bw, by + bh / 2)]
            tx, ty, anchor = side - 4, (ay + by) / 2, "end"
        else:
            x1, y1, x2 = ax + aw / 2, ay + ah, bx + bw / 2
            points = [(x1, y1), (x1, by - 25), (x2, by - 25), (x2, by)]
            tx, ty, anchor = x2 + 6, by - 8, "start"
        lines += _wire(points, w)
        label = " ".join(t for t in (w["label"], _badge(wire_badges[n]) if n in wire_badges else "") if t)
        if label:
            lines += _text(tx, ty, label, 11, anchor)
    drawn = "".join(_body(d, s, boxes[s]) for s in ids)
    for name, numbers in shape_badges.items():
        bx, by, bw, _bh = boxes[name]
        drawn += _text(bx + bw - 2, by - 3, "".join(_badge(k) for k in numbers), 13, "end", "#a16207")
    width = span + 60 + loops * 14
    height = max(b[1] + b[3] for b in boxes.values()) + 20
    return _svg(width, height, _defs(d["wires"]) + lines + drawn, _below(d, listed))