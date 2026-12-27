import { createContext, memo, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, type Node, type NodeProps } from "@xyflow/react";
import { api } from "../api";
import { anyMatcher } from "../pattern";
import { layoutTrace, type LaidTrace, type TraceNodeData } from "../traceLayout";
import type { PortInfo, TraceResult } from "../types";

type P = NodeProps<Node<TraceNodeData>>;

/** Tracing on from a pin of the trace schematic (Verdi-like): ``expand`` adds to the trace on screen (``full``: that
 * path to its end), ``fresh`` starts a new trace there. */
export interface TraceActions {
  expand: (path: string, direction: "loads" | "drivers", full: boolean) => void;
  fresh: (path: string, direction: "loads" | "drivers") => void;
}
const Ctx = createContext<{ actions?: TraceActions; cut: Map<string, Set<string>>; busy: string | null }>({ cut: new Map(), busy: null });

/** An instance box of the trace schematic (nested like the hierarchy). Double-click: show it in the main schematic. */
const TGroup = memo(function TGroup({ data }: P) {
  const name = data.path.split(".").pop() || data.label;
  return (
    <div className={`tr-group d${(data.depth ?? 0) % 3}`} data-testid={`tr-group-${data.path}`} title={`${data.path}\ndouble-click: show in the schematic`}>
      <div className="tr-ghead"><span className="name">{name}</span><span className="muted"> {data.path}</span></div>
    </div>
  );
});

/** Right-click on an instance box: its ports (all of them, not only the traced ones), each traced on into this trace
 * (Verdi-like: "sdm drives pin sdm of this instance; now trace its other pins"). */
function InstancePorts({ path, actions, onDone }: { path: string; actions: TraceActions; onDone: () => void }) {
  const [ports, setPorts] = useState<PortInfo[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => {
    api.instance(path).then((d) => setPorts(d.port_groups.flatMap((g) => g.ports))).catch((e) => setErr(e.message));
  }, [path]);
  const m = anyMatcher(q);
  const shown = (ports ?? []).filter((p) => m([p.name]));
  return (
    <div className="tr-ports" data-testid="tr-ports">
      <div className="cm-title">{path}: trace a pin</div>
      <input autoFocus data-testid="tr-ports-filter" placeholder="filter ports (glob, re:)" value={q} onChange={(e) => setQ(e.target.value)} />
      {err && <div className="err small">{err}</div>}
      {!ports && !err && <div className="muted small">loading…</div>}
      <div className="tr-ports-list">
        {shown.slice(0, 300).map((p) => (
          <div key={p.name} className="tr-port" data-testid={`tr-port-${p.name}`}>
            <button className="nodrag" data-testid={`tr-port-drv-${p.name}`} title="trace its drivers into this trace" disabled={!p.drivers}
              onClick={() => { actions.expand(`${path}.${p.name}`, "drivers", false); onDone(); }}>◂</button>
            <span className={`tr-port-name ${p.direction}`} title={`${p.direction} ${p.type_text} · ${p.drivers} driver(s), ${p.loads} load(s)`}>{p.name}</span>
            <span className="muted small">{p.direction === "input" ? "in" : p.direction === "output" ? "out" : p.direction}{p.width && p.width > 1 ? ` [${p.width - 1}:0]` : ""}</span>
            <button className="nodrag" data-testid={`tr-port-ld-${p.name}`} title="trace its loads into this trace" disabled={!p.loads}
              onClick={() => { actions.expand(`${path}.${p.name}`, "loads", false); onDone(); }}>▸</button>
          </div>))}
        {shown.length > 300 && <div className="muted small">{shown.length - 300} more: filter to narrow</div>}
      </div>
    </div>
  );
}

/** A traced endpoint (port / signal). Click: Properties; double-click: its instance in the main schematic.
 * Hover: ◂ trace its drivers / ▸ its loads (added to this trace); "+" where the trace stopped: continue that path. */
const TPin = memo(function TPin({ data }: P) {
  const { actions, cut, busy } = useContext(Ctx);
  const ep = data.ep;
  const stop = cut.get(data.path);
  const go = (e: React.MouseEvent, d: "loads" | "drivers", full: boolean) => { e.stopPropagation(); actions?.expand(data.path, d, full); };
  const rawDir = (ep as (typeof ep & { port_direction?: string | null }) | undefined)?.port_direction ?? ep?.direction ?? null;
  const dir = rawDir === "input" ? "in" : rawDir === "output" ? "out" : rawDir === "inout" ? "io" : "";
  return (
    <div className={`tr-pin ${ep?.kind ?? ""} ${dir} ${data.root ? "root" : ""}`} data-testid={`tr-pin-${data.path}`}
         title={`${data.path}\n${ep?.kind ?? ""}${rawDir ? " · " + rawDir : ""}${ep?.width ? " · " + ep.width + " bit(s)" : ""}`}>
      <Handle type="target" position={Position.Left} className="tr-h" />
      {actions && <button className="tr-x l nodrag" data-testid={`tr-drv-${data.path}`} title="Trace the drivers of this pin (added to this trace)"
        onClick={(e) => go(e, "drivers", false)}>◂</button>}
      {actions && stop?.has("drivers") && <button className="tr-more l nodrag" data-testid={`tr-more-drivers-${data.path}`}
        title="The trace stopped here (limit): continue this path to its end (drivers)" onClick={(e) => go(e, "drivers", true)}>+</button>}
      <span>{busy === data.path ? "…" : data.label}</span>
      {actions && stop?.has("loads") && <button className="tr-more r nodrag" data-testid={`tr-more-loads-${data.path}`}
        title="The trace stopped here (limit): continue this path to its end (loads)" onClick={(e) => go(e, "loads", true)}>+</button>}
      {actions && <button className="tr-x r nodrag" data-testid={`tr-ld-${data.path}`} title="Trace the loads of this pin (added to this trace)"
        onClick={(e) => go(e, "loads", false)}>▸</button>}
      <Handle type="source" position={Position.Right} className="tr-h" />
    </div>
  );
});

const nodeTypes = { tgroup: TGroup, tpin: TPin };

function ClampedMenu({ x, y, testId, onClose, children }: { x: number; y: number; testId?: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x, y });
  useEffect(() => {
    const down = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as globalThis.Node | null)) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("mousedown", down, true);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("mousedown", down, true);
      window.removeEventListener("keydown", key, true);
    };
  }, [onClose]);
  useEffect(() => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    setPos({ x: Math.min(x, window.innerWidth - r.width - 8), y: Math.min(y, window.innerHeight - r.height - 8) });
  }, [x, y]);
  return (
    <div ref={ref} className="ctxmenu" data-testid={testId} style={{ left: pos.x, top: pos.y }} onContextMenu={(e) => e.preventDefault()}>
      {children}
    </div>
  );
}

export function TraceSchematic({ trace, onSelectEndpoint, onOpenInstance, onOpenSource, onPathFrom, actions, busy = null }: {
  trace: TraceResult;
  onSelectEndpoint: (p: string) => void;
  onOpenInstance?: (p: string) => void;
  onOpenSource?: (object: string) => void;
  onPathFrom?: (endpoint: string) => void;
  actions?: TraceActions;
  busy?: string | null;
}) {
  const [laid, setLaid] = useState<LaidTrace | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number; path: string; group?: boolean } | null>(null);
  const cut = useMemo(() => {
    const m = new Map<string, Set<string>>();
    for (const f of trace.frontier ?? []) (m.get(f.path) ?? m.set(f.path, new Set()).get(f.path)!).add(f.direction);
    return m;
  }, [trace]);
  const ctx = useMemo(() => ({ actions, cut, busy }), [actions, cut, busy]);
  useEffect(() => {
    let cancel = false;
    setErr(null);   // the previous drawing stays until the new layout is ready (tracing on from a pin keeps the view)
    layoutTrace(trace).then((l) => { if (!cancel) setLaid(l); }).catch((e) => { if (!cancel) setErr((e as Error).message); });
    return () => { cancel = true; };
  }, [trace]);

  if (err) return <div className="err">trace schematic: {err}</div>;
  if (!laid) return <div className="empty">laying out the trace…</div>;
  if (!laid.edges.length) return <div className="empty" data-testid="trace-sch-empty">Nothing connected to draw.</div>;
  return (
    <div className="trace-sch" data-testid="trace-schematic">
      <Ctx.Provider value={ctx}>
      <ReactFlowProvider>
        <ReactFlow nodes={laid.nodes} edges={laid.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08, maxZoom: 1.2 }}
                   onInit={(rf) => { const r = laid.rootAt; if (r && laid.nodes.length > 80) setTimeout(() => rf.setCenter(r.x + 220, r.y, { zoom: 0.9 }), 60); }}
                   minZoom={0.05} maxZoom={2.5} nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}
                   onNodeClick={(_, n) => { if (n.type === "tpin") onSelectEndpoint(n.data.path); }}
                   onNodeContextMenu={(e, n) => {
                     if (!actions) return;
                     e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, path: n.data.path, group: n.type === "tgroup" });
                   }}
                   onNodeDoubleClick={(_, n) => {
                     const p = n.type === "tgroup" ? n.data.path : n.data.instance;
                     if (p && onOpenInstance) onOpenInstance(p);
                   }}>
          <Background gap={18} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
      </Ctx.Provider>
      {menu?.group && actions && (
        <ClampedMenu x={menu.x} y={menu.y} onClose={() => setMenu(null)}>
          <InstancePorts path={menu.path} actions={actions} onDone={() => setMenu(null)} />
        </ClampedMenu>
      )}
      {menu && !menu.group && actions && (
        <ClampedMenu x={menu.x} y={menu.y} testId="tr-menu" onClose={() => setMenu(null)}>
          <div className="cm-title">{menu.path}</div>
          {([["drivers", "Trace drivers from here"], ["loads", "Trace loads from here"]] as const).map(([d, t]) => (
            <div key={d} className="cm-item" data-testid={`tr-mi-${d}`} onClick={() => { actions.expand(menu.path, d, false); setMenu(null); }}><span>{t}</span></div>))}
          {([["drivers", "Trace drivers to the end"], ["loads", "Trace loads to the end"]] as const).map(([d, t]) => (
            <div key={d} className="cm-item" data-testid={`tr-mi-full-${d}`} title="No depth limit (up to 2000 pins): the whole path from this pin"
                 onClick={() => { actions.expand(menu.path, d, true); setMenu(null); }}><span>{t}</span></div>))}
          <hr />
          {([["drivers", "New trace: drivers of this pin"], ["loads", "New trace: loads of this pin"]] as const).map(([d, t]) => (
            <div key={d} className="cm-item" data-testid={`tr-mi-new-${d}`} onClick={() => { actions.fresh(menu.path, d); setMenu(null); }}><span>{t}</span></div>))}
          <hr />
          {onOpenSource && <div className="cm-item" data-testid="tr-mi-rtl" onClick={() => { onOpenSource(menu.path); setMenu(null); }}><span>Open RTL</span></div>}
          {onPathFrom && <div className="cm-item" data-testid="tr-mi-path" onClick={() => { onPathFrom(menu.path); setMenu(null); }}><span>Path to…</span></div>}
          <div className="cm-item" data-testid="tr-mi-props" onClick={() => { onSelectEndpoint(menu.path); setMenu(null); }}><span>Properties</span></div>
          <div className="cm-item" data-testid="tr-mi-copy" onClick={() => { void navigator.clipboard?.writeText(menu.path); setMenu(null); }}><span>Copy path</span></div>
        </ClampedMenu>
      )}
    </div>
  );
}
