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
type Elk = { layout: (g: any) => Promise<any>; terminateWorker?: () => void };
let elkInst: Elk | null = null;
let elkIsWorker = false;
let elkInFlight = 0;
const elkCancelWaiters = new Set<() => void>();

export class LayoutCancelledError extends Error {
  constructor() {
    super("Layout cancelled");
    this.name = "LayoutCancelledError";
  }
}

/** Cancel any in-flight ELK Web Worker layout immediately so a new scope never queues behind a dead layout. */
export function cancelElkLayout(): void {
  if (elkIsWorker && elkInst && elkInFlight > 0) {
    try { elkInst.terminateWorker?.(); } catch { /* ignore */ }
    elkInst = null;
    elkIsWorker = false;
    elkInFlight = 0;
    for (const cb of [...elkCancelWaiters]) cb();
    elkCancelWaiters.clear();
  }
}

export async function elkLayout(g: any, signal?: AbortSignal): Promise<any> {
  if (signal?.aborted) throw new LayoutCancelledError();
  if (!elkInst) {
    if (typeof Worker !== "undefined") {
      elkInst = new ELKApi({ workerUrl: elkWorkerUrl }) as unknown as Elk;
      elkIsWorker = true;
    } else {
      elkInst = new (await import("elkjs/lib/elk.bundled.js")).default() as unknown as Elk;
      elkIsWorker = false;
    }
  }
  const inst = elkInst;
  elkInFlight++;
  let onCancel: (() => void) | null = null;
  let onAbort: (() => void) | null = null;
  try {
    const work = inst.layout(g);
    if (!elkIsWorker && !signal) return await work;
    return await new Promise<any>((resolve, reject) => {
      let settled = false;
      const done = (err: unknown, val?: any) => {
        if (settled) return;
        settled = true;
        if (err) reject(err);
        else resolve(val);
      };
      onCancel = () => done(new LayoutCancelledError());
      elkCancelWaiters.add(onCancel);
      if (signal) {
        onAbort = () => {
          if (elkIsWorker && inst === elkInst) cancelElkLayout();
          done(new LayoutCancelledError());
        };
        if (signal.aborted) { onAbort(); return; }
        signal.addEventListener("abort", onAbort, { once: true });
      }
      work.then((v) => done(null, v), (e) => done(e));
    });
  } finally {
    if (onCancel) elkCancelWaiters.delete(onCancel);
    if (signal && onAbort) signal.removeEventListener("abort", onAbort);
    elkInFlight = Math.max(0, elkInFlight - 1);
  }
}
export const elk: { layout: (g: any, signal?: AbortSignal) => Promise<any> } = {
  layout: (g: any, signal?: AbortSignal) => elkLayout(g, signal),
};

export type LayoutMode = "elk" | "elk-fast" | "fast";

export interface LayoutOpts {
  forceElk?: boolean;
  signal?: AbortSignal;
}

export const FAST_ELK_NODE_THRESHOLD = 40;
export const FAST_ELK_EDGE_THRESHOLD = 120;
export const INSTANT_NODE_THRESHOLD = 150;
export const INSTANT_EDGE_THRESHOLD = 500;

export function chooseSchematicTier(nodeCount: number, routedEdges: number, forceElk = false): LayoutMode {
  if (!forceElk && (nodeCount > INSTANT_NODE_THRESHOLD || routedEdges > INSTANT_EDGE_THRESHOLD)) return "fast";
  if (nodeCount > FAST_ELK_NODE_THRESHOLD || routedEdges > FAST_ELK_EDGE_THRESHOLD) return "elk-fast";
  return "elk";
}

export function effectiveHub(nodeCount: number): number {
  return nodeCount > 60 ? 6 : HUB;
}

const FAST_ELK_OPTS: Record<string, string> = {
  "elk.layered.thoroughness": "1",
  "elk.layered.crossingMinimization.greedySwitch.type": "OFF",
  "elk.layered.nodePlacement.strategy": "SIMPLE",
  "elk.layered.mergeEdges": "true",
};

export interface FastLayoutPort {
  id: string;
  x: number;
  y: number;
  side: "WEST" | "EAST";
}

export interface FastLayoutNode {
  id: string;
  width: number;
  height: number;
  layerConstraint?: "FIRST" | "LAST";
  ports?: FastLayoutPort[];
}

export interface FastLayoutEdge {
  id: string;
  source: string;
  target: string;
}

/** Pure-JS deterministic topological layered layout for huge scopes (> 150 nodes or > 500 routed edges).
 *  Runs in < 20ms for 500-1000 nodes with clean column wrapping and orthogonal L/Z-bend routes. */
export function fastLayeredLayout(
  nodes: FastLayoutNode[],
  edges: FastLayoutEdge[],
  opts?: { colGap?: number; rowGap?: number },
): CachedSchematicGeometry {
  const colGap = opts?.colGap ?? 110;
  const rowGap = opts?.rowGap ?? 32;
  const portOwner = new Map<string, { nodeId: string; x: number; y: number; side: "WEST" | "EAST" }>();
  const firstNodes: FastLayoutNode[] = [];
  const lastNodes: FastLayoutNode[] = [];
  const midNodes: FastLayoutNode[] = [];

  for (const n of nodes) {
    if (n.ports) {
      for (const p of n.ports) portOwner.set(p.id, { nodeId: n.id, x: p.x, y: p.y, side: p.side });
    }
    if (n.layerConstraint === "FIRST") firstNodes.push(n);
    else if (n.layerConstraint === "LAST") lastNodes.push(n);
    else midNodes.push(n);
  }

  const resolveNode = (ep: string): string => portOwner.get(ep)?.nodeId ?? ep;
  const midSet = new Set(midNodes.map((n) => n.id));
  const outAdj = new Map<string, string[]>();
  const inAdj = new Map<string, string[]>();
  const inDeg = new Map<string, number>();
  for (const n of midNodes) {
    outAdj.set(n.id, []);
    inAdj.set(n.id, []);
    inDeg.set(n.id, 0);
  }
  const seenEdge = new Set<string>();
  for (const e of edges) {
    const u = resolveNode(e.source);
    const v = resolveNode(e.target);
    if (u === v || !midSet.has(u) || !midSet.has(v)) continue;
    const ek = `${u}\0${v}`;
    if (seenEdge.has(ek)) continue;
    seenEdge.add(ek);
    outAdj.get(u)!.push(v);
    inAdj.get(v)!.push(u);
    inDeg.set(v, (inDeg.get(v) ?? 0) + 1);
  }

  // Kahn's BFS topological layering
  const layerOf = new Map<string, number>();
  const queue: string[] = [];
  for (const n of midNodes) {
    if ((inDeg.get(n.id) ?? 0) === 0) {
      layerOf.set(n.id, 0);
      queue.push(n.id);
    }
  }
  let head = 0;
  while (head < queue.length) {
    const u = queue[head++];
    const lu = layerOf.get(u) ?? 0;
    for (const v of outAdj.get(u) ?? []) {
      const nextL = lu + 1;
      if (nextL > (layerOf.get(v) ?? 0)) layerOf.set(v, nextL);
      const rem = (inDeg.get(v) ?? 1) - 1;
      inDeg.set(v, rem);
      if (rem === 0) queue.push(v);
    }
  }
  // Break any remaining cycles deterministically in model order
  for (const n of midNodes) {
    if (!layerOf.has(n.id)) {
      let best = 0;
      for (const u of inAdj.get(n.id) ?? []) {
        const lu = layerOf.get(u);
        if (lu !== undefined && lu + 1 > best) best = lu + 1;
      }
      layerOf.set(n.id, best);
    }
  }

  // Group interior nodes by topological layer
  const rawLayers = new Map<number, FastLayoutNode[]>();
  let maxMidLayer = -1;
  for (const n of midNodes) {
    const l = layerOf.get(n.id) ?? 0;
    if (l > maxMidLayer) maxMidLayer = l;
    const list = rawLayers.get(l);
    if (list) list.push(n);
    else rawLayers.set(l, [n]);
  }

  // Build ordered columns: FIRST -> interior layers (wrapped into sub-columns when tall) -> LAST
  const columns: FastLayoutNode[][] = [];
  if (firstNodes.length) columns.push(firstNodes);
  const maxPerCol = Math.max(10, Math.min(24, Math.ceil(Math.sqrt(Math.max(1, midNodes.length) * 1.4))));
  const prevY = new Map<string, number>();
  if (firstNodes.length) {
    let y = 0;
    for (const n of firstNodes) { prevY.set(n.id, y + n.height / 2); y += n.height + rowGap; }
  }
  for (let l = 0; l <= maxMidLayer; l++) {
    const list = rawLayers.get(l);
    if (!list || !list.length) continue;
    // Single-pass barycenter order from placed predecessors to keep wires tidy in O(E)
    if (list.length > 1) {
      const idxOrder = new Map<string, number>();
      const score = new Map<string, number>();
      list.forEach((n, i) => {
        idxOrder.set(n.id, i);
        let sum = 0, cnt = 0;
        for (const u of inAdj.get(n.id) ?? []) {
          const py = prevY.get(u);
          if (py !== undefined) { sum += py; cnt++; }
        }
        score.set(n.id, cnt > 0 ? sum / cnt : Number.MAX_SAFE_INTEGER);
      });
      list.sort((a, b) => {
        const sa = score.get(a.id)!, sb = score.get(b.id)!;
        return sa !== sb ? sa - sb : idxOrder.get(a.id)! - idxOrder.get(b.id)!;
      });
    }
    const subCols = Math.ceil(list.length / maxPerCol);
    const perCol = Math.ceil(list.length / subCols);
    for (let s = 0; s < subCols; s++) {
      const slice = list.slice(s * perCol, (s + 1) * perCol);
      columns.push(slice);
      let y = 0;
      for (const n of slice) { prevY.set(n.id, y + n.height / 2); y += n.height + rowGap; }
    }
  }
  if (lastNodes.length) columns.push(lastNodes);

  // Assign x/y positions
  const pos = new Map<string, Pt>();
  const box = new Map<string, { x: number; y: number; w: number; h: number }>();
  const colHeights = columns.map((col) =>
    col.reduce((acc, n, i) => acc + n.height + (i > 0 ? rowGap : 0), 0),
  );
  const maxColH = Math.max(0, ...colHeights);
  let xCursor = 0;
  let width = 0;
  let height = 0;
  for (let c = 0; c < columns.length; c++) {
    const col = columns[c];
    let colW = 0;
    for (const n of col) if (n.width > colW) colW = n.width;
    let yCursor = Math.max(0, Math.round((maxColH - colHeights[c]) / 2));
    for (const n of col) {
      pos.set(n.id, { x: xCursor, y: yCursor });
      box.set(n.id, { x: xCursor, y: yCursor, w: n.width, h: n.height });
      if (xCursor + n.width > width) width = xCursor + n.width;
      if (yCursor + n.height > height) height = yCursor + n.height;
      yCursor += n.height + rowGap;
    }
    xCursor += colW + colGap;
  }

  // Orthogonal L/Z-bend routes compatible with roundedPath
  const route = new Map<string, Pt[]>();
  const outDegCount = new Map<string, number>();
  const inDegCount = new Map<string, number>();
  for (const e of edges) {
    if (!portOwner.has(e.source)) outDegCount.set(e.source, (outDegCount.get(e.source) ?? 0) + 1);
    if (!portOwner.has(e.target)) inDegCount.set(e.target, (inDegCount.get(e.target) ?? 0) + 1);
  }
  const outSeen = new Map<string, number>();
  const inSeen = new Map<string, number>();

  for (let idx = 0; idx < edges.length; idx++) {
    const e = edges[idx];
    const sp = portOwner.get(e.source);
    const tp = portOwner.get(e.target);
    const sb = box.get(sp ? sp.nodeId : e.source);
    const tb = box.get(tp ? tp.nodeId : e.target);
    if (!sb || !tb) continue;

    let p0: Pt;
    if (sp) {
      p0 = { x: sb.x + sp.x, y: sb.y + sp.y };
    } else {
      const tot = outDegCount.get(e.source) ?? 1;
      const k = outSeen.get(e.source) ?? 0;
      outSeen.set(e.source, k + 1);
      const frac = tot <= 1 ? 0.5 : 0.15 + (0.7 * k) / (tot - 1);
      p0 = { x: sb.x + sb.w, y: sb.y + sb.h * frac };
    }
    let p1: Pt;
    if (tp) {
      p1 = { x: tb.x + tp.x, y: tb.y + tp.y };
    } else {
      const tot = inDegCount.get(e.target) ?? 1;
      const k = inSeen.get(e.target) ?? 0;
      inSeen.set(e.target, k + 1);
      const frac = tot <= 1 ? 0.5 : 0.15 + (0.7 * k) / (tot - 1);
      p1 = { x: tb.x, y: tb.y + tb.h * frac };
    }

    if (p1.x >= p0.x + 20) {
      if (Math.abs(p0.y - p1.y) < 1) {
        route.set(e.id, [p0, p1]);
      } else {
        const lane = 0.3 + (idx % 7) * 0.06;
        const midX = p0.x + (p1.x - p0.x) * lane;
        route.set(e.id, [p0, { x: midX, y: p0.y }, { x: midX, y: p1.y }, p1]);
      }
    } else {
      // Backward or same-column edge: clean orthogonal detour
      const outX = p0.x + 16 + (idx % 5) * 5;
      const inX = p1.x - 16 - (idx % 5) * 5;
      const jogY = p0.y <= p1.y
        ? Math.min(sb.y, tb.y) - 14 - (idx % 4) * 6
        : Math.max(sb.y + sb.h, tb.y + tb.h) + 14 + (idx % 4) * 6;
      route.set(e.id, [p0, { x: outX, y: p0.y }, { x: outX, y: jogY }, { x: inX, y: jogY }, { x: inX, y: p1.y }, p1]);
    }
  }

  return { pos, box, route, width, height };
}

export const SCHEMATIC_LAYOUT_CACHE_MAX = 32;

interface CachedSchematicGeometry {
  pos: Map<string, Pt>;
  box: Map<string, { x: number; y: number; w: number; h: number }>;
  route: Map<string, Pt[]>;
  width: number;
  height: number;
}

const schematicLayoutCache = new Map<string, CachedSchematicGeometry>();

/** Clear the bounded LRU schematic geometry cache (primarily for tests or forced re-layout). */
export function clearSchematicLayoutCache(): void {
  schematicLayoutCache.clear();
}

/** Current schematic layout cache size and capacity (diagnostics / tests). */
export function schematicLayoutCacheStats(): { size: number; max: number } {
  return { size: schematicLayoutCache.size, max: SCHEMATIC_LAYOUT_CACHE_MAX };
}

function schCacheGet(key: string): CachedSchematicGeometry | undefined {
  const hit = schematicLayoutCache.get(key);
  if (!hit) return undefined;
  // Refresh LRU recency
  schematicLayoutCache.delete(key);
  schematicLayoutCache.set(key, hit);
  return hit;
}

function schCacheSet(key: string, value: CachedSchematicGeometry): void {
  if (schematicLayoutCache.has(key)) schematicLayoutCache.delete(key);
  schematicLayoutCache.set(key, value);
  while (schematicLayoutCache.size > SCHEMATIC_LAYOUT_CACHE_MAX) {
    const oldest = schematicLayoutCache.keys().next().value;
    if (oldest === undefined) break;
    schematicLayoutCache.delete(oldest);
  }
}

function extractGeometry(out: any): CachedSchematicGeometry {
  const pos = new Map<string, Pt>();
  const box = new Map<string, { x: number; y: number; w: number; h: number }>();
  let width = 0;
  let height = 0;
  for (const c of out.children ?? []) {
    const x = c.x ?? 0;
    const y = c.y ?? 0;
    const w = c.width ?? 0;
    const h = c.height ?? 0;
    pos.set(c.id, { x, y });
    box.set(c.id, { x, y, w, h });
    if (x + w > width) width = x + w;
    if (y + h > height) height = y + h;
  }
  const route = new Map<string, Pt[]>();
  for (const e of out.edges ?? []) {
    const s = (e as { sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[] }).sections?.[0];
    if (s) route.set(e.id, [s.startPoint, ...(s.bendPoints ?? []), s.endPoint].map((q) => ({ x: q.x, y: q.y })));
  }
  return { pos, box, route, width, height };
}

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
export function hubItems<T>(items: T[], src: (t: T) => string, dst: (t: T) => string, enabled: boolean, hub = HUB): Set<T> {
  const flagged = new Set<T>();
  if (!enabled) return flagged;
  const by = (key: (t: T) => string) => {
    const m = new Map<string, T[]>();
    for (const it of items) { const k = key(it); const l = m.get(k); if (l) l.push(it); else m.set(k, [it]); }
    return m;
  };
  for (const m of [by(src), by(dst)]) for (const list of m.values()) if (list.length > hub) list.slice(1).forEach((x) => flagged.add(x));
  return flagged;
}
const FLAG_STYLE = { strokeDasharray: "4 3", strokeWidth: 1.2 };

/** A long chain of instances is wrapped into rows (screen-shaped) instead of one endless strip. */
export function wrapOpts(n: number, routedEdges = 0): Record<string, string> {
  return n > 14 && routedEdges <= 200 ? { "elk.layered.wrapping.strategy": "MULTI_EDGE", "elk.aspectRatio": "1.6",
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
  layoutMode?: LayoutMode;
  layoutMs?: number;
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
  graph: SchGraph, inner: Record<string, SchGraph> = {}, parent: string | null = null, opts: LayoutOpts = {},
): Promise<Laid> {
  const t0 = performance.now();
  const innerLaid: Record<string, Laid> = {};
  for (const n of graph.nodes) {
    if (n.kind === "instance" && n.expanded && inner[n.id] && n.group_size === 1) {
      innerLaid[n.id] = await layoutGraph(inner[n.id], inner, n.id, opts);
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
  const hub = effectiveHub(graph.nodes.length);
  const flagged = hubItems(shown, (e) => endOf(e.source, "in"), (e) => endOf(e.target, "out"), graph.nodes.length > 16, hub);
  const routed = shown.filter((e) => !flagged.has(e));
  const nonBnd = graph.nodes.filter((n) => n.kind !== "boundary");
  const tier = chooseSchematicTier(nonBnd.length + halves.length, routed.length, !!opts.forceElk);
  const useWrap = graph.nodes.length > 14 && routed.length <= 200;
  const cacheKey = JSON.stringify([
    "grouped",
    tier,
    useWrap ? 1 : 0,
    hub,
    nonBnd.map((n) => {
      const s = sizes.get(n.id)!;
      return [n.id, s.width, s.height, n.expanded ? 1 : 0];
    }),
    halves.map((h) => [halfId(h.node.id, h.side), h.size.width, h.size.height, h.side]),
    shown.map((e) => [e.id, endOf(e.source, "in"), endOf(e.target, "out"), e.label, flagged.has(e) ? 1 : 0]),
  ]);
  let geom = schCacheGet(cacheKey);
  if (!geom) {
    if (tier === "fast") {
      const fastNodes: FastLayoutNode[] = [
        ...nonBnd.map((n) => ({ id: n.id, ...sizes.get(n.id)! })),
        ...halves.map((h) => ({
          id: halfId(h.node.id, h.side),
          ...h.size,
          layerConstraint: (h.side === "in" ? "FIRST" : "LAST") as "FIRST" | "LAST",
        })),
      ];
      const fastEdges: FastLayoutEdge[] = routed.map((e) => ({
        id: e.id,
        source: endOf(e.source, "in"),
        target: endOf(e.target, "out"),
      }));
      geom = fastLayeredLayout(fastNodes, fastEdges, { colGap: 110, rowGap: 36 });
    } else {
      const out = await elk.layout({
        id: "root",
        layoutOptions: {
          "elk.algorithm": "layered", "elk.direction": "RIGHT",
          "elk.spacing.nodeNode": "40", "elk.layered.spacing.nodeNodeBetweenLayers": "110",
          "elk.layered.spacing.edgeNodeBetweenLayers": "26", "elk.layered.spacing.edgeEdgeBetweenLayers": "14",
          "elk.edgeRouting": "ORTHOGONAL", "elk.layered.mergeEdges": "false",
          ...wrapOpts(graph.nodes.length, routed.length),
          ...(tier === "elk-fast" ? FAST_ELK_OPTS : {}),
        },
        children: [
          ...nonBnd.map((n) => ({ id: n.id, ...sizes.get(n.id)! })),
          ...halves.map((h) => ({ id: halfId(h.node.id, h.side), ...h.size,
                                  layoutOptions: { "elk.layered.layering.layerConstraint": h.side === "in" ? "FIRST" : "LAST" } })),
        ],
        edges: routed.map((e) => ({ id: e.id, sources: [endOf(e.source, "in")], targets: [endOf(e.target, "out")] })),
      }, opts.signal);
      geom = extractGeometry(out);
    }
    schCacheSet(cacheKey, geom);
  }
  const pos = geom.pos;
  const boxOf = geom.box;
  // net flags: a stub into the left side of each target (stacked when several arrive at the same node)
  const flagRoute = new Map<string, Pt[]>();
  const stack = new Map<string, number>();
  for (const e of shown) {
    if (!flagged.has(e)) continue;
    const t = boxOf.get(endOf(e.target, "out"));
    if (!t) continue;
    const k = stack.get(e.target) ?? 0;
    stack.set(e.target, k + 1);
    const y = t.y + Math.min(t.h - 6, t.h / 2 + k * 12);
    flagRoute.set(e.id, [{ x: t.x - STUB, y }, { x: t.x, y }]);
  }

  const nodes: Node<NodeData>[] = [];
  const edges: Edge[] = [];
  for (const h of halves) {
    const hid = halfId(h.node.id, h.side);
    const hp = pos.get(hid);
    nodes.push({
      id: nid(parent, hid), type: "boundary", position: hp ? { x: hp.x, y: hp.y } : { x: 0, y: 0 }, data: { node: h.node, scope: graph.scope, side: h.side },
      ...(parent ? { parentId: parent, extent: "parent" as const } : {}), width: h.size.width, height: h.size.height,
    });
  }
  for (const n of nonBnd) {
    const rawPos = pos.get(n.id);
    const p = rawPos ? { x: rawPos.x, y: rawPos.y } : { x: 0, y: 0 };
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
    const pts = (flagRoute.get(e.id) ?? geom.route.get(e.id) ?? []).map((q) => ({ x: q.x, y: q.y }));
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
  return { nodes, edges, width: geom.width, height: geom.height, layoutMode: tier, layoutMs: performance.now() - t0 };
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

export async function layoutDetail(graph: SchGraph, filter: PinFilter, opts: LayoutOpts = {}): Promise<Laid> {
  const t0 = performance.now();
  const bnd = graph.nodes.find((n) => n.kind === "boundary");
  const inner = graph.nodes.filter((n) => n.kind !== "boundary");
  const terms = bnd ? visiblePins(bnd, filter) : [];
  const ids = new Set([...inner.map((n) => n.id), ...terms.map((p) => termId(p.path))]);
  const graphIds = new Set(graph.nodes.map((n) => n.id));
  const nodePins = new Map<string, SchPin[]>();
  for (const n of inner) nodePins.set(n.id, visiblePins(n, filter));
  const size = new Map(inner.map((n) => {
    if (n.kind !== "instance") return [n.id, nodeSize(n)] as const;
    const pins = nodePins.get(n.id)!;
    const longest = Math.max(10, ...pins.map((p) => p.name.length + 12));
    return [n.id, { width: Math.min(360, Math.max(200, longest * 7 + 30)), height: PIN_HEAD + Math.max(1, pins.length) * PIN_H + PIN_FOOT }] as const;
  }));
  for (const p of terms) size.set(termId(p.path), termSize(p));
  if (bnd) size.set(NEW_PORT_TERM, { width: 96, height: 24 });
  // pin path -> {node, row index, side}; only visible pins have a port
  const pinAt = new Map<string, { node: string; idx: number; side: "left" | "right" }>();
  const portsByNode = new Map<string, { path: string; idx: number; side: "left" | "right" }[]>();
  for (const n of inner) {
    const list: { path: string; idx: number; side: "left" | "right" }[] = [];
    nodePins.get(n.id)!.forEach((p, i) => {
      const side = pinSide(n, p);
      pinAt.set(p.path, { node: n.id, idx: i, side });
      list.push({ path: p.path, idx: i, side });
    });
    portsByNode.set(n.id, list);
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
  const hub = effectiveHub(inner.length);
  const flagged = hubItems(wires, (w) => w.from, (w) => w.to, wires.length > 60, hub);
  const routedWires = wires.filter((w) => !flagged.has(w));
  // net names sit on the wires next to the pins: leave room for them between the layers
  const netLen = Math.min(NET_MAX, Math.max(8, ...inner.flatMap((n) => nodePins.get(n.id)!.map((p) => (p.expression ?? "").length))));
  const totalDetailNodes = inner.length + terms.length + (bnd ? 1 : 0);
  const tier = chooseSchematicTier(totalDetailNodes, routedWires.length, !!opts.forceElk);
  const useWrap = graph.nodes.length > 14 && routedWires.length <= 200;
  const cacheKey = JSON.stringify([
    "pins",
    tier,
    filter.q,
    filter.unconnectedOnly ? 1 : 0,
    useWrap ? 1 : 0,
    hub,
    wires.length > 60 ? 1 : 0,
    netLen,
    bnd ? 1 : 0,
    inner.map((n) => {
      const sz = size.get(n.id)!;
      const ports = (portsByNode.get(n.id) ?? []).map((v) => [v.path, v.side, pinY(v.idx)]);
      return [n.id, sz.width, sz.height, ports];
    }),
    terms.map((p) => {
      const sz = size.get(termId(p.path))!;
      return [termId(p.path), sz.width, sz.height, p.path, pinSide(bnd!, p)];
    }),
    wires.map((w) => [w.id, w.from, w.to, w.sig.name, flagged.has(w) ? 1 : 0]),
  ]);
  let geom = schCacheGet(cacheKey);
  if (!geom) {
    if (tier === "fast") {
      const fastNodes: FastLayoutNode[] = [
        ...inner.map((n) => {
          const sz = size.get(n.id)!;
          const ports: FastLayoutPort[] = (portsByNode.get(n.id) ?? []).map((v) => ({
            id: v.path, x: v.side === "left" ? 0 : sz.width, y: pinY(v.idx), side: v.side === "left" ? "WEST" : "EAST",
          }));
          return { id: n.id, ...sz, ports };
        }),
        ...terms.map((p) => {
          const sz = size.get(termId(p.path))!, side = pinSide(bnd!, p);
          return {
            id: termId(p.path),
            ...sz,
            layerConstraint: (side === "right" ? "FIRST" : "LAST") as "FIRST" | "LAST",
            ports: [{ id: p.path, x: side === "left" ? 0 : sz.width, y: sz.height / 2, side: (side === "left" ? "WEST" : "EAST") as "WEST" | "EAST" }],
          };
        }),
        ...(bnd ? [{ id: NEW_PORT_TERM, ...size.get(NEW_PORT_TERM)!, layerConstraint: "LAST" as const }] : []),
      ];
      const fastEdges: FastLayoutEdge[] = routedWires.map((w) => ({ id: w.id, source: w.from, target: w.to }));
      geom = fastLayeredLayout(fastNodes, fastEdges, { colGap: Math.max(150, netLen * 6.4 + 70), rowGap: 36 });
    } else {
      const out = await elk.layout({
        id: "root",
        layoutOptions: {
          "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.spacing.nodeNode": "46",
          "elk.layered.spacing.nodeNodeBetweenLayers": String(Math.max(150, netLen * 6.4 + 70)), "elk.layered.spacing.edgeNodeBetweenLayers": "30",
          "elk.layered.spacing.edgeEdgeBetweenLayers": "10", "elk.edgeRouting": "ORTHOGONAL",
          "elk.layered.mergeEdges": "false", "elk.spacing.edgeEdge": "6",
          ...wrapOpts(graph.nodes.length, routedWires.length),
          ...(tier === "elk-fast" ? FAST_ELK_OPTS : {}),
        },
        children: [...inner.map((n) => {
          const sz = size.get(n.id)!;
          const ports = (portsByNode.get(n.id) ?? []).map((v) => ({
            id: v.path, x: v.side === "left" ? 0 : sz.width, y: pinY(v.idx), width: 0, height: 0,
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
        edges: routedWires.map((w) => ({ id: w.id, sources: [w.from], targets: [w.to] })),
      }, opts.signal);
      geom = extractGeometry(out);
    }
    schCacheSet(cacheKey, geom);
  }
  const pos = geom.pos;
  const nodeBox = geom.box;
  // net flags: a stub at the load pin, pointing away from the node
  const flagRoute = new Map<string, Pt[]>();
  for (const w of wires) {
    if (!flagged.has(w)) continue;
    const at = pinAt.get(w.to), b = nodeBox.get(at?.node ?? w.to);
    if (!b) continue;
    const left = !at || at.side === "left";
    const x = left ? b.x : b.x + b.w, y = at ? b.y + (at.idx < 0 ? b.h / 2 : pinY(at.idx)) : b.y + b.h / 2;
    flagRoute.set(w.id, [{ x: x + (left ? -STUB : STUB), y }, { x, y }]);
  }
  const wired = new Set<string>();
  for (const w of wires) { if (pinAt.get(w.from)?.idx !== -1) wired.add(w.from); if (!flagged.has(w) && pinAt.get(w.to)?.idx !== -1) wired.add(w.to); }
  const nodes: Node<NodeData>[] = inner.map((n) => {
    const sz = size.get(n.id)!;
    const p = pos.get(n.id);
    return {
      id: n.id, type: n.kind === "instance" ? "pininstance" : n.kind,
      position: p ? { x: p.x, y: p.y } : { x: 0, y: 0 }, width: sz.width, height: sz.height,
      data: { node: n, scope: graph.scope, filter, wired },
    };
  });
  for (const p of [...terms, ...(bnd ? [null] : [])]) {
    const id = p ? termId(p.path) : NEW_PORT_TERM, sz = size.get(id)!;
    const pt = pos.get(id);
    nodes.push({ id, type: "portterm", position: pt ? { x: pt.x, y: pt.y } : { x: 0, y: 0 }, width: sz.width, height: sz.height,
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
    const pts = (flagRoute.get(w.id) ?? geom!.route.get(w.id) ?? []).map((q) => ({ x: q.x, y: q.y }));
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
  return { nodes, edges, width: geom.width, height: geom.height, layoutMode: tier, layoutMs: performance.now() - t0 };
}
