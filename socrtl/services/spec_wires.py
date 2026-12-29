"""Orthogonal wires for the spec diagrams: a dot where one net branches or joins, a hop where two nets only cross."""

from __future__ import annotations

import html

_R = 5          # hop radius
_STROKE = "#64748b"
_BUS = "#3b5b85"


def _segments(points: list[tuple[float, float]]):
    return [(a, b) for a, b in zip(points, points[1:]) if a != b]


def _dots(segments: list) -> set[tuple[float, float]]:
    """Points of one net where three or more directions meet."""
    out = set()
    for p in {q for s in segments for q in s}:
        ways = set()
        for (ax, ay), (bx, by) in segments:
            if ay == by == p[1] and min(ax, bx) <= p[0] <= max(ax, bx):
                ways |= {w for w, there in (("l", min(ax, bx) < p[0]), ("r", max(ax, bx) > p[0])) if there}
            elif ax == bx == p[0] and min(ay, by) <= p[1] <= max(ay, by):
                ways |= {w for w, there in (("u", min(ay, by) < p[1]), ("d", max(ay, by) > p[1])) if there}
        if len(ways) >= 3:
            out.add(p)
    return out


def wires(routes: list[tuple[str, list[tuple[float, float]], bool, str, str]], marker: str,
          labels: dict[str, str] | None = None) -> str:
    """SVG of ``routes`` = (net, points, bus?, bus size, tooltip). Only horizontal and vertical segments."""
    vertical = [(net, a[0], min(a[1], b[1]), max(a[1], b[1])) for net, pts, _bus, _s, _t in routes
                for a, b in _segments(pts) if a[0] == b[0]]
    nets: dict[str, list] = {}
    out = []
    for net, pts, bus, size, tip in routes:
        segs = _segments(pts)
        nets.setdefault(net, []).extend(segs)
        d = f"M{pts[0][0]:.0f} {pts[0][1]:.0f}"
        for (ax, ay), (bx, by) in segs:
            if ay == by:
                sign = 1 if bx > ax else -1
                last = None
                for x in sorted({x for n, x, lo, hi in vertical
                                 if n != net and lo < ay < hi and min(ax, bx) + _R < x < max(ax, bx) - _R}, reverse=sign < 0):
                    if last is not None and abs(x - last) < 2 * _R:
                        continue
                    d += f"H{x - sign * _R:.0f}A{_R} {_R} 0 0 {1 if sign > 0 else 0} {x + sign * _R:.0f} {ay:.0f}"
                    last = x
                d += f"H{bx:.0f}"
            else:
                d += f"V{by:.0f}"
        out.append(f'<path d="{d}" fill="none" stroke="{_BUS if bus else _STROKE}" stroke-width="{2.2 if bus else 1}" marker-end="url(#{marker})">'
                   f"<title>{tip}</title></path>")
        if size:   # bus slash and size next to the source, away from the pins
            x, y = pts[0][0] + 7, pts[0][1]
            out.append(f'<path d="M{x - 3:.0f} {y + 4:.0f}L{x + 3:.0f} {y - 4:.0f}" stroke="{_BUS}" stroke-width="1"/>'
                       f'<text x="{x:.0f}" y="{y - 5:.0f}" font-size="8" text-anchor="middle" fill="{_BUS}">{size}</text>')
    for net, pts, _bus, _size, _tip in routes:   # what the wire carries, above its last level stretch
        text = (labels or {}).get(net)
        level = [(a, b) for a, b in _segments(pts) if a[1] == b[1]]
        if text and level:
            (ax, ay), (bx, _by) = level[-1]
            text = text if len(text) <= 34 else text[:33] + "\u2026"
            out.append(f'<text x="{max(ax, bx) - 12:.0f}" y="{ay - 3:.0f}" font-size="9" text-anchor="end" fill="#0b2a4a" '
                       f'stroke="#fff" stroke-width="3" paint-order="stroke">{html.escape(text)}</text>')
    for segs in nets.values():
        out += [f'<circle cx="{x:.0f}" cy="{y:.0f}" r="3.5" fill="#334155"/>' for x, y in _dots(segs)]
    return "".join(out)