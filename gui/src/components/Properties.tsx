import { useEffect, useState } from "react";
import { api } from "../api";
import { anyMatcher, PATTERN_HELP } from "../pattern";
import type { EndpointInfo, InstanceDetail, InterfaceLink, SchEdge, Selection } from "../types";
import { totalIssues } from "../model";
import { ContextMenu, floatSpec, tieItems, tieSpec, type EditSpec, type MenuState } from "./SchematicEdit";

export interface TraceOpts { bits?: string; stop_at_ff?: boolean; ignore_clk_rst?: boolean; depth?: number }

interface Props {
  selection: Selection;
  onSelectEndpoint: (path: string) => void;
  onTrace: (endpoint: string, direction: string, collapse: boolean, resolved: boolean, opts?: TraceOpts) => void;
  onOpenSource: (object: string) => void;
  onDrill: (path: string) => void;
  onConnect: (port: string) => void;
  onDesign?: (kind: "replace" | "remove" | "param", instance: string) => void;
  onPortMap?: (instance: string) => void;
  onConnectivity?: (instance: string) => void;
  onLogicDetail?: (instance: string) => void;
  onIoStudio?: (instance: string) => void;
  onSpecStudio?: (instance: string) => void;
  onChangeSet?: (module: string, instance: string) => void;
  onPathFrom?: (endpoint: string) => void;
  onBulkFrom?: (source: string) => void;
  onIssues?: (instance: string) => void;
  onEdit?: (spec: EditSpec) => void;        // tie / float quick actions: ONE plan, previewed and validated before applying
}

function Issues({ issues, onClick }: { issues: Record<string, number>; onClick?: () => void }) {
  if (!totalIssues(issues)) return null;
  return (
    <span className={`badges${onClick ? " click" : ""}`} data-testid="props-issues" onClick={onClick}
          title={onClick ? "Show these findings" : undefined}>
      {(["error", "warning", "note"] as const).filter((s) => issues[s]).map((s) => (
        <span key={s} className={`badge ${s}`}>{issues[s]} {s}</span>
      ))}
    </span>
  );
}

/** The specification of the selected instance. */
function SpecSection({ instance, onOpen }: { instance: string; onOpen: (instance: string) => void }) {
  const [specs, setSpecs] = useState<string[] | null>(null);
  useEffect(() => { setSpecs(null); api.specFor(instance).then((r) => setSpecs(r.specs)).catch(() => setSpecs([])); }, [instance]);
  return (
    <details open data-testid="props-spec"><summary>Specification</summary>
      <div className="muted">{specs === null ? "looking..." : specs.length ? `Written in spec/${specs.join(", spec/")}` : "No spec for this instance yet. A new one takes its ports and sub-blocks from the RTL."}</div>
      <div className="btns"><button data-testid="btn-specstudio" onClick={() => onOpen(instance)}>{specs?.length ? "Open in Spec Studio" : "Create in Spec Studio"}</button></div>
    </details>
  );
}

function InstanceProps({ path, onSelectEndpoint, onOpenSource, onDrill, onDesign, onPortMap, onConnectivity, onLogicDetail, onIoStudio, onSpecStudio, onChangeSet, onIssues, onEdit, onConnect }: { path: string } & Omit<Props, "selection" | "onTrace">) {
  const [d, setD] = useState<InstanceDetail | null>(null);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [portQ, setPortQ] = useState("");
  useEffect(() => {
    setD(null); setErr(null); setPortQ("");
    api.instance(path).then((x) => { setD(x); setOpen({ DFT: true, Other: true }); }).catch((e) => setErr(e.message));
  }, [path]);
  if (err) return <div className="err">{err}</div>;
  if (!d) return <div className="empty">loading...</div>;
  const unconnected = d.port_groups.flatMap((g) => g.ports).filter((p) => !p.connected && p.direction === "input" && !d.is_top);
  const editable = !!onEdit && !d.is_top;    // the top's own ports are not bound here
  type Port = (typeof d.port_groups)[number]["ports"][number];
  const portMenu = (p: Port, x: number, y: number) => {
    const full = `${d.path}.${p.name}`, isIn = p.direction === "input";
    setMenu({ x, y, title: `${d.name}.${p.name}`, items: [
      { id: "pp-tie", label: "Tie to", disabled: isIn ? undefined : "only inputs are tied (an output is floated)", sub: tieItems(onEdit!, "pp", [full], p.connected) },
      { id: "pp-float", label: "Float (leave unconnected)", disabled: p.connected ? undefined : "already unconnected",
        run: () => onEdit!(floatSpec([full], p.expression ? `.${p.name}(${p.expression})` : undefined)) },
      ...(isIn && onConnect ? [{ id: "pp-connect", label: "Connect… (pick a source)", run: () => onConnect(full) }] : []),
      "-",
      { id: "pp-select", label: "Properties of this port", run: () => onSelectEndpoint(full) },
    ] });
  };
  return (
    <div data-testid="props-instance">
      <div className="props-title" data-testid="props-title">{d.name}</div>
      <div className="props-sub">{d.definition} <span className="muted">({d.definition_kind})</span></div>
      <Issues issues={d.issues} onClick={onIssues ? () => onIssues(d.path) : undefined} />
      <div className="kv"><span>Path</span><code>{d.path}</code></div>
      <div className="kv"><span>Ports</span><b>{d.port_count}</b></div>
      <div className="kv"><span>Children</span><b>{d.children}</b></div>
      {d.source && <div className="kv"><span>RTL</span><code>{d.source.rel_path}:{d.source.start_line}</code></div>}
      <div className="btns">
        <button data-testid="btn-open-rtl" onClick={() => onOpenSource(d.path)}>Open RTL</button>
        {d.children > 0 && <button data-testid="btn-drill" onClick={() => onDrill(d.path)}>Drill in</button>}
        {onPortMap && <button data-testid="btn-portmap" onClick={() => onPortMap(d.path)}>Port map</button>}
        {onConnectivity && <button data-testid="btn-connectivity" title="Show all connected instances/cells and their port/net table" onClick={() => onConnectivity(d.path)}>Connectivity</button>}
        {onLogicDetail && <button data-testid="btn-logic-detail" title="Open operator-level Logic Detail for this instance" onClick={() => onLogicDetail(d.path)}>Logic Detail</button>}
        {onIoStudio && <button data-testid="btn-iostudio" title="The .io definition of this instance's module" onClick={() => onIoStudio(d.path)}>IO Studio</button>}
        {onChangeSet && <button data-testid="btn-addport" title={`add a port to module ${d.definition} (queued in the Change set)`} onClick={() => onChangeSet(d.definition, d.path)}>Add port…</button>}
        {onChangeSet && <button data-testid="btn-changeset" onClick={() => onChangeSet(d.definition, d.path)}>Change set…</button>}
        {onDesign && !d.is_top && <>
          <button data-testid="btn-replace-ip" onClick={() => onDesign("replace", d.path)}>Replace IP…</button>
          <button data-testid="btn-remove-ip" onClick={() => onDesign("remove", d.path)}>Remove…</button>
          <button data-testid="btn-param" onClick={() => onDesign("param", d.path)}>Parameters…</button>
        </>}
      </div>
      {onSpecStudio && <SpecSection instance={d.path} onOpen={onSpecStudio} />}
      {Object.keys(d.parameters).length > 0 && (
        <details open><summary>Parameters</summary>
          <table className="plain"><tbody>
            {Object.entries(d.parameters).map(([k, v]) => <tr key={k}><td>{k}</td><td><code>{v}</code></td></tr>)}
          </tbody></table>
        </details>
      )}
      {unconnected.length > 0 && (
        <div className="warnbox" data-testid="unconnected-warning">
          {unconnected.length} unconnected input{unconnected.length > 1 ? "s" : ""}: {unconnected.map((p) => p.name).join(", ")}
          {editable && <div className="qa-row">
            <button className="small" data-testid="qa-tie-all0" title="tie every unconnected input of this instance to '0 (all bits): one plan, previewed first"
                    onClick={() => onEdit!(tieSpec(unconnected.map((p) => `${d.path}.${p.name}`), false, "'0"))}>Tie all to '0</button>
            <button className="small" data-testid="qa-float-all" title="keep them unconnected on purpose: nothing to edit, the findings stay (waive them in Problems)"
                    onClick={() => onIssues?.(d.path)}>Review in Problems</button>
          </div>}
        </div>
      )}
      <div className="section">PORTS (grouped)</div>
      <div className="props-port-filter">
        <input data-testid="props-port-filter" value={portQ} onChange={(e) => setPortQ(e.target.value)}
               placeholder="Filter ports (name, expr, dir; glob, re:)" title={PATTERN_HELP}
               onKeyDown={(e) => { if (e.key === "Escape") setPortQ(""); }} />
        {portQ && <button className="small" title="Clear filter" onClick={() => setPortQ("")}>×</button>}
      </div>
      {(() => {
        const q = portQ.trim();
        const pm = anyMatcher(q);
        const groups = d.port_groups
          .map((g) => ({ group: g.group, ports: q ? g.ports.filter((p) => pm([p.name, p.expression, p.direction, g.group])) : g.ports }))
          .filter((g) => !q || g.ports.length > 0);
        if (q && !groups.length) return <div className="muted small" style={{ padding: "4px 0" }}>No ports match “{q}”.</div>;
        return groups.map((g) => {
          const isOpen = !!q || !!open[g.group];
          return (
            <div key={g.group} className="pgroup" data-testid={`pgroup-${g.group}`}>
              <div className="pgroup-head" onClick={() => setOpen({ ...open, [g.group]: !open[g.group] })}>
                {isOpen ? "▾" : "▸"} {g.group} <span className="muted">({g.ports.length})</span>
              </div>
              {isOpen && g.ports.map((p) => (
                <div key={p.name} className={`port-row ${!p.connected && !d.is_top ? "unconn" : ""}`}
                     data-testid={`port-${p.name}`} onClick={() => onSelectEndpoint(`${d.path}.${p.name}`)}
                     onContextMenu={editable ? (e) => { e.preventDefault(); portMenu(p, e.clientX, e.clientY); } : undefined}
                     title={editable ? "right-click: tie / float" : undefined}>
                  <span className="pn">{p.name}</span>
                  <span className="pd">{p.direction === "input" ? "in" : p.direction === "output" ? "out" : p.direction}{p.width && p.width > 1 ? ` [${p.width - 1}:0]` : ""}</span>
                  <span className="pc">{p.connected ? p.expression : d.is_top ? "" : "unconnected"}</span>
                  {editable && <span className="qa" onClick={(e) => e.stopPropagation()}>
                    {p.direction === "input" && <>
                      <button data-testid={`qa-tie0-${p.name}`} title={`tie ${p.name} to ${p.width && p.width > 1 ? "'0" : "1'b0"}`}
                              onClick={() => onEdit!(tieSpec([`${d.path}.${p.name}`], p.connected, p.width && p.width > 1 ? "'0" : "1'b0"))}>0</button>
                      <button data-testid={`qa-tie1-${p.name}`} title={`tie ${p.name} to ${p.width && p.width > 1 ? "'1 (all bits)" : "1'b1"}`}
                              onClick={() => onEdit!(tieSpec([`${d.path}.${p.name}`], p.connected, p.width && p.width > 1 ? "'1" : "1'b1"))}>1</button></>}
                    {p.connected && <button data-testid={`qa-float-${p.name}`} title={`float ${p.name} (leave unconnected)`}
                              onClick={() => onEdit!(floatSpec([`${d.path}.${p.name}`], `.${p.name}(${p.expression})`))}>⌀</button>}
                  </span>}
                </div>
              ))}
            </div>
          );
        });
      })()}
      {menu && <ContextMenu menu={menu} onClose={() => setMenu(null)} />}
    </div>
  );
}

function EndpointProps({ path, onTrace, onOpenSource, onConnect, onPathFrom, onBulkFrom, onEdit }: { path: string } & Pick<Props, "onTrace" | "onOpenSource" | "onConnect" | "onPathFrom" | "onBulkFrom" | "onEdit">) {
  const [e, setE] = useState<EndpointInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [collapse, setCollapse] = useState(false);
  const [resolved, setResolved] = useState(false);
  const [bits, setBits] = useState("");
  const [bound, setBound] = useState<{ connected: boolean; expression?: string | null } | null>(null);   // the port's binding
  useEffect(() => {
    setE(null); setErr(null); setBound(null); setBits("");
    api.endpoint(path).then((x) => {
      setE(x);
      if (onEdit && x.endpoint.kind === "PORT" && x.instance.includes(".")) {
        api.instance(x.instance).then((d) => {
          const name = path.slice(x.instance.length + 1);
          const port = d.port_groups.flatMap((g) => g.ports).find((q) => q.name === name);
          if (port) setBound({ connected: port.connected, expression: port.expression });
        }).catch(() => undefined);
      }
    }).catch((x) => setErr(x.message));
  }, [path]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="err">{err}</div>;
  if (!e) return <div className="empty">loading...</div>;
  const ep = e.endpoint, s = e.summary;
  const driven = s?.fully_driven === true ? "yes" : s?.fully_driven === false ? "NO" : "unknown (operators)";
  const traceOpts = bits.trim() ? { bits: bits.trim() } : undefined;
  return (
    <div data-testid="props-endpoint">
      <div className="props-title" data-testid="props-title">{ep.path.split(".").pop()}</div>
      <div className="props-sub">{ep.kind.toLowerCase()} {ep.direction ?? ""} {ep.width ? `[${ep.width - 1}:0]` : ""}</div>
      <div className="kv"><span>Path</span><code>{ep.path}</code></div>
      <div className="kv"><span>Instance</span><code>{e.instance}</code></div>
      <div className="kv"><span>Drivers</span><b data-testid="ep-drivers">{s?.in_edges ?? 0}</b></div>
      <div className="kv"><span>Loads</span><b data-testid="ep-loads">{s?.out_edges ?? 0}</b></div>
      <div className="kv"><span>Fully driven</span><b className={s?.fully_driven === false ? "bad" : ""}>{driven}</b></div>
      <div className="btns">
        <button data-testid="btn-trace-loads" onClick={() => onTrace(path, "loads", collapse, resolved, traceOpts)}>Trace loads</button>
        <button data-testid="btn-trace-drivers" onClick={() => onTrace(path, "drivers", collapse, resolved, traceOpts)}>Trace drivers</button>
        <button data-testid="btn-trace-both" onClick={() => onTrace(path, "both", collapse, resolved, traceOpts)}>Both</button>
        <input className="ep-bits-input" data-testid="ep-trace-bits" value={bits} onChange={(x) => setBits(x.target.value)}
               placeholder="bits (e.g. 7:0)" title="Optional bit slice (msb:lsb or single bit) for bit-accurate tracing" />
        <button data-testid="btn-open-rtl" onClick={() => onOpenSource(path)}>Open RTL</button>
        {onPathFrom && <button data-testid="btn-pathfrom" onClick={() => onPathFrom(path)}>Path to…</button>}
        {ep.kind === "PORT" && ep.direction === "input" && e.instance.includes(".") && (
          <button data-testid="btn-connect" className="primary" onClick={() => onConnect(path)}>Connect…</button>
        )}
        {onEdit && bound && <>
          {ep.direction === "input" && <>
            <button data-testid="btn-tie0" title="tie this input to 0 (one plan, previewed first)"
                    onClick={() => onEdit(tieSpec([path], bound.connected, (ep.width ?? 1) > 1 ? "'0" : "1'b0"))}>Tie 0</button>
            <button data-testid="btn-tie1" title="tie this input to 1 (all bits)"
                    onClick={() => onEdit(tieSpec([path], bound.connected, (ep.width ?? 1) > 1 ? "'1" : "1'b1"))}>Tie 1</button></>}
          <button data-testid="btn-float" disabled={!bound.connected} title={bound.connected ? "leave this port unconnected on purpose (.port())" : "already unconnected"}
                  onClick={() => onEdit(floatSpec([path], bound.expression ?? undefined))}>Float</button></>}
        {onBulkFrom && (ep.kind === "NET" || !!ep.direction) && (
          <button data-testid="btn-bulkfrom" title="open Pattern Search with this signal as the bulk-connect source: search, select (group by), preview ONE validated plan"
                  onClick={() => onBulkFrom(path)}>Bulk connect from here…</button>)}
      </div>
      <label className="chk"><input type="checkbox" data-testid="chk-collapse" checked={collapse}
        onChange={(x) => setCollapse(x.target.checked)} /> collapse pass-through hierarchy</label>
      <label className="chk"><input type="checkbox" data-testid="chk-resolved" checked={resolved}
        onChange={(x) => setResolved(x.target.checked)} /> resolved (driver to final loads)</label>
    </div>
  );
}

function Compat({ edge }: { edge: SchEdge }) {
  const [link, setLink] = useState<InterfaceLink | null>(null);
  useEffect(() => {
    api.interfaceLinks().then((ls) => setLink(ls.find((l) => l.source === edge.interfaces[0] && l.target === edge.interfaces[1]) ?? null)).catch(() => setLink(null));
  }, [edge]);
  if (!link) return null;
  return (
    <div data-testid="interface-compat">
      <div className="section">INTERFACE COMPATIBILITY · {link.status}</div>
      <div className="kv"><span>{link.source.replace("if:", "")}</span><span>→ {link.target.replace("if:", "")}</span></div>
      <table className="compat"><tbody>
        {link.rows.map((r) => (
          <tr key={r.check} data-testid={`compat-${r.check}`} title={r.detail}>
            <td>{r.check}</td><td>{r.left}{r.right ? ` → ${r.right}` : ""}</td><td className={r.status}>{r.status}</td>
          </tr>
        ))}
      </tbody></table>
    </div>
  );
}

function EdgeProps({ edge, onSelectEndpoint }: { edge: SchEdge; onSelectEndpoint: (p: string) => void }) {
  return (
    <div data-testid="props-edge">
      <div className="props-title" data-testid="props-title">{edge.label}</div>
      <div className="props-sub">{edge.source.split(".").pop()} → {edge.target.split(".").pop()}</div>
      <div className="kv"><span>Signals</span><b>{edge.signal_count}</b></div>
      <div className="kv"><span>Kind</span><b>{edge.kind}</b></div>
      {edge.issue && <div className="warnbox">worst finding on this connection: {edge.issue}</div>}
      {edge.kind === "interface" && <Compat edge={edge} />}
      <div className="section">SIGNALS</div>
      {[...new Map(edge.signals.map((s) => [s.name, s])).values()].map((s) => (
        <div key={s.name} className="port-row" onClick={() => onSelectEndpoint(s.name)}>
          <span className="pn">{s.name.split(".").pop()}</span><span className="pd">{s.width ? `[${s.width - 1}:0]` : ""}</span>
        </div>
      ))}
    </div>
  );
}

export function Properties(p: Props) {
  const sel = p.selection;
  return (
    <div className="panel props" data-testid="properties">
      <div className="props-body">
        {!sel && <div className="empty">Select an instance, connection or port.</div>}
        {sel?.type === "instance" && <InstanceProps path={sel.path} onSelectEndpoint={p.onSelectEndpoint} onOpenSource={p.onOpenSource} onDrill={p.onDrill} onDesign={p.onDesign} onPortMap={p.onPortMap} onConnectivity={p.onConnectivity} onLogicDetail={p.onLogicDetail} onIoStudio={p.onIoStudio} onSpecStudio={p.onSpecStudio} onChangeSet={p.onChangeSet} onIssues={p.onIssues} onEdit={p.onEdit} onConnect={p.onConnect} />}
        {sel?.type === "endpoint" && <EndpointProps path={sel.path} onTrace={p.onTrace} onOpenSource={p.onOpenSource} onConnect={p.onConnect} onPathFrom={p.onPathFrom} onBulkFrom={p.onBulkFrom} onEdit={p.onEdit} />}
        {sel?.type === "edge" && <EdgeProps edge={sel.edge} onSelectEndpoint={p.onSelectEndpoint} />}
      </div>
    </div>
  );
}
