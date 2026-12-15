import { useState } from "react";
import { sortFindings } from "../model";
import { TraceSchematic, type TraceActions } from "./TraceSchematic";
import type { Finding, SchEdge, TraceResult } from "../types";

export function Connections({ edge, onSelectEndpoint }: { edge: SchEdge | null; onSelectEndpoint: (p: string) => void }) {
  if (!edge) return <div className="empty">Select a connection in the schematic to list the signals it bundles.</div>;
  return (
    <table className="grid" data-testid="connections-table">
      <thead><tr><th>Signal</th><th>Width</th><th>Driver</th><th>Load</th></tr></thead>
      <tbody>
        {edge.signals.map((s, i) => (
          <tr key={i} data-testid={`conn-row-${i}`} onClick={() => onSelectEndpoint(s.name)}>
            <td><code>{s.name}</code></td><td>{s.width ?? "?"}</td><td><code>{s.driver}</code></td><td><code>{s.load}</code></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Issues({ findings, onOpenFinding }: { findings: Finding[]; onOpenFinding: (f: Finding) => void }) {
  const rows = sortFindings(findings);
  if (!rows.length) return <div className="empty" data-testid="no-issues">No findings.</div>;
  return (
    <div className="issues" data-testid="issues-list">
      {rows.map((f, i) => (
        <div key={f.id} className={`issue ${f.severity}`} data-testid={`finding-${f.check_id}-${i}`}
             onClick={() => onOpenFinding(f)}>
          <span className={`sev ${f.severity}`}>{f.severity.toUpperCase()}</span>
          <span className="cid">{f.check_id}</span>
          <span className="ititle">{f.title}</span>
          <span className="imsg">{f.message}</span>
          <span className="iloc">{f.file ? `${f.file}:${f.line}` : ""}</span>
        </div>
      ))}
    </div>
  );
}

export function Trace({ trace, error, onSelectEndpoint, onOpenInstance, actions, busy }: {
  trace: TraceResult | null; error: string | null; onSelectEndpoint: (p: string) => void; onOpenInstance?: (p: string) => void;
  actions?: TraceActions; busy?: string | null;
}) {
  const [view, setView] = useState<"both" | "schematic" | "table">("both");
  if (error) return <div className="err" data-testid="trace-error">{error}</div>;
  if (!trace) return <div className="empty">Select a port and press “Trace loads” or “Trace drivers”.</div>;
  return (
    <div data-testid="trace-result" className={`trace-result v-${view}`}>
      <div className="trace-head" data-testid="trace-head">
        <b>{trace.root}</b> · {trace.direction} · mode <b>{trace.mode}</b> · {trace.nodes.length} nodes, {trace.edges.length} edges
        {trace.truncated && <span className="badge warning" data-testid="trace-truncated"
          title={actions ? "The depth / node limit stopped the trace: click + on a pin to continue that path to its end" : undefined}>
          truncated{trace.frontier?.length ? ` · ${trace.frontier.length} stop(s): click + to continue` : ""}</span>}
        {!!trace.expanded?.length && <span className="muted small" data-testid="trace-expanded"
          title={trace.expanded.map((x) => `${x.direction} of ${x.path}`).join("\n")}> · +{trace.expanded.length} traced from pins</span>}
        {actions && <span className="muted small"> · hover a pin: ◂ drivers ▸ loads · right-click a pin: more, an instance: trace its other pins</span>}
        <span className="seg trace-views">
          {(["both", "schematic", "table"] as const).map((v) => (
            <button key={v} data-testid={`trace-view-${v}`} className={view === v ? "on" : ""} onClick={() => setView(v)}>
              {v === "both" ? "Schematic + table" : v === "schematic" ? "Schematic" : "Table"}</button>))}
        </span>
      </div>
      {view !== "table" && <TraceSchematic trace={trace} onSelectEndpoint={onSelectEndpoint} onOpenInstance={onOpenInstance} actions={actions} busy={busy} />}
      {view !== "schematic" && <div className="trace-table">
      <table className="grid">
        <thead><tr><th>Source</th><th></th><th>Target</th><th>Kind</th><th title="Connection steps from the traced point (port bindings, assigns, logic); pass-through hierarchy levels hidden in the collapsed view are counted here">Hops</th><th>Skipped (pass-through)</th></tr></thead>
        <tbody>
          {trace.edges.map((e, i) => (
            <tr key={i} data-testid={`trace-edge-${i}`}>
              <td><code onClick={() => onSelectEndpoint(e.source)}>{e.source}</code></td><td>→</td>
              <td><code onClick={() => onSelectEndpoint(e.target)}>{e.target}</code></td>
              <td>{e.kind}/{e.mapping}</td><td>{e.hops}</td><td className="muted">{e.via.map((v) => v.split(".").pop()).join(" › ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {trace.groups.length > 0 && (
        <div className="groups-list" data-testid="trace-groups">
          {trace.groups.map((g) => <div key={g.key}><code>{g.label}</code> <span className="muted">{g.count} endpoints</span></div>)}
        </div>
      )}
      {trace.notes.map((n) => <div key={n} className="muted">note: {n}</div>)}
      </div>}
    </div>
  );
}
