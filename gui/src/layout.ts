// Hierarchical left-to-right layout (ELK). Expanded instances become compound nodes holding
// the layout of their own scope; outer connections still attach to the compound node.
// Edges are drawn along the orthogonal routes ELK computed (not re-routed by the renderer).
import ELKApi from "elkjs/lib/elk-api.js";
import elkWorkerUrl from "elkjs/lib/elk-worker.min.js?url";
import { MarkerType, type Edge, type Node } from "@xyflow/react";
import type { SchEdge, SchGraph, SchNode, SchPin, SchSignal } from "./types";
import { edgeIssueColor } from "./model";
import { anyMatcher, matcher, parsePinQuery } from "./pattern";

// ELK runs in a Web Worker: a big layout never freezes the page. Without workers (unit tests) the bundled build is used.
type Elk = { layout: (g: any) => Promise<any> };
let elkInst: Elk | null = null;
export async function elkLayout(g: any): Promise<any> {
  if (!elkInst) {
    if (typeof Worker !== "undefined") elkInst = new ELKApi({ workerUrl: elkWorkerUrl }) as unknown as Elk;
    else elkInst = new (await import("elkjs/lib/elk.bundled.js")).default() as unknown as Elk;
  }
  return elkInst.layout(g);
}
const elk = { layout: elkLayout };

/** Node ids of the scope's own ports, drawn as terminals at the left (inputs) and right (outputs) edges. */
export const termId = (pinPath: string) => `<boundary>::${pinPath}`;
export const NEW_PORT_TERM = "<boundary>::+";
export const halfId = (rid: string, side: "in" | "out") => `${rid}#${side}`;
export const PAD = 14;
export const HEADER = 34;

export interface Pt { x: number; y: number }

/** High-fanout nets (clock, reset, config, scan...) are drawn as NET FLAGS - a short labelled stub at each pin - and not
 *  routed: hundreds of long wires through every layer make the layout explode (seconds -> minutes) and are unreadable.
 *  One wire of each such net stays routed so its driver keeps its place. Only above HUB loads, in non-trivial scopes. */
export const HUB = 12;
const STUB = 56;
export function hubItems<T>(items: T[], src: (t: T) => string, dst: (t: T) => string, enabled: boolean): Set<T> {
  const flagged = new Set<T>();
  if (!enabled) return flagged;
  const by = (key: (t: T) => string) => {
    const m = new Map<string, T[]>();
    for (const it of items) { const k = key(it); const l = m.get(k); if (l) l.push(it); else m.set(k, [it]); }
    return m;
  };
  for (const m of [by(src), by(dst)]) for (const list of m.values()) if (list.length > HUB) list.slice(1).forEach((x) => flagged.add(x));
  return flagged;
}
const FLAG_STYLE = { strokeDasharray: "4 3", strokeWidth: 1.2 };

/** A long chain of instances is wrapped into rows (screen-shaped) instead of one endless strip. */
export function wrapOpts(n: number): Record<string, string> {
  return n > 14 ? { "elk.layered.wrapping.strategy": "MULTI_EDGE", "elk.aspectRatio": "1.6",
                    "elk.layered.wrapping.additionalEdgeSpacing": "20" } : {};
}

export interface NodeData extends Record<string, unknown> {
  node: SchNode;
  scope: string;
  filter?: { q: string; unconnectedOnly: boolean };
  pin?: SchPin | null;          // port terminal (pins view): the scope port it stands for; null = "new port"
  side?: "in" | "out";          // boundary half (grouped view)
  wired?: Set<string>;          // pins view: pins whose net is drawn as a wire (the net name is shown ON the wire)
}

export interface Laid {
  nodes: Node<NodeData>[];
  edges: Edge[];
  width: number;
  height: number;
}

export function nid(parent: string | null, id: string): string {
  return parent && id.startsWith("<") ? `${parent}::${id}` : id;
}

export function nodeSize(n: SchNode): { width: number; height: number } {
  if (n.kind === "instance") return { width: 240, height: 64 + 20 * Math.max(1, n.port_groups.length) };
  if (n.kind === "boundary") return { width: 170, height: 34 + 22 * Math.max(1, n.port_groups.length) };
  return { width: 130, height: 44 };
}

/** Polyline with rounded corners. */
export function roundedPath(pts: Pt[], r = 8): string {
  if (pts.length < 2) return "";
  let d = `M ${pts[0].x} ${pts[0].y}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const a = pts[i - 1], b = pts[i], c = pts[i + 1];
    const l1 = Math.hypot(b.x - a.x, b.y - a.y), l2 = Math.hypot(c.x - b.x, c.y - b.y);
    const k = Math.min(r, l1 / 2, l2 / 2);
    if (k < 0.5) { d += ` L ${b.x} ${b.y}`; continue; }
    const p1 = { x: b.x - ((b.x - a.x) / l1) * k, y: b.y - ((b.y - a.y) / l1) * k };
    const p2 = { x: b.x + ((c.x - b.x) / l2) * k, y: b.y + ((c.y - b.y) / l2) * k };
    d += ` L ${p1.x} ${p1.y} Q ${b.x} ${b.y} ${p2.x} ${p2.y}`;
  }
  const last = pts[pts.length - 1];
  return d + ` L ${last.x} ${last.y}`;
}

/** Point at half the polyline's length (label anchor). */
export function midpoint(pts: Pt[]): Pt {
  if (!pts.length) return { x: 0, y: 0 };
  const seg: number[] = [];
  let total = 0;
  for (let i = 1; i < pts.length; i++) { const l = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y); seg.push(l); total += l; }
  let acc = 0;
  for (let i = 0; i < seg.length; i++) {
    if (acc + seg[i] >= total / 2) {
      const t = seg[i] === 0 ? 0 : (total / 2 - acc) / seg[i];
      return { x: pts[i].x + (pts[i + 1].x - pts[i].x) * t, y: pts[i].y + (pts[i + 1].y - pts[i].y) * t };
    }
    acc += seg[i];
  }
  return pts[pts.length - 1];
}

export async function layoutGraph(
  graph: SchGraph, inner: Record<string, SchGraph> = {}, parent: string | null = null,
): Promise<Laid> {
  const innerLaid: Record<string, Laid> = {};
  for (const n of graph.nodes) {
    if (n.kind === "instance" && n.expanded && inner[n.id] && n.group_size === 1) {
      innerLaid[n.id] = await layoutGraph(inner[n.id], inner, n.id);
    }
  }
  const sizes = new Map<string, { width: number; height: number }>();
  for (const n of graph.nodes) {
    const il = innerLaid[n.id];
    sizes.set(n.id, il ? { width: il.width + 2 * PAD, height: il.height + HEADER + PAD } : nodeSize(n));
  }
  const ids = new Set(graph.nodes.map((n) => n.id));
  const shown = graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
  // the scope's boundary: inputs drawn as a terminal column on the left, outputs on the right (never one block)
  const bnd = graph.nodes.find((n) => n.kind === "boundary");
  const halves: { side: "in" | "out"; node: SchNode; size: { width: number; height: number } }[] = [];
  if (bnd) {
    const rows = (side: "in" | "out") => bnd.port_groups.filter((g) => (side === "in" ? g.inputs : g.count - g.inputs) > 0).length;
    for (const side of ["in", "out"] as const) {
      const used = shown.some((e) => (side === "in" ? e.source : e.target) === bnd.id);
      if (rows(side) || used) halves.push({ side, node: bnd, size: { width: 150, height: 30 + 22 * Math.max(1, rows(side)) } });
    }
  }
  const endOf = (id: string, side: "in" | "out") => (bnd && id === bnd.id ? halfId(id, side) : id);
  const flagged = hubItems(shown, (e) => endOf(e.source, "in"), (e) => endOf(e.target, "out"), graph.nodes.length > 16);
  const out = await elk.layout({
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "40", "elk.layered.spacing.nodeNodeBetweenLayers": "110",
      "elk.layered.spacing.edgeNodeBetweenLayers": "26", "elk.layered.spacing.edgeEdgeBetweenLayers": "14",
      "elk.edgeRouting": "ORTHOGONAL", "elk.layered.mergeEdges": "false",
      ...wrapOpts(graph.nodes.length),
    },
    children: [
      ...graph.nodes.filter((n) => n.kind !== "boundary").map((n) => ({ id: n.id, ...sizes.get(n.id)! })),
      ...halves.map((h) => ({ id: halfId(h.node.id, h.side), ...h.size,
                              layoutOptions: { "elk.layered.layering.layerConstraint": h.side === "in" ? "FIRST" : "LAST" } })),
    ],
    edges: shown.filter((e) => !flagged.has(e)).map((e) => ({ id: e.id, sources: [endOf(e.source, "in")], targets: [endOf(e.target, "out")] })),
  });
  const pos = new Map<string, Pt>((out.children ?? []).map((c: any) => [c.id, { x: c.x ?? 0, y: c.y ?? 0 }]));
  const route = new Map<string, Pt[]>();
  for (const e of out.edges ?? []) {
    const s = (e as { sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[] }).sections?.[0];
    if (s) route.set(e.id, [s.startPoint, ...(s.bendPoints ?? []), s.endPoint]);
  }
  // net flags: a stub into the left side of each target (stacked when several arrive at the same node)
  const boxOf = new Map<string, { x: number; y: number; w: number; h: number }>((out.children ?? []).map((c: any) =>
    [c.id, { x: c.x ?? 0, y: c.y ?? 0, w: c.width ?? 0, h: c.height ?? 0 }]));
  const stack = new Map<string, number>();
  for (const e of shown) {
    if (!flagged.has(e)) continue;
    const t = boxOf.get(endOf(e.target, "out"));
    if (!t) continue;
    const k = stack.get(e.target) ?? 0;
    stack.set(e.target, k + 1);
    const y = t.y + Math.min(t.h - 6, t.h / 2 + k * 12);
    route.set(e.id, [{ x: t.x - STUB, y }, { x: t.x, y }]);
  }

  const nodes: Node<NodeData>[] = [];
  const edges: Edge[] = [];
  for (const h of halves) {
    const hid = halfId(h.node.id, h.side);
    nodes.push({
      id: nid(parent, hid), type: "boundary", position: pos.get(hid) ?? { x: 0, y: 0 }, data: { node: h.node, scope: graph.scope, side: h.side },
      ...(parent ? { parentId: parent, extent: "parent" as const } : {}), width: h.size.width, height: h.size.height,
    });
  }
  for (const n of graph.nodes) {
    if (n.kind === "boundary") continue;
    const p = pos.get(n.id) ?? { x: 0, y: 0 };
    const s = sizes.get(n.id)!;
    const il = innerLaid[n.id];
    const rid = nid(parent, n.id);
    nodes.push({
      id: rid, type: n.kind, position: p, data: { node: n, scope: graph.scope },
      ...(parent ? { parentId: parent, extent: "parent" as const } : {}),
      ...(il ? { style: { width: s.width, height: s.height }, zIndex: 0 } : {}),
      width: s.width, height: s.height,
    });
    if (il) {
      const dx = p.x + PAD, dy = p.y + HEADER; // inner origin, relative to this level's origin
      for (const c of il.nodes) {
        // direct children are placed below the header; deeper nodes keep their parent-relative position
        nodes.push(c.parentId === n.id
          ? { ...c, parentId: rid, position: { x: c.position.x + PAD, y: c.position.y + HEADER }, zIndex: 1 }
          : c);
      }
      for (const e of il.edges) {
        const pts = ((e.data as { points?: Pt[] })?.points ?? []).map((q) => ({ x: q.x + dx, y: q.y + dy }));
        edges.push({ ...e, data: { ...(e.data ?? {}), points: pts }, zIndex: 2 });
      }
    }
  }
  const srcLabel = (id: string) => (bnd && id === bnd.id ? "inputs" : graph.nodes.find((n) => n.id === id)?.label ?? id);
  for (const e of shown) {
    const color = edgeIssueColor(e);
    const pts = route.get(e.id) ?? [];
    const flag = flagged.has(e);
    edges.push({
      id: nid(parent, e.id), source: nid(parent, endOf(e.source, "in")), target: nid(parent, endOf(e.target, "out")), type: "elk",
      label: (flag ? `${srcLabel(e.source)} ▸ ` : "") + (e.kind === "interface" ? `${e.label} · ${e.signal_count} signals`
        : e.label + (e.width && e.width > 1 && e.signal_count === 1 ? ` [${e.width}]` : "")),
      data: { edge: e, points: pts },
      markerEnd: { type: MarkerType.ArrowClosed, color },
      ...(e.bidirectional ? { markerStart: { type: MarkerType.ArrowClosed, color } } : {}),
      style: flag ? { stroke: color, ...FLAG_STYLE } : { stroke: color, strokeWidth: e.kind === "interface" ? 4 : 1.5 + Math.min(e.signal_count, 4) * 0.4,
               strokeDasharray: e.kind === "logic" ? "3 4" : e.kind === "const" || e.kind === "interface" ? "7 4" : undefined },
      ...(flag ? { className: "netflag" } : {}),
    });
  }
  const w = Math.max(...(out.children ?? []).map((c: any) => (c.x ?? 0) + (c.width ?? 0)), 0);
  const h = Math.max(...(out.children ?? []).map((c: any) => (c.y ?? 0) + (c.height ?? 0)), 0);
  return { nodes, edges, width: w, height: h };
}

// ------------------------------------------------------------------------------------------------
// Detail ("pins") layout: every port is a pin row with its own handle; each wire is one edge from
// the driving pin to the loading pin. Nodes are not nested (drill in to see the inside).
export const PIN_H = 18;
export const PIN_HEAD = 44;
export const PIN_FOOT = 22;

export interface PinFilter { q: string; unconnectedOnly: boolean }

/** Whether an instance passes the def: / inst: words of a structured pin query (other nodes: only when neither is set). */
export function nodePasses(n: SchNode, q: string): boolean {
  const pq = parsePinQuery(q);
  if (!pq.structured || (!pq.def && !pq.inst)) return true;
  if (n.kind !== "instance") return false;   // scope terminals, logic, constants belong to no instance
  if (pq.def && !matcher(pq.def)(n.definition ?? "")) return false;
  if (pq.inst) {
    const m = matcher(pq.inst);
    if (![n.label, ...(n.members ?? [])].some((s) => s != null && m(s))) return false;
  }
  return true;
}

/** Pins that pass the filter, in declaration order. Plain text: one pattern against the pin name or its connection (as
 *  before); a query with key: words (see parsePinQuery): name / free words / dir / state / width on the pin, def / inst on
 *  the instance, all combined with AND. */
export function visiblePins(n: SchNode, f: PinFilter) {
  const pq = parsePinQuery(f.q);
  const base = (p: SchPin) => !f.unconnectedOnly || !p.connected;
  if (!pq.structured) {
    const m = anyMatcher(f.q);   // plain text, glob (* ** ?) or regex (re:... / /.../)
    return n.pins.filter((p) => base(p) && m([p.name, p.expression]));
  }
  if (!nodePasses(n, f.q)) return [];
  const name = pq.name ? matcher(pq.name) : null;
  const words = pq.words.map((w) => anyMatcher(w));
  return n.pins.filter((p) => base(p)
    && (!name || name(p.name))
    && words.every((m) => m([p.name, p.expression]))
    && (!pq.dir || p.direction === pq.dir)
    && (!pq.state || (pq.state === "open" ? !p.connected : !!p.connected))
    && (pq.width === undefined || (p.width ?? 1) === pq.width));
}

/** Which side a pin's handle is on: drivers on the right, loads on the left (the boundary is inverted). */
export function pinSide(n: SchNode, p: { direction: string }): "left" | "right" {
  const drives = n.kind === "boundary" ? p.direction === "input" : p.direction === "output";
  return drives ? "right" : "left";
}

export function pinNodeSize(n: SchNode, f: PinFilter): { width: number; height: number } {
  const pins = visiblePins(n, f);
  // the net names are drawn outside the node, on the wires: the node only needs room for the pin names
  const longest = Math.max(10, ...pins.map((p) => p.name.length + 12));
  return { width: Math.min(360, Math.max(200, longest * 7 + 30)), height: PIN_HEAD + Math.max(1, pins.length) * PIN_H + PIN_FOOT };
}

/** Where a pins-view wire's net label sits: next to this end point, on the side `dir` (1 = right of it, -1 = left). */
export interface LabelAt { x: number; y: number; dir: 1 | -1 }
const NET_MAX = 28;   // longer net names are cut with an ellipsis (the tooltip has all)

export function pinY(index: number): number {
  return PIN_HEAD + index * PIN_H + PIN_H / 2;
}

export function termSize(p: SchPin): { width: number; height: number } {
  const rng = p.width && p.width > 1 ? String(p.width).length * 2 + 4 : 0;
  return { width: Math.max(84, (p.name.length + rng) * 7 + 40), height: 24 };
}

export async function layoutDetail(graph: SchGraph, filter: PinFilter): Promise<Laid> {
  const bnd = graph.nodes.find((n) => n.kind === "boundary");
  const inner = graph.nodes.filter((n) => n.kind !== "boundary");
  const terms = bnd ? visiblePins(bnd, filter) : [];
  const ids = new Set([...inner.map((n) => n.id), ...terms.map((p) => termId(p.path))]);
  const graphIds = new Set(graph.nodes.map((n) => n.id));
  const size = new Map(inner.map((n) => [n.id, n.kind === "instance" ? pinNodeSize(n, filter) : nodeSize(n)] as const));
  for (const p of terms) size.set(termId(p.path), termSize(p));
  if (bnd) size.set(NEW_PORT_TERM, { width: 96, height: 24 });
  // pin path -> {node, row index, side}; only visible pins have a port
  const pinAt = new Map<string, { node: string; idx: number; side: "left" | "right" }>();
  for (const n of inner) {
    visiblePins(n, filter).forEach((p, i) => pinAt.set(p.path, { node: n.id, idx: i, side: pinSide(n, p) }));
  }
  for (const p of terms) pinAt.set(p.path, { node: termId(p.path), idx: -1, side: pinSide(bnd!, p) });
  const wires: { id: string; edge: SchEdge; sig: SchSignal; from: string; to: string }[] = [];
  for (const e of graph.edges) {
    if (!graphIds.has(e.source) || !graphIds.has(e.target)) continue;
    e.signals.forEach((s, i) => {
      const a = pinAt.get(s.driver), b = pinAt.get(s.load);
      if (filter.q.trim() || filter.unconnectedOnly) { if (!a && !b) return; }  // a filter hides unrelated wires
      const from = a ? s.driver : e.source, to = b ? s.load : e.target;
      if ((!a && bnd && from === bnd.id) || (!b && bnd && to === bnd.id)) return;   // a scope port hidden by the filter
      wires.push({ id: `${e.id}#${i}`, edge: e, sig: s, from, to });
    });
  }
  const flagged = hubItems(wires, (w) => w.from, (w) => w.to, wires.length > 60);
  // net names sit on the wires next to the pins: leave room for them between the layers
  const netLen = Math.min(NET_MAX, Math.max(8, ...inner.flatMap((n) => visiblePins(n, filter).map((p) => (p.expression ?? "").length))));
  const out = await elk.layout({
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.spacing.nodeNode": "46",
      "elk.layered.spacing.nodeNodeBetweenLayers": String(Math.max(150, netLen * 6.4 + 70)), "elk.layered.spacing.edgeNodeBetweenLayers": "30",
      "elk.layered.spacing.edgeEdgeBetweenLayers": "10", "elk.edgeRouting": "ORTHOGONAL",
      "elk.layered.mergeEdges": "false", "elk.spacing.edgeEdge": "6",
      ...wrapOpts(graph.nodes.length),
    },
    children: [...inner.map((n) => {
      const sz = size.get(n.id)!;
      const ports = [...pinAt.entries()].filter(([, v]) => v.node === n.id).map(([path, v]) => ({
        id: path, x: v.side === "left" ? 0 : sz.width, y: pinY(v.idx), width: 0, height: 0,
        layoutOptions: { "elk.port.side": v.side === "left" ? "WEST" : "EAST" },
      }));
      return { id: n.id, ...sz, ports, layoutOptions: { "elk.portConstraints": "FIXED_POS" } };
    }), ...terms.map((p) => {
      // a scope port: input terminals in the first layer (wire leaves on the right), outputs in the last layer
      const sz = size.get(termId(p.path))!, side = pinSide(bnd!, p);
      return { id: termId(p.path), ...sz,
               ports: [{ id: p.path, x: side === "left" ? 0 : sz.width, y: sz.height / 2, width: 0, height: 0,
                         layoutOptions: { "elk.port.side": side === "left" ? "WEST" : "EAST" } }],
               layoutOptions: { "elk.portConstraints": "FIXED_POS",
                                "elk.layered.layering.layerConstraint": side === "right" ? "FIRST" : "LAST" } };
    }), ...(bnd ? [{ id: NEW_PORT_TERM, ...size.get(NEW_PORT_TERM)!, layoutOptions: { "elk.layered.layering.layerConstraint": "LAST" } }] : [])],
    edges: wires.filter((w) => !flagged.has(w)).map((w) => ({ id: w.id, sources: [w.from], targets: [w.to] })),
  });
  const pos = new Map<string, Pt>((out.children ?? []).map((c: any) => [c.id, { x: c.x ?? 0, y: c.y ?? 0 }]));
  const route = new Map<string, Pt[]>();
  for (const e of out.edges ?? []) {
    const s = (e as { sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[] }).sections?.[0];
    if (s) route.set(e.id, [s.startPoint, ...(s.bendPoints ?? []), s.endPoint]);
  }
  // net flags: a stub at the load pin, pointing away from the node
  const nodeBox = new Map<string, { x: number; y: number; w: number; h: number }>((out.children ?? []).map((c: any) =>
    [c.id, { x: c.x ?? 0, y: c.y ?? 0, w: c.width ?? 0, h: c.height ?? 0 }]));
  for (const w of wires) {
    if (!flagged.has(w)) continue;
    const at = pinAt.get(w.to), b = nodeBox.get(at?.node ?? w.to);
    if (!b) continue;
    const left = !at || at.side === "left";
    const x = left ? b.x : b.x + b.w, y = at ? b.y + (at.idx < 0 ? b.h / 2 : pinY(at.idx)) : b.y + b.h / 2;
    route.set(w.id, [{ x: x + (left ? -STUB : STUB), y }, { x, y }]);
  }
  const wired = new Set<string>();
  for (const w of wires) { if (pinAt.get(w.from)?.idx !== -1) wired.add(w.from); if (!flagged.has(w) && pinAt.get(w.to)?.idx !== -1) wired.add(w.to); }
  const nodes: Node<NodeData>[] = inner.map((n) => {
    const sz = size.get(n.id)!;
    return {
      id: n.id, type: n.kind === "instance" ? "pininstance" : n.kind,
      position: pos.get(n.id) ?? { x: 0, y: 0 }, width: sz.width, height: sz.height,
      data: { node: n, scope: graph.scope, filter, wired },
    };
  });
  for (const p of [...terms, ...(bnd ? [null] : [])]) {
    const id = p ? termId(p.path) : NEW_PORT_TERM, sz = size.get(id)!;
    nodes.push({ id, type: "portterm", position: pos.get(id) ?? { x: 0, y: 0 }, width: sz.width, height: sz.height,
                 data: { node: bnd!, scope: graph.scope, filter, pin: p } });
  }
  // pins view: a wire is coloured by the findings on ITS pins, not by the worst finding of the whole bundle
  const pinIssue = new Map<string, string>();
  for (const n of graph.nodes) for (const p of n.pins) if (p.issue) pinIssue.set(p.path, p.issue);
  const labelled = new Set<string>();   // one net label per pin end: a fan-out does not stack identical labels
  const edges: Edge[] = wires.map((w) => {
    const issue = pinIssue.get(w.sig.driver) ?? pinIssue.get(w.sig.load) ?? (w.edge.kind === "logic" ? w.edge.issue : null);
    const color = edgeIssueColor({ ...w.edge, issue });
    const bits = w.sig.width ?? 1;
    // the bits of the NET that travel on this wire (a 4-bit slice into an 8-bit port is drawn as [3:0], not [7:0])
    const rng = w.sig.net_out_range ?? w.sig.net_in_range ?? w.sig.load_range ?? w.sig.driver_range ?? (bits > 1 ? `[${bits - 1}:0]` : "");
    const pinRng = w.sig.note ? w.sig.load_range : null;   // ... and which bits of the port they reach
    const net = w.sig.name.includes(".") && !w.sig.name.startsWith("1'") ? w.sig.name.split(".").pop() : w.sig.name;
    const single: SchEdge = { ...w.edge, id: w.id, label: net ?? w.sig.name, signal_count: 1, signals: [w.sig], width: bits, issue };
    // the net name sits on the wire right next to the instance pin (like a schematic net label), not mid-wire:
    // at the driver pin, or at the load pin when the driver is a scope-port terminal (which already names the net)
    const pts = route.get(w.id) ?? [];
    const fromTerm = pinAt.get(w.from)?.idx === -1 || !pinAt.has(w.from);
    const at: LabelAt | undefined = flagged.has(w) || pts.length < 2 ? undefined
      : fromTerm && pinAt.get(w.to) && pinAt.get(w.to)!.idx !== -1 ? { ...pts[pts.length - 1], dir: -1 } : { ...pts[0], dir: 1 };
    const lkey = at ? `${at.x},${at.y}|${net}` : "";
    const dupLabel = !!at && labelled.has(lkey);
    if (at) labelled.add(lkey);
    return {
      id: w.id, source: pinAt.get(w.from)?.node ?? (ids.has(w.from) ? w.from : w.edge.source),
      target: pinAt.get(w.to)?.node ?? (ids.has(w.to) ? w.to : w.edge.target),
      sourceHandle: pinAt.has(w.from) ? w.from : undefined, targetHandle: pinAt.has(w.to) ? w.to : undefined,
      type: "elk", label: dupLabel ? undefined : `${flagged.has(w) ? "▸ " : ""}${net}${rng && !String(net).endsWith("]") ? rng : ""}${pinRng ? ` → ${pinRng}` : ""}${w.sig.note ? " ⚠" : ""}`,
      ...(flagged.has(w) ? { className: "netflag" } : {}),
      data: { edge: single, points: pts, base: w.edge.id, labelAt: at },
      markerEnd: { type: MarkerType.ArrowClosed, color },
      style: flagged.has(w) ? { stroke: color, ...FLAG_STYLE } : { stroke: bits > 1 && !issue ? "var(--bus, #3b6db3)" : color, strokeWidth: bits > 1 ? 2.4 : 1.3,
               strokeDasharray: w.edge.kind === "logic" ? "3 4" : w.edge.kind === "const" ? "7 4" : undefined },
    };
  });
  const w = Math.max(...(out.children ?? []).map((c: any) => (c.x ?? 0) + (c.width ?? 0)), 0);
  const h = Math.max(...(out.children ?? []).map((c: any) => (c.y ?? 0) + (c.height ?? 0)), 0);
  return { nodes, edges, width: w, height: h };
}
