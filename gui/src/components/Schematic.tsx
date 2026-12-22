import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background, ConnectionMode, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../api";
import { layoutDetail, layoutGraph, nodePasses, visiblePins, type Laid, type NodeData, type PinFilter } from "../layout";
import { matcher, parsePinQuery } from "../pattern";
import { highlightFromTrace, signalKey } from "../model";
import type { DrawnWire, SchEdge, SchGraph, SchNode, TraceResult } from "../types";
import { edgeTypes } from "./ElkEdge";
import { nodeTypes, SchematicCtx } from "./Nodes";

interface Props {
  scope: string;
  expanded: string[];
  trace: TraceResult | null;
  selectedPath: string | null;
  selectedEdgeId: string | null;
  onSelectInstance: (path: string) => void;
  onSelectEdge: (e: SchEdge) => void;
  onToggle: (id: string) => void;
  onDrill: (id: string) => void;
  onGraph: (g: SchGraph) => void;
  onLaid?: (d: DossierSchematic) => void;   // the laid-out schematic, for the design dossier export
  detail: boolean;
  pinFilter: PinFilter;
  selectedPin: string | null;
  onSelectPin: (path: string) => void;
  onDraw: (w: DrawnWire) => void;
  selPins?: string[];
  selNodes?: string[];
  onPinClick?: (path: string, additive: boolean) => void;
  onNodeSelect?: (id: string, additive: boolean) => void;
  onIssues?: (path: string) => void;
  onShowRtl?: (path: string) => void;
  onLogic?: () => void;
  focus?: { path: string; n: number } | null;                // zoom to this node once it is laid out (error navigation)
  onDropOnNode?: (src: string, target: string) => void;      // regroup by drag & drop: move into a sibling
  onSelectNodes?: (ids: string[]) => void;                   // Shift+drag a box: the instances inside it
  onDropOnCrumb?: (src: string, crumb: string) => void;      // ... or out, onto a breadcrumb
  onContext?: (t: { kind: "pin"; path: string } | { kind: "node"; node: SchNode } | { kind: "edge"; edge: SchEdge } | { kind: "pane" }, x: number, y: number) => void;
}

const NO_NODES: string[] = [];
// laid-out scopes, most recent first: going back to a scope (or re-applying the same view) skips ELK entirely
const LAYOUTS: { key: string; laid: Laid }[] = [];
function hashText(s: string): string {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0).toString(36) + ":" + s.length;
}
async function cachedLayout(key: string, make: () => Promise<Laid>): Promise<Laid> {
  const hit = LAYOUTS.findIndex((x) => x.key === key);
  if (hit >= 0) { const [e] = LAYOUTS.splice(hit, 1); LAYOUTS.unshift(e); return e.laid; }
  const laid = await make();
  LAYOUTS.unshift({ key, laid });
  LAYOUTS.length = Math.min(LAYOUTS.length, 24);
  return laid;
}

async function loadScope(scope: string, expanded: string[], inner: Record<string, SchGraph>, detail = false): Promise<SchGraph> {
  const g = await api.graph(scope, [], detail);
  if (detail) return g; // pins view: no nested expansion, drill in instead
  const nodes = g.nodes.map((n) => ({ ...n, expanded: n.kind === "instance" && expanded.includes(n.id) }));
  await Promise.all(nodes.filter((n) => n.expanded && n.group_size === 1).map(async (n) => {
    inner[n.id] = await loadScope(n.id, expanded, inner);
  }));
  return { ...g, nodes };
}

export interface DossierSchematic {
  scope: string;
  nodes: { id: string; label: string; kind: string; definition: string | null; x: number; y: number; w: number; h: number }[];
  edges: { points: { x: number; y: number }[]; label: string }[];
  width: number;
  height: number;
}

/** Map a completed layout to the small, stable payload the dossier endpoint renders as SVG. */
function toDossier(l: Laid, scope: string): DossierSchematic {
  const nodes = l.nodes.map((n) => {
    const nd = (n.data as NodeData).node;
    return { id: n.id, label: nd?.label ?? n.id, kind: nd?.kind ?? "instance", definition: nd?.definition ?? null,
             x: n.position?.x ?? 0, y: n.position?.y ?? 0, w: Number(n.width ?? 120), h: Number(n.height ?? 44) };
  });
  const edges = l.edges.map((e) => {
    const pts = ((e.data as { points?: { x: number; y: number }[] })?.points ?? []).map((q) => ({ x: q.x, y: q.y }));
    return { points: pts, label: typeof e.label === "string" ? e.label : "" };
  });
  return { scope, nodes, edges, width: l.width, height: l.height };
}

function Canvas(p: Props) {
  const [laid, setLaid] = useState<Laid | null>(null);
  const [graph, setGraph] = useState<SchGraph | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [rev, setRev] = useState(0); // remount ReactFlow per layout so `fitView` sees the real nodes
  const [busy, setBusy] = useState(false);   // a layout is being computed (in the worker): say so, never look frozen
  const rf = useReactFlow();
  const lasso = useRef<Record<string, boolean>>({});
  const key = `${p.expanded.join("|")}#${p.detail}#${p.pinFilter.q}#${p.pinFilter.unconnectedOnly}`;

  useEffect(() => {
    let cancel = false;
    const t = setTimeout(() => { if (!cancel) setBusy(true); }, 150);
    (async () => {
      try {
        const inner: Record<string, SchGraph> = {};
        const g = await loadScope(p.scope, p.expanded, inner, p.detail);
        const lkey = `${p.detail ? "D" : "G"}#${p.pinFilter.q}#${p.pinFilter.unconnectedOnly}#${hashText(JSON.stringify([g, inner]))}`;
        const l = await cachedLayout(lkey, () => (p.detail ? layoutDetail(g, p.pinFilter) : layoutGraph(g, inner)));
        if (cancel) return;
        setGraph(g); setLaid(l); setRev((r) => r + 1); setErr(null); p.onGraph(g);
        try { p.onLaid?.(toDossier(l, p.scope)); } catch { /* best effort */ }
      } catch (e) {
        if (!cancel) setErr((e as Error).message);
      } finally {
        clearTimeout(t);
        if (!cancel) setBusy(false);
      }
    })();
    return () => { cancel = true; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.scope, key]);

  useEffect(() => {
    if (!laid) return;
    // fit again once the browser has measured/painted the nodes (belt and braces with `fitView`)
    const t = setTimeout(() => rf.fitView({ padding: 0.12 }), 120);
    return () => clearTimeout(t);
  }, [laid, rf]);

  // error navigation: zoom onto the node of the finding (after the general fit above)
  useEffect(() => {
    const f = p.focus;
    if (!laid || !f) return;
    const hit = laid.nodes.find((n) => n.id === f.path || (n.data as NodeData).node.members?.includes(f.path));
    if (!hit) return;
    const t = setTimeout(() => rf.fitView({ nodes: [{ id: hit.id }], padding: 0.6, maxZoom: 1.1, duration: 300 }), 260);
    return () => clearTimeout(t);
  }, [laid, p.focus, rf]);

  // a canvas laid out while its tab was hidden (e.g. after an apply from the Edit tab) has a zero size: fit again when it shows
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = box.current?.closest(".schematic") as HTMLElement | null;
    if (!el || typeof ResizeObserver === "undefined") return;
    let wasHidden = el.clientWidth === 0 || el.clientHeight === 0;
    const ro = new ResizeObserver(() => {
      const hidden = el.clientWidth === 0 || el.clientHeight === 0;
      if (wasHidden && !hidden) setTimeout(() => rf.fitView({ padding: 0.12 }), 60);
      wasHidden = hidden;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [rf, laid]);

  const hl = useMemo(() => highlightFromTrace(graph ?? { scope: "", nodes: [], edges: [], truncated: false, max_nodes: 0, notes: [] }, p.trace),
    [graph, p.trace]);

  // the pin filter box as a FIND: instances that match (name / path / module, or one of their pins) are lit, the rest
  // dimmed, and the view zooms to them; the find bar steps through them one by one
  const q = p.pinFilter.q.trim();
  const matches: string[] = useMemo(() => {
    if (!laid || !q) return [];
    const pq = parsePinQuery(q);
    const byName = pq.structured ? null : matcher(q);
    const instOnly = pq.structured && !!(pq.def || pq.inst) && !pq.name && !pq.words.length && !pq.dir && !pq.state && pq.width === undefined;
    const out: string[] = [];
    for (const n of laid.nodes) {
      const node = (n.data as NodeData).node;
      if (!node || node.kind !== "instance" || n.type === "portterm" || n.type === "boundary") continue;
      const named = byName ? [node.label, node.definition, ...(node.members ?? [])].some((s) => s != null && byName(String(s)))
        : instOnly && nodePasses(node, q);
      if (named || (node.pins?.length ? visiblePins(node, p.pinFilter).length > 0 : false)) out.push(n.id);
    }
    return out;
  }, [laid, q, p.pinFilter.unconnectedOnly]);  // eslint-disable-line react-hooks/exhaustive-deps
  const matchSet = useMemo(() => new Set(matches), [matches]);
  const hlNodes = useMemo(() => (matches.length ? new Set<string>([...hl.nodes, ...matches]) : hl.nodes), [hl, matches]);
  const [findAt, setFindAt] = useState(-1);
  useEffect(() => setFindAt(-1), [matches]);
  const at = findAt >= 0 && findAt < matches.length ? findAt : -1;
  useEffect(() => {
    if (!laid || !matches.length) return;
    const ids = at >= 0 ? [matches[at]] : matches;
    const t = setTimeout(() => rf.fitView({ nodes: ids.map((id) => ({ id })), padding: at >= 0 ? 0.6 : 0.15, maxZoom: 1.1, duration: 300 }), 260);
    return () => clearTimeout(t);
  }, [laid, matches, at, rf]);

  const selNodes = p.selNodes ?? NO_NODES;
  const [dragPos, setDragPos] = useState<Record<string, { x: number; y: number }>>({});
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const [crumbHover, setCrumbHover] = useState<Element | null>(null);
  const isInst = (n: Node) => (n.data as NodeData).node.kind === "instance" && !n.parentId;
  // node objects keep their identity unless THEIR state changes: dragging one node of a big scope must not make
  // React Flow re-measure every node on every mouse move
  const nodeCache = useRef(new Map<string, { src: Node<NodeData>; key: string; out: Node<NodeData> }>());
  const nodes: Node<NodeData>[] = useMemo(() => {
    const next = new Map<string, { src: Node<NodeData>; key: string; out: Node<NodeData> }>();
    const out: Node<NodeData>[] = [];
    for (const n of laid?.nodes ?? []) {
      const sel = p.selectedPath === n.id || selNodes.includes(n.id);
      const pos = dragPos[n.id];
      const drag = isInst(n) && !!p.onDropOnNode;
      const find = !matchSet.size || (n.data as NodeData).node?.kind !== "instance" ? "" : matchSet.has(n.id) ? "sch-match" : "sch-dim";
      const cls = [dropTarget === n.id ? "drop-target" : "", find].filter(Boolean).join(" ") || undefined;
      const key = `${sel}|${pos ? `${pos.x},${pos.y}` : ""}|${drag}|${cls ?? ""}`;
      const prev = nodeCache.current.get(n.id);
      const o = prev && prev.src === n && prev.key === key ? prev.out
        : { ...n, selected: sel, position: pos ?? n.position, draggable: drag, className: cls };
      next.set(n.id, { src: n, key, out: o });
      out.push(o);
    }
    nodeCache.current = next;
    return out;
  }, [laid, p.selectedPath, selNodes, dragPos, dropTarget, matchSet]);  // eslint-disable-line react-hooks/exhaustive-deps
  const crumbAt = (x: number, y: number) => document.elementFromPoint(x, y)?.closest('[data-testid^="crumb-"]') ?? null;

  const edges: Edge[] = useMemo(() => (laid?.edges ?? []).map((e) => {
    const d = e.data as { base?: string; edge?: SchEdge } | undefined;
    const base = d?.base ?? e.id;
    // pins view: one wire per signal - lit only if THAT signal is on the trace; grouped view: the bundle carrying it
    const lit = d?.base ? !!d.edge?.signals.some((s) => hl.signals.has(signalKey(s))) : hl.edges.has(base);
    const on = lit || p.selectedEdgeId === e.id;
    return on ? { ...e, animated: lit, style: { ...e.style, stroke: "#1769e0", strokeWidth: 3.2 },
                  className: "edge-on", zIndex: 10 } : e;
  }), [laid, hl, p.selectedEdgeId]);

  const selPins = useMemo(() => new Set(p.selPins ?? []), [p.selPins]);
  const ctx = useMemo(() => ({
    selectedNode: p.selectedPath, highlighted: hlNodes, hlPins: hl.pins, onToggle: p.onToggle, onDrill: p.onDrill,
    onSelectEdge: p.onSelectEdge, onSelectPin: p.onSelectPin, selectedPin: p.selectedPin, selPins,
    onPinClick: (path: string, add: boolean) => (p.onPinClick ? p.onPinClick(path, add) : p.onSelectPin(path)),
    onPinContext: (path: string, x: number, y: number) => p.onContext?.({ kind: "pin", path }, x, y),
    onEdgeContext: (edge: SchEdge, x: number, y: number) => p.onContext?.({ kind: "edge", edge }, x, y),
    onIssues: p.onIssues, onShowRtl: p.onShowRtl, onLogic: p.onLogic,
    big: (laid?.nodes.length ?? 0) > 80,
  }), [laid, p.selectedPath, hl, hlNodes, p.onToggle, p.onDrill, p.onSelectEdge, p.onSelectPin, p.selectedPin, selPins, p.onPinClick, p.onContext, p.onIssues, p.onShowRtl, p.onLogic]);  // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="empty err" data-testid="schematic-error">{err}</div>;
  return (
    <SchematicCtx.Provider value={ctx}>
      <div ref={box} style={{ display: "none" }} />
      <ReactFlow
        key={rev} fitView fitViewOptions={{ padding: 0.04, maxZoom: 1 }}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} minZoom={0.05} maxZoom={2}
        proOptions={{ hideAttribution: true }} nodesConnectable={p.detail} connectionMode={ConnectionMode.Loose}
        elementsSelectable deleteKeyCode={null} multiSelectionKeyCode={null}
        onlyRenderVisibleElements={p.detail && nodes.length + edges.length > 600}
        onMoveStart={() => box.current?.closest(".schematic")?.classList.add("sch-moving")}
        onMoveEnd={() => box.current?.closest(".schematic")?.classList.remove("sch-moving")}
        onSelectionStart={() => { lasso.current = {}; }}
        onSelectionEnd={() => {
          const ids = Object.entries(lasso.current).filter(([, on]) => on).map(([id]) => id).filter((id) => { const n = rf.getNode(id); return !!n && isInst(n); });
          lasso.current = {};
          if (ids.length) p.onSelectNodes?.(ids);
        }}
        onNodesChange={(chs) => {
          const upd: Record<string, { x: number; y: number }> = {};
          for (const c of chs) if (c.type === "select") lasso.current[c.id] = c.selected;
          for (const c of chs) if (c.type === "position" && c.position) upd[c.id] = c.position;
          if (Object.keys(upd).length) setDragPos((cur) => ({ ...cur, ...upd }));
        }}
        onNodeDrag={(e, n) => {
          const hit = rf.getIntersectingNodes(n).find((x) => x.id !== n.id && isInst(x) && (x.data as NodeData).node.group_size === 1);
          setDropTarget(hit?.id ?? null);
          const ch = crumbAt((e as MouseEvent).clientX, (e as MouseEvent).clientY);
          if (ch !== crumbHover) { crumbHover?.classList.remove("drop-target"); ch?.classList.add("drop-target"); setCrumbHover(ch); }
        }}
        onNodeDragStop={(e, n) => {
          const target = dropTarget, ch = crumbAt((e as MouseEvent).clientX, (e as MouseEvent).clientY);
          crumbHover?.classList.remove("drop-target");
          setDragPos({}); setDropTarget(null); setCrumbHover(null);
          if (target) p.onDropOnNode?.(n.id, target);
          else if (ch) p.onDropOnCrumb?.(n.id, (ch.getAttribute("data-testid") ?? "").slice("crumb-".length));
        }}
        onNodeContextMenu={(e, n) => {
          e.preventDefault();
          const d = n.data as NodeData;
          p.onContext?.(d.node.kind === "instance" ? { kind: "node", node: d.node } : { kind: "pane" }, e.clientX, e.clientY);
        }}
        onEdgeContextMenu={(e, ed) => { e.preventDefault(); const d = ed.data as { edge: SchEdge } | undefined; if (d) { p.onSelectEdge(d.edge); p.onContext?.({ kind: "edge", edge: d.edge }, e.clientX, e.clientY); } }}
        onPaneContextMenu={(e) => { e.preventDefault(); p.onContext?.({ kind: "pane" }, (e as MouseEvent).clientX, (e as MouseEvent).clientY); }}
        onConnect={(c) => { if (c.sourceHandle && c.targetHandle) p.onDraw({ scope: p.scope, from: c.sourceHandle, to: c.targetHandle }); }}
        onNodeClick={(ev, n) => {
          const d = n.data as NodeData;
          if (d.node.kind === "instance") p.onNodeSelect?.(n.id, ev.ctrlKey || ev.metaKey || ev.shiftKey);
          if (d.node.kind === "instance") p.onSelectInstance(d.node.members[0] ?? d.node.id);
          else if (d.node.kind === "boundary") p.onSelectInstance(d.scope);
        }}
        onEdgeClick={(_, e) => { const d = e.data as { edge: SchEdge } | undefined; if (d) p.onSelectEdge(d.edge); }}
      >
        <Background gap={20} color="rgba(128,142,165,.35)" />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable nodeColor={(n) => (n.type === "instance" || n.type === "pininstance" ? "#3b7dd8" : n.type === "portterm" || n.type === "boundary" ? "#b0894a" : "#6b7280")} nodeStrokeWidth={0} maskColor="rgba(0,0,0,.35)" style={{ width: 150, height: 96 }} />
      </ReactFlow>
      {q && laid && (
        <div className="sch-findbar" data-testid="sch-findbar">
          {matches.length ? <>
            <b data-testid="find-count">{at >= 0 ? `${at + 1} / ${matches.length}` : matches.length}</b> matching instance{matches.length === 1 ? "" : "s"}
            <button data-testid="find-prev" title="Previous match" onClick={() => setFindAt((i) => (i <= 0 ? matches.length - 1 : i - 1))}>◀</button>
            <button data-testid="find-next" title="Next match" onClick={() => setFindAt((i) => (i + 1) % matches.length)}>▶</button>
            <button data-testid="find-all" title="Zoom to all matches" onClick={() => setFindAt(-1)}>All</button>
          </> : <span data-testid="find-none">no instance matches {q}</span>}
        </div>)}
      {graph?.truncated && <div className="banner" data-testid="truncated-banner">{graph.notes.join(" ")}</div>}
      {p.detail && graph && graph.nodes.length > 150 && !p.pinFilter.q && !busy && (
        <div className="banner" data-testid="pins-heavy">{graph.nodes.length} instances in the pins view: use the Grouped view, a pin filter (glob / re:), or drill into one instance for a lighter canvas.</div>)}
      {busy && <div className="sch-busy" data-testid="schematic-busy"><span className="spin" /> laying out {p.scope.split(".").pop()}…</div>}
    </SchematicCtx.Provider>
  );
}

export function Schematic(p: Props) {
  return (
    <div className="schematic" data-testid="schematic" data-scope={p.scope}>
      <ReactFlowProvider><Canvas {...p} /></ReactFlowProvider>
    </div>
  );
}
