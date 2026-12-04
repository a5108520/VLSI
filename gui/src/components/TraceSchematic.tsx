import { memo, useEffect, useState } from "react";
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, type Node, type NodeProps } from "@xyflow/react";
import { layoutTrace, type LaidTrace, type TraceNodeData } from "../traceLayout";
import type { TraceResult } from "../types";

type P = NodeProps<Node<TraceNodeData>>;

/** An instance box of the trace schematic (nested like the hierarchy). Double-click: show it in the main schematic. */
const TGroup = memo(function TGroup({ data }: P) {
  const name = data.path.split(".").pop() || data.label;
  return (
    <div className={`tr-group d${(data.depth ?? 0) % 3}`} data-testid={`tr-group-${data.path}`} title={`${data.path}\ndouble-click: show in the schematic`}>
      <div className="tr-ghead"><span className="name">{name}</span><span className="muted"> {data.path}</span></div>
    </div>
  );
});

/** A traced endpoint (port / signal). Click: Properties; double-click: its instance in the main schematic. */
const TPin = memo(function TPin({ data }: P) {
  const ep = data.ep;
  const dir = ep?.direction === "input" ? "in" : ep?.direction === "output" ? "out" : ep?.direction === "inout" ? "io" : "";
  return (
    <div className={`tr-pin ${ep?.kind ?? ""} ${dir} ${data.root ? "root" : ""}`} data-testid={`tr-pin-${data.path}`}
         title={`${data.path}\n${ep?.kind ?? ""}${ep?.direction ? " · " + ep.direction : ""}${ep?.width ? " · " + ep.width + " bit(s)" : ""}`}>
      <Handle type="target" position={Position.Left} className="tr-h" />
      <span>{data.label}</span>
      <Handle type="source" position={Position.Right} className="tr-h" />
    </div>
  );
});

const nodeTypes = { tgroup: TGroup, tpin: TPin };

export function TraceSchematic({ trace, onSelectEndpoint, onOpenInstance }: {
  trace: TraceResult; onSelectEndpoint: (p: string) => void; onOpenInstance?: (p: string) => void;
}) {
  const [laid, setLaid] = useState<LaidTrace | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let cancel = false;
    setLaid(null); setErr(null);
    layoutTrace(trace).then((l) => { if (!cancel) setLaid(l); }).catch((e) => { if (!cancel) setErr((e as Error).message); });
    return () => { cancel = true; };
  }, [trace]);
  if (err) return <div className="err">trace schematic: {err}</div>;
  if (!laid) return <div className="empty">laying out the trace…</div>;
  if (!laid.edges.length) return <div className="empty" data-testid="trace-sch-empty">Nothing connected to draw.</div>;
  return (
    <div className="trace-sch" data-testid="trace-schematic">
      <ReactFlowProvider>
        <ReactFlow nodes={laid.nodes} edges={laid.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08, maxZoom: 1.2 }}
                   onInit={(rf) => { const r = laid.rootAt; if (r) setTimeout(() => rf.setCenter(r.x + 220, r.y + 60, { zoom: 0.95 }), 60); }}
                   minZoom={0.05} maxZoom={2.5} nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}
                   onNodeClick={(_, n) => { if (n.type === "tpin") onSelectEndpoint(n.data.path); }}
                   onNodeDoubleClick={(_, n) => {
                     const p = n.type === "tgroup" ? n.data.path : n.data.instance;
                     if (p && onOpenInstance) onOpenInstance(p);
                   }}>
          <Background gap={18} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}
