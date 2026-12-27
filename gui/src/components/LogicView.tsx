import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useReactFlow, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../api";
import { layoutLogic, inHandle, OUT_HANDLE, pinTop, widthText, mergeLogic, logicNodeSize, type LogicLaid, type LogicNodeData } from "../logicLayout";
import type { LGraph, LNode, LRegion } from "../logicTypes";
import { edgeTypes } from "./ElkEdge";
import { traceLogic, type LogicTrace, type TraceDir } from "../logicTrace";
import { collapseGroups, groupLogic } from "../logicGroups";

const SYMBOL_OPS = new Set(["SIGNAL", "CONST"]);

function LogicOpNode({ id, data, selected }: NodeProps<Node<LogicNodeData>>) {
  const n = data.node;
  const cls = ["lop", `op-${n.op.toLowerCase()}`, selected ? "sel" : "", data.dim ? "dim" : "", data.hot ? "hot" : "",
               n.reason ? "opaque" : "", "nopan", n.op === "SIGNAL" && n.is_input ? "in" : "", n.op === "SIGNAL" && n.is_output ? "out" : ""].join(" ");
  const w = widthText(n.width);
  const title = [n.expr_text ?? n.label, n.reason ? `not modelled: ${n.reason}` : "", n.width ? `${n.width} bit${n.width === 1 ? "" : "s"}${n.signed ? ", signed" : ""}` : ""]
    .filter(Boolean).join("\n");
  return (
    <div className={cls} data-testid={`lnode-${id}`} data-op={n.op} title={title}
         style={n.op === "GROUP" ? { minHeight: logicNodeSize(n).height } : undefined}>
      {n.pins.map((p, i) => (
        <Handle key={p.name} id={inHandle(p.name)} type="target" position={Position.Left} className="pin-h" style={{ top: pinTop(n, i) }} />
      ))}
      <div className="lop-title">{n.label}{w && <span className="lop-w">{w}</span>}</div>
      {!SYMBOL_OPS.has(n.op) && n.op !== "EXPAND" && n.op !== "GROUP" && n.pins.map((p) => <div key={p.name} className="lop-pin">{p.name.replace(/#\d+$/, "")}</div>)}
      {n.op === "DFF" && <div className="lop-sub">{n.params.edge === "negedge" ? "↓" : "↑"} {n.params.rst_kind ? `rst ${n.params.rst_active}→${n.params.rst_value}` : ""}</div>}
      <Handle id={OUT_HANDLE} type="source" position={Position.Right} className="pin-h" />
    </div>
  );
}
const nodeTypes = { lop: memo(LogicOpNode) };

interface Props {
  instance: string;
  level: "functional" | "detailed";
  onOpenRtl: (file: string, line: number) => void;
  highlight?: Set<string> | null;       // trace: node ids on the traced path (null = no trace)
  onGraph?: (g: LGraph | null) => void;
  onSelectNode?: (node: LNode | null, region?: LRegion) => void;
}

function Canvas({ instance, level, onOpenRtl, highlight, onGraph, onSelectNode }: Props) {
  const [graph, setGraph] = useState<LGraph | null>(null);
  const [regions, setRegions] = useState<Record<string, LRegion>>({});
  const [laid, setLaid] = useState<LogicLaid | null>(null);
  const [rev, setRev] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [fetchBusy, setFetchBusy] = useState(false);
  const [layoutBusy, setLayoutBusy] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [info, setInfo] = useState<{ cached: boolean; ms: number } | null>(null);
  const [trace, setTrace] = useState<LogicTrace | null>(null);          // Trace is independent of the level and of the expansion
  const [onlyTraced, setOnlyTraced] = useState(false);
  const [menu, setMenu] = useState<{ x: number; y: number; id: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());          // functional groups shown as their operators
  const [findOpen, setFindOpen] = useState(false);
  const [findQ, setFindQ] = useState("");
  const [findAt, setFindAt] = useState(-1);
  const viewRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const findRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);
  const layoutSeq = useRef(0);
  const rf = useReactFlow();

  const load = useCallback(async (only?: string[]) => {
    const n = ++seq.current;                       // a slower answer of an older request is dropped
    setFetchBusy(true);
    try {
      const r = await api.logic(instance, { only });
      if (n !== seq.current) return;
      setGraph((g) => (only ? mergeLogic(g, r.graph) : r.graph));
      setRegions((x) => (only ? { ...x, ...r.regions } : r.regions));
      setInfo({ cached: r.cached, ms: r.ms }); setErr(null);
    } catch (e) {
      if (n === seq.current) setErr((e as Error).message);
    } finally {
      if (n === seq.current) setFetchBusy(false);
    }
  }, [instance]);

  useEffect(() => { setGraph(null); setLaid(null); setSel(null); setFindQ(""); void load(); return () => { seq.current++; layoutSeq.current++; }; }, [load]);
  useEffect(() => { onGraph?.(graph); }, [graph, onGraph]);

  const groups = useMemo(() => (graph ? groupLogic(graph) : []), [graph]);
  const groupOf = useMemo(() => { const m = new Map<string, string>(); for (const x of groups) for (const id of x.members) m.set(id, x.id); return m; }, [groups]);
  const shown = useMemo(() => (graph ? (level === "detailed" ? graph : collapseGroups(graph, groups, open)) : null), [graph, groups, open, level]);
  const toggleGroup = (id: string) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  useEffect(() => {
    if (!shown) return;
    const ln = ++layoutSeq.current;
    setLayoutBusy(true);
    layoutLogic(shown).then((l) => {
      if (ln !== layoutSeq.current) return;
      setLaid(l); setRev((r) => r + 1);
    }).catch((e) => {
      if (ln === layoutSeq.current) setErr((e as Error).message);
    }).finally(() => {
      if (ln === layoutSeq.current) setLayoutBusy(false);
    });
    return () => { layoutSeq.current++; };
  }, [shown]);
  useEffect(() => { if (laid) { const t = setTimeout(() => rf.fitView({ padding: 0.12 }), 100); return () => clearTimeout(t); } }, [laid, rf]);

  const cancelWork = () => {
    seq.current++;
    layoutSeq.current++;
    setFetchBusy(false);
    setLayoutBusy(false);
    setNotice("Logic layout cancelled.");
  };

  // Ctrl+F / Cmd+F opens the Find bar when LogicView is visible
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "f") return;
      const el = viewRef.current;
      if (!el || el.clientWidth === 0 || el.clientHeight === 0) return;
      const target = e.target as HTMLElement | null;
      if (target && target.closest(".monaco-editor, .xmodal, .palette")) return;
      e.preventDefault();
      setFindOpen(true);
      setTimeout(() => { findRef.current?.focus(); findRef.current?.select(); }, 0);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Capture-phase outside-click & Escape dismiss for right-click menu
  useEffect(() => {
    if (!menu) return;
    const down = (e: MouseEvent) => { if (menuRef.current && !menuRef.current.contains(e.target as globalThis.Node | null)) setMenu(null); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(null); };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("mousedown", down, true);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("mousedown", down, true);
      window.removeEventListener("keydown", key, true);
    };
  }, [menu]);

  const findMatches = useMemo(() => {
    const q = findQ.trim().toLowerCase();
    if (!q || !shown) return [];
    return shown.nodes
      .filter((n) => n.op !== "EXPAND" && [n.label, n.op, n.expr_text ?? "", n.id].some((s) => s.toLowerCase().includes(q)))
      .map((n) => n.id);
  }, [shown, findQ]);
  const findSet = useMemo(() => new Set(findMatches), [findMatches]);
  useEffect(() => setFindAt(-1), [findMatches]);
  const curFind = findAt >= 0 && findAt < findMatches.length ? findAt : -1;
  useEffect(() => {
    if (!laid || !findMatches.length) return;
    const ids = curFind >= 0 ? [findMatches[curFind]] : findMatches;
    if (curFind >= 0) setSel(findMatches[curFind]);
    const t = setTimeout(() => rf.fitView({ nodes: ids.map((id) => ({ id })), padding: curFind >= 0 ? 0.6 : 0.16, maxZoom: 1.2, duration: 250 }), 120);
    return () => clearTimeout(t);
  }, [laid, findMatches, curFind, rf]);

  // a trace only changes how nodes are DRAWN: positions, expansion and the graph itself stay as they are
  const tr = useMemo(() => (trace && graph ? traceLogic(graph, trace.root, trace.dir) : null), [trace, graph]);
  // Trace runs on the FULL graph; a collapsed group is on the path when any of its operators is
  const groupMembers = useMemo(() => new Map(groups.map((x) => ["G:" + x.id, x.members])), [groups]);
  const onPath = (id: string): boolean => !!tr && (tr.nodes.has(id) || !!groupMembers.get(id)?.some((m) => tr.nodes.has(m)));
  const nodes = useMemo(() => (laid?.nodes ?? []).map((n) => {
    const on = tr ? onPath(n.id) : findSet.size ? findSet.has(n.id) : highlight ? highlight.has(n.id) : null;
    return { ...n, selected: n.id === sel, hidden: !!tr && onlyTraced && !on,
             data: { ...n.data, dim: on === false, hot: on === true } };
  }), [laid, sel, highlight, tr, onlyTraced, groupMembers, findSet]);  // eslint-disable-line react-hooks/exhaustive-deps
  const edges = useMemo(() => (laid?.edges ?? []).map((e) => {
    if (!tr) return e;
    const on = tr.wires.has(e.id) || ((groupMembers.has(e.source) || groupMembers.has(e.target)) && onPath(e.source) && onPath(e.target));
    return { ...e, hidden: onlyTraced && !on, style: { ...e.style, opacity: on ? 1 : 0.15, ...(on ? { stroke: "#2ee6d6" } : {}) } };
  }), [laid, tr, onlyTraced, groupMembers]);  // eslint-disable-line react-hooks/exhaustive-deps
  const startTrace = (id: string, dir: TraceDir) => { setTrace({ root: id.startsWith("G:") ? id.slice(2) : id, dir }); setMenu(null); };
  const traceName = trace ? (graph?.nodes.find((n) => n.id === trace.root)?.label ?? trace.root) : "";

  const selNode: LNode | null = useMemo(() => shown?.nodes.find((n) => n.id === sel) ?? null, [shown, sel]);
  const where = selNode?.region_id ? regions[selNode.region_id] : undefined;
  useEffect(() => { onSelectNode?.(selNode, where); }, [selNode, where, onSelectNode]);
  const pending = graph?.boundaries[0]?.pending;
  const isVhdl = useMemo(() => !!graph && graph.nodes.some((n) => n.language?.toLowerCase() === "vhdl"), [graph]);
  const busy = fetchBusy || layoutBusy;

  const menuNode = useMemo(() => (menu ? shown?.nodes.find((n) => n.id === menu.id) ?? null : null), [menu, shown]);
  const menuWhere = menuNode?.region_id ? regions[menuNode.region_id] : undefined;

  const expandMore = () => {
    const shownCount = graph?.nodes.length ?? 0, more = graph?.boundaries[0]?.pending;
    if (!more) return;
    if (shownCount >= 1000) { setNotice("1000 nodes are shown: the limit of one view. Select a smaller scope, or use Trace and Show Only Traced Logic to reduce what is drawn."); return; }
    setNotice(shownCount >= 500 ? "More than 500 nodes: laying out the larger view can take several seconds." : null);
    void load(more);
  };
  if (err) return <div className="empty err" data-testid="logic-error">{err}</div>;
  return (
    <div ref={viewRef} className="logic-view" data-testid="logic-view" data-instance={instance} data-partial={graph?.partial ? "1" : "0"}>
      <ReactFlow key={rev} fitView nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
                 minZoom={0.05} maxZoom={2} proOptions={{ hideAttribution: true }} nodesConnectable={false} elementsSelectable
                 onlyRenderVisibleElements={nodes.length > 400}
                 onNodeClick={(_, n) => { const d = n.data as LogicNodeData; if (d.node.op === "EXPAND" && pending) expandMore(); else setSel(n.id); }}
                 onNodeDoubleClick={(_, n) => { const d = (n.data as LogicNodeData).node; if (d.op === "GROUP") { toggleGroup(d.id.slice(2)); return; } const r = d.region_id ? regions[d.region_id] : undefined; if (r) onOpenRtl(r.file, r.start_line); }}
                 onNodeContextMenu={(e, n) => { e.preventDefault(); setMenu({ x: (e as unknown as MouseEvent).clientX, y: (e as unknown as MouseEvent).clientY, id: n.id }); }}
                 onPaneClick={() => { setSel(null); setMenu(null); }}>
        <Background gap={20} color="rgba(128,142,165,.35)" />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable nodeStrokeWidth={0} maskColor="rgba(0,0,0,.35)" style={{ width: 150, height: 96 }} />
      </ReactFlow>
      <div className="logic-top-stack" style={{ position: "absolute", top: 8, left: 8, right: selNode ? 300 : 12, zIndex: 5, display: "flex", flexDirection: "column", gap: 6, alignItems: "center", pointerEvents: "none" }}>
        {findOpen && (
          <div className="sch-findbar" data-testid="logic-findbar" style={{ position: "static", pointerEvents: "auto" }}>
            <input ref={findRef} data-testid="logic-find-input" style={{ width: 200 }} placeholder="Find signal / operator (Ctrl+F)" value={findQ}
                   onChange={(e) => setFindQ(e.target.value)}
                   onKeyDown={(e) => {
                     if (e.key === "Escape") { setFindQ(""); setFindOpen(false); }
                     else if (e.key === "Enter" && findMatches.length) {
                       e.preventDefault();
                       setFindAt((i) => (e.shiftKey ? (i <= 0 ? findMatches.length - 1 : i - 1) : (i + 1) % findMatches.length));
                     }
                   }} />
            {findQ.trim() && (findMatches.length ? <>
              <b data-testid="logic-find-count">{curFind >= 0 ? `${curFind + 1} / ${findMatches.length}` : findMatches.length}</b>
              <button data-testid="logic-find-prev" title="Previous match" onClick={() => setFindAt((i) => (i <= 0 ? findMatches.length - 1 : i - 1))}>◀</button>
              <button data-testid="logic-find-next" title="Next match" onClick={() => setFindAt((i) => (i + 1) % findMatches.length)}>▶</button>
              <button data-testid="logic-find-all" title="Zoom to all matches" onClick={() => setFindAt(-1)}>All</button>
            </> : <span className="muted" data-testid="logic-find-none">no match</span>)}
            <button data-testid="logic-find-close" title="Close (Esc)" onClick={() => { setFindQ(""); setFindOpen(false); }}>✕</button>
          </div>
        )}
        {trace && tr && (
          <div className="logic-tracebar" data-testid="logic-tracebar" style={{ position: "static", pointerEvents: "auto", maxWidth: "100%" }}>
            Trace {trace.dir === "in" ? "fan-in" : trace.dir === "out" ? "fan-out" : "both directions"} of <b>{traceName}</b>: {tr.nodes.size} node(s)
            {tr.partial && <span className="err" data-testid="trace-partial"> · the graph is partial: the path may continue behind “+ Expand more”</span>}
            <button data-testid="trace-only" onClick={() => setOnlyTraced((v) => !v)}>{onlyTraced ? "Show All Logic" : "Show Only Traced Logic"}</button>
            <button data-testid="trace-clear" onClick={() => { setTrace(null); setOnlyTraced(false); }}>Clear Trace</button>
          </div>
        )}
        {graph?.partial && <div className="banner" data-testid="logic-partial" style={{ position: "static", transform: "none", pointerEvents: "auto" }}>Partial: {pending?.length ?? 0} more driver(s) are not shown. Click “+ Expand more”.</div>}
        {notice && <div className="banner" data-testid="logic-notice" style={{ position: "static", transform: "none", pointerEvents: "auto" }}>{notice}</div>}
        {isVhdl && <div className="banner muted" data-testid="logic-vhdl-note" style={{ position: "static", transform: "none", pointerEvents: "auto" }}>VHDL scope: procedural process decomposition is not yet implemented (processes are shown as opaque nodes).</div>}
        {graph && graph.notes.length > 0 && <div className="banner muted" data-testid="logic-notes" style={{ position: "static", transform: "none", pointerEvents: "auto" }}>{graph.notes.join(" · ")}</div>}
      </div>
      {level === "functional" && groups.length > 0 && (
        <div className="logic-groupbar" data-testid="logic-groupbar" style={{ left: 56, bottom: 32 }}>
          {groups.length} functional group(s)
          <button data-testid="groups-expand-all" onClick={() => setOpen(new Set(groups.map((x) => x.id)))}>Expand all groups</button>
          <button data-testid="groups-collapse-all" onClick={() => setOpen(new Set())}>Collapse all</button>
        </div>)}
      {menu && (
        <div ref={menuRef} className="logic-menu" data-testid="logic-menu"
             style={{ position: "fixed", left: Math.min(menu.x, window.innerWidth - 220), top: Math.min(menu.y, window.innerHeight - 260) }}>
          <button data-testid="trace-in" onClick={() => startTrace(menu.id, "in")}>Trace Fan-in</button>
          <button data-testid="trace-out" onClick={() => startTrace(menu.id, "out")}>Trace Fan-out</button>
          <button data-testid="trace-both" onClick={() => startTrace(menu.id, "both")}>Trace Both Directions</button>
          {level === "functional" && (menu.id.startsWith("G:")
            ? <button data-testid="group-expand" onClick={() => { toggleGroup(menu.id.slice(2)); setMenu(null); }}>Expand group</button>
            : groupOf.has(menu.id) && <button data-testid="group-collapse" onClick={() => { toggleGroup(groupOf.get(menu.id)!); setMenu(null); }}>Collapse group</button>)}
          <button data-testid="logic-menu-rtl" disabled={!menuWhere} title={menuWhere ? `${menuWhere.file}:${menuWhere.start_line}` : "no RTL location for this node"}
                  onClick={() => { if (menuWhere) onOpenRtl(menuWhere.file, menuWhere.start_line); setMenu(null); }}>Open RTL</button>
          <button data-testid="logic-menu-copy" onClick={() => { if (menuNode) void navigator.clipboard?.writeText(menuNode.expr_text || menuNode.label); setMenu(null); }}>Copy expression / label</button>
          {trace && <button data-testid="trace-clear-menu" onClick={() => { setTrace(null); setMenu(null); }}>Clear Trace</button>}
        </div>
      )}
      {busy && (
        <div className="sch-busy" data-testid="logic-busy" style={{ top: "auto", bottom: 12 }}>
          <span className="spin" /> {layoutBusy ? "laying out logic…" : "extracting logic…"}
          <button className="small" data-testid="logic-cancel" onClick={cancelWork}>Cancel</button>
        </div>
      )}
      {info && (
        <div className="logic-stat muted" data-testid="logic-stat" style={{ left: 56, display: "flex", alignItems: "center", gap: 8 }}>
          <span>{graph?.nodes.filter((n) => !SYMBOL_OPS.has(n.op) && n.op !== "EXPAND").length ?? 0} operators · {info.cached ? "cached" : `${info.ms} ms`}</span>
          <button className="small" data-testid="logic-find-btn" title="Find signal or operator (Ctrl+F)"
                  onClick={() => { setFindOpen(true); setTimeout(() => { findRef.current?.focus(); findRef.current?.select(); }, 0); }}>Find</button>
        </div>
      )}
      {selNode && (
        <div className="logic-inspect" data-testid="logic-inspect">
          <b>{selNode.op}</b> {selNode.label}
          <div>{selNode.width ? `${selNode.width} bit${selNode.width === 1 ? "" : "s"}${selNode.signed ? ", signed" : ""}` : "width unknown"}</div>
          {selNode.expr_text && <pre>{selNode.expr_text}</pre>}
          {selNode.reason && <div className="err">not modelled: {selNode.reason}</div>}
          <div className="muted">{selNode.instance_path} · {selNode.language}</div>
          {Object.keys(selNode.param_context).length > 0 && <div className="muted">{Object.entries(selNode.param_context).map(([k, v]) => `${k}=${v}`).join(", ")}</div>}
          {where ? <button data-testid="logic-goto" onClick={() => onOpenRtl(where.file, where.start_line)}>{where.file}:{where.start_line}:{where.start_col}</button>
                 : <div className="muted">no RTL location for this node</div>}
        </div>
      )}
    </div>
  );
}

export function LogicView(p: Props) {
  return <ReactFlowProvider><Canvas {...p} /></ReactFlowProvider>;
}