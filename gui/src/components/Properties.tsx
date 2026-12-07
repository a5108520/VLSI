import { useEffect, useState } from "react";
import { api } from "../api";
import type { EndpointInfo, InstanceDetail, InterfaceLink, SchEdge, Selection } from "../types";
import { totalIssues } from "../model";

interface Props {
  selection: Selection;
  onSelectEndpoint: (path: string) => void;
  onTrace: (endpoint: string, direction: string, collapse: boolean, resolved: boolean) => void;
  onOpenSource: (object: string) => void;
  onDrill: (path: string) => void;
  onConnect: (port: string) => void;
  onDesign?: (kind: "replace" | "remove" | "param", instance: string) => void;
  onPortMap?: (instance: string) => void;
  onIoStudio?: (instance: string) => void;
  onChangeSet?: (module: string, instance: string) => void;
  onPathFrom?: (endpoint: string) => void;
  onBulkFrom?: (source: string) => void;
  onIssues?: (instance: string) => void;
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

function InstanceProps({ path, onSelectEndpoint, onOpenSource, onDrill, onDesign, onPortMap, onIoStudio, onChangeSet, onIssues }: { path: string } & Omit<Props, "selection" | "onTrace" | "onConnect">) {
  const [d, setD] = useState<InstanceDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  useEffect(() => {
    setD(null); setErr(null);
    api.instance(path).then((x) => { setD(x); setOpen({ DFT: true, Other: true }); }).catch((e) => setErr(e.message));
  }, [path]);
  if (err) return <div className="err">{err}</div>;
  if (!d) return <div className="empty">loading...</div>;
  const unconnected = d.port_groups.flatMap((g) => g.ports).filter((p) => !p.connected && p.direction === "input" && !d.is_top);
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
        {onIoStudio && <button data-testid="btn-iostudio" title="The .io definition of this instance's module" onClick={() => onIoStudio(d.path)}>IO Studio</button>}
        {onChangeSet && <button data-testid="btn-addport" title={`add a port to module ${d.definition} (queued in the Change set)`} onClick={() => onChangeSet(d.definition, d.path)}>Add port…</button>}
        {onChangeSet && <button data-testid="btn-changeset" onClick={() => onChangeSet(d.definition, d.path)}>Change set…</button>}
        {onDesign && !d.is_top && <>
          <button data-testid="btn-replace-ip" onClick={() => onDesign("replace", d.path)}>Replace IP…</button>
          <button data-testid="btn-remove-ip" onClick={() => onDesign("remove", d.path)}>Remove…</button>
          <button data-testid="btn-param" onClick={() => onDesign("param", d.path)}>Parameters…</button>
        </>}
      </div>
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
        </div>
      )}
      <div className="section">PORTS (grouped)</div>
      {d.port_groups.map((g) => (
        <div key={g.group} className="pgroup" data-testid={`pgroup-${g.group}`}>
          <div className="pgroup-head" onClick={() => setOpen({ ...open, [g.group]: !open[g.group] })}>
            {open[g.group] ? "▾" : "▸"} {g.group} <span className="muted">({g.ports.length})</span>
          </div>
          {open[g.group] && g.ports.map((p) => (
            <div key={p.name} className={`port-row ${!p.connected && !d.is_top ? "unconn" : ""}`}
                 data-testid={`port-${p.name}`} onClick={() => onSelectEndpoint(`${d.path}.${p.name}`)}>
              <span className="pn">{p.name}</span>
              <span className="pd">{p.direction === "input" ? "in" : p.direction === "output" ? "out" : p.direction}{p.width && p.width > 1 ? ` [${p.width - 1}:0]` : ""}</span>
              <span className="pc">{p.connected ? p.expression : d.is_top ? "" : "unconnected"}</span>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

function EndpointProps({ path, onTrace, onOpenSource, onConnect, onPathFrom, onBulkFrom }: { path: string } & Pick<Props, "onTrace" | "onOpenSource" | "onConnect" | "onPathFrom" | "onBulkFrom">) {
  const [e, setE] = useState<EndpointInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [collapse, setCollapse] = useState(false);
  const [resolved, setResolved] = useState(false);
  useEffect(() => {
    setE(null); setErr(null);
    api.endpoint(path).then(setE).catch((x) => setErr(x.message));
  }, [path]);
  if (err) return <div className="err">{err}</div>;
  if (!e) return <div className="empty">loading...</div>;
  const ep = e.endpoint, s = e.summary;
  const driven = s?.fully_driven === true ? "yes" : s?.fully_driven === false ? "NO" : "unknown (operators)";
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
        <button data-testid="btn-trace-loads" onClick={() => onTrace(path, "loads", collapse, resolved)}>Trace loads</button>
        <button data-testid="btn-trace-drivers" onClick={() => onTrace(path, "drivers", collapse, resolved)}>Trace drivers</button>
        <button data-testid="btn-trace-both" onClick={() => onTrace(path, "both", collapse, resolved)}>Both</button>
        <button data-testid="btn-open-rtl" onClick={() => onOpenSource(path)}>Open RTL</button>
        {onPathFrom && <button data-testid="btn-pathfrom" onClick={() => onPathFrom(path)}>Path to…</button>}
        {ep.kind === "PORT" && ep.direction === "input" && e.instance.includes(".") && (
          <button data-testid="btn-connect" className="primary" onClick={() => onConnect(path)}>Connect…</button>
        )}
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
        {sel?.type === "instance" && <InstanceProps path={sel.path} onSelectEndpoint={p.onSelectEndpoint} onOpenSource={p.onOpenSource} onDrill={p.onDrill} onDesign={p.onDesign} onPortMap={p.onPortMap} onIoStudio={p.onIoStudio} onChangeSet={p.onChangeSet} onIssues={p.onIssues} />}
        {sel?.type === "endpoint" && <EndpointProps path={sel.path} onTrace={p.onTrace} onOpenSource={p.onOpenSource} onConnect={p.onConnect} onPathFrom={p.onPathFrom} onBulkFrom={p.onBulkFrom} />}
        {sel?.type === "edge" && <EdgeProps edge={sel.edge} onSelectEndpoint={p.onSelectEndpoint} />}
      </div>
    </div>
  );
}
