// Layout of the operator-level logic graph (GET /api/logic) on the SAME ELK worker the schematic uses (layout.ts).
// Every pin of a node is an ELK port, so a wire enters the exact pin it drives (MUX: sel / true / false stay apart)
// and the direction of every connection is the direction of the data. Routes are orthogonal.
import { MarkerType, type Edge, type Node } from "@xyflow/react";
import { elkLayout, type Pt } from "./layout";
import type { LGraph, LNode } from "./logicTypes";

export const L_PIN_H = 18;
export const inHandle = (pin: string) => `i:${pin}`;
export const OUT_HANDLE = "o";

export interface LogicNodeData extends Record<string, unknown> {
  node: LNode;
  dim?: boolean;          // trace: not on the traced path (kept in place, just faded)
  hot?: boolean;          // trace: on the traced path
}

export interface LogicLaid { nodes: Node<LogicNodeData>[]; edges: Edge[]; width: number; height: number }

export function logicNodeSize(n: LNode): { width: number; height: number } {
  if (n.op === "SIGNAL") return { width: Math.max(88, Math.min(220, 28 + n.label.length * 7)), height: 26 + (n.pins.length > 1 ? (n.pins.length - 1) * L_PIN_H : 0) };
  if (n.op === "CONST") return { width: Math.max(70, 24 + n.label.length * 7), height: 26 };
  if (n.op === "EXPAND") return { width: 150, height: 30 };
  const rows = Math.max(1, n.pins.length);
  const wide = n.op === "DFF" || n.op === "PROCESS" || n.op === "UNKNOWN" || n.op === "DYN_SELECT";
  return { width: wide ? 110 : Math.max(76, 24 + n.label.length * 7), height: 22 + rows * L_PIN_H };
}

export const pinTop = (n: LNode, i: number): number =>
  n.op === "SIGNAL" ? 13 + i * L_PIN_H : 22 + i * L_PIN_H - L_PIN_H / 2 + 2;

export const widthText = (w: number | null | undefined): string => (w && w > 1 ? `[${w - 1}:0]` : "");

export const LOGIC_LAYOUT_CACHE_MAX = 24;

interface CachedGeometry {
  pos: Map<string, Pt>;
  route: Map<string, Pt[]>;
  width: number;
  height: number;
}

const layoutCache = new Map<string, CachedGeometry>();

/** Clear the bounded LRU layout cache (primarily for tests or forced re-layout). */
export function clearLogicLayoutCache(): void {
  layoutCache.clear();
}

/** Current cache size and capacity (diagnostic / tests). */
export function logicLayoutCacheStats(): { size: number; max: number } {
  return { size: layoutCache.size, max: LOGIC_LAYOUT_CACHE_MAX };
}

function buildKey(
  nodes: LNode[],
  size: Map<string, { width: number; height: number }>,
  wires: { id: string; from: string; to: string; pin: string }[],
  drives: Set<string>,
  extra: Record<string, string>,
): string {
  const extraEntries = Object.keys(extra).sort().map((k) => [k, extra[k]]);
  return JSON.stringify([
    extraEntries,
    nodes.map((n) => {
      const sz = size.get(n.id)!;
      const lc = n.op === "SIGNAL" && n.is_input && n.pins.length === 0 ? "F"
        : n.op === "SIGNAL" && n.is_output && !drives.has(n.id) ? "L" : "";
      return [
        n.id,
        sz.width,
        sz.height,
        lc,
        drives.has(n.id) ? 1 : 0,
        n.pins.map((p, i) => [p.name, pinTop(n, i)]),
      ];
    }),
    wires.map((w) => [w.id, w.from, w.to, w.pin]),
  ]);
}

/** Deterministic structural signature of a logic graph + layout options. */
export function logicLayoutKey(g: LGraph, extra: Record<string, string> = {}): string {
  const nodes = g.nodes;
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const size = new Map(nodes.map((n) => [n.id, logicNodeSize(n)]));
  const wires: { id: string; from: string; to: string; pin: string }[] = [];
  for (const n of nodes) for (const p of n.pins) {
    if (p.src && byId.has(p.src)) wires.push({ id: `${p.src}>${n.id}:${p.name}`, from: p.src, to: n.id, pin: p.name });
  }
  const drives = new Set(wires.map((w) => w.from));
  return buildKey(nodes, size, wires, drives, extra);
}

function cacheGet(key: string): CachedGeometry | undefined {
  const hit = layoutCache.get(key);
  if (!hit) return undefined;
  // Refresh LRU recency
  layoutCache.delete(key);
  layoutCache.set(key, hit);
  return hit;
}

function cacheSet(key: string, value: CachedGeometry): void {
  if (layoutCache.has(key)) layoutCache.delete(key);
  layoutCache.set(key, value);
  while (layoutCache.size > LOGIC_LAYOUT_CACHE_MAX) {
    const oldest = layoutCache.keys().next().value;
    if (oldest === undefined) break;
    layoutCache.delete(oldest);
  }
}

/** Lay out ``g`` (the merged graph of the requests so far). Deterministic for the same graph. */
export async function layoutLogic(g: LGraph, extra: Record<string, string> = {}): Promise<LogicLaid> {
  const nodes = g.nodes;
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const size = new Map(nodes.map((n) => [n.id, logicNodeSize(n)]));
  const wires: { id: string; from: string; to: string; pin: string; width: number | null }[] = [];
  for (const n of nodes) for (const p of n.pins) {
    if (p.src && byId.has(p.src)) wires.push({ id: `${p.src}>${n.id}:${p.name}`, from: p.src, to: n.id, pin: p.name, width: p.width ?? byId.get(p.src)!.width });
  }
  const drives = new Set(wires.map((w) => w.from));
  const key = buildKey(nodes, size, wires, drives, extra);
  let geom = cacheGet(key);
  if (!geom) {
    const out = await elkLayout({
      id: "root",
      layoutOptions: {
        "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.spacing.nodeNode": "22",
        "elk.layered.spacing.nodeNodeBetweenLayers": "70", "elk.layered.spacing.edgeNodeBetweenLayers": "18",
        "elk.layered.spacing.edgeEdgeBetweenLayers": "10", "elk.edgeRouting": "ORTHOGONAL", "elk.layered.mergeEdges": "false",
        "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP", "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
        // measured on 200 / 500 / 1000 operators: these two options are the cheapest that keep the picture readable
        "elk.layered.thoroughness": "1", "elk.layered.nodePlacement.strategy": "SIMPLE",
        ...extra,
      },
      children: nodes.map((n) => {
        const sz = size.get(n.id)!;
        const ports: unknown[] = n.pins.map((p, i) => ({
          id: `${n.id}#${inHandle(p.name)}`, x: 0, y: pinTop(n, i), width: 0, height: 0, layoutOptions: { "elk.port.side": "WEST" } }));
        if (drives.has(n.id)) ports.push({ id: `${n.id}#${OUT_HANDLE}`, x: sz.width, y: sz.height / 2, width: 0, height: 0, layoutOptions: { "elk.port.side": "EAST" } });
        // module inputs start the picture, module outputs end it
        const lc = n.op === "SIGNAL" && n.is_input && n.pins.length === 0 ? "FIRST" : n.op === "SIGNAL" && n.is_output && !drives.has(n.id) ? "LAST" : undefined;
        return { id: n.id, ...sz, ports, layoutOptions: { "elk.portConstraints": "FIXED_POS", ...(lc ? { "elk.layered.layering.layerConstraint": lc } : {}) } };
      }),
      edges: wires.map((w) => ({ id: w.id, sources: [`${w.from}#${OUT_HANDLE}`], targets: [`${w.to}#${inHandle(w.pin)}`] })),
    });
    const pos = new Map<string, Pt>((out.children ?? []).map((c: { id: string; x?: number; y?: number }) => [c.id, { x: c.x ?? 0, y: c.y ?? 0 }]));
    const route = new Map<string, Pt[]>();
    for (const e of out.edges ?? []) {
      const s = (e as { sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[] }).sections?.[0];
      if (s) route.set(e.id, [s.startPoint, ...(s.bendPoints ?? []), s.endPoint]);
    }
    const width = Math.max(0, ...(out.children ?? []).map((c: { x?: number; width?: number }) => (c.x ?? 0) + (c.width ?? 0)));
    const height = Math.max(0, ...(out.children ?? []).map((c: { y?: number; height?: number }) => (c.y ?? 0) + (c.height ?? 0)));
    geom = { pos, route, width, height };
    cacheSet(key, geom);
  }
  const laidNodes: Node<LogicNodeData>[] = nodes.map((n) => {
    const p = geom!.pos.get(n.id);
    return {
      id: n.id, type: "lop", position: p ? { x: p.x, y: p.y } : { x: 0, y: 0 }, width: size.get(n.id)!.width, height: size.get(n.id)!.height, data: { node: n },
    };
  });
  const edges: Edge[] = wires.map((w) => {
    const bits = w.width ?? 1;
    const pts = (geom!.route.get(w.id) ?? []).map((pt) => ({ x: pt.x, y: pt.y }));
    return {
      id: w.id, source: w.from, target: w.to, sourceHandle: OUT_HANDLE, targetHandle: inHandle(w.pin), type: "elk",
      label: widthText(w.width) || undefined,
      // ElkEdge expects the schematic's SchEdge in data; only its (absent) notes are read here
      data: { edge: { id: w.id, source: w.from, target: w.to, label: "", signal_count: 1, signals: [], kind: "wire", width: bits }, points: pts },
      markerEnd: { type: MarkerType.ArrowClosed },
      style: { strokeWidth: bits > 1 ? 2.4 : 1.3, stroke: bits > 1 ? "var(--bus, #3b6db3)" : undefined },
    };
  });
  return { nodes: laidNodes, edges, width: geom.width, height: geom.height };
}

/** Merge the result of an "expand more" request into the graph shown. Node ids are stable, so the same node arriving
 *  twice is ONE node; a signal can gain pins (it is driven by several drivers) but never loses one. */
export function mergeLogic(base: LGraph | null, add: LGraph): LGraph {
  if (!base) return add;
  const by = new Map(base.nodes.filter((n) => n.op !== "EXPAND").map((n) => [n.id, n]));
  for (const n of add.nodes) {
    if (n.op === "EXPAND") continue;
    const old = by.get(n.id);
    if (!old) { by.set(n.id, n); continue; }
    const have = new Set(old.pins.map((p) => `${p.name}|${p.src}|${p.lo}`));
    const names = new Set(old.pins.map((p) => p.name));
    const extra = [];
    for (const p of n.pins) {
      if (have.has(`${p.name}|${p.src}|${p.lo}`)) continue;
      let name = p.name, k = 2;
      while (names.has(name)) name = `${p.name}#${k++}`;
      names.add(name);
      extra.push({ ...p, name });
    }
    if (extra.length) by.set(n.id, { ...old, pins: [...old.pins, ...extra] });
  }
  const nodes = [...by.values(), ...add.nodes.filter((n) => n.op === "EXPAND")];
  return { ...add, nodes, notes: [...new Set([...base.notes, ...add.notes])] };
}