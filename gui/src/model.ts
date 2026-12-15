// Pure, testable GUI logic: no React, no network.
import type { Finding, HierarchyRow, SchEdge, SchGraph, TraceFrontier, TraceResult } from "./types";
import { anyMatcher } from "./pattern";

export const BOUNDARY = "<boundary>";
const SEV_RANK: Record<string, number> = { note: 0, warning: 1, error: 2, fatal: 3 };

export function worstSeverity(issues: Record<string, number> | undefined): string | null {
  let best: string | null = null;
  for (const [sev, n] of Object.entries(issues ?? {})) {
    if (n > 0 && (best === null || SEV_RANK[sev] > SEV_RANK[best])) best = sev;
  }
  return best;
}

export function totalIssues(issues: Record<string, number> | undefined): number {
  return Object.values(issues ?? {}).reduce((a, b) => a + b, 0);
}

/** Paths use '.' only as a separator ('[0]' never contains one). */
export function breadcrumbs(path: string): { label: string; path: string }[] {
  const parts = path.split(".");
  return parts.map((label, i) => ({ label, path: parts.slice(0, i + 1).join(".") }));
}

export function parentPath(path: string): string | null {
  const i = path.lastIndexOf(".");
  return i < 0 ? null : path.slice(0, i);
}

/** Selecting an instance shows its own scope if it has children, else its parent's scope. */
export function scopeFor(path: string, childCount: number): string {
  return childCount > 0 ? path : parentPath(path) ?? path;
}

/** Which schematic node represents instance `instPath` in a graph of scope `graph.scope`? */
export function ownerNode(graph: SchGraph, instPath: string): string | null {
  if (instPath === graph.scope) return BOUNDARY;
  let best: string | null = null;
  for (const n of graph.nodes) {
    if (n.kind !== "instance") continue;
    const ids = n.members.length ? n.members : [n.id];
    for (const id of ids) {
      if ((instPath === id || instPath.startsWith(id + ".")) && (best === null || id.length > best.length)) {
        best = n.id;
      }
    }
  }
  return best;
}

export interface Highlight {
  nodes: Set<string>;
  edges: Set<string>;     // bundles (grouped view) that carry at least one traced signal
  signals: Set<string>;   // the traced signals themselves (signalKey): a bundle's OTHER wires stay unlit in the pins view
  pins: Set<string>;      // traced endpoints (scope port terminals / instance pins), replica indices folded
}

/** A replicated instance is drawn once (g[0] stands for g[*]): compare paths with the indices folded. */
export const foldIdx = (path: string) => path.replace(/\[\d+\]/g, "[*]");
export const signalKey = (s: { driver: string; load: string }) => `${s.driver}>${s.load}`;

/** Map a trace / path result onto the nodes, wires and pins visible in the current scope graph.
 *  A wire is lit only when BOTH its ends are endpoints of the trace: a net that also goes elsewhere (a clock to 100
 *  blocks), or the other signals bundled with it, are not part of the path. */
export function highlightFromTrace(graph: SchGraph, trace: TraceResult | null): Highlight {
  const out: Highlight = { nodes: new Set(), edges: new Set(), signals: new Set(), pins: new Set() };
  if (!trace) return out;
  const eps = new Set(trace.nodes.map((n) => foldIdx(n.path)));
  for (const n of trace.nodes) {
    const owner = ownerNode(graph, n.instance_path);
    if (owner) out.nodes.add(owner);
  }
  out.pins = eps;
  for (const e of graph.edges) {
    if (!out.nodes.has(e.source) || !out.nodes.has(e.target)) continue;
    for (const s of e.signals) {
      const d = eps.has(foldIdx(s.driver)), l = eps.has(foldIdx(s.load));
      // logic / constant drivers have no endpoint path of their own: the traced net names them
      const viaNet = e.kind !== "wire" && e.kind !== "interface" && eps.has(foldIdx(s.name)) && (d || l);
      if ((d && l) || viaNet) { out.signals.add(signalKey(s)); out.edges.add(e.id); }
    }
  }
  return out;
}

export interface TreeNode {
  path: string;
  name: string;
  definition: string;
  childCount: number;
  children: TreeNode[] | null; // null = not loaded yet
}

export function rowToTree(r: HierarchyRow): TreeNode {
  return { path: r.path, name: r.name, definition: r.definition, childCount: r.child_count, children: null };
}

/** Case-insensitive filter that keeps ancestors of every match. Unloaded subtrees are kept. */
/** The tree cut down to the nodes matching ``q`` and the path to them. A matching node keeps only its matching
 * descendants (its whole subtree, opened, was 125k rows on a big design and froze the app); at most ``limit`` matches
 * (``truncated`` tells). */
export function filterTree(node: TreeNode, q: string, limit = 2000): TreeNode | null {
  return filterTreeInfo(node, q, limit).tree;
}

export function filterTreeInfo(node: TreeNode, q: string, limit = 2000): { tree: TreeNode | null; matches: number; truncated: boolean } {
  if (!q.trim()) return { tree: node, matches: 0, truncated: false };
  const m = anyMatcher(q);   // plain text (substring), glob (* ** ?) or regex (re:... / /.../) on path, name or module
  let matches = 0;
  let truncated = false;
  const walk = (n: TreeNode): TreeNode | null => {
    if (matches >= limit) { truncated = true; return null; }
    const self = m([n.path, n.name, n.definition]);
    if (self) matches++;
    if (n.children === null) return self ? n : null;   // not loaded yet: kept as it is (lazy browsing)
    const kids = (n.children ?? []).map(walk).filter((c): c is TreeNode => c !== null);
    if (self || kids.length) return { ...n, children: kids };
    return null;
  };
  return { tree: walk(node), matches, truncated };
}

export function edgeIssueColor(e: SchEdge): string {
  switch (e.issue) {
    case "error": case "fatal": return "#d64545";
    case "warning": return "#d89614";
    case "note": return "#7a8aa0";
    default: return "var(--wire, #5b6b82)";
  }
}

export function findingsFor(findings: Finding[], instPath: string | null): Finding[] {
  if (!instPath) return findings;
  return findings.filter((f) => {
    const p = f.instance_path ?? "";
    return p === instPath || p.startsWith(instPath + ".");
  });
}

/** Stable per-severity sort used by the Issues tab. */
export function sortFindings(findings: Finding[]): Finding[] {
  return [...findings].sort((a, b) =>
    SEV_RANK[b.severity] - SEV_RANK[a.severity] || a.check_id.localeCompare(b.check_id)
    || (a.instance_path ?? "").localeCompare(b.instance_path ?? ""));
}


/** Add a trace made from one of its pins (``from``, traced ``direction``) to a trace on screen, Verdi-like: nodes and
 * edges once each. Stop marks ("+") the new trace went past are dropped; where it stopped itself is added. */
export function mergeTrace(cur: TraceResult, add: TraceResult, from: string, direction: string): TraceResult {
  const nodes = new Map(cur.nodes.map((n) => [n.path, n]));
  for (const n of add.nodes) if (!nodes.has(n.path)) nodes.set(n.path, n);
  const ek = (e: TraceResult["edges"][number]) => `${e.source}>${e.target}|${e.kind}|${e.via.join(",")}|${e.target_lsb ?? ""}`;
  const edges = new Map(cur.edges.map((e) => [ek(e), e]));
  for (const e of add.edges) if (!edges.has(ek(e))) edges.set(ek(e), e);
  const fk = (f: TraceFrontier) => `${f.path}|${f.direction}`;
  const stillCut = new Set((add.frontier ?? []).map(fk));
  const reached = new Set(add.nodes.map((n) => n.path));
  const went = (f: TraceFrontier) => (direction === "both" || f.direction === direction)   // the new trace went on from f
    && (f.path === from || reached.has(f.path)) && !stillCut.has(fk(f));
  const frontier = new Map<string, TraceFrontier>();
  for (const f of cur.frontier ?? []) if (!went(f)) frontier.set(fk(f), f);
  for (const f of add.frontier ?? []) frontier.set(fk(f), f);
  const fr = [...frontier.values()];
  return {
    ...cur, nodes: [...nodes.values()], edges: [...edges.values()], frontier: fr, truncated: fr.length > 0,
    notes: [...new Set([...cur.notes, ...add.notes])],
    expanded: [...(cur.expanded ?? []), { path: from, direction }],
  };
}
