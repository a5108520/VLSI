"""Render a laid-out schematic (the one the GUI already shows) as one inline SVG for the design dossier.

The GUI computes the ELK layout (gui/src/layout.ts) and sends a small, stable payload - boxes with a label and kind,
wires as polylines, the canvas size - so this never depends on React Flow internals. The SVG is self-contained
(inline styles, no fonts or scripts), vector (prints well) and uses the dossier's bright theme.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any

# the dossier's bright palette (white boxes, navy header strip with white text, light-blue port boxes, slate wires)
_BG = "#ffffff"
_NODE = "#ffffff"
_BOUND = "#eff6ff"
_NODE_BD = "#cbd5e1"
_HEAD = "#13235b"
_INK = "#ffffff"          # text on the navy header strip
_MUTED = "#64748b"
_WIRE = "#64748b"
_PORT_IN = "#2563eb"
_PORT_OUT = "#14b8a6"
_ACCENT = "#2563eb"


@dataclass
class SvgNode:
    id: str
    label: str
    kind: str              # instance | boundary | logic | const
    x: float
    y: float
    w: float
    h: float
    definition: str | None = None


@dataclass
class SvgEdge:
    points: list[tuple[float, float]]
    label: str = ""


@dataclass
class SvgSchematic:
    nodes: list[SvgNode] = field(default_factory=list)
    edges: list[SvgEdge] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0


def _esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def _poly(points: list[tuple[float, float]]) -> str:
    if len(points) < 2:
        return ""
    d = f"M {points[0][0]:.1f} {points[0][1]:.1f}"
    for x, y in points[1:]:
        d += f" L {x:.1f} {y:.1f}"
    return d


def _mid(points: list[tuple[float, float]]) -> tuple[float, float]:
    if not points:
        return (0.0, 0.0)
    if len(points) == 1:
        return points[0]
    total = 0.0
    segs = []
    for i in range(1, len(points)):
        dx = points[i][0] - points[i - 1][0]
        dy = points[i][1] - points[i - 1][1]
        length = (dx * dx + dy * dy) ** 0.5
        segs.append(length)
        total += length
    acc = 0.0
    for i, length in enumerate(segs):
        if acc + length >= total / 2:
            t = 0.0 if length == 0 else (total / 2 - acc) / length
            return (points[i][0] + (points[i + 1][0] - points[i][0]) * t,
                    points[i][1] + (points[i + 1][1] - points[i][1]) * t)
        acc += length
    return points[-1]


def from_payload(data: dict[str, Any]) -> SvgSchematic:
    """Build an :class:`SvgSchematic` from the GUI payload (tolerant of missing fields)."""
    nodes = [SvgNode(id=str(n.get("id", "")), label=str(n.get("label", "")), kind=str(n.get("kind", "instance")),
                     x=float(n.get("x", 0)), y=float(n.get("y", 0)), w=float(n.get("w", 120)), h=float(n.get("h", 44)),
                     definition=(n.get("definition") or None))
             for n in data.get("nodes", [])]
    edges = []
    for e in data.get("edges", []):
        pts = [(float(p["x"]), float(p["y"])) for p in e.get("points", []) if "x" in p and "y" in p]
        edges.append(SvgEdge(points=pts, label=str(e.get("label", "") or "")))
    w = float(data.get("width") or (max((n.x + n.w for n in nodes), default=0)))
    h = float(data.get("height") or (max((n.y + n.h for n in nodes), default=0)))
    return SvgSchematic(nodes=nodes, edges=edges, width=w, height=h)


def render_svg(s: SvgSchematic, max_width: int = 1100) -> str:
    """One ``<svg>`` element (a viewBox keeps it crisp at any size; it scales to ``max_width`` px on the page)."""
    if not s.nodes and not s.edges:
        return '<div class="dossier-empty">No schematic for this scope.</div>'
    pad = 20
    vw = max(s.width + 2 * pad, 1.0)
    vh = max(s.height + 2 * pad, 1.0)
    disp_w = min(max_width, int(vw))
    out: list[str] = []
    out.append(f'<svg class="dossier-sch" viewBox="{-pad} {-pad} {vw:.0f} {vh:.0f}" '
               f'width="{disp_w}" style="max-width:100%;height:auto;background:{_BG};border-radius:8px" '
               f'xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, system-ui, sans-serif">')
    out.append(f'<defs><marker id="ar" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
               f'<path d="M0,0 L7,3 L0,6 Z" fill="{_WIRE}"/></marker></defs>')
    # wires first, so boxes sit on top
    for e in s.edges:
        d = _poly(e.points)
        if not d:
            continue
        out.append(f'<path d="{d}" fill="none" stroke="{_WIRE}" stroke-width="1.4" marker-end="url(#ar)"/>')
        if e.label:
            mx, my = _mid(e.points)
            lbl = _esc(e.label[:40])
            out.append(f'<text x="{mx:.1f}" y="{my - 3:.1f}" fill="{_MUTED}" font-size="10" '
                       f'text-anchor="middle">{lbl}</text>')
    for n in s.nodes:
        if n.kind in ("logic", "const"):
            out.append(f'<rect x="{n.x:.1f}" y="{n.y:.1f}" width="{n.w:.1f}" height="{n.h:.1f}" rx="6" '
                       f'fill="none" stroke="{_NODE_BD}" stroke-dasharray="4 3"/>')
            out.append(f'<text x="{n.x + n.w / 2:.1f}" y="{n.y + n.h / 2 + 4:.1f}" fill="{_MUTED}" '
                       f'font-size="11" text-anchor="middle">{_esc(n.label[:24])}</text>')
            continue
        bd = _PORT_IN if n.kind == "boundary" else _NODE_BD
        out.append(f'<rect x="{n.x:.1f}" y="{n.y:.1f}" width="{n.w:.1f}" height="{n.h:.1f}" rx="7" '
                   f'fill="{_BOUND if n.kind == "boundary" else _NODE}" stroke="{bd}" stroke-width="1.2"/>')
    # the header strip of an instance box
    for n in s.nodes:
        if n.kind != "instance":
            continue
        head = min(22.0, n.h)
        out.append(f'<path d="M{n.x:.1f},{n.y + head:.1f} L{n.x:.1f},{n.y + 7:.1f} '
                   f'Q{n.x:.1f},{n.y:.1f} {n.x + 7:.1f},{n.y:.1f} L{n.x + n.w - 7:.1f},{n.y:.1f} '
                   f'Q{n.x + n.w:.1f},{n.y:.1f} {n.x + n.w:.1f},{n.y + 7:.1f} L{n.x + n.w:.1f},{n.y + head:.1f} Z" '
                   f'fill="{_HEAD}"/>')
        out.append(f'<text x="{n.x + 10:.1f}" y="{n.y + 15:.1f}" fill="{_INK}" font-size="12" '
                   f'font-weight="600">{_esc(n.label[:28])}</text>')
        if n.definition:
            out.append(f'<text x="{n.x + 10:.1f}" y="{n.y + head + 15:.1f}" fill="{_MUTED}" '
                       f'font-size="10">{_esc(n.definition[:30])}</text>')
    for n in s.nodes:
        if n.kind == "boundary":
            out.append(f'<text x="{n.x + n.w / 2:.1f}" y="{n.y + n.h / 2 + 4:.1f}" fill="{_ACCENT}" '
                       f'font-size="11" font-weight="600" text-anchor="middle">{_esc(n.label[:20])}</text>')
    out.append("</svg>")
    return "".join(out)
