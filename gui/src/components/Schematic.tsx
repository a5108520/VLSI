import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background, ConnectionMode, Controls, MiniMap, ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../api";
import {
  cancelElkLayout, LayoutCancelledError, layoutDetail, layoutGraph, nodePasses, visiblePins,
  type Laid, type NodeData, type PinFilter,
} from "../layout";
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
const EMPTY_GRAPH: SchGraph = { scope: "", nodes: [], edges: [], truncated: false, max_nodes: 0, notes: [] };
const minimapNodeColor = (n: Node) =>
  n.type === "instance" || n.type === "pininstance" ? "#3b7dd8" : n.type === "portterm" || n.type === "boundary" ? "#b0894a" : "#6b7280";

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
  const [fetched, setFetched] = useState<{ key: string; scope: string; detail: boolean; graph: SchGraph; inner: Record<string, SchGraph> } | null>(null);
  const [laid, setLaid] = useState<Laid | null>(null);
  const [graph, setGraph] = useState<SchGraph | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [rev, setRev] = useState(0); // remount ReactFlow only on scope/expanded/detail changes (not pinFilter typing)
  const [busy, setBusy] = useState(false);   // a layout is being computed (in the worker): say so, never look frozen
  const [findOpen, setFindOpen] = useState(false);
  const [localQ, setLocalQ] = useState("");
  const [forceElk, setForceElk] = useState(false);
  const findInputRef = useRef<HTMLInputElement>(null);
  const rf = useReactFlow();
  const lasso = useRef<Record<string, boolean>>({});
  const expandedKey = p.expanded.join("|");
  const fetchKey = `${p.scope}#${expandedKey}#${p.detail}`;

  useEffect(() => { setLocalQ(""); setDragPos({}); setForceElk(false); }, [p.scope, expandedKey, p.detail]);

  // 1) Network fetch decoupled from pinFilter: typing in the pin filter never re-fetches /api/graph.
  useEffect(() => {
    let cancel = false;
    const t = setTimeout(() => { if (!cancel) setBusy(true); }, 150);
    (async () => {
      try {
        const inner: Record<string, SchGraph> = {};
        const g = await loadScope(p.scope, p.expanded, inner, p.detail);
        if (cancel) return;
        setGraph(g);
        setFetched({ key: fetchKey, scope: p.scope, detail: p.detail, graph: g, inner });
        setErr(null);
        p.onGraph(g);
      } catch (e) {
        if (!cancel) { setErr((e as Error).message); setBusy(false); }
      } finally {
        clearTimeout(t);
      }
    })();
    return () => { cancel = true; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchKey]);

  const cbRef = useRef(p);
  cbRef.current = p;

  // 2) Layout computation: in Grouped mode independent of pinFilter; in Pins mode re-runs client-side only.
  // Selection / hover / trace-highlight updates never trigger this effect; layout.ts caches ELK geometry in an LRU cache.
  const layoutFilterQ = p.detail ? p.pinFilter.q : "";
  const layoutFilterUnconn = p.detail ? p.pinFilter.unconnectedOnly : false;
  const lastRevKey = useRef("");
  useEffect(() => {
    if (!fetched || fetched.key !== fetchKey) return;
    let cancel = false;
    const ac = new AbortController();
    const t = setTimeout(() => { if (!cancel) setBusy(true); }, 150);
    (async () => {
      try {
        const filter: PinFilter = { q: layoutFilterQ, unconnectedOnly: layoutFilterUnconn };
        const lOpts = { forceElk, signal: ac.signal };
        const l = await (fetched.detail ? layoutDetail(fetched.graph, filter, lOpts) : layoutGraph(fetched.graph, fetched.inner, null, lOpts));
        if (cancel) return;
        setLaid(l);
        if (lastRevKey.current !== fetched.key) {
          lastRevKey.current = fetched.key;
          setRev((r) => r + 1);
        }
        setErr(null);
        try { cbRef.current.onLaid?.(toDossier(l, fetched.scope)); } catch { /* best effort */ }
      } catch (e) {
        if (!cancel && !(e instanceof LayoutCancelledError)) setErr((e as Error).message);
      } finally {
        clearTimeout(t);
        if (!cancel) setBusy(false);
      }
    })();
    return () => { cancel = true; ac.abort(); cancelElkLayout(); clearTimeout(t); };
  }, [fetched, fetchKey, layoutFilterQ, layoutFilterUnconn, forceElk]);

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
  }, [rf]);

  // Ctrl+F / Cmd+F opens the canvas Find bar in both Grouped and Pins modes
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "f") return;
      const host = box.current?.closest(".schematic") as HTMLElement | null;
      if (!host || host.clientWidth === 0 || host.clientHeight === 0) return;
      const target = e.target as HTMLElement | null;
      if (target && target.closest(".monaco-editor, .xmodal, .palette")) return;
      e.preventDefault();
      setFindOpen(true);
      setTimeout(() => { findInputRef.current?.focus(); findInputRef.current?.select(); }, 0);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const hl = useMemo(() => highlightFromTrace(graph ?? EMPTY_GRAPH, p.trace), [graph, p.trace]);

  // the pin filter / Ctrl+F box as a FIND: instances that match (name / path / module, or one of their pins) are lit, the rest
  // dimmed, and the view zooms to them; the find bar steps through them one by one (works in Grouped and Pins modes)
  const q = (p.pinFilter.q || localQ).trim();
  const effFilter = useMemo<PinFilter>(() => ({ q, unconnectedOnly: p.pinFilter.unconnectedOnly }), [q, p.pinFilter.unconnectedOnly]);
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
      if (named || (node.pins?.length ? visiblePins(node, effFilter).length > 0 : false)) out.push(n.id);
    }
    return out;
  }, [laid, q, effFilter]);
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
  const selNodesKey = selNodes.join("\0");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const selNodeSet = useMemo(() => new Set(selNodes), [selNodesKey]);
  const [dragPos, setDragPos] = useState<Record<string, { x: number; y: number }>>({});
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const [crumbHover, setCrumbHover] = useState<Element | null>(null);
  const isInst = (n: Node) => (n.data as NodeData).node.kind === "instance" && !n.parentId;
  const canDrag = !!p.onDropOnNode;
  // node objects keep their identity unless THEIR state changes: dragging one node of a big scope must not make
  // React Flow re-measure every node on every mouse move
  const nodeCache = useRef(new Map<string, { src: Node<NodeData>; key: string; out: Node<NodeData> }>());
  const nodes: Node<NodeData>[] = useMemo(() => {
    const next = new Map<string, { src: Node<NodeData>; key: string; out: Node<NodeData> }>();
    const out: Node<NodeData>[] = [];
    for (const n of laid?.nodes ?? []) {
      const sel = p.selectedPath === n.id || selNodeSet.has(n.id);
      const pos = dragPos[n.id];
      const drag = isInst(n) && canDrag;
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
  }, [laid, p.selectedPath, selNodeSet, canDrag, dragPos, dropTarget, matchSet]);
  const crumbAt = (x: number, y: number) => document.elementFromPoint(x, y)?.closest('[data-testid^="crumb-"]') ?? null;

  const edgeCache = useRef(new Map<string, { src: Edge; key: string; out: Edge }>());
  const edges: Edge[] = useMemo(() => {
    const next = new Map<string, { src: Edge; key: string; out: Edge }>();
    const out: Edge[] = [];
    for (const e of laid?.edges ?? []) {
      const d = e.data as { base?: string; edge?: SchEdge } | undefined;
      const base = d?.base ?? e.id;
      // pins view: one wire per signal - lit only if THAT signal is on the trace; grouped view: the bundle carrying it
      const lit = d?.base ? !!d.edge?.signals.some((s) => hl.signals.has(signalKey(s))) : hl.edges.has(base);
      const on = lit || p.selectedEdgeId === e.id;
      const key = `${lit ? 1 : 0}|${on ? 1 : 0}`;
      const prev = edgeCache.current.get(e.id);
      const o = prev && prev.src === e && prev.key === key ? prev.out
        : on ? { ...e, animated: lit, style: { ...e.style, stroke: "#1769e0", strokeWidth: 3.2 }, className: "edge-on", zIndex: 10 } : e;
      next.set(e.id, { src: e, key, out: o });
      out.push(o);
    }
    edgeCache.current = next;
    return out;
  }, [laid, hl, p.selectedEdgeId]);

  const selPinsKey = (p.selPins ?? NO_NODES).join("\0");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const selPins = useMemo(() => new Set(p.selPins ?? NO_NODES), [selPinsKey]);
  const isBig = (laid?.nodes.length ?? 0) > 80;
  const hasIssues = !!p.onIssues;
  const hasShowRtl = !!p.onShowRtl;
  const hasLogic = !!p.onLogic;
  const ctx = useMemo(() => ({
    selectedNode: p.selectedPath, highlighted: hlNodes, hlPins: hl.pins,
    onToggle: (id: string) => cbRef.current.onToggle(id),
    onDrill: (id: string) => cbRef.current.onDrill(id),
    onSelectEdge: (edge: SchEdge) => cbRef.current.onSelectEdge(edge),
    onSelectPin: (path: string) => cbRef.current.onSelectPin(path),
    selectedPin: p.selectedPin, selPins,
    onPinClick: (path: string, add: boolean) => (cbRef.current.onPinClick ? cbRef.current.onPinClick(path, add) : cbRef.current.onSelectPin(path)),
    onPinContext: (path: string, x: number, y: number) => cbRef.current.onContext?.({ kind: "pin", path }, x, y),
    onEdgeContext: (edge: SchEdge, x: number, y: number) => cbRef.current.onContext?.({ kind: "edge", edge }, x, y),
    onIssues: hasIssues ? (path: string) => cbRef.current.onIssues?.(path) : undefined,
    onShowRtl: hasShowRtl ? (path: string) => cbRef.current.onShowRtl?.(path) : undefined,
    onLogic: hasLogic ? () => cbRef.current.onLogic?.() : undefined,
    big: isBig,
  }), [isBig, p.selectedPath, hl.pins, hlNodes, p.selectedPin, selPins, hasIssues, hasShowRtl, hasLogic]);

  if (err) return <div className="empty err" data-testid="schematic-error">{err}</div>;
  return (
    <SchematicCtx.Provider value={ctx}>
      <div ref={box} style={{ display: "none" }} />
      <ReactFlow
        key={rev} fitView fitViewOptions={{ padding: 0.04, maxZoom: 1 }}
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} minZoom={0.05} maxZoom={2}
        proOptions={{ hideAttribution: true }} nodesConnectable={p.detail} connectionMode={ConnectionMode.Loose}
        elementsSelectable deleteKeyCode={null} multiSelectionKeyCode={null}
        onlyRenderVisibleElements={nodes.length + edges.length > 600}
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
          // Gate hierarchy move-into / move-out behind Alt+drag so normal node drag never triggers an accidental refactor
          if (!(e as MouseEvent).altKey) {
            if (dropTarget) setDropTarget(null);
            if (crumbHover) { crumbHover.classList.remove("drop-target"); setCrumbHover(null); }
            return;
          }
          const hit = rf.getIntersectingNodes(n).find((x) => x.id !== n.id && isInst(x) && (x.data as NodeData).node.group_size === 1);
          setDropTarget(hit?.id ?? null);
          const ch = crumbAt((e as MouseEvent).clientX, (e as MouseEvent).clientY);
          if (ch !== crumbHover) { crumbHover?.classList.remove("drop-target"); ch?.classList.add("drop-target"); setCrumbHover(ch); }
        }}
        onNodeDragStop={(e, n) => {
          const alt = !!(e as MouseEvent).altKey;
          const target = alt ? dropTarget : null;
          const ch = alt ? crumbAt((e as MouseEvent).clientX, (e as MouseEvent).clientY) : null;
          crumbHover?.classList.remove("drop-target");
          setDropTarget(null); setCrumbHover(null);
          if (target) { setDragPos({}); p.onDropOnNode?.(n.id, target); }
          else if (ch) { setDragPos({}); p.onDropOnCrumb?.(n.id, (ch.getAttribute("data-testid") ?? "").slice("crumb-".length)); }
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
        <MiniMap pannable zoomable nodeColor={minimapNodeColor} nodeStrokeWidth={0} maskColor="rgba(0,0,0,.35)" style={{ width: 150, height: 96 }} />
      </ReactFlow>
      {(findOpen || q) && laid && (
        <div className="sch-findbar" data-testid="sch-findbar">
          {(findOpen || !p.pinFilter.q) && (
            <input ref={findInputRef} data-testid="sch-find-input" style={{ width: 190 }}
                   placeholder="Find instance / module (Ctrl+F)"
                   value={localQ} onChange={(e) => setLocalQ(e.target.value)}
                   onKeyDown={(e) => {
                     if (e.key === "Escape") { setLocalQ(""); setFindOpen(false); }
                     else if (e.key === "Enter" && matches.length) {
                       e.preventDefault();
                       setFindAt((i) => (e.shiftKey ? (i <= 0 ? matches.length - 1 : i - 1) : (i + 1) % matches.length));
                     }
                   }} />
          )}
          {q && (matches.length ? <>
            <b data-testid="find-count">{at >= 0 ? `${at + 1} / ${matches.length}` : matches.length}</b> matching instance{matches.length === 1 ? "" : "s"}
            <button data-testid="find-prev" title="Previous match (Shift+Enter)" onClick={() => setFindAt((i) => (i <= 0 ? matches.length - 1 : i - 1))}>◀</button>
            <button data-testid="find-next" title="Next match (Enter)" onClick={() => setFindAt((i) => (i + 1) % matches.length)}>▶</button>
            <button data-testid="find-all" title="Zoom to all matches" onClick={() => setFindAt(-1)}>All</button>
          </> : <span data-testid="find-none">no instance matches {q}</span>)}
          {findOpen && <button data-testid="find-close" title="Close find (Esc)" onClick={() => { setLocalQ(""); setFindOpen(false); }}>✕</button>}
        </div>)}
      {graph?.truncated && <div className="banner" data-testid="truncated-banner">{graph.notes.join(" ")}</div>}
      {p.detail && graph && graph.nodes.length > 150 && !p.pinFilter.q && !busy && (
        <div className="banner" data-testid="pins-heavy">{graph.nodes.length} instances in the pins view: use the Grouped view, a pin filter (glob / re:), or drill into one instance for a lighter canvas.</div>)}
      {laid?.layoutMode === "fast" && !busy && (
        <div className="sch-fast-chip" data-testid="sch-fast-layout">
          <span>Fast layout · {Math.max(1, Math.round(laid.layoutMs ?? 0))}ms</span>
          <button
            data-testid="sch-force-elk"
            title="Run full crossing-minimized ELK layout on this scope (slower on huge scopes)"
            onClick={() => setForceElk(true)}
          >
            Full ELK layout
          </button>
        </div>
      )}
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
