import { createContext, memo, useContext } from "react";
import { Handle, Position, useStore, type Node, type NodeProps } from "@xyflow/react";
import { PIN_H, PIN_HEAD, pinSide, pinY, visiblePins, type NodeData } from "../layout";
import { foldIdx, worstSeverity } from "../model";
import { NEW_PIN, type PortGroupInfo, type SchEdge, type SchPin } from "../types";

export interface SchematicCtxValue {
  selectedNode: string | null;
  highlighted: Set<string>;
  hlPins?: Set<string>;   // traced endpoints (replica indices folded): only these port terminals / pins are lit
  onToggle: (id: string) => void;
  onDrill: (id: string) => void;
  onSelectEdge: (e: SchEdge) => void;
  onSelectPin: (path: string) => void;
  selectedPin: string | null;
  selPins: Set<string>;
  onPinClick: (path: string, additive: boolean) => void;
  onPinContext: (path: string, x: number, y: number) => void;
  onEdgeContext?: (e: SchEdge, x: number, y: number) => void;
  onIssues?: (path: string) => void;   // click on a node's issue badges: show that instance's findings
  onShowRtl?: (path: string) => void;  // double-click a pin / wire label: the exact RTL (binding) beside the schematic
  onLogic?: () => void;   // double-click the glue-logic block: show its operators (Logic Detail: Detailed)
  big?: boolean;   // a big scope: far-zoomed nodes draw only their name (level of detail)
}
export const SchematicCtx = createContext<SchematicCtxValue>({
  selectedNode: null, highlighted: new Set(), onToggle: () => {}, onDrill: () => {}, onSelectEdge: () => {},
  onSelectPin: () => {}, selectedPin: null, selPins: new Set(), onPinClick: () => {}, onPinContext: () => {},
});

type P = NodeProps<Node<NodeData>>;

// level of detail: in a big scope, below this zoom a node is a few pixels tall - its rows are not drawn
const LOD_ZOOM = 0.3;
const lodSel = (s: { transform: [number, number, number] }) => s.transform[2] < LOD_ZOOM;
function useLod(): boolean {
  const ctx = useContext(SchematicCtx);
  const far = useStore(lodSel);
  return !!ctx.big && far;
}

function IssueBadges({ issues, path }: { issues: Record<string, number>; path?: string }) {
  const ctx = useContext(SchematicCtx);
  const sev = worstSeverity(issues);
  if (!sev) return null;
  const go = path && ctx.onIssues ? ctx.onIssues : null;
  return (
    <span className={`badges${go ? " click" : ""}`} data-testid={path ? `issue-badges-${path}` : "issue-badges"}
          title={go ? "Show these findings (Problems) and the first one in the schematic and RTL" : undefined}
          onMouseDown={go ? (e) => e.stopPropagation() : undefined}
          onDoubleClick={go ? (e) => e.stopPropagation() : undefined}
          onClick={go ? (e) => { e.stopPropagation(); go(path!); } : undefined}>
      {(["error", "warning", "note"] as const).filter((s) => issues[s]).map((s) => (
        <span key={s} className={`badge ${s}`} title={`${issues[s]} ${s}(s)`}>{issues[s]}</span>
      ))}
    </span>
  );
}

function Groups({ groups }: { groups: PortGroupInfo[] }) {
  return (
    <div className="groups">
      {groups.map((g) => (
        <div key={g.group} className="group" title={g.names.join(", ") + (g.count > g.names.length ? ", ..." : "")}
             data-testid={`group-${g.group}`}>
          <span className="gname">{g.group}</span>
          <span className="gcount">{g.count}</span>
          <span className="gdir">{g.interfaces.length ? `${g.interfaces.length} logical` : `${g.inputs}in / ${g.outputs}out`}</span>
          {g.interfaces.map((i) => <span key={i} className="iface" data-testid={`iface-${i.split(" ")[0]}`}>{i}</span>)}
        </div>
      ))}
    </div>
  );
}

const Handles = () => (
  <>
    <Handle type="target" position={Position.Left} className="h" />
    <Handle type="source" position={Position.Right} className="h" />
  </>
);

export function InstanceNode({ id, data }: P) {
  const ctx = useContext(SchematicCtx);
  const lod = useLod();
  const n = data.node;
  if (lod) {
    return (
      <div className={`sch-node instance lod ${ctx.selectedNode === id ? "sel" : ""} ${ctx.highlighted.has(id) ? "hl" : ""}`}
           data-testid={`node-${id}`} onDoubleClick={() => ctx.onDrill(n.members[0] ?? id)}>
        <span className="name">{n.label}</span><Handles />
      </div>
    );
  }
  const cls = ["sch-node", "instance", ctx.selectedNode === id ? "sel" : "", ctx.highlighted.has(id) ? "hl" : "",
               n.expanded ? "expanded" : ""].join(" ");
  return (
    <div className={cls} data-testid={`node-${id}`} onDoubleClick={() => ctx.onDrill(n.members[0] ?? id)}>
      <div className="title">
        {n.children > 0 && n.group_size === 1 && (
          <button className="toggle" data-testid={`toggle-${id}`} title={n.expanded ? "Collapse" : "Expand"}
                  onClick={(e) => { e.stopPropagation(); ctx.onToggle(id); }}>{n.expanded ? "▾" : "▸"}</button>
        )}
        <span className="name">{n.label}</span>
        {n.lang && <span className={`langtag ${n.lang.toLowerCase()}`} title={`${n.definition} is ${n.lang === "VHDL" ? "VHDL" : n.lang === "V" ? "Verilog" : "SystemVerilog"}`}>{n.lang}</span>}
        {n.group_size > 1 && <span className="rep" title={n.members.join("\n")}>x{n.group_size}</span>}
        <IssueBadges issues={n.issues} path={n.members[0] ?? id} />
      </div>
      <div className="def">{n.definition}{n.children > 0 ? ` · ${n.children} child${n.children > 1 ? "ren" : ""}` : ""}</div>
      {!n.expanded && <Groups groups={n.port_groups} />}
      <Handles />
    </div>
  );
}

/** Grouped view: the scope's ports as two terminal columns, inputs (left, wires leave on the right) and outputs (right). */
export function BoundaryNode({ data }: P) {
  const ctx = useContext(SchematicCtx);
  const n = data.node;
  const side = data.side ?? "in";
  const rows = n.port_groups.map((g) => ({ g, k: side === "in" ? g.inputs : g.count - g.inputs })).filter((r) => r.k > 0);
  return (
    <div className={`sch-node boundary bterm ${side} ${ctx.highlighted.has(n.id) ? "hl" : ""}`} data-testid={`node-${n.id}-${side}`}
         title={`ports of ${data.scope.split(".").pop()} (${side === "in" ? "inputs" : "outputs / inouts"})`}>
      <div className="title"><span className="name">{side === "in" ? "inputs" : "outputs"}</span>{side === "in" && <IssueBadges issues={n.issues} />}</div>
      {rows.map(({ g, k }) => (
        <div key={g.group} className="bt-row" data-testid={`bterm-${side}-${g.group}`} title={g.names.join(", ") + (g.count > g.names.length ? ", ..." : "")}>
          <span className="bt-shape">{g.group}</span><span className="gcount">{k}</span>
        </div>))}
      {side === "in" ? <Handle type="source" position={Position.Right} className="h" /> : <Handle type="target" position={Position.Left} className="h" />}
    </div>
  );
}

/** Pins view: one scope port = one terminal (an arrow), at the left edge for inputs and the right edge for outputs. */
export const PortTerm = memo(function PortTerm({ id, data }: P) {
  const ctx = useContext(SchematicCtx);
  const p = data.pin ?? null;
  if (!p) {
    return (
      <div className="port-term newport" data-testid="newport-term" title="Drag a wire here to create a new port on this module and connect it">
        <span className="pt-body">＋ new port</span>
        <Handle id={`${data.scope}.${NEW_PIN}`} type="target" position={Position.Left} className="pin-h new" data-testid="newpin-in-<boundary>" />
        <Handle id={`${data.scope}.${NEW_PIN}`} type="source" position={Position.Right} className="pin-h new" data-testid="newpin-out-<boundary>" />
      </div>
    );
  }
  const side = pinSide(data.node, p);
  const input = side === "right";
  const cls = ["port-term", input ? "in" : p.direction === "inout" ? "io" : "out", p.connected ? "" : "unconn",
               ctx.selectedPin === p.path || ctx.selPins.has(p.path) ? "psel" : "", ctx.hlPins?.has(foldIdx(p.path)) ? "hl" : ""].join(" ");
  return (
    <div className={cls} data-testid={`pin-${p.path}`} data-node={id}
         title={`port ${p.name} · ${p.direction}${rangeText(p)} · right-click: edit · Ctrl+click: multi-select`}
         onClick={(e) => { e.stopPropagation(); ctx.onPinClick(p.path, e.ctrlKey || e.metaKey || e.shiftKey); }}
         onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); ctx.onPinContext(p.path, e.clientX, e.clientY); }}>
      <span className="pt-body"><span className="pn">{p.name}</span><span className="pr">{rangeText(p)}</span>
        {p.issue && <span className={`pdot ${p.issue}`} />}</span>
      <Handle id={p.path} type={input ? "source" : "target"} position={input ? Position.Right : Position.Left} className="pin-h"
              data-testid={`handle-${p.path}`} />
    </div>
  );
});

export function LogicNode({ id, data }: P) {
  const ctx = useContext(SchematicCtx);
  return (
    <div className={`sch-node logic nopan ${ctx.highlighted.has(id) ? "hl" : ""}`} data-testid={`node-${id}`}
         onDoubleClick={(e) => { e.stopPropagation(); ctx.onLogic?.(); }}
         title="Operators / procedural logic in this scope. Double-click: show its functional groups (Logic Detail: Functional).">
      {data.node.label}<Handles />
    </div>
  );
}

export function ConstNode({ id, data }: P) {
  return (
    <div className="sch-node const" data-testid={`node-${id}`}>{data.node.label}<Handles /></div>
  );
}

function rangeText(p: SchPin): string {
  if (p.width == null || p.width <= 1) return "";
  return p.msb != null && p.lsb != null ? `[${p.msb}:${p.lsb}]` : `[${p.width - 1}:0]`;
}

/** Detail view: every port is a row with its own handle (drag a wire from one handle to another). */
function PinNode({ id, data }: P) {
  const ctx = useContext(SchematicCtx);
  const lod = useLod();
  const n = data.node;
  const filter = data.filter ?? { q: "", unconnectedOnly: false };
  const pins = visiblePins(n, filter);
  if (lod) {
    return (
      <div className={`sch-node pin-node lod ${n.kind} ${ctx.selectedNode === id ? "sel" : ""} ${ctx.highlighted.has(id) ? "hl" : ""}`}
           data-testid={`node-${id}`} onDoubleClick={() => n.kind === "instance" && ctx.onDrill(n.members[0] ?? id)}>
        <span className="name">{n.label}</span>
        {pins.map((p, i) => {
          const side = pinSide(n, p);
          return <Handle key={p.path} id={p.path} type={side === "left" ? "target" : "source"}
                         position={side === "left" ? Position.Left : Position.Right} className="pin-h" style={{ top: pinY(i) }} />;
        })}
      </div>
    );
  }
  const hidden = n.pins.length - pins.length;
  const owner = n.kind === "boundary" ? data.scope : (n.members[0] ?? id);
  const cls = ["sch-node", "pin-node", n.kind, ctx.selectedNode === id ? "sel" : "", ctx.highlighted.has(id) ? "hl" : ""].join(" ");
  return (
    <div className={cls} data-testid={`node-${id}`} onDoubleClick={() => n.kind === "instance" && ctx.onDrill(owner)}>
      <div className="pin-head" style={{ height: PIN_HEAD }}>
        <div className="title"><span className="name">{n.label}</span>
          {n.lang && <span className={`langtag ${n.lang.toLowerCase()}`}>{n.lang}</span>}
          {n.group_size > 1 && <span className="rep" title={n.members.join("\n")}>x{n.group_size}</span>}
          <IssueBadges issues={n.issues} path={owner} /></div>
        <div className="def">{n.definition} · {n.pins.length} pin{n.pins.length === 1 ? "" : "s"}
          {hidden > 0 && <span className="muted"> ({hidden} hidden by the filter)</span>}</div>
      </div>
      {pins.map((p) => {
        const side = pinSide(n, p);
        return (
          <div key={p.path} className={`pin-row ${side} ${p.connected ? "" : "unconn"} ${ctx.selectedPin === p.path || ctx.selPins.has(p.path) ? "psel" : ""} ${ctx.hlPins?.has(foldIdx(p.path)) ? "phl" : ""}`}
               style={{ height: PIN_H }} data-testid={`pin-${p.path}`}
               title={`${p.name} · ${p.direction}${rangeText(p)} ${p.expression ? "= " + p.expression : p.connected ? "" : "(unconnected)"} · right-click: edit · Ctrl+click: multi-select`}
               onClick={(e) => { e.stopPropagation(); ctx.onPinClick(p.path, e.ctrlKey || e.metaKey || e.shiftKey); }}
               onDoubleClick={(e) => { e.stopPropagation(); ctx.onShowRtl?.(p.path); }}
               onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); ctx.onPinContext(p.path, e.clientX, e.clientY); }}>
            <span className="pn">{p.name}</span><span className="pr">{rangeText(p)}</span>
            {/* the net name: on the wire when one is drawn (see the edge label), else on a stub outside the pin */}
            {p.expression ? (!data.wired?.has(p.path) && <span className="pe out" data-testid={`net-${p.path}`}>{p.expression}</span>)
              : <span className="pe">{p.connected ? "" : "unconnected"}</span>}
            {p.issue && <span className={`pdot ${p.issue}`} />}
          </div>
        );
      })}
      {pins.map((p, i) => {
        const side = pinSide(n, p);
        return (
          <Handle key={p.path} id={p.path} type={side === "left" ? "target" : "source"}
                  position={side === "left" ? Position.Left : Position.Right} className="pin-h"
                  style={{ top: pinY(i) }} data-testid={`handle-${p.path}`} />
        );
      })}
      {pins.length === 0 && <div className="pin-row muted" style={{ height: PIN_H }}>no pins match the filter</div>}
      <div className="pin-row newpin" style={{ height: 22 }} data-testid={`newpin-${id}`}
           title="Drag a wire here to create a new pin on this module and connect it">
        ＋ new pin
      </div>
      <Handle id={`${owner}.${NEW_PIN}`} type="target" position={Position.Left} className="pin-h new"
                data-testid={`newpin-in-${id}`} style={{ top: PIN_HEAD + Math.max(1, pins.length) * PIN_H + 11 }} />
      <Handle id={`${owner}.${NEW_PIN}`} type="source" position={Position.Right} className="pin-h new"
                data-testid={`newpin-out-${id}`} style={{ top: PIN_HEAD + Math.max(1, pins.length) * PIN_H + 11 }} />
    </div>
  );
}

export const nodeTypes = {
  instance: memo(InstanceNode), boundary: memo(BoundaryNode), logic: memo(LogicNode), const: memo(ConstNode),
  pininstance: memo(PinNode), portterm: PortTerm,
};
