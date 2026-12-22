// Trace on the operator-level logic graph (GET /api/logic). It works on the SAME LGraph the Detailed view draws and only
// computes WHICH nodes / wires are on the path: it never builds another graph, never moves a node, never reloads.
//   fan-in   everything that can influence the node       (follow every pin to the node that drives it)
//   fan-out  everything the node can influence            (follow every wire the other way)
//   both     the union of the two walks (fan-out is NOT followed from the fan-in side, nor the reverse)
// A path is only as complete as the graph it runs on: when the graph is partial (a "+ Expand more" boundary exists) the
// result says so. Wire ids are the ones logicLayout draws, so a result can be applied to the picture directly.
import type { LGraph } from "./logicTypes";

export type TraceDir = "in" | "out" | "both";

export interface LogicTrace { root: string; dir: TraceDir }

export interface TraceResult {
  nodes: Set<string>;      // node ids on the path (the root included)
  wires: Set<string>;      // wire ids on the path
  partial: boolean;        // the graph is not complete: the path may continue behind a boundary
}

/** The id of the wire that drives pin `pin` of node `dst` from node `src` (logicLayout uses the same). */
export const wireId = (src: string, dst: string, pin: string): string => `${src}>${dst}:${pin}`;

export function traceLogic(g: LGraph, root: string, dir: TraceDir): TraceResult {
  const nodes = new Set<string>();
  const wires = new Set<string>();
  const ids = new Set(g.nodes.map((n) => n.id));
  if (!ids.has(root)) return { nodes, wires, partial: g.partial };
  nodes.add(root);
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  // who is driven by whom, both ways
  const out = new Map<string, { to: string; wire: string }[]>();
  for (const n of g.nodes) for (const p of n.pins) {
    if (!p.src || !ids.has(p.src)) continue;
    const l = out.get(p.src);
    const w = { to: n.id, wire: wireId(p.src, n.id, p.name) };
    if (l) l.push(w); else out.set(p.src, [w]);
  }
  const walk = (forward: boolean) => {
    const seen = new Set<string>([root]);          // a combinational loop ends the walk instead of repeating it
    const queue = [root];
    while (queue.length) {
      const id = queue.shift()!;
      const next = forward
        ? (out.get(id) ?? []).map((w) => ({ to: w.to, wire: w.wire }))
        : (byId.get(id)?.pins ?? []).filter((p) => p.src && ids.has(p.src)).map((p) => ({ to: p.src!, wire: wireId(p.src!, id, p.name) }));
      for (const { to, wire } of next) {
        wires.add(wire);
        nodes.add(to);
        if (!seen.has(to)) { seen.add(to); queue.push(to); }
      }
    }
  };
  if (dir === "in" || dir === "both") walk(false);
  if (dir === "out" || dir === "both") walk(true);
  return { nodes, wires, partial: g.partial };
}