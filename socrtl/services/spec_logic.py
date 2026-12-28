"""RTL logic diagrams for the spec: one connected schematic per module, from the logic graph.

Signals flow left to right; a shared signal appears once and feedback runs below. Clock and reset are written on the
flip-flop, not wired."""

from __future__ import annotations

import html

from socrtl.model.schema import DesignModel
from socrtl.services.logic_service.ir import SYMBOL, LogicGraph, LogicNode, Op
from socrtl.services.logic_service.service import logic_graph
from socrtl.services.spec_wires import wires

MAX_NODES = 150        # per drawing; a bigger one is unreadable on paper
_W, _H, _DX, _DY = 36, 24, 110, 46
_LEFT = 120            # room for the names of the leftmost signals
_GATES = {Op.AND: (False, "and"), Op.NAND: (True, "and"), Op.LAND: (False, "and"), Op.OR: (False, "or"),
          Op.NOR: (True, "or"), Op.LOR: (False, "or"), Op.XOR: (False, "xor"), Op.XNOR: (True, "xor"),
          Op.NOT: (True, "not"), Op.LNOT: (True, "not")}


def _short(s: str, n: int = 26) -> str:
    return s if len(s) <= n else s[:n - 1] + "\u2026"


def _text(x: float, y: float, s: str, anchor: str = "middle", size: int = 11, fill: str = "#1a1a1a") -> str:
    return (f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{fill}">'
            f'{html.escape(_short(s))}</text>')


def _leaf(n: LogicNode, sink: str) -> bool:
    return n.id != sink and n.op in (Op.SIGNAL, Op.CONST)


def _inputs(n: LogicNode) -> list:
    skip = ("clk", "rst") if n.op == Op.DFF else ()
    return [p for p in n.pins if p.src and p.name not in skip]


def _shape(n: LogicNode, x: float, y: float, nodes: dict[str, LogicNode]) -> str:
    color = {Op.DFF: "#dcefd9", Op.MUX: "#e7dcf5"}.get(n.op, "#d8e8fb")   # the block diagram palette
    pen = f'fill="{color}" stroke="#334155" stroke-width="1.1"'
    top, bot, mid, r = y - _H / 2, y + _H / 2, x + _W / 2, x + _W
    if n.op in _GATES:
        bubble, kind = _GATES[n.op]
        end = r - (6 if bubble else 0)
        if kind == "and":
            d = f"M{x} {top}H{end - 12}C{end + 4} {top} {end + 4} {bot} {end - 12} {bot}H{x}Z"
        elif kind == "not":
            d = f"M{x + 8} {top + 3}L{end} {y}L{x + 8} {bot - 3}ZM{x} {y}H{x + 8}"
        else:
            d = f"M{x} {top}Q{end - 10} {top} {end} {y}Q{end - 10} {bot} {x} {bot}Q{x + 9} {y} {x} {top}Z"
            if kind == "xor":
                d += f"M{x - 4} {bot}Q{x + 5} {y} {x - 4} {top}"
        s = f'<path d="{d}" {pen}/>'
        return s + (f'<circle cx="{end + 3}" cy="{y}" r="3" {pen}/>' if bubble else "")
    if n.op == Op.MUX:
        return f'<path d="M{x + 8} {top - 3}L{r - 8} {top + 4}V{bot - 4}L{x + 8} {bot + 3}ZM{x} {y}H{x + 8}M{r - 8} {y}H{r}" {pen}/>'
    if n.op == Op.DFF:
        clk = next((nodes[p.src].label for p in n.pins if p.name == "clk" and p.src), "")
        rst = next((nodes[p.src].label for p in n.pins if p.name == "rst" and p.src), "")
        s = (f'<rect x="{x}" y="{top - 2}" width="{_W}" height="{_H + 4}" {pen}/>' + _text(mid, y + 2, "DFF", size=9)
             + f'<path d="M{mid - 4} {bot + 2}L{mid} {bot - 4}L{mid + 4} {bot + 2}" fill="none" stroke="#334155"/>')
        edge = "falling " if n.params.get("edge") == "negedge" else ""
        s += _text(mid, bot + 12, edge + clk, size=9, fill="#475569")
        if rst:
            low = "!" if n.params.get("rst_active") == "low" else ""
            s += _text(mid, top - 6, f"rst {low}{rst} = {n.params.get('rst_value', '')}", size=9, fill="#475569")
        return s
    dash = ' stroke-dasharray="4 3"' if n.op in (Op.PROCESS, Op.UNKNOWN, Op.DYN_SELECT, Op.EXPAND) else ""
    name = SYMBOL.get(n.op) or n.op.value
    tip = html.escape(n.reason or n.expr_text or name)
    return (f'<rect x="{x}" y="{top}" width="{_W}" height="{_H}" rx="4" {pen}{dash}><title>{tip}</title></rect>'
            + _text(mid, y + 3, _short(name, 6), size=9))


def _edges(nodes: dict[str, LogicNode]) -> list[tuple[str, str, object]]:
    """(source, target, pin) of every wire. Clock and reset are written on the flip-flop, not wired."""
    return [(p.src, n.id, p) for n in nodes.values() for p in _inputs(n) if p.src in nodes]


def _place(ids: list[str], edges: list, _pins_of: dict) -> tuple[dict, dict, set]:
    """(column, row, feedback wires). Columns follow the signal flow; a long wire keeps a free row in every column
    it crosses, so it never runs through a box."""
    nxt: dict[str, list[str]] = {}
    for a, b, _pin in edges:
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

    fed = {b for _a, b, _pin in edges}
    for v in sorted(ids, key=lambda v: v in fed):
        if v not in state:
            visit(v)
    col = {v: 0 for v in ids}
    for v in reversed(order):
        for w in nxt.get(v, ()):
            if (v, w) not in back:
                col[w] = max(col[w], col[v] + 1)
    columns: list[list] = [[] for _ in range(max(col.values()) + 1)]
    for v in reversed(order):
        columns[col[v]].append(v)
    before: dict = {}
    for a, b, _pin in edges:
        if (a, b) in back:
            continue
        prev = a
        for c in range(col[a] + 1, col[b]):
            dummy = (a, c)          # one pass-through per net and column, shared by all its targets
            if dummy not in before:
                columns[c].append(dummy)
                before[dummy] = [prev]
            prev = dummy
        before.setdefault(b, []).append(prev)
    row: dict = {}
    for items in columns:
        want = {v: (sum(row[u] for u in before[v]) / len(before[v]) if before.get(v) else i)
                for i, v in enumerate(items)}
        free = 0.0
        for v in sorted(items, key=lambda v: want[v]):
            row[v] = max(free, want[v])
            free = row[v] + 1
    # second look from the outputs: order each column by where its signals are used (mux pins stay in pin order)
    used: dict = {}
    for a, b, pin in edges:
        if (a, b) not in back and col[b] == col[a] + 1:
            names = [p.name for p in _pins_of[b]]
            used.setdefault(a, []).append((b, names.index(pin.name) / 10))
    for items in reversed(columns[:-1]):
        want = {v: (sum(row[b] + k for b, k in used[v]) / len(used[v]) if v in used else row[v]) for v in items}
        free = 0.0
        for v in sorted(items, key=lambda v: want[v]):
            row[v] = max(free, round(want[v]))
            free = row[v] + 1
    return col, row, back


def _order(left: dict, right: dict) -> list:
    """Track order of the nets in one gap: a net leaving at a height turns before the net arriving at that height."""
    after = {n: [m for m in right if m != n and any(abs(y - z) < 3 for y in left.get(n, ()) for z in right[m])]
             for n in right}
    done: list = []
    seen: set = set()

    def visit(n) -> None:
        if n not in seen:
            seen.add(n)
            for m in after[n]:
                visit(m)
            done.append(n)

    for n in sorted(right, key=lambda n: min(right[n])):
        visit(n)
    return done[::-1]


def _draw(nodes: dict[str, LogicNode], title: str) -> str:
    """One inline SVG of the connected logic in ``nodes``. Every net has its own vertical track in every gap."""
    edges = _edges(nodes)
    ids = [i for i in nodes if any(i in (a, b) for a, b, _pin in edges)]
    col, row, back = _place(ids, edges, {i: _inputs(nodes[i]) for i in ids})
    last = max(col.values())
    ypos = lambda v: 40 + row[v] * _DY

    def pin_y(b: str, pin) -> float:
        n = nodes[b]
        if n.op == Op.SIGNAL:
            return ypos(b)
        pins = [p for p in _inputs(n) if p.src in nodes]
        return ypos(b) - _H / 2 + _H * (pins.index(pin) + 1) / (len(pins) + 1)

    left: list[dict] = [{} for _ in range(last + 2)]     # gap g (index g+1) lies right of column g
    right: list[dict] = [{} for _ in range(last + 2)]
    low = 50 + max(row.values()) * _DY
    lanes: dict[str, float] = {}
    for a, b, pin in edges:
        if (a, b) in back:
            lane = lanes.setdefault(a, low + 9 * len(lanes))
            left[col[a] + 1].setdefault(a, set()).add(ypos(a))
            right[col[a] + 1].setdefault(a, set()).add(lane)
            left[col[b]].setdefault(a, set()).add(lane)
            right[col[b]].setdefault(a, set()).add(pin_y(b, pin))
            continue
        y = ypos(a)
        for c in range(col[a], col[b]):
            to = pin_y(b, pin) if c == col[b] - 1 else ypos((a, c + 1))
            left[c + 1].setdefault(a, set()).add(y)
            right[c + 1].setdefault(a, set()).add(to)
            y = to
    track: list[dict] = []
    xs: list[float] = []
    x = float(_LEFT)
    for g in range(last + 2):
        order = _order(left[g], right[g])
        wide = 0 if g == 0 and not order else 34 + 9 * len(order)
        track.append({net: x + 18 + 9 * i for i, net in enumerate(order)})
        x += wide
        if g <= last:
            xs.append(x)
            x += _W
    width, height = x + 180, low + 30 + 9 * len(lanes)
    driven = {b for _a, b, _pin in edges}
    feeds = {a for a, _b, _pin in edges}
    routes, marks, shapes, sized = [], [], [], set()
    for a, b, pin in edges:
        n = nodes[b]
        sx, sy, tx, ty = xs[col[a]] + _W, ypos(a), xs[col[b]], pin_y(b, pin)
        points = [(sx, sy)]
        if (a, b) in back:
            down, up = track[col[a] + 1][a], track[col[b]][a]
            points += [(down, sy), (down, lanes[a]), (up, lanes[a]), (up, ty)]
        else:
            y = sy
            for c in range(col[a], col[b]):
                to = ty if c == col[b] - 1 else ypos((a, c + 1))
                points += [(track[c + 1][a], y), (track[c + 1][a], to)]
                y = to
        points.append((tx, ty))
        bits = nodes[a].width or 1
        size = str(bits) if bits > 1 and a not in sized and nodes[a].op != Op.CONST else ""
        routes.append((a, points, bits > 1, size, html.escape(nodes[a].label)))
        sized.add(a)
        if n.op in (Op.MUX, Op.DFF):
            marks.append(_text(tx - 3, ty - 2, {"true": "1", "false": "0"}.get(pin.name, pin.name), "end", 8, "#475569"))
        if pin.lo:
            hi = pin.lo + (pin.width or 1) - 1
            marks.append(_text(sx + 4, sy + 10, f"[{hi}:{pin.lo}]" if hi > pin.lo else f"[{pin.lo}]", "start", 8, "#475569"))
    for v in ids:
        n = nodes[v]
        x, y = xs[col[v]], ypos(v)
        if n.op == Op.CONST:
            shapes.append(_text(x + _W - 4, y + 4, n.const or n.label, "end", 11))
        elif n.op != Op.SIGNAL:
            shapes.append(_shape(n, x, y, nodes))
        elif v not in driven:    # read here, driven elsewhere
            shapes.append(_text(x + _W - 4, y + 4, n.label, "end", 11))
        elif v not in feeds:     # driven here, read elsewhere
            shapes.append(_text(x + 6, y + 4, n.label, "start", 11))
        else:                    # both: a named wire
            shapes.append(f'<path d="M{x} {y:.0f}H{x + _W}" stroke="#64748b" stroke-width="1"/>'
                          + _text(x + _W / 2, y - 5, n.label, "middle", 10))
    marker = ('<defs><marker id="la" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" '
              'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" fill="#475569"/></marker></defs>')
    return (f'<div style="overflow-x:auto"><svg viewBox="0 0 {width:.0f} {height:.0f}" width="{width:.0f}" '
            f'style="max-width:none" role="img" aria-label="{html.escape(title)}">{marker}{wires(routes, "la")}'
            f'{"".join(marks + shapes)}</svg></div>')


def _parts(nodes: dict[str, LogicNode]) -> list[dict[str, LogicNode]]:
    """Independent pieces of the logic."""
    root = {i: i for i in nodes}

    def find(i: str) -> str:
        while root[i] != i:
            root[i] = i = root[root[i]]
        return i

    edges = _edges(nodes)
    for a, b, _pin in edges:
        root[find(a)] = find(b)
    out: dict[str, dict] = {}
    for a, b, _pin in edges:
        for i in (a, b):
            out.setdefault(find(i), {})[i] = nodes[i]
    return list(out.values())


def _block(graph: LogicGraph, title: str) -> str:
    nodes = graph.by_id()
    notes = list(graph.notes)
    if graph.partial:
        notes.append("The logic of this block is incomplete here: it is over the size limit.")
    out = []
    if not any(n.op not in (Op.SIGNAL, Op.CONST) for n in graph.nodes):
        notes.insert(0, "No logic of its own.")
    elif len(nodes) <= MAX_NODES:
        out.append(_draw(nodes, title))
    else:
        for part in _parts(nodes):
            if len(part) <= MAX_NODES:
                out.append(_draw(part, title))
            else:
                names = ", ".join(n.label for n in part.values() if n.op == Op.SIGNAL and n.pins)
                notes.append(f"Too large to draw ({len(part)} elements): {names}")
    return "".join(out) + "".join(f'<p class="empty">{html.escape(x)}</p>' for x in notes)


def anchor(module: str) -> str:
    return f"logic-{module}"


def drawn_instances(model: DesignModel, scope: str, max_sub: int = 12) -> tuple[list, list]:
    """(instances whose module gets a schematic, instances over the limit)."""
    top = next((i for i in model.instances if i.path == scope), None)
    if top is None:
        return [], []
    todo, seen = [], set()
    for inst in [top, *(i for i in model.instances if i.parent_id == top.id)]:
        if inst.definition_id not in seen:
            seen.add(inst.definition_id)
            todo.append(inst)
    return todo[:max_sub + 1], todo[max_sub + 1:]


def module_logic(model: DesignModel, inst) -> str:
    """The RTL logic of one instance's module."""
    graph, _info = logic_graph(model, inst.path, max_ops=1000)
    return _block(graph, inst.path)
