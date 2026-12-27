import { useEffect, useState } from "react";
import { sortFindings } from "../model";
import { TraceSchematic, type TraceActions } from "./TraceSchematic";
import type { Finding, SchEdge, TraceResult } from "../types";

function bitsFmt(lsb: number | null, w: number | null): string {
  if (lsb === null || w === null) return "";
  return w === 1 ? `[${lsb}]` : `[${lsb + w - 1}:${lsb}]`;
}

function downloadTraceCsv(name: string, rows: (string | number | null)[][]) {
  const esc = (v: string | number | null) => { const t = v === null ? "" : String(v); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
  const blob = new Blob([rows.map((r) => r.map(esc).join(",")).join("\n") + "\n"], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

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

export interface TraceRunParams {
  direction: string;
  collapse: boolean;
  resolved: boolean;
  depth: number;
  bits?: string;
  stop_at_ff?: boolean;
  ignore_clk_rst?: boolean;
}

export function Trace({ trace, error, onSelectEndpoint, onOpenInstance, onOpenSource, onPathFrom, actions, busy, traceParams, onRerun }: {
  trace: TraceResult | null;
  error: string | null;
  onSelectEndpoint: (p: string) => void;
  onOpenInstance?: (p: string) => void;
  onOpenSource?: (object: string) => void;
  onPathFrom?: (endpoint: string) => void;
  actions?: TraceActions;
  busy?: string | null;
  traceParams?: { bits?: string; stop_at_ff?: boolean; ignore_clk_rst?: boolean; depth?: number };
  onRerun?: (params: TraceRunParams) => void;
}) {
  const [view, setView] = useState<"both" | "schematic" | "table">("both");
  const [dir, setDir] = useState(trace?.direction ?? "loads");
  const [mode, setMode] = useState<"raw" | "collapsed" | "resolved">(
    trace?.mode === "resolved" ? "resolved" : trace?.mode === "collapsed" ? "collapsed" : "raw"
  );
  const [depth, setDepth] = useState<number>(traceParams?.depth ?? trace?.max_depth ?? 10);
  const [bits, setBits] = useState<string>(traceParams?.bits ?? "");
  const [stopAtFf, setStopAtFf] = useState<boolean>(!!traceParams?.stop_at_ff);
  const [ignoreClkRst, setIgnoreClkRst] = useState<boolean>(!!traceParams?.ignore_clk_rst);

  useEffect(() => {
    if (!trace) return;
    setDir(trace.direction);
    setMode(trace.mode === "resolved" ? "resolved" : trace.mode === "collapsed" ? "collapsed" : "raw");
    setDepth(traceParams?.depth ?? trace.max_depth ?? 10);
    setBits(traceParams?.bits ?? "");
    setStopAtFf(!!traceParams?.stop_at_ff);
    setIgnoreClkRst(!!traceParams?.ignore_clk_rst);
  }, [trace?.root, trace?.direction, trace?.mode, trace?.max_depth, traceParams?.bits, traceParams?.stop_at_ff, traceParams?.ignore_clk_rst, traceParams?.depth]);

  if (error) return <div className="err" data-testid="trace-error">{error}</div>;
  if (!trace) return <div className="empty">Select a port and press “Trace loads” or “Trace drivers”.</div>;

  const rerun = (over?: Partial<{ dir: string; mode: "raw" | "collapsed" | "resolved"; depth: number; bits: string; stopAtFf: boolean; ignoreClkRst: boolean }>) => {
    if (!onRerun) return;
    const d = over?.dir ?? dir;
    const m = over?.mode ?? mode;
    const dp = Math.max(1, Math.min(64, Number(over?.depth ?? depth) || 10));
    const b = (over?.bits ?? bits).trim();
    const sff = over?.stopAtFf ?? stopAtFf;
    const icr = over?.ignoreClkRst ?? ignoreClkRst;
    onRerun({
      direction: d,
      collapse: m === "collapsed",
      resolved: m === "resolved",
      depth: dp,
      bits: b || undefined,
      stop_at_ff: sff || undefined,
      ignore_clk_rst: icr || undefined,
    });
  };

  const exportCsv = () => {
    const safeName = (trace.root.split(".").pop() || "trace").replace(/[^A-Za-z0-9_.-]/g, "_");
    downloadTraceCsv(`${safeName}_${trace.direction}_trace.csv`, [
      ["source", "source_bits", "target", "target_bits", "kind", "mapping", "hops", "via"],
      ...trace.edges.map((e) => [
        e.source,
        bitsFmt(e.source_lsb, e.width),
        e.target,
        bitsFmt(e.target_lsb, e.target_width ?? e.width),
        e.kind,
        e.mapping,
        e.hops,
        e.via.join(" > "),
      ]),
    ]);
  };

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
      <div className="trace-controls" data-testid="trace-controls">
        {onRerun && (
          <>
            <label className="small">Dir
              <select data-testid="trace-dir" value={dir} onChange={(e) => { setDir(e.target.value); rerun({ dir: e.target.value }); }}>
                <option value="loads">loads</option>
                <option value="drivers">drivers</option>
                <option value="both">both</option>
              </select>
            </label>
            <label className="small">Mode
              <select data-testid="trace-mode" value={mode} onChange={(e) => { const m = e.target.value as "raw" | "collapsed" | "resolved"; setMode(m); rerun({ mode: m }); }}>
                <option value="raw">raw</option>
                <option value="collapsed">collapsed</option>
                <option value="resolved">resolved</option>
              </select>
            </label>
            <label className="small">Depth
              <input type="number" data-testid="trace-depth" min={1} max={64} style={{ width: 52 }} value={depth}
                     onChange={(e) => setDepth(Number(e.target.value) || 1)}
                     onKeyDown={(e) => { if (e.key === "Enter") rerun(); }} />
            </label>
            <label className="small">Bits
              <input data-testid="trace-bits" style={{ width: 78 }} placeholder="e.g. 7:0" value={bits}
                     onChange={(e) => setBits(e.target.value)}
                     onKeyDown={(e) => { if (e.key === "Enter") rerun(); }} />
            </label>
            <label className="small chk" title="Stop tracing at flip-flop boundaries">
              <input type="checkbox" data-testid="trace-stop-ff" checked={stopAtFf}
                     onChange={(e) => { setStopAtFf(e.target.checked); rerun({ stopAtFf: e.target.checked }); }} /> stop at FF
            </label>
            <label className="small chk" title="Skip clock and reset nets/ports">
              <input type="checkbox" data-testid="trace-ignore-clkrst" checked={ignoreClkRst}
                     onChange={(e) => { setIgnoreClkRst(e.target.checked); rerun({ ignoreClkRst: e.target.checked }); }} /> ignore clk/rst
            </label>
            <button className="small" data-testid="trace-rerun" onClick={() => rerun()}>Re-run</button>
          </>
        )}
        <button className="small" data-testid="trace-csv" style={{ marginLeft: "auto" }} onClick={exportCsv}>Export CSV</button>
      </div>
      {view !== "table" && <TraceSchematic trace={trace} onSelectEndpoint={onSelectEndpoint} onOpenInstance={onOpenInstance} onOpenSource={onOpenSource} onPathFrom={onPathFrom} actions={actions} busy={busy} />}
      {view !== "schematic" && <div className="trace-table">
      <table className="grid">
        <thead><tr><th>Source</th><th></th><th>Target</th><th>Kind</th><th title="Connection steps from the traced point (port bindings, assigns, logic); pass-through hierarchy levels hidden in the collapsed view are counted here">Hops</th><th>Skipped (pass-through)</th></tr></thead>
        <tbody>
          {trace.edges.map((e, i) => (
            <tr key={i} data-testid={`trace-edge-${i}`}>
              <td><code onClick={() => onSelectEndpoint(e.source)}>{e.source}{bitsFmt(e.source_lsb, e.width)}</code></td><td>→</td>
              <td><code onClick={() => onSelectEndpoint(e.target)}>{e.target}{bitsFmt(e.target_lsb, e.target_width ?? e.width)}</code></td>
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
