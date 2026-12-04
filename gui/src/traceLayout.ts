// Trace schematic: a temporary, Verdi-like schematic of ONE trace - only the endpoints the trace reached and the
// connections between them, each endpoint inside the box of its instance, boxes nested like the hierarchy.
// Positions come from ELK (layered, left to right, hierarchy included); wires are drawn by React Flow.
import { MarkerType, type Edge, type Node } from "@xyflow/react";
import { elkLayout } from "./layout";
import type { TraceEdge, TraceNode, TraceResult } from "./types";

export const PILL_H = 22;
const HEAD = 26;
const PAD = 12;
const MAX_LABEL = 34;

export interface TraceNodeData extends Record<string, unknown> {
  path: string;
  label: string;
  kind: "group" | "pin";
  instance?: string;
  ep?: TraceNode;
  root?: boolean;
  depth?: number;          // group nesting depth (for shading)
}

const leaf = (p: string) => p.split(".").pop() ?? p;
const parentOf = (p: string) => (p.includes(".") ? p.slice(0, p.lastIndexOf(".")) : "");

/** The deepest instance path containing every given path ("" when they share nothing). */
export function commonScope(paths: string[]): string {
  if (!paths.length) return "";
  let parts = paths[0].split(".");
  for (const p of paths.slice(1)) {
    const q = p.split(".");
    let i = 0;
    while (i < parts.length && i < q.length && parts[i] === q[i]) i++;
    parts = parts.slice(0, i);
  }
  return parts.join(".");
}

export function pillLabel(n: TraceNode): string {
  const w = n.width && n.width > 1 ? `[${n.width - 1}:0]` : "";
  const s = leaf(n.path) + (leaf(n.path).endsWith("]") ? "" : w);
  return s.length > MAX_LABEL ? s.slice(0, MAX_LABEL - 1) + "…" : s;
}

export function edgeLabel(e: TraceEdge): string {
  // a partial connection says which bits go where; a full-width one needs no label
  const sw = e.width, tw = e.target_width ?? e.width;
  if (e.source_lsb == null && e.target_lsb == null) return "";
  // the whole vector, bit for bit: nothing to say
  if ((e.source_lsb ?? 0) === 0 && (e.target_lsb ?? 0) === 0 && (tw == null || sw == null || tw === sw)) return "";
  const rng = (lsb: number | null, w: number | null) => (lsb == null || w == null ? "" : w > 1 ? `[${lsb + w - 1}:${lsb}]` : `[${lsb}]`);
  const a = rng(e.source_lsb, sw), b = rng(e.target_lsb, sw ?? tw);
  return a || b ? `${a}→${b}` : "";
}

/** The ELK graph of a trace (exported for tests): group nodes = instances, leaves = endpoints. */
export function traceGraph(t: TraceResult): any {
  const eps = new Map(t.nodes.map((n) => [n.path, n] as const));
  const owner = (n: TraceNode) => n.instance_path || parentOf(n.path);
  const top = commonScope([...eps.values()].map(owner));
  // every instance on the way from the common scope down to each endpoint's owner becomes a box
  const groups = new Map<string, { id: string; path: string; children: any[] }>();
  const group = (p: string): { children: any[] } => {
    let g = groups.get(p);
    if (g) return g;
    g = { id: `g:${p}`, path: p, children: [] };
    groups.set(p, g);
    if (p !== top && p.length > top.length) group(parentOf(p) || top).children.push(g);
    return g;
  };
  const rootBox = group(top);
  for (const n of eps.values()) {
    const w = Math.min(MAX_LABEL, pillLabel(n).length) * 6.8 + 30;
    group(owner(n)).children.push({ id: n.path, width: Math.max(70, w), height: PILL_H });
  }
  const box = (g: { id: string; path: string; children: any[] }): any => ({
    id: g.id, children: g.children.map((c) => ("path" in c ? box(c) : c)),
    layoutOptions: { "elk.padding": `[top=${HEAD + 6},left=${PAD},bottom=${PAD},right=${PAD}]`,
                     "elk.algorithm": "layered", "elk.direction": "RIGHT" },
  });
  const edges = t.edges.filter((e) => eps.has(e.source) && eps.has(e.target) && e.source !== e.target)
    .map((e, i) => ({ id: `te${i}`, sources: [e.source], targets: [e.target] }));
  return {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      "elk.spacing.nodeNode": "18", "elk.layered.spacing.nodeNodeBetweenLayers": "56",
      "elk.layered.spacing.edgeNodeBetweenLayers": "20", "elk.edgeRouting": "ORTHOGONAL",
    },
    children: [box(rootBox as any)],
    edges,
  };
}

export interface LaidTrace { nodes: Node<TraceNodeData>[]; edges: Edge[]; scope: string; rootAt: { x: number; y: number } | null }

export async function layoutTrace(t: TraceResult): Promise<LaidTrace> {
  const eps = new Map(t.nodes.map((n) => [n.path, n] as const));
  const g = traceGraph(t);
  const out = await elkLayout(g);
  const nodes: Node<TraceNodeData>[] = [];
  let rootAt: { x: number; y: number } | null = null;
  const walk = (c: any, parent: string | undefined, depth: number, ox = 0, oy = 0) => {
    const isGroup = String(c.id).startsWith("g:");
    const path = isGroup ? String(c.id).slice(2) : String(c.id);
    const ep = eps.get(path);
    nodes.push({
      id: c.id, type: isGroup ? "tgroup" : "tpin", parentId: parent,
      position: { x: c.x ?? 0, y: c.y ?? 0 }, width: c.width ?? 0, height: c.height ?? 0,
      style: { width: c.width ?? 0, height: c.height ?? 0 },
      data: isGroup ? { path, label: path || "(design)", kind: "group", depth }
        : { path, label: ep ? pillLabel(ep) : leaf(path), kind: "pin", ep, instance: ep?.instance_path, root: path === t.root },
      draggable: false, selectable: !isGroup, zIndex: isGroup ? depth : 100,
    });
    const ax = ox + (c.x ?? 0), ay = oy + (c.y ?? 0);
    if (!isGroup && path === t.root) rootAt = { x: ax + (c.width ?? 0) / 2, y: ay + (c.height ?? 0) / 2 };
    for (const ch of c.children ?? []) walk(ch, c.id, depth + 1, ax, ay);
  };
  for (const c of out.children ?? []) walk(c, undefined, 0);
  const color = "#1769e0";
  const edges: Edge[] = t.edges.filter((e) => eps.has(e.source) && eps.has(e.target) && e.source !== e.target).map((e, i) => {
    const lbl = edgeLabel(e);
    const bus = (e.width ?? 1) > 1;
    return {
      id: `te${i}`, source: e.source, target: e.target, type: "smoothstep", zIndex: 1000,
      label: lbl || undefined, labelStyle: { fontSize: 10, fill: "var(--ink2, #c8d3e6)" }, labelBgPadding: [3, 1] as [number, number],
      labelBgStyle: { fill: "var(--editor, #1e1e1e)" },
      animated: e.source === t.root || e.target === t.root,
      markerEnd: { type: MarkerType.ArrowClosed, color },
      style: { stroke: color, strokeWidth: bus ? 2.4 : 1.4, strokeDasharray: e.kind.includes("logic") || e.layer === "logic" ? "4 3" : undefined },
      data: { edge: e },
    };
  });
  return { nodes, edges, rootAt, scope: commonScope([...eps.values()].map((n) => n.instance_path || parentOf(n.path))) };
}
