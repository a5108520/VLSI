import { useConnEdit } from "./ConnEdit";
import type { EditSpec } from "./SchematicEdit";
import { anyMatcher, isPattern, patternError, PATTERN_HELP } from "../pattern";
import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { api, localTime, reportUrl, type EcrRecord, type PathsResult } from "../api";
import { refLabel } from "./Ecr";
import { ChangeReports } from "./ReviewReport";
import type { CheckHelp, Finding, HierarchyRow, InstanceConnRow, InstanceConnectivity, InstanceDetail, PortInfo, Summary, TraceResult, Waiver, WaiversInfo } from "../types";
import type { FindingsPage, FindingsQuery, FindingsSummary } from "../types";
import { Icon } from "./Icons";
import { PathBrowser, relOrFullPath } from "./PathBrowser";

/* Engineer workbench views: command palette / quick open, design overview, port map, connection path finder,
   snapshot compare and the problems triage list. All of them read the real backend. */
/* eslint-disable @typescript-eslint/no-explicit-any */

// ------------------------------------------------------------------------------------------------ helpers
function fuzzy(q: string, s: string): number {
  // subsequence match; lower is better, -1 = no match. Contiguous runs and matches after '.' / '_' score better.
  if (!q) return 0;
  const a = q.toLowerCase(), b = s.toLowerCase();
  const sub = b.indexOf(a);
  if (sub >= 0) return sub + (b.length - a.length) * 0.01;
  let i = 0, score = 0, last = -1;
  for (let j = 0; j < b.length && i < a.length; j++) {
    if (b[j] === a[i]) {
      score += last === j - 1 ? 0 : (j - last) + (j > 0 && ".:_/[".includes(b[j - 1]) ? 0 : 3);
      last = j; i++;
    }
  }
  return i === a.length ? 100 + score : -1;
}

function downloadCsv(name: string, rows: (string | number | null)[][]) {
  const esc = (v: string | number | null) => { const t = v === null ? "" : String(v); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
  const blob = new Blob([rows.map((r) => r.map(esc).join(",")).join("\n") + "\n"], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function useSort<T>(rows: T[], init: keyof T, desc = false) {
  const [key, setKey] = useState<keyof T>(init);
  const [dsc, setDsc] = useState(desc);
  const sorted = useMemo(() => [...rows].sort((x, y) => {
    const a = x[key] as any, b = y[key] as any;
    const c = typeof a === "number" && typeof b === "number" ? a - b : String(a ?? "").localeCompare(String(b ?? ""), undefined, { numeric: true });
    return dsc ? -c : c;
  }), [rows, key, dsc]);
  const th = (k: keyof T, label: string, cls = "") => (
    <th className={`sortable ${cls}`} onClick={() => { if (k === key) setDsc(!dsc); else { setKey(k); setDsc(false); } }}>
      {label}{k === key ? (dsc ? " ▾" : " ▴") : ""}</th>);
  return { sorted, th };
}

// ------------------------------------------------------------------------------------------------ palette
export interface PaletteCommand { id: string; label: string; hint?: string; run: () => void; disabled?: boolean }
interface PItem { kind: "instance" | "file" | "command"; label: string; detail: string; run: () => void; score: number }

export function CommandPalette({ mode, onClose, commands, onOpenInstance, onOpenFile }: {
  mode: "quick" | "command"; onClose: () => void; commands: PaletteCommand[];
  onOpenInstance: (path: string) => void; onOpenFile: (rel: string) => void;
}) {
  const [q, setQ] = useState(mode === "command" ? ">" : "");
  const [sel, setSel] = useState(0);
  const [insts, setInsts] = useState<HierarchyRow[] | null>(null);
  const [files, setFiles] = useState<{ rel_path: string; language: string }[] | null>(null);
  const [searching, setSearching] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const seqRef = useRef(0);
  useEffect(() => { input.current?.focus(); }, []);
  const isCmd = q.startsWith(">");
  const term = (isCmd ? q.slice(1) : q).trim();
  useEffect(() => {
    if (isCmd || files !== null) return;
    api.files().then(setFiles).catch(() => setFiles([]));
  }, [isCmd, files]);
  useEffect(() => {
    if (isCmd) return;
    const n = ++seqRef.current;
    setSearching(true);
    const delay = term ? 150 : 0;
    const timer = window.setTimeout(() => {
      const req = term
        ? api.hierarchySearch(term, 120).then((r) => r.rows)
        : api.hierarchy(undefined, 2);
      req.then((rows) => { if (n === seqRef.current) { setInsts(rows); setSearching(false); } })
         .catch(() => { if (n === seqRef.current) { setInsts([]); setSearching(false); } });
    }, delay);
    return () => window.clearTimeout(timer);
  }, [isCmd, term]);
  const items = useMemo<PItem[]>(() => {
    const out: PItem[] = [];
    if (isCmd) {
      for (const c of commands) {
        if (c.disabled) continue;
        const s = fuzzy(term, c.label);
        if (s >= 0) out.push({ kind: "command", label: c.label, detail: c.hint ?? "", run: c.run, score: s });
      }
    } else {
      for (const r of insts ?? []) {
        const s = term ? fuzzy(term, `${r.path} ${r.definition}`) : 0;
        if (s >= 0) out.push({ kind: "instance", label: r.name, detail: `${r.path} · ${r.definition}`, run: () => onOpenInstance(r.path), score: s + 0.5 });
      }
      for (const f of files ?? []) {
        const s = fuzzy(term, f.rel_path);
        if (s >= 0) out.push({ kind: "file", label: f.rel_path.split("/").pop() ?? f.rel_path, detail: f.rel_path, run: () => onOpenFile(f.rel_path), score: s });
      }
    }
    return out.sort((a, b) => a.score - b.score).slice(0, 60);
  }, [isCmd, term, insts, files, commands, onOpenInstance, onOpenFile]);
  useEffect(() => setSel(0), [q]);
  const go = (it?: PItem) => { if (!it) return; onClose(); it.run(); };
  return (
    <div className="palette-bg" onMouseDown={onClose}>
      <div className="palette" data-testid="palette" onMouseDown={(e) => e.stopPropagation()}>
        <input ref={input} data-testid="palette-input" value={q} spellCheck={false}
               placeholder={isCmd ? "Type a command" : "Search instances and files by name — type > for commands"}
               onChange={(e) => setQ(e.target.value)}
               onKeyDown={(e) => {
                 if (e.key === "Escape") onClose();
                 else if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, items.length - 1)); }
                 else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
                 else if (e.key === "Enter") go(items[sel]);
               }} />
        <div className="palette-list">
          {!isCmd && searching && items.length === 0 && <div className="palette-empty">searching…</div>}
          {items.map((it, i) => (
            <div key={`${it.kind}:${it.detail}:${it.label}`} className={`palette-item ${i === sel ? "sel" : ""}`} data-testid="palette-item"
                 onMouseEnter={() => setSel(i)} onClick={() => go(it)}>
              <span className={`pk ${it.kind}`}><Icon name={it.kind === "file" ? "files" : it.kind === "instance" ? "hierarchy" : "chevronRight"} size={14} /></span>
              <span className="pl">{it.label}</span><span className="pd">{it.detail}</span>
            </div>))}
          {items.length === 0 && (!searching || isCmd) && <div className="palette-empty">No matches.</div>}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ overview
interface DefRow { name: string; kind: string; language: string; elaborated: boolean; instances: number; ports: number; issues: number; representative: string | null; file: string | null; line: number | null }

export function OverviewView({ summary, findings, onSelectInstance, onOpenFile, onFilterProblems, onShowSeverity }: {
  summary: Summary; findings: FindingsSummary | null; onSelectInstance: (path: string) => void;
  onOpenFile: (rel: string, line: number) => void; onFilterProblems: (text: string) => void;
  onShowSeverity?: (sev: "error" | "warning") => void;
}) {
  const [defs, setDefs] = useState<DefRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [rec, setRec] = useState<EcrRecord | null>(null);
  const [showRec, setShowRec] = useState(false);
  useEffect(() => { api.definitions().then(setDefs).catch((e) => setErr(e.message)); }, [summary.snapshot_id]);
  useEffect(() => { api.ecrRecord().then(setRec).catch(() => setRec(null)); }, [summary.snapshot_id]);
  const ecrOf = (file?: string | null) => (file && rec?.files[file]) || [];
  const shown = useMemo(() => { const m = anyMatcher(q); return defs.filter((d) => m([d.name, d.file])); }, [defs, q]);
  const { sorted, th } = useSort<DefRow>(shown, "instances", true);
  const byCheck = useMemo(() => {
    const m: Record<string, { title: string; sev: string; n: number }> = {};
    for (const c of findings?.by_check ?? []) if (c.active) m[c.check_id] = { title: c.title, sev: c.severity, n: c.active };
    return Object.entries(m).sort((a, b) => b[1].n - a[1].n);
  }, [findings]);
  const langs = useMemo(() => {
    const m: Record<string, number> = {};
    for (const d of defs) if (d.instances) m[d.language] = (m[d.language] ?? 0) + 1;
    return m;
  }, [defs]);
  const used = defs.filter((d) => d.instances > 0).length;
  const card = (label: string, value: string | number, sub?: string, cls = "", go?: () => void, tip?: string) => (
    <div className={`ov-card ${cls} ${go ? "click" : ""}`} onClick={go} title={tip} data-testid={go ? `ov-card-${label.toLowerCase()}` : undefined}>
      <div className="ov-val">{value}</div><div className="ov-label">{label}</div>{sub && <div className="ov-sub">{sub}</div>}</div>);
  const nErr = summary.issues.error ?? 0, nWarn = summary.issues.warning ?? 0;
  return (
    <div className="ov" data-testid="overview">
      <div className="ov-head"><h2>{summary.project}</h2><span className="muted">top <code>{summary.top}</code> · snapshot <code>{summary.snapshot_id}</code> · {summary.created_at}</span></div>
      <div className="ov-cards">
        {card("Instances", summary.counts.instances ?? 0)}
        {card("Modules in use", used, `${defs.length - used} unused · ${Object.entries(langs).map(([k, v]) => `${v} ${k}`).join(", ")}`)}
        {card("Ports / nets", summary.counts.endpoints ?? 0)}
        {card("Connections", summary.counts.edges ?? 0)}
        {card("Errors", nErr, nErr ? "click to list them" : undefined, nErr ? "bad" : "good",
          nErr && onShowSeverity ? () => onShowSeverity("error") : undefined, "List the errors in the Problems panel (bottom); click one to see why and jump to the RTL")}
        {card("Warnings", nWarn, `${summary.issues.note ?? 0} notes`, nWarn ? "warnc" : "",
          nWarn && onShowSeverity ? () => onShowSeverity("warning") : undefined, "List the warnings in the Problems panel (bottom)")}
        {card("Compile", summary.compile_pass ? "PASS" : "FAIL", undefined, summary.compile_pass ? "good" : "bad")}
        {rec && card("Changes", rec.counts.change_sets, `${rec.counts.refs} ECR(s)` + (rec.counts.without_ref ? ` · ${rec.counts.without_ref} without ECR` : ""),
          rec.counts.without_ref ? "warnc" : "", () => setShowRec((v) => !v), "Applied changes and their ECR numbers: the change reports (ECR record, review report, equivalence)")}
      </div>
      {showRec && <ChangeReports onClose={() => setShowRec(false)} />}
      {err && <div className="err">{err}</div>}
      <div className="ov-split">
        <section>
          <div className="ov-sec"><b>Modules</b> <span className="muted">{shown.length} of {defs.length}</span>
            <input className={`ov-filter ${patternError(q) ? "bad" : ""}`} data-testid="ov-filter" placeholder="filter modules / files (glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
            <button onClick={() => downloadCsv("modules.csv", [["module", "kind", "language", "instances", "ports", "issues", "file", "line"], ...sorted.map((d) => [d.name, d.kind, d.language, d.instances, d.ports, d.issues, d.file, d.line])])}>CSV</button></div>
          <div className="ov-table"><table className="grid" data-testid="ov-defs">
            <thead><tr>{th("name", "Module")}{th("kind", "Kind")}{th("language", "Lang")}{th("instances", "Instances", "num")}{th("ports", "Ports", "num")}{th("issues", "Issues", "num")}<th title="ECR numbers of the changes applied to this module's file">ECR</th>{th("file", "Source")}</tr></thead>
            <tbody>{sorted.map((d) => (
              <tr key={d.name} data-testid={`ov-def-${d.name}`} className={d.instances ? "" : "dim"}>
                <td>{d.representative ? <a onClick={() => onSelectInstance(d.representative!)} title={`go to ${d.representative}`}>{d.name}</a> : d.name}</td>
                <td>{d.kind.replace("SV_", "").replace("VHDL_", "VHDL ").toLowerCase()}</td><td>{d.language === "vhdl" ? "VHDL" : "SV"}</td>
                <td className="num">{d.instances}</td><td className="num">{d.ports}</td>
                <td className="num">{d.issues ? <a onClick={() => onFilterProblems(d.name)}>{d.issues}</a> : ""}</td>
                <td data-testid={`ov-ecr-${d.name}`}>{ecrOf(d.file).map((k) => <span key={k} className={`ecr-tag${k.startsWith("(") ? " none" : ""}`} title={k}>{k.startsWith("(") ? "no ECR" : refLabel(k)}</span>)}</td>
                <td>{d.file ? <a onClick={() => onOpenFile(d.file!, d.line ?? 1)}><code>{d.file}:{d.line}</code></a> : <span className="muted">—</span>}</td>
              </tr>))}</tbody></table></div>
        </section>
        <section>
          <div className="ov-sec"><b>Findings by check</b></div>
          <div className="ov-table"><table className="grid" data-testid="ov-checks"><thead><tr><th>Check</th><th>Title</th><th className="num">Count</th></tr></thead>
            <tbody>{byCheck.map(([id, v]) => (
              <tr key={id} onClick={() => onFilterProblems(id)} className="click"><td><span className={`sev ${v.sev}`}>{id}</span></td><td>{v.title}</td><td className="num">{v.n}</td></tr>))}
              {!byCheck.length && <tr><td colSpan={3} className="muted">No findings.</td></tr>}</tbody></table></div>
        </section>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ port map
interface PortRow { name: string; group: string; direction: string; width: number | null; type: string; expression: string; drivers: number; loads: number; status: string }

function portStatus(p: PortInfo): string {
  if (p.direction === "input" && !p.connected) return "unconnected";
  if (p.direction === "output" && p.loads === 0) return "unloaded";
  if (p.fully_driven === false) return "partially driven";
  return "ok";
}

export function PortMapView({ path, onSelectEndpoint, onTrace, onOpenSource, onEditConnections }: {
  onEditConnections?: (instance: string) => void;
  path: string; onSelectEndpoint: (p: string) => void; onOpenSource: (o: string) => void;
  onTrace: (endpoint: string, direction: string, collapse: boolean, resolved: boolean) => void;
}) {
  const [d, setD] = useState<InstanceDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [dir, setDir] = useState("all");
  const [st, setSt] = useState("all");
  useEffect(() => { setD(null); api.instance(path).then(setD).catch((e) => setErr(e.message)); }, [path]);
  const rows = useMemo<PortRow[]>(() => (d?.port_groups ?? []).flatMap((g) => g.ports.map((p) => ({
    name: p.name, group: g.group, direction: p.direction, width: p.width, type: p.type_text, expression: p.expression ?? "",
    drivers: p.drivers, loads: p.loads, status: portStatus(p),
  }))), [d]);
  const pm = anyMatcher(q);
  const shown = rows.filter((r) => pm([r.name, r.expression])
    && (dir === "all" || r.direction === dir) && (st === "all" || (st === "issues" ? r.status !== "ok" : r.status === st)));
  const { sorted, th } = useSort<PortRow>(shown, "name");
  if (err) return <div className="err">{err}</div>;
  if (!d) return <div className="empty">loading {path}…</div>;
  const nIssues = rows.filter((r) => r.status !== "ok").length;
  return (
    <div className="pm" data-testid="portmap">
      <div className="pm-head">
        <b>{d.name}</b> <span className="muted">{d.definition} · <code>{path}</code></span>
        <span className="pm-count" data-testid="pm-count">{shown.length} of {rows.length} ports{nIssues ? ` · ${nIssues} need attention` : ""}</span>
      </div>
      <div className="pm-bar">
        <input data-testid="pm-filter" className={patternError(q) ? "bad" : ""} placeholder="filter port / connection (glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
        <select data-testid="pm-dir" value={dir} onChange={(e) => setDir(e.target.value)}>
          <option value="all">all directions</option><option value="input">input</option><option value="output">output</option><option value="inout">inout</option></select>
        <select data-testid="pm-status" value={st} onChange={(e) => setSt(e.target.value)}>
          <option value="all">all</option><option value="issues">needs attention</option><option value="unconnected">unconnected</option>
          <option value="unloaded">unloaded</option><option value="partially driven">partially driven</option></select>
        <button data-testid="pm-csv" onClick={() => downloadCsv(`${d.name}_ports.csv`, [["port", "group", "direction", "width", "type", "connection", "drivers", "loads", "status"],
          ...sorted.map((r) => [r.name, r.group, r.direction, r.width, r.type, r.expression, r.drivers, r.loads, r.status])])}>Export CSV</button>
        <button onClick={() => onOpenSource(path)}>Open RTL</button>
        {onEditConnections && <button data-testid="pm-edit" title="Reconnect, disconnect or split these ports in the Connectivity tab" onClick={() => onEditConnections(path)}>Edit connections</button>}
      </div>
      <div className="pm-table"><table className="grid">
        <thead><tr>{th("name", "Port")}{th("group", "Group")}{th("direction", "Dir")}{th("width", "Width", "num")}{th("expression", "Connected to")}{th("drivers", "Drv", "num")}{th("loads", "Loads", "num")}{th("status", "Status")}<th /></tr></thead>
        <tbody>{sorted.map((r) => (
          <tr key={r.name} data-testid={`pm-row-${r.name}`} className={`click ${r.status === "ok" ? "" : "attn"}`} onClick={() => onSelectEndpoint(`${path}.${r.name}`)}>
            <td><code>{r.name}</code></td><td className="muted">{r.group}</td><td className={`dir ${r.direction}`}>{r.direction}</td>
            <td className="num">{r.width ?? "?"}</td><td><code>{r.expression || (r.direction === "input" ? "—" : "")}</code></td>
            <td className="num">{r.drivers}</td><td className="num">{r.loads}</td>
            <td><span className={`st ${r.status.replace(" ", "-")}`}>{r.status}</span></td>
            <td className="row-act" onClick={(e) => e.stopPropagation()}>
              <button title="Trace drivers" onClick={() => onTrace(`${path}.${r.name}`, "drivers", true, false)}>◀</button>
              <button title="Trace loads" onClick={() => onTrace(`${path}.${r.name}`, "loads", true, false)}>▶</button>
            </td>
          </tr>))}</tbody></table></div>
    </div>
  );
}

const CLK_RST_RX = /(^|_)(clk|clock|rst|reset|arst|srst|por)(_|$|\d)/i;
const DFT_RX = /(^|_)(dft|scan|mbist|bist|jtag|tck|tms|tdi|tdo|trst|test_?mode|test_?en|atpg)(_|$|\d)/i;

const CONN_PAGE_INIT = 200;
const CONN_PAGE_STEP = 500;
const EMPTY_CONN_ROWS: InstanceConnRow[] = [];

// ------------------------------------------------------------------------------------------------ instance connectivity
export function InstanceConnectivityView({ path, onSelectEndpoint, onSelectInstance, onOpenConnectivity, onTrace, onOpenSource, onEdit }: {
  onEdit?: (spec: EditSpec) => void;
  path: string;
  onSelectEndpoint: (p: string) => void;
  onSelectInstance: (p: string) => void;
  onOpenConnectivity: (p: string) => void;
  onTrace: (endpoint: string, direction: string, collapse: boolean, resolved: boolean) => void;
  onOpenSource: (o: string) => void;
}) {
  const [mode, setMode] = useState<"resolved" | "direct">("resolved");
  const [data, setData] = useState<InstanceConnectivity | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reloading, setReloading] = useState(false);
  const [loadAll, setLoadAll] = useState(false);
  const [q, setQ] = useState("");
  const [dir, setDir] = useState("all");
  const [peerKind, setPeerKind] = useState("all");
  const [hideClkRst, setHideClkRst] = useState(false);
  const [hideDft, setHideDft] = useState(false);
  const [peerFilter, setPeerFilter] = useState<string | null>(null);
  const [showUnconn, setShowUnconn] = useState(true);
  const [rowLimit, setRowLimit] = useState(CONN_PAGE_INIT);
  const prevScopeRef = useRef("");
  const ce = useConnEdit(path, onEdit);
  const [jump, setJump] = useState("");

  useEffect(() => {
    const scopeKey = `${path}#${mode}`;
    if (prevScopeRef.current !== scopeKey) {
      prevScopeRef.current = scopeKey;
      setData(null);
      setPeerFilter(null);
      setRowLimit(CONN_PAGE_INIT);
      if (loadAll) {
        setLoadAll(false);
        return; // re-run effect with loadAll=false
      }
    }
    let cancel = false;
    setErr(null);
    setReloading(true);
    const opts = {
      ...(loadAll ? { max_rows: 0, max_peers_per_port: 0 } : {}),
      ...(hideClkRst ? { ignore_clk_rst: true } : {}),
    };
    api.instanceConnectivity(path, mode, opts)
      .then((res) => { if (!cancel) setData(res); })
      .catch((e) => { if (!cancel) setErr(e.message); })
      .finally(() => { if (!cancel) setReloading(false); });
    return () => { cancel = true; };
  }, [path, mode, loadAll, hideClkRst]);

  const rows = data?.rows ?? EMPTY_CONN_ROWS;
  const qDeferred = useDeferredValue(q);
  const pm = useMemo(() => anyMatcher(qDeferred), [qDeferred]);
  const shown = useMemo(() => rows.filter((r) =>
    (showUnconn || r.peer_kind !== "unconnected")
    && (peerKind === "all" || r.peer_kind === peerKind)
    && (!hideClkRst || (!CLK_RST_RX.test(r.target_port) && !CLK_RST_RX.test(r.net || "")))
    && (!hideDft || (!DFT_RX.test(r.target_port) && !DFT_RX.test(r.net || "")))
    && (!peerFilter || `${r.peer_kind}:${r.peer_instance}` === peerFilter)
    && (dir === "all" || (dir === "inout" ? (r.target_direction === "inout" || r.link_direction === "inout") : r.link_direction === dir))
    && pm([r.target_port, r.net, r.expression, r.from_instance, r.from_port, r.to_instance, r.to_port, r.peer_definition, r.mapping, r.target_range, r.peer_range])
  ), [rows, showUnconn, peerKind, hideClkRst, hideDft, peerFilter, dir, pm]);
  const { sorted, th } = useSort<InstanceConnRow>(shown, "target_port");
  useEffect(() => setRowLimit(CONN_PAGE_INIT), [path, mode, sorted]);

  const connectedLinks = useMemo(
    () => rows.reduce((acc, r) => acc + (r.peer_kind !== "unconnected" ? 1 : 0), 0),
    [rows],
  );
  const peerChips = useMemo(
    () => (data?.peers ?? []).map((p, i) => ({
      key: `${p.kind}:${p.instance}`,
      idx: i,
      label: p.instance === "<const>" ? "<const>" : p.instance.split(".").pop() || p.instance,
      title: `${p.instance}${p.definition ? ` (${p.definition})` : ""} — ports: ${p.ports.join(", ")}`,
      peer: p,
    })),
    [data?.peers],
  );
  const visibleRows = useMemo(() => sorted.slice(0, rowLimit), [sorted, rowLimit]);

  if (err) return <div className="err">{err}</div>;
  if (!data) return <div className="empty">loading connectivity for {path}…</div>;
  const truncPorts = data.truncated_ports ?? [];
  const isTruncated = !!(data.truncated || data.rows_truncated || truncPorts.length > 0);
  return (
    <div className="ic" data-testid="inst-connectivity">
      <datalist id="ce-instances">{ce.instances.map((p) => <option key={p} value={p} />)}</datalist>
      <input aria-label="Other instance" list="ce-instances" placeholder="open another instance: name or path, then Enter" value={jump} style={{ minWidth: 340 }}
             onChange={(e) => setJump(e.target.value)} onKeyDown={(e) => {
               if (e.key !== "Enter") return;
               const same = ce.instances.filter((p) => p === jump || p.endsWith(`.${jump}`));
               if (same.length === 1) { setJump(""); onOpenConnectivity(same[0]); }
             }} />
      <div className="pm-head">
        <b>{data.name}</b> <span className="muted">{data.definition} · <code>{path}</code></span>
        <span className="pm-count" data-testid="ic-summary">
          {data.peer_count} connected peer{data.peer_count === 1 ? "" : "s"} · {connectedLinks} link{connectedLinks === 1 ? "" : "s"} ({shown.length} shown)
          {data.skipped_clk_rst ? ` · ${data.skipped_clk_rst} clk/rst skipped` : ""}
        </span>
        {isTruncated && <span className="badge warning" data-testid="ic-truncated" title="Result hit the server row/fanout limit; some links may be omitted">truncated</span>}
      </div>
      {isTruncated && (
        <div className="ic-trunc-banner" data-testid="conn-truncated-banner">
          <span>
            <b>High-fanout connectivity capped</b>
            {truncPorts.length > 0 && (
              <>
                {" · capped port"}{truncPorts.length === 1 ? "" : "s"}:{" "}
                {truncPorts.slice(0, 6).map((tp, idx) => (
                  <span key={tp.port}>
                    {idx > 0 ? ", " : ""}
                    <code>{tp.port}</code> ({tp.shown}/{tp.limit})
                  </span>
                ))}
                {truncPorts.length > 6 ? ` +${truncPorts.length - 6} more` : ""}
              </>
            )}
            {data.rows_truncated && ` · row limit (${data.max_rows ?? rows.length}) reached`}
          </span>
          <span className="ic-trunc-acts">
            {!hideClkRst && (
              <button data-testid="conn-hide-clkrst" disabled={reloading} onClick={() => setHideClkRst(true)}>
                Hide Clk/Rst
              </button>
            )}
            {!loadAll && (
              <button data-testid="conn-load-all" disabled={reloading} onClick={() => setLoadAll(true)}>
                {reloading ? "Loading…" : "Load all rows"}
              </button>
            )}
          </span>
        </div>
      )}
      <div className="pm-bar">
        <input data-testid="ic-filter" className={patternError(q) ? "bad" : ""} placeholder="filter port / net / instance (glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
        <select data-testid="ic-dir" value={dir} onChange={(e) => setDir(e.target.value)}>
          <option value="all">all directions</option><option value="in">incoming</option><option value="out">outgoing</option><option value="inout">inout</option>
        </select>
        <select data-testid="ic-peerkind" value={peerKind} onChange={(e) => setPeerKind(e.target.value)}>
          <option value="all">all peer kinds</option>
          <option value="instance">instance</option>
          <option value="top_port">top port</option>
          <option value="constant">constant</option>
          <option value="logic">logic</option>
          <option value="unconnected">unconnected</option>
        </select>
        <label className="small"><input type="checkbox" data-testid="ic-unconn" checked={showUnconn} onChange={(e) => setShowUnconn(e.target.checked)} /> show unconnected</label>
        <label className="small" title="Hide clock and reset ports/nets (also skips clk/rst fanout on the server)"><input type="checkbox" data-testid="ic-hide-clkrst" checked={hideClkRst} onChange={(e) => setHideClkRst(e.target.checked)} /> hide Clk/Rst</label>
        <label className="small" title="Hide DFT / scan / BIST / JTAG ports/nets"><input type="checkbox" data-testid="ic-hide-dft" checked={hideDft} onChange={(e) => setHideDft(e.target.checked)} /> hide DFT</label>
        <span className="seg">
          <button data-testid="ic-mode-resolved" className={mode === "resolved" ? "on" : ""} title="Trace through transparent pass-through hierarchy to the real connected cell ports" onClick={() => setMode("resolved")}>Resolved</button>
          <button data-testid="ic-mode-direct" className={mode === "direct" ? "on" : ""} title="Stop at immediate sibling or parent ports" onClick={() => setMode("direct")}>Direct</button>
        </span>
        <button data-testid="ic-csv" onClick={() => downloadCsv(`${data.name}_connectivity_${mode}.csv`, [
          ["target_port", "target_range", "target_direction", "link_direction", "width", "net", "expression", "from_instance", "from_port", "to_instance", "to_port", "peer_range", "peer_kind", "peer_definition", "mapping", "hops", "via"],
          ...sorted.map((r) => [r.target_port, r.target_range ?? "", r.target_direction, r.link_direction, r.width, r.net, r.expression, r.from_instance, r.from_port, r.to_instance, r.to_port, r.peer_range ?? "", r.peer_kind, r.peer_definition, r.mapping, r.hops, r.via.join(" > ")]),
        ])}>Export CSV</button>
        <button onClick={() => onOpenSource(path)}>Open RTL</button>
      </div>
      {ce.bar}
      {peerChips.length > 0 && (
        <div className="ic-peers" data-testid="ic-peers">
          <button className={`ic-chip${peerFilter === null ? " on" : ""}`} data-testid="ic-peer-all" onClick={() => setPeerFilter(null)}>
            All ({connectedLinks})
          </button>
          {peerChips.map(({ key, idx, label, title, peer: p }) => (
            <button key={key} className={`ic-chip${peerFilter === key ? " on" : ""}`} data-testid={`ic-peer-${idx}`}
              title={title}
              onClick={() => setPeerFilter(peerFilter === key ? null : key)}>
              <code>{label}</code>
              {p.definition && <span className="muted">{p.definition}</span>}
              <span className="muted">{p.in_count}↓ {p.out_count}↑</span>
            </button>
          ))}
        </div>
      )}
      <div className="ic-table">
        <table className="grid" data-testid="ic-table">
          <thead>
            <tr>
              {th("target_port", "Target Port")}
              {th("target_range", "Target Bits")}
              {th("link_direction", "Dir")}
              {th("width", "Width", "num")}
              {th("net", "Net")}
              {th("from_instance", "From (Instance : Port)")}
              {th("to_instance", "To (Instance : Port)")}
              {th("peer_range", "Peer Bits")}
              {th("mapping", "Mapping")}
              {th("peer_definition", "Peer Cell")}
              {th("hops", "Hops", "num")}
              <th />
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((r, i) => {
              const canOpenPeer = (r.peer_kind === "instance" || r.peer_kind === "top_port") && !!r.peer_instance && r.peer_instance !== path;
              return (
                <tr key={`${r.target_port}:${r.link_direction}:${r.net}:${r.peer_kind}:${r.peer_instance}:${r.peer_port}:${r.target_range ?? ""}:${r.peer_range ?? ""}:${i}`} data-testid={`ic-row-${i}`}
                    className={r.peer_kind === "unconnected" ? "attn" : ""}>
                  <td><code className="click" onClick={() => onSelectEndpoint(`${path}.${r.target_port}`)}>{r.target_port}</code></td>
                  <td className="muted"><code>{r.target_range || ""}</code></td>
                  <td className={`dir ${r.target_direction}`}>{r.link_direction}</td>
                  <td className="num">{r.width ?? "?"}</td>
                  <td className={ce.changed(r.target_port) ? "attn" : ""}>{ce.net(r.target_port, r.net || r.expression || "") ?? <code>{r.net || r.expression || "\u2014"}</code>}</td>
                  <td>
                    {r.from_instance ? (
                      <>
                        {r.from_instance !== "<const>" ? (
                          <a onClick={() => onSelectInstance(r.from_instance)}><code>{r.from_instance}</code></a>
                        ) : <code>&lt;const&gt;</code>}
                        {r.from_port ? <> : <code>{r.from_port}</code></> : null}
                      </>
                    ) : <span className="muted">—</span>}
                  </td>
                  <td>
                    {r.to_instance ? (
                      <>
                        {r.to_instance !== "<const>" ? (
                          <a onClick={() => onSelectInstance(r.to_instance)}><code>{r.to_instance}</code></a>
                        ) : <code>&lt;const&gt;</code>}
                        {r.to_port ? <> : <code>{r.to_port}</code></> : null}
                      </>
                    ) : <span className="muted">—</span>}
                  </td>
                  <td className="muted"><code>{r.peer_range || ""}</code></td>
                  <td className="muted small">{r.mapping && r.mapping !== "DIRECT" ? r.mapping.toLowerCase().replace(/_/g, " ") : r.mapping || ""}</td>
                  <td className="muted">{r.peer_kind === "unconnected" ? "unconnected" : r.peer_definition || r.peer_kind}</td>
                  <td className="num" title={r.via.length ? r.via.join(" › ") : undefined}>{r.hops || ""}</td>
                  <td className="row-act">
                    <button title="Trace drivers" onClick={() => onTrace(`${path}.${r.target_port}`, "drivers", true, mode === "resolved")}>◀</button>
                    <button title="Trace loads" onClick={() => onTrace(`${path}.${r.target_port}`, "loads", true, mode === "resolved")}>▶</button>
                    {ce.split(r.target_port)}{ce.disconnect(r.target_port)}
                    {canOpenPeer && <button title={`Open connectivity table for ${r.peer_instance}`} onClick={() => onOpenConnectivity(r.peer_instance)}>⇄</button>}
                  </td>
                </tr>
              );
            })}
            {!sorted.length && <tr><td colSpan={12} className="muted">No connections match the filter.</td></tr>}
          </tbody>
        </table>
        {sorted.length > visibleRows.length && (
          <div className="tbl-pager" data-testid="conn-pager">
            <span>Showing {visibleRows.length} of {sorted.length} rows</span>
            <button data-testid="conn-show-more" onClick={() => setRowLimit((n) => n + CONN_PAGE_STEP)}>
              Show +{Math.min(CONN_PAGE_STEP, sorted.length - visibleRows.length)}
            </button>
            <button data-testid="conn-show-all" onClick={() => setRowLimit(sorted.length)}>
              Show all ({sorted.length})
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ path finder
export function PathFinderView({ from, scope, onShow, onOpenTrace, onSelectEndpoint }: {
  from: string;
  scope?: string | null;
  onShow: (t: TraceResult) => void;
  onOpenTrace?: (t: TraceResult) => void;
  onSelectEndpoint: (p: string) => void;
}) {
  const [src, setSrc] = useState(from);
  const [dst, setDst] = useState("");
  const [mode, setMode] = useState<"resolved" | "direct">("resolved");
  const [maxDepth, setMaxDepth] = useState(64);
  const [maxPaths, setMaxPaths] = useState(1);
  const [res, setRes] = useState<TraceResult | null>(null);
  const [kPick, setKPick] = useState(0);
  const [many, setMany] = useState<PathsResult | null>(null);
  const [pick, setPick] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [scopeEps, setScopeEps] = useState<string[]>([]);
  const [queryEps, setQueryEps] = useState<string[]>([]);
  useEffect(() => { if (from) setSrc(from); }, [from]);

  // Endpoint autocomplete suggestions from current scope
  useEffect(() => {
    if (!scope) { setScopeEps([]); return; }
    let live = true;
    api.search(`kind:signal scope:${scope}`).then((r) => {
      if (!live) return;
      const ps = ((r?.hits ?? []) as { path?: string }[]).map((h) => h.path).filter((p): p is string => !!p);
      setScopeEps(ps.slice(0, 150));
    }).catch(() => { if (live) setScopeEps([]); });
    return () => { live = false; };
  }, [scope]);

  // Dynamic autocomplete suggestions from typed src/dst fragment
  const [activeInput, setActiveInput] = useState("");
  useEffect(() => {
    const raw = activeInput.trim();
    if (raw.length < 2 || isPattern(raw)) { setQueryEps([]); return; }
    const leaf = raw.includes(".") ? raw.slice(raw.lastIndexOf(".") + 1) : raw;
    if (leaf.length < 2) return;
    let live = true;
    const t = setTimeout(() => {
      api.search(`kind:signal name:*${leaf}*`).then((r) => {
        if (!live) return;
        const ps = ((r?.hits ?? []) as { path?: string }[]).map((h) => h.path).filter((p): p is string => !!p);
        setQueryEps(ps.slice(0, 100));
      }).catch(() => { if (live) setQueryEps([]); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [activeInput]);

  const epSuggestions = useMemo(() => Array.from(new Set([...scopeEps, ...queryEps])).slice(0, 200), [scopeEps, queryEps]);

  const find = () => {
    setBusy(true); setErr(null); setRes(null); setMany(null); setPick(0); setKPick(0);
    const s = src.trim(), d = dst.trim();
    const depth = Math.max(1, Math.min(256, Number(maxDepth) || 64));
    const k = Math.max(1, Math.min(50, Number(maxPaths) || 1));
    // a glob / regex on either side: the shortest path of EVERY matching (source, destination) pair
    (isPattern(s) || isPattern(d)
      ? api.paths(s, d, { mode, max_depth: depth }).then((r) => { setMany(r); setRes(r.paths[0] ?? null); })
      : api.path(s, d, { mode, max_depth: depth, max_paths: k }).then((r) => { setRes(r); setKPick(0); })
    ).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const bits = (lsb: number | null, w: number | null) => (lsb === null || w === null ? "" : w === 1 ? `[${lsb}]` : `[${lsb + w - 1}:${lsb}]`);

  const kPaths = !many && res?.paths && res.paths.length > 1 ? res.paths : null;
  const activeRes = kPaths ? (kPaths[kPick] ?? res) : res;

  const exportPathCsv = (pathsToExport: TraceResult[], filename: string) => {
    const out: (string | number | null)[][] = [["path_index", "hop", "from", "from_bits", "to", "to_bits", "kind", "mapping", "hops"]];
    pathsToExport.forEach((p, pi) => {
      p.edges.forEach((e, hi) => {
        out.push([pi + 1, hi + 1, e.source, bits(e.source_lsb, e.width), e.target, bits(e.target_lsb, e.target_width ?? e.width), e.kind, e.mapping, e.hops]);
      });
    });
    downloadCsv(filename, out);
  };

  return (
    <div className="pf" data-testid="pathfinder">
      <datalist id="pf-endpoints">{epSuggestions.map((ep) => <option key={ep} value={ep} />)}</datalist>
      <div className="pf-bar">
        <label>From</label><input data-testid="pf-from" list="pf-endpoints" value={src} placeholder="soc_top.dft_en  or  soc_top.u_cpu.m_*" title={PATTERN_HELP}
                                   onChange={(e) => { setSrc(e.target.value); setActiveInput(e.target.value); }} />
        <button title="swap" onClick={() => { setSrc(dst); setDst(src); }}>⇄</button>
        <label>To</label><input data-testid="pf-to" list="pf-endpoints" value={dst} placeholder="soc_top.u_x.port  or  soc_top.**.scan_*  or  re:irq" title={PATTERN_HELP}
                                 onChange={(e) => { setDst(e.target.value); setActiveInput(e.target.value); }}
                                 onKeyDown={(e) => { if (e.key === "Enter") find(); }} />
        <button className="primary" data-testid="pf-go" disabled={busy || !src.trim() || !dst.trim()} onClick={find}>{busy ? "Searching…" : "Find path"}</button>
      </div>
      <div className="pf-bar pf-opts small">
        <label>Mode
          <select data-testid="pf-mode" value={mode} onChange={(e) => setMode(e.target.value as "resolved" | "direct")}>
            <option value="resolved">Through logic (resolved)</option>
            <option value="direct">Wire / port only (direct)</option>
          </select>
        </label>
        <label title="Maximum hop depth (1..256)">Max depth
          <input data-testid="pf-max-depth" type="number" min={1} max={256} style={{ width: 62 }} value={maxDepth}
                 onChange={(e) => setMaxDepth(Math.max(1, Math.min(256, Number(e.target.value) || 1)))} />
        </label>
        <label title="Maximum K-shortest paths to find between literal endpoints (1..50)">Max paths
          <input data-testid="pf-max-paths" type="number" min={1} max={50} style={{ width: 54 }} value={maxPaths}
                 onChange={(e) => setMaxPaths(Math.max(1, Math.min(50, Number(e.target.value) || 1)))} />
        </label>
      </div>
      <div className="muted small pf-help">Shortest chain of connections from one port / net to another across the hierarchy (through port bindings, assignments and logic).
        <b>Hops</b> = connection steps (port binding, assign, logic) along the path. Either side may be a pattern — glob <code>*</code> (one level) <code>**</code> (any levels) <code>?</code>, or regex <code>re:…</code> / <code>/…/</code> — then every matching pair is searched.</div>
      {err && <div className="err" data-testid="pf-error">{err}</div>}
      {many && (
        <div className="pf-many" data-testid="pf-many">
          <div className="pf-sum">
            <span><b>{many.found}</b> path{many.found === 1 ? "" : "s"} · {many.sources} source{many.sources === 1 ? "" : "s"}{many.sources_truncated ? "+" : ""} × {many.destinations} destination{many.destinations === 1 ? "" : "s"}{many.destinations_truncated ? "+" : ""} · {many.unconnected_pairs} pair(s) not connected{many.truncated ? " · list truncated" : ""}</span>
            {many.paths.length > 0 && (
              <button className="small" data-testid="pf-csv-all" onClick={() => exportPathCsv(many.paths, "paths.csv")}>Export all CSV</button>
            )}
          </div>
          {many.paths.length > 0 && <div className="xtable pf-list"><table className="grid"><thead><tr><th>Source</th><th /><th>Destination</th><th className="num" title="A hop is one connection step: a port binding (a net into / out of an instance port), an assign, or a pass through logic. Fewer hops = a more direct connection.">Hops</th></tr></thead>
            <tbody>{many.paths.map((p, i) => (
              <tr key={i} data-testid={`pf-path-${i}`} className={`click ${i === pick ? "on" : ""}`} onClick={() => { setPick(i); setRes(p); }}>
                <td><code>{p.root}</code></td><td>→</td><td><code>{p.edges.length ? p.edges[p.edges.length - 1].target : p.root}</code></td><td className="num">{p.edges.length}</td>
              </tr>))}</tbody></table></div>}
        </div>)}
      {many && !many.paths.length && <div className="xnote warn" data-testid="pf-none">No connection between any matching pair.</div>}
      {kPaths && (
        <div className="pf-many" data-testid="pf-kpaths">
          <div className="pf-sum">
            <span><b>{kPaths.length}</b> simple paths found (shortest first)</span>
            <button className="small" data-testid="pf-csv-all" onClick={() => exportPathCsv(kPaths, "k_paths.csv")}>Export all {kPaths.length} CSV</button>
          </div>
          <div className="xtable pf-list"><table className="grid"><thead><tr><th className="num">#</th><th>Via</th><th className="num">Hops</th></tr></thead>
            <tbody>{kPaths.map((p, i) => (
              <tr key={i} data-testid={`pf-kpath-${i}`} className={`click ${i === kPick ? "on" : ""}`} onClick={() => setKPick(i)}>
                <td className="num">{i + 1}</td>
                <td className="muted small"><code>{p.edges.map((e) => e.source.split(".").slice(-2).join(".")).concat(p.edges.length ? [p.edges[p.edges.length - 1].target.split(".").slice(-2).join(".")] : []).join(" → ")}</code></td>
                <td className="num">{p.edges.length}</td>
              </tr>))}</tbody></table></div>
        </div>
      )}
      {activeRes && (
        <div data-testid="pf-result">
          {activeRes.edges.length === 0 ? <div className="xnote warn">{activeRes.notes.join(" ") || "No connection between these two points."}</div> : (
            <>
              <div className="pf-sum" title="A hop is one connection step: a port binding (a net into / out of an instance port), an assign, or a pass through logic. Fewer hops = a more direct connection.">
                <span><b>{activeRes.edges.length}</b> hop{activeRes.edges.length > 1 ? "s" : ""} · {new Set(activeRes.edges.map((e) => e.target.split(".").slice(0, -1).join("."))).size} instance(s) crossed</span>
                <span className="pf-sum-acts">
                  <button data-testid="pf-csv" onClick={() => exportPathCsv([activeRes], "path.csv")}>Export CSV</button>
                  {onOpenTrace && <button data-testid="pf-open-trace" onClick={() => onOpenTrace(activeRes)}>Open in Trace schematic</button>}
                  <button data-testid="pf-show" onClick={() => onShow(activeRes)}>Highlight on schematic</button>
                </span>
              </div>
              <table className="grid"><thead><tr><th className="num">#</th><th>From</th><th /><th>To</th><th>Kind</th></tr></thead>
                <tbody>{activeRes.edges.map((e, i) => (
                  <tr key={i} data-testid={`pf-hop-${i}`}>
                    <td className="num">{i + 1}</td>
                    <td><a onClick={() => onSelectEndpoint(e.source)}><code>{e.source}{bits(e.source_lsb, e.width)}</code></a></td><td>→</td>
                    <td><a onClick={() => onSelectEndpoint(e.target)}><code>{e.target}{bits(e.target_lsb, e.target_width ?? e.width)}</code></a></td>
                    <td className="muted">{e.kind.toLowerCase().replace(/_/g, " ")}{e.mapping && e.mapping !== "DIRECT" ? ` · ${e.mapping.toLowerCase()}` : ""}</td>
                  </tr>))}</tbody></table>
            </>)}
        </div>)}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ snapshot compare
const SECTIONS: [string, string][] = [
  ["instances_added", "Instances added"], ["instances_removed", "Instances removed"],
  ["definitions_added", "Modules added"], ["definitions_removed", "Modules removed"],
  ["ports_added", "Ports added"], ["ports_removed", "Ports removed"], ["ports_changed", "Ports changed"],
  ["connections_changed", "Connections changed"], ["edges_added", "Edges added"], ["edges_removed", "Edges removed"],
  ["endpoints_changed", "Endpoints changed"],
  ["parameters_changed", "Parameters changed"], ["instance_parameters_changed", "Instance parameters changed"],
  ["signals_added", "Signals added"], ["signals_removed", "Signals removed"], ["files_changed", "Files changed"],
  ["findings_added", "Findings added"], ["findings_removed", "Findings resolved"],
];

function diffRowText(x: any): string {
  if (typeof x === "string") return x;
  if (x.instance !== undefined && x.parameter !== undefined) return `${x.instance}.${x.parameter}: ${x.old ?? "—"} -> ${x.new ?? "—"}`;
  if (x.port !== undefined && x.old !== undefined) return `${x.port}: ${x.old ?? "unconnected"} -> ${x.new ?? "unconnected"}`;
  if (x.endpoint !== undefined && x.old !== undefined) return `${x.endpoint}: ${x.old ?? "—"} -> ${x.new ?? "—"}`;
  if (x.parameter !== undefined) return `${x.parameter}: ${x.old ?? "—"} -> ${x.new ?? "—"}`;
  if (x.source !== undefined && x.target !== undefined) return `${x.source} -> ${x.target}${x.kind ? ` (${x.kind})` : ""}`;
  if (x.check !== undefined) return `${x.check} ${x.severity ?? ""} ${x.instance ?? ""} ${x.endpoint ?? ""} ${x.message ?? ""}`.trim();
  return JSON.stringify(x);
}

const DIFF_PAGE = 200;

export function SnapshotDiffView({ snaps, current, onSelectInstance, onSelectEndpoint }: {
  snaps: { snapshot_id: string; created_at: string }[];
  current: string;
  onSelectInstance?: (path: string) => void;
  onSelectEndpoint?: (path: string) => void;
}) {
  const ids = snaps.map((s) => s.snapshot_id);
  const [a, setA] = useState(ids.length > 1 ? ids[ids.length - 2] : ids[0] ?? current);
  const [b, setB] = useState(ids[ids.length - 1] ?? current);
  const [res, setRes] = useState<any | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [secLimits, setSecLimits] = useState<Record<string, number>>({});
  const [q, setQ] = useState("");
  const qDeferred = useDeferredValue(q);
  const compare = () => { setErr(null); setRes(null); setSecLimits({}); api.snapDiff(a, b).then((r) => { setRes(r); setOpen({}); }).catch((e) => setErr(e.message)); };
  const label = (s: { snapshot_id: string; created_at: string }) => `${localTime(s.created_at)}  (${s.snapshot_id})`;
  const dm = useMemo(() => anyMatcher(qDeferred), [qDeferred]);
  useEffect(() => setSecLimits({}), [res, qDeferred]);

  const rowTarget = (sec: string, x: any): (() => void) | undefined => {
    if (!onSelectInstance && !onSelectEndpoint) return undefined;
    if (typeof x === "string") {
      if ((sec === "instances_added" || sec === "instances_removed") && onSelectInstance) return () => onSelectInstance(x);
      if ((sec === "ports_added" || sec === "ports_removed" || sec === "signals_added" || sec === "signals_removed") && onSelectEndpoint) return () => onSelectEndpoint(x);
      return undefined;
    }
    if (x.port && onSelectEndpoint) return () => onSelectEndpoint(x.port);
    if (x.endpoint && onSelectEndpoint) return () => onSelectEndpoint(x.endpoint);
    if (x.source && onSelectEndpoint) return () => onSelectEndpoint(x.source);
    if (x.instance && onSelectInstance) return () => onSelectInstance(x.instance);
    return undefined;
  };

  const cell = (x: any) => {
    if (typeof x === "string") return <code>{x}</code>;
    if (x.instance !== undefined && x.parameter !== undefined) {
      return <><code>{x.instance}.{x.parameter}</code>: <span className="del">{x.old ?? "—"}</span> → <span className="add">{x.new ?? "—"}</span></>;
    }
    if (x.port !== undefined && x.old !== undefined) {
      return <><code>{x.port}</code>: <span className="del">{x.old ?? "unconnected"}</span> → <span className="add">{x.new ?? "unconnected"}</span></>;
    }
    if (x.endpoint !== undefined && x.old !== undefined) {
      return <><code>{x.endpoint}</code>: <span className="del">{String(x.old ?? "—")}</span> → <span className="add">{String(x.new ?? "—")}</span></>;
    }
    if (x.parameter !== undefined) {
      return <><code>{x.parameter}</code>: <span className="del">{x.old ?? "—"}</span> → <span className="add">{x.new ?? "—"}</span></>;
    }
    if (x.source !== undefined && x.target !== undefined) {
      return <><code>{x.source}</code> → <code>{x.target}</code>{x.kind ? <span className="muted small"> ({x.kind})</span> : null}</>;
    }
    if (x.check !== undefined) {
      return (
        <>
          <span className={`sev ${x.severity}`}>{x.check}</span>{" "}
          {x.endpoint ? <code>{x.endpoint}</code> : x.instance ? <code>{x.instance}</code> : null}
          {x.instance && x.endpoint && <span className="muted small"> ({x.instance})</span>}
          {x.message && <span className="muted small"> — {x.message}</span>}
        </>
      );
    }
    return JSON.stringify(x);
  };

  const filteredSections = useMemo(() => {
    if (!res) return [] as { key: string; title: string; rows: any[]; total: number; truncated: boolean }[];
    return SECTIONS.map(([k, t]) => {
      const raw: any[] = Array.isArray(res[k]) ? res[k] : [];
      const rows = qDeferred.trim() ? raw.filter((x) => dm([diffRowText(x)])) : raw;
      const total = typeof res.totals?.[k] === "number" ? res.totals[k] : raw.length;
      const truncated = !!res.truncated?.[k];
      return { key: k, title: t, rows, total, truncated, rawCount: raw.length };
    }).filter((s) => s.rawCount > 0);
  }, [res, qDeferred, dm]);

  const exportCsv = () => {
    if (!res) return;
    const rows: (string | number | null)[][] = [["section", "detail"]];
    for (const s of filteredSections) {
      for (const x of s.rows) rows.push([s.key, diffRowText(x)]);
    }
    downloadCsv(`diff_${a.slice(0, 8)}_to_${b.slice(0, 8)}.csv`, rows);
  };

  return (
    <div className="sd" data-testid="snapdiff">
      <div className="pf-bar">
        <label>From</label><select data-testid="sd-a" value={a} onChange={(e) => setA(e.target.value)}>{snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>{label(s)}</option>)}</select>
        <button title="swap" onClick={() => { setA(b); setB(a); }}>⇄</button>
        <label>To</label><select data-testid="sd-b" value={b} onChange={(e) => setB(e.target.value)}>{snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>{label(s)}</option>)}</select>
        <button className="primary" data-testid="sd-go" onClick={compare}>Compare</button>
        {res && (
          <>
            <input data-testid="sd-filter" className={`sd-filter ${patternError(q) ? "bad" : ""}`}
                   placeholder="Filter diff (glob, re:)" title={patternError(q) ?? PATTERN_HELP}
                   value={q} onChange={(e) => setQ(e.target.value)} />
            <button data-testid="sd-csv" onClick={exportCsv}>Export CSV</button>
          </>
        )}
      </div>
      {snaps.length < 2 && <div className="muted small pf-help">Only one snapshot exists: apply an edit or rebuild after changing files to have something to compare.</div>}
      {err && <div className="err">{err}</div>}
      {res && (
        <div data-testid="sd-result">
          <div className="sd-chips">
            {filteredSections.map((s) => (
              <span key={s.key} className="chip" onClick={() => setOpen({ ...open, [s.key]: true })}>
                <b>{s.rows.length}{s.truncated ? `+/${s.total}` : ""}</b> {s.title.toLowerCase()}
              </span>
            ))}
            {filteredSections.length === 0 && <span className="muted">No differences.</span>}
          </div>
          {filteredSections.map((s) => {
            const secLim = secLimits[s.key] ?? DIFF_PAGE;
            const visible = s.rows.slice(0, secLim);
            return (
              <div key={s.key} className="sd-sec" data-testid={`sd-section-${s.key}`}>
                <div className="sd-title" onClick={() => setOpen({ ...open, [s.key]: !open[s.key] })}>
                  {open[s.key] === false ? "▸" : "▾"} {s.title}{" "}
                  <span className="muted">({s.rows.length}{q.trim() ? ` / ${res[s.key].length}` : ""})</span>
                  {s.truncated && <span className="badge warning sd-trunc" data-testid={`sd-trunc-${s.key}`}>truncated ({res[s.key].length} of {s.total})</span>}
                </div>
                {open[s.key] !== false && (
                  <div className="sd-list">
                    {visible.map((x: any, i: number) => {
                      const go = rowTarget(s.key, x);
                      return (
                        <div key={i} className={`sd-row${go ? " click" : ""}`} onClick={go} title={go ? "Click to jump to schematic / inspector" : undefined}>
                          {cell(x)}
                        </div>
                      );
                    })}
                    {s.rows.length > visible.length && (
                      <div className="tbl-pager sd-pager" data-testid={`sd-pager-${s.key}`}>
                        <span>Showing {visible.length} of {s.rows.length} rows</span>
                        <button
                          data-testid={`sd-show-more-${s.key}`}
                          onClick={() => setSecLimits((m) => ({ ...m, [s.key]: (m[s.key] ?? DIFF_PAGE) + DIFF_PAGE }))}
                        >
                          Show +{Math.min(DIFF_PAGE, s.rows.length - visible.length)}
                        </button>
                        <button
                          data-testid={`sd-show-all-${s.key}`}
                          onClick={() => setSecLimits((m) => ({ ...m, [s.key]: s.rows.length }))}
                        >
                          Show all ({s.rows.length})
                        </button>
                      </div>
                    )}
                    {s.rows.length === 0 && <div className="sd-row muted small">No items match filter.</div>}
                  </div>
                )}
              </div>
            );
          })}
        </div>)}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ problems
const PAGE = 200;
/** The first ``n`` findings that match, asked for in the server's largest pages. */
async function fetchFindings(query: FindingsQuery, n: number): Promise<FindingsPage> {
  const first = await api.findingsPage({ ...query, offset: 0, limit: Math.min(n, 2000) });
  while (first.items.length < Math.min(n, first.filtered)) {
    const next = await api.findingsPage({ ...query, offset: first.items.length, limit: Math.min(n - first.items.length, 2000) });
    if (!next.items.length) break;
    first.items.push(...next.items);
    Object.assign(first.groups, next.groups);
  }
  return first;
}
let CHECK_HELP: Promise<Record<string, CheckHelp>> | null = null;
function checkHelp(): Promise<Record<string, CheckHelp>> {
  CHECK_HELP ??= api.checks().then((cs) => Object.fromEntries(cs.map((c) => [c.check, c]))).catch(() => { CHECK_HELP = null; return {}; });
  return CHECK_HELP;
}

type ProblemsProps = {
  summary: FindingsSummary | null; onOpenFinding: (f: Finding) => void; filter?: string;
  only?: { sev: string; n: number };   // show only this severity (Overview Errors / Warnings tile); n re-applies it
  scope?: string | null; project?: string; snapshotId?: string;
  onTrace?: (endpoint: string) => void; onChanged?: () => void; readOnly?: boolean;
};

export function ProblemsView({ summary, onOpenFinding, filter, only, scope, project, snapshotId, onTrace, onChanged, readOnly }: ProblemsProps) {
  const [sev, setSev] = useState<Record<string, boolean>>({ error: true, warning: true, note: true });
  const [q, setQ] = useState(filter ?? "");
  const [checkFilter, setCheckFilter] = useState("all");
  const [catFilter, setCatFilter] = useState("all");
  const [scopeOnly, setScopeOnly] = useState(false);
  const [group, setGroup] = useState("none");
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const [showWaived, setShowWaived] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [help, setHelp] = useState<Record<string, CheckHelp>>({});
  const [winfo, setWinfo] = useState<WaiversInfo | null>(null);
  const [showWaivers, setShowWaivers] = useState(false);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkMode, setBulkMode] = useState<"fingerprints" | "by-check">("fingerprints");
  const [bulkWhere, setBulkWhere] = useState("");
  const [bulkReason, setBulkReason] = useState("");
  const [bulkBy, setBulkBy] = useState("");
  const [bulkUntil, setBulkUntil] = useState("");
  const [bulkFile, setBulkFile] = useState("");
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkErr, setBulkErr] = useState<string | null>(null);
  const [wfPath, setWfPath] = useState("");
  const [wfBusy, setWfBusy] = useState(false);
  const [wfErr, setWfErr] = useState<string | null>(null);
  const [wfBrowse, setWfBrowse] = useState(false);
  const [waiveNow, setWaiveNow] = useState(0);            // bumped by a row's Waive… (opens the form in the details pane)
  const [menu, setMenu] = useState<{ x: number; y: number; f: Finding } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [limit, setLimit] = useState(PAGE);              // rows drawn: a big design has ~100k findings (one DOM row each froze the app)
  useEffect(() => { if (!menu) return; const off = () => setMenu(null); window.addEventListener("click", off); return () => window.removeEventListener("click", off); }, [menu]);
  useEffect(() => { if (!done) return; const t = setTimeout(() => setDone(null), 6000); return () => clearTimeout(t); }, [done]);
  // why waiving is not possible right now (shown on the disabled buttons instead of hiding them)
  const cannotWaive = readOnly ? "read-only: you are viewing an older snapshot (switch to the latest)"
    : winfo && !winfo.file ? "no waivers file: open the design as a project (File > Open Project, or serve --project)"
    : winfo?.error ? `fix the waivers file first: ${winfo.error}` : null;
  // a compile error (failed build) is not a design finding: it is fixed, not waived
  const noWaive = (f: Finding) => f.check_id === "COMPILE" ? "a compile error cannot be waived: fix it and build again" : cannotWaive;
  const startWaive = (f: Finding) => { setSel(f.id); setWaiveNow((n) => n + 1); setMenu(null); };
  useEffect(() => { if (filter !== undefined) setQ(filter); }, [filter]);
  useEffect(() => { if (only) setSev(only.sev === "all" ? { error: true, warning: true, note: true } : { error: only.sev === "error", warning: only.sev === "warning", note: false }); }, [only?.n]);
  useEffect(() => { checkHelp().then(setHelp); }, []);
  useEffect(() => { api.waivers().then(setWinfo).catch(() => setWinfo(null)); }, [summary]);
  const nWaived = summary?.waived ?? 0;
  const checkIds = useMemo(() => (summary?.by_check ?? []).map((c) => c.check_id).sort(), [summary]);
  const categories = useMemo(() => Array.from(new Set((summary?.by_check ?? []).map((c) => c.category).filter(Boolean))).sort(), [summary]);
  const counts: Record<string, number> = summary?.issues ?? {};
  const [qLive, setQLive] = useState(q);                 // the filter text is sent when typing pauses
  useEffect(() => { const t = setTimeout(() => setQLive(q), 150); return () => clearTimeout(t); }, [q]);
  const query = useMemo<FindingsQuery>(() => ({
    severity: (["error", "warning", "note"] as const).filter((s) => sev[s]).join(",") || "none", q: qLive, waived: showWaived,
    check: checkFilter === "all" ? undefined : checkFilter, category: catFilter === "all" ? undefined : catFilter,
    scope: scopeOnly && scope ? scope : undefined, group: group === "none" ? undefined : group,
  }), [sev, qLive, showWaived, checkFilter, catFilter, scopeOnly, scope, group]);
  useEffect(() => setLimit(PAGE), [query]);
  const [data, setData] = useState<FindingsPage | null>(null);
  const seq = useRef(0);
  useEffect(() => {
    const n = ++seq.current;                             // only the answer to the latest request is shown
    fetchFindings(query, limit).then((p) => { if (n === seq.current) setData(p); }).catch(() => undefined);   // a bad pattern keeps the list
  }, [query, limit, summary]);
  const rows = data?.items ?? [];
  const filtered = data?.filtered ?? 0;
  const nWaivable = data?.waivable ?? 0;
  const bulkChecks = data?.waivable_checks ?? [];
  const isFiltered = !sev.error || !sev.warning || !sev.note || q.trim() !== "" || checkFilter !== "all" || catFilter !== "all" || scopeOnly || showWaived;
  const groups = useMemo<[string, Finding[]][]>(() => !data || !Object.keys(data.groups).length ? [["", data?.items ?? []]] : Object.entries(data.items.reduce((m: Record<string, Finding[]>, f) => {
    const k = query.group === "check" ? `${f.check_id} \u00b7 ${f.title}` : (f.instance_path ?? "(design)");
    (m[k] ??= []).push(f); return m;
  }, {})), [data]);
  const [current, setCurrent] = useState<Finding | null>(null);   // stays in the details pane when the filter hides it
  useEffect(() => {
    if (!sel) { setCurrent(null); return; }
    let stop = false;
    api.findingsPage({ id: sel, waived: true, limit: 1 }).then((p) => { if (!stop) setCurrent(p.items[0] ?? null); }).catch(() => undefined);
    return () => { stop = true; };
  }, [sel, summary]);
  if (!summary?.total) return <div className="empty" data-testid="no-issues">No findings.</div>;
  const stale = winfo?.stale.length ?? 0;
  const staleText = winfo ? winfo.waivers.filter((w) => winfo.stale.includes(w.index)).map((w) => w.check + (w.where ? " @ " + w.where : "")).join("; ") : "";
  const waiverFiles = winfo?.files?.length ? winfo.files : (winfo?.file ? [winfo.file] : []);
  const runBulkWaive = async () => {
    if (!bulkReason.trim() || bulkBusy || !!cannotWaive || !nWaivable) return;
    setBulkBusy(true); setBulkErr(null);
    const reason = bulkReason.trim();
    const by = bulkBy.trim() || undefined;
    const until = bulkUntil.trim() || undefined;
    const file = (bulkFile || winfo?.file || waiverFiles[0] || "").trim() || undefined;
    let ok = 0, skipped = 0;
    let lastFile = file ?? "waivers/waivers.yaml";
    try {
      const payloads: Waiver[] = bulkMode === "by-check"
        ? bulkChecks.map((check) => ({ check, reason, where: bulkWhere.trim() || undefined, by, until, file }))
        : (await fetchFindings(query, filtered)).items.filter((f) => !f.waived && f.check_id !== "COMPILE")
          .map((f) => ({ check: f.check_id, fingerprint: f.fingerprint, reason, by, until, file }));
      for (const w of payloads) {
        try {
          const r = await api.addWaiver(w);
          ok += r.covered ?? 1;
          if (r.file) lastFile = r.file;
        } catch (e: any) {
          if (String(e?.message ?? "").toLowerCase().includes("already waived")) skipped++;
          else throw e;
        }
      }
      setBulkOpen(false);
      setBulkReason("");
      setDone(`Bulk waived ${ok} finding${ok === 1 ? "" : "s"}${skipped ? ` (${skipped} already waived)` : ""} - recorded in ${lastFile}`);
      onChanged?.();
    } catch (e: any) {
      setBulkErr(e?.message ?? "Bulk waive failed");
      if (ok > 0) onChanged?.();
    } finally {
      setBulkBusy(false);
    }
  };
  const exportFilteredCsv = async () => {
    const all = (await fetchFindings(query, filtered)).items;
    const proj = (project || "design").replace(/[^A-Za-z0-9_.-]/g, "_");
    const snap = (snapshotId || "filtered").slice(0, 12);
    downloadCsv(`findings-${proj}-${snap}-filtered.csv`, [
      ["severity", "check_id", "category", "title", "message", "instance_path", "endpoint_path", "file", "line", "column", "waived", "waiver_reason", "fingerprint"],
      ...all.map((f) => [f.severity, f.check_id, f.category, f.title, f.message, f.instance_path ?? "", f.endpoint_path ?? "", f.file ?? "", f.line, f.column, f.waived ? "yes" : "no", f.waiver?.reason ?? "", f.fingerprint]),
    ]);
  };
  const attachWaiverFile = (rawPath: string, idempotent = false): Promise<WaiversInfo | null> => {
    const p = rawPath.trim();
    if (!p || wfBusy || readOnly) return Promise.resolve(null);
    setWfBusy(true); setWfErr(null);
    return api.addWaiverFile(p, idempotent).then((r) => {
      setWinfo(r);
      setWfPath("");
      setDone(r.already_listed ? `Waiver file already attached: ${r.added ?? p}` : `Attached waiver file: ${r.added ?? p}`);
      onChanged?.();
      return r;
    }).catch((e) => { setWfErr(e.message); return null; }).finally(() => setWfBusy(false));
  };
  const addWaiverFile = () => { attachWaiverFile(wfPath, false); };
  const removeWaiverFile = (path: string) => {
    if (wfBusy || readOnly) return;
    if (!window.confirm(`Remove waiver file "${path}" from project.yaml?`)) return;
    setWfBusy(true); setWfErr(null);
    api.deleteWaiverFile(path).then((r) => {
      setWinfo(r);
      setDone(`Removed waiver file: ${path}`);
      onChanged?.();
    }).catch((e) => setWfErr(e.message)).finally(() => setWfBusy(false));
  };
  const deleteWaiver = (index: number) => {
    if (wfBusy || readOnly) return;
    setWfBusy(true); setWfErr(null);
    api.deleteWaiver(index).then((r) => {
      setWinfo(r);
      setDone(`Removed waiver #${index + 1}`);
      onChanged?.();
    }).catch((e) => setWfErr(e.message)).finally(() => setWfBusy(false));
  };
  const pruneWaivers = () => {
    if (wfBusy || readOnly || !stale) return;
    if (!window.confirm(`Prune ${stale} stale waiver(s) that match no current finding?`)) return;
    setWfBusy(true); setWfErr(null);
    api.pruneWaivers().then((r) => {
      setWinfo(r);
      setDone(`Pruned ${stale} stale waiver(s)`);
      onChanged?.();
    }).catch((e) => setWfErr(e.message)).finally(() => setWfBusy(false));
  };
  let idx = 0;
  return (
    <div className="pb" data-testid="problems">
      <div className="pb-bar">
        {(["error", "warning", "note"] as const).map((s) => (
          <button key={s} className={`pb-sev ${s} ${sev[s] ? "on" : ""}`} data-testid={`pb-sev-${s}`} onClick={() => setSev({ ...sev, [s]: !sev[s] })}>
            {s === "error" ? "⊗" : s === "warning" ? "⚠" : "ⓘ"} {counts[s]}</button>))}
        <input data-testid="pb-filter" className={patternError(q) ? "bad" : ""} placeholder="Filter (check, text, instance, file; glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
        <select data-testid="pb-check" title="Filter by check ID" value={checkFilter} onChange={(e) => setCheckFilter(e.target.value)}>
          <option value="all">all checks</option>
          {checkIds.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select data-testid="pb-category" title="Filter by category" value={catFilter} onChange={(e) => setCatFilter(e.target.value)}>
          <option value="all">all categories</option>
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        {scope && (
          <label className="small pb-wchk" title={`Only findings inside ${scope} and its sub-instances`}>
            <input type="checkbox" data-testid="pb-scope-only" checked={scopeOnly} onChange={(e) => setScopeOnly(e.target.checked)} /> current scope
          </label>
        )}
        <select data-testid="pb-group" value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="none">no grouping</option><option value="check">group by check</option><option value="instance">group by instance</option></select>
        <label className="small pb-wchk" title="Waived findings were reviewed and accepted (waivers/waivers.yaml); they do not fail the check">
          <input type="checkbox" data-testid="pb-show-waived" checked={showWaived} onChange={(e) => setShowWaived(e.target.checked)} /> show waived ({nWaived})</label>
        <span className="muted small">{filtered} of {summary.total}</span>
        <button
          className={`small pb-waivers-btn${bulkOpen ? " on" : ""}`}
          data-testid="pb-bulk-waive"
          disabled={!!cannotWaive || nWaivable === 0}
          title={cannotWaive ?? (nWaivable ? `Waive ${nWaivable} filtered finding(s)` : "No waiveable findings match the active filter")}
          onClick={() => {
            setBulkOpen((v) => !v);
            setBulkErr(null);
            if (!bulkOpen) {
              setBulkMode(nWaivable > 50 ? "by-check" : "fingerprints");
              setBulkWhere(scopeOnly && scope ? scope : "");
              setBulkFile(winfo?.file ?? waiverFiles[0] ?? "");
            }
          }}
        >
          Bulk waive ({nWaivable})…
        </button>
        <button
          className={`pb-waivers-btn${showWaivers ? " on" : ""}`}
          data-testid="pb-waivers-btn"
          title="View loaded waiver files and add a waiver file to project.yaml"
          onClick={() => setShowWaivers((v) => !v)}
        >
          Waivers{winfo ? ` (${winfo.waivers.length})` : ""}
        </button>
        <span className="pb-export">
          <a data-testid="pb-report-html" href={reportUrl("html")} download title="Self-contained HTML report: summary by check with explanations, every finding with its RTL lines, waivers">Report</a>
          <a data-testid="pb-report-csv" href={reportUrl("csv")} download
             title={isFiltered ? `Export the ${filtered} filtered finding(s) as CSV` : "CSV for spreadsheets (all findings)"}
             onClick={isFiltered ? (e) => { e.preventDefault(); void exportFilteredCsv(); } : undefined}>
            {isFiltered ? `CSV (${filtered})` : "CSV"}
          </a>
        </span>
      </div>
      {bulkOpen && (
        <div className="pb-waivers pb-bulk-waive" data-testid="pb-bulk-waive-form">
          <div className="pb-waivers-head">
            <span><b>Bulk waive filtered</b> · {nWaivable} finding{nWaivable === 1 ? "" : "s"} ({bulkChecks.join(", ")})</span>
            <button className="pbd-x" title="Close" onClick={() => setBulkOpen(false)}>×</button>
          </div>
          <div className="xrow small" style={{ flexWrap: "wrap", gap: 8 }}>
            <label><input type="radio" checked={bulkMode === "fingerprints"} onChange={() => setBulkMode("fingerprints")} /> Individual findings ({nWaivable})</label>
            <label><input type="radio" checked={bulkMode === "by-check"} onChange={() => setBulkMode("by-check")} /> One rule per check ({bulkChecks.length})</label>
            {bulkMode === "by-check" && (
              <input data-testid="pb-bulk-where" style={{ width: 220 }} placeholder="Where scope/glob (empty = whole design)"
                     value={bulkWhere} onChange={(e) => setBulkWhere(e.target.value)} />
            )}
          </div>
          <div className="xrow small" style={{ flexWrap: "wrap", gap: 6 }}>
            <input data-testid="pb-bulk-reason" style={{ flex: "2 1 220px" }} placeholder="Reason (required): why these filtered findings are acceptable"
                   value={bulkReason} onChange={(e) => setBulkReason(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter" && bulkReason.trim() && !bulkBusy) runBulkWaive(); }} />
            <input data-testid="pb-bulk-by" style={{ width: 130 }} placeholder="Reviewed by" value={bulkBy} onChange={(e) => setBulkBy(e.target.value)} />
            <input data-testid="pb-bulk-until" type="date" title="Optional expiry date" value={bulkUntil} onChange={(e) => setBulkUntil(e.target.value)} />
            {waiverFiles.length > 0 && (
              <select data-testid="pb-bulk-file" value={bulkFile} onChange={(e) => setBulkFile(e.target.value)}>
                {waiverFiles.map((wf) => <option key={wf} value={wf}>{wf}</option>)}
              </select>
            )}
            <button className="primary" data-testid="pb-bulk-ok" disabled={!bulkReason.trim() || bulkBusy || !nWaivable} onClick={runBulkWaive}>
              {bulkBusy ? "Waiving…" : `Waive ${nWaivable}`}
            </button>
          </div>
          {bulkErr && <div className="error small" data-testid="pb-bulk-err">{bulkErr}</div>}
        </div>
      )}
      {done && <div className="pb-note ok" data-testid="pb-waived-msg">{done}</div>}
      {(winfo?.error || stale > 0) && (
        <div className={`pb-note ${winfo?.error ? "bad" : ""}`} data-testid="pb-waiver-note">
          {winfo?.error ? `waivers file ignored: ${winfo.error}` : `${stale} waiver(s) in ${winfo?.file} match no finding any more: ${staleText}`}
        </div>)}
      {showWaivers && (
        <div className="pb-waivers" data-testid="pb-waivers-panel">
          <div className="pb-waivers-head" data-testid="pb-waivers-summary">
            <span>
              <b>Waivers</b> · {waiverFiles.length} file{waiverFiles.length === 1 ? "" : "s"} · {winfo?.waivers.length ?? 0} entr{(winfo?.waivers.length ?? 0) === 1 ? "y" : "ies"} · {winfo?.waived ?? 0} covered · {stale} stale · {winfo?.expired.length ?? 0} expired
            </span>
            <span className="pb-waivers-head-act">
              {stale > 0 && (
                <button className="small" data-testid="pb-waivers-prune" disabled={!!readOnly || wfBusy}
                        title={readOnly ? "read-only snapshot" : "Remove all stale waivers that match no finding"}
                        onClick={pruneWaivers}>Prune stale ({stale})</button>
              )}
              <button className="pbd-x" title="Close" onClick={() => setShowWaivers(false)}>×</button>
            </span>
          </div>
          <div className="pb-waivers-files" data-testid="pb-waiver-files">
            {waiverFiles.length > 0
              ? waiverFiles.map((wf, i) => (
                  <div key={wf} className="pb-waiver-file">
                    <code>{wf}</code>
                    <button className="small pb-waiver-del" data-testid={`pb-waiver-file-del-${i}`}
                            disabled={!!readOnly || wfBusy}
                            title={readOnly ? "read-only snapshot" : `Remove ${wf} from project.yaml`}
                            onClick={() => removeWaiverFile(wf)}>Remove</button>
                  </div>
                ))
              : <div className="pb-waiver-empty muted small">
                  <span>No waiver files configured.</span>
                  <button className="small" data-testid="waiver-browse-file-empty"
                          disabled={!!readOnly || wfBusy}
                          title={readOnly ? "read-only: viewing an older snapshot" : "Browse disk for an existing waiver .yaml/.yml file"}
                          onClick={() => setWfBrowse(true)}>Attach file…</button>
                </div>}
          </div>
          {winfo && winfo.waivers.length > 0 && (
            <div className="pb-waivers-list">
              {winfo.waivers.map((w) => {
                const isStale = winfo.stale.includes(w.index);
                return (
                  <div key={w.index} className="pb-waiver-row" data-testid={`pb-waiver-row-${w.index}`}>
                    <span className="cid">{w.check}</span>
                    <span className="pb-waiver-scope">{w.where ?? w.fingerprint ?? "all"}</span>
                    <span className="pb-waiver-reason">{w.reason}</span>
                    {w.by && <span className="pb-waiver-meta muted small" title="Reviewed by">by {w.by}</span>}
                    {w.until && <span className="pb-waiver-meta muted small" title="Expires">until {w.until}</span>}
                    {w.file && <span className="pb-waiver-meta muted small" title={w.file}><code>{w.file.split(/[\\/]/).pop()}</code></span>}
                    <span className="pb-waiver-cnt">{w.covers} covered</span>
                    {isStale && <span className="pb-waiver-tag stale">stale</span>}
                    {w.expired && <span className="pb-waiver-tag expired">expired</span>}
                    <button className="small pb-waiver-del" data-testid={`pb-waiver-del-${w.index}`}
                            disabled={!!readOnly || wfBusy}
                            title={readOnly ? "read-only snapshot" : "Delete this waiver"}
                            onClick={() => deleteWaiver(w.index)}>Delete</button>
                  </div>
                );
              })}
            </div>
          )}
          <div className="pb-waivers-add" data-testid="pb-waiver-file-form">
            <input
              data-testid="pb-waiver-file-input"
              placeholder="Add waiver file path (e.g. waivers/team.yaml)"
              value={wfPath}
              onChange={(e) => { setWfPath(e.target.value); setWfErr(null); }}
              onKeyDown={(e) => { if (e.key === "Enter" && wfPath.trim() && !wfBusy && !readOnly) addWaiverFile(); }}
              disabled={!!readOnly || wfBusy}
            />
            <button
              data-testid="waiver-browse-file"
              disabled={!!readOnly || wfBusy}
              title={readOnly ? "read-only: viewing an older snapshot" : "Browse disk for an existing waiver .yaml/.yml file to attach"}
              onClick={() => setWfBrowse(true)}
            >
              Browse file…
            </button>
            <button
              data-testid="pb-waiver-file-add"
              className="primary"
              disabled={!!readOnly || wfBusy || !wfPath.trim()}
              onClick={addWaiverFile}
            >
              Add file
            </button>
          </div>
          {wfErr && <div className="error small" data-testid="pb-waiver-file-err">{wfErr}</div>}
        </div>
      )}
      {wfBrowse && (
        <PathBrowser
          mode="file"
          exts={[".yaml", ".yml"]}
          title="Attach waiver file"
          subtitle="Pick an existing waiver .yaml/.yml file on disk to register in project.yaml waivers: and load immediately."
          confirmLabel="Attach file"
          onPick={(p, info) => {
            setWfBrowse(false);
            attachWaiverFile(relOrFullPath(p, info?.projectRoot), true);
          }}
          onClose={() => setWfBrowse(false)}
        />
      )}
      <div className="pb-main">
        <div className="issues" data-testid="issues-list">
          {groups.map(([g, fs]) => (
            <div key={g || "all"}>
              {g && <div className="pb-group" onClick={() => setClosed({ ...closed, [g]: !closed[g] })}>{closed[g] ? "▸" : "▾"} {g} <span className="muted">({data?.groups[g] ?? fs.length})</span></div>}
              {!closed[g] && fs.slice(0, Math.max(0, limit - idx)).map((f) => {
                const i = idx++;
                return (
                  <div key={f.id} className={`issue ${f.severity}${f.waived ? " waived" : ""}${f.id === sel ? " sel" : ""}`} data-testid={`finding-${f.check_id}-${i}`}
                       onClick={() => { setSel(f.id); onOpenFinding(f); }}
                       onContextMenu={(e) => { e.preventDefault(); setSel(f.id); setMenu({ x: e.clientX, y: e.clientY, f }); }}>
                    <span className={`sev ${f.severity}`}>{f.severity.toUpperCase()}</span>
                    <span className="cid">{f.check_id}</span>
                    <span className="ititle">{f.title}{f.waived && <span className="wtag" title={f.waiver?.reason}>waived</span>}</span>
                    <span className="imsg">{f.message}</span>
                    <span className="iloc">{f.file ? `${f.file}:${f.line}` : ""}</span>
                    {!f.waived && <button className="pb-row-waive" data-testid={`pb-row-waive-${i}`} disabled={!!noWaive(f)}
                      title={noWaive(f) ?? "Waive this finding (reviewed and accepted): a reason is recorded in waivers/waivers.yaml"}
                      onClick={(e) => { e.stopPropagation(); startWaive(f); }}>Waive…</button>}
                  </div>);
              })}
            </div>))}
          {rows.length < filtered && (
            <div className="pb-more tbl-pager" data-testid="pb-more">
              <span>Showing {rows.length} of {filtered} findings</span>
              <button data-testid="pb-show-more" onClick={() => setLimit((n) => n + PAGE)}>
                Show +{Math.min(PAGE, filtered - rows.length)}
              </button>
              <button data-testid="pb-show-all" onClick={() => setLimit(filtered)}>
                Show all ({filtered})
              </button>
              <span className="muted"> · narrow with filter, group by check, or use CSV / Report for all</span>
            </div>
          )}
          {data && !filtered && <div className="empty">No finding matches the filter.</div>}
        </div>
        {current && <FindingDetail f={current} help={help[current.check_id]} onClose={() => setSel(null)} onOpen={() => onOpenFinding(current)}
          onTrace={onTrace} cannotWaive={noWaive(current)} waiveNow={waiveNow}
          waiverFiles={waiverFiles} defaultWaiverFile={winfo?.file ?? undefined}
          onAttachFile={readOnly ? undefined : (p) => attachWaiverFile(p, true)}
          onWaived={(n, file) => { setDone(`Waived ${n} finding${n === 1 ? "" : "s"} - recorded in ${file}`); onChanged?.(); }} />}
        {menu && <div className="ctx-menu pb-menu" data-testid="pb-menu" style={{ position: "fixed", left: menu.x, top: menu.y, zIndex: 60 }} onClick={(e) => e.stopPropagation()}>
          {!menu.f.waived && <div className={`mi${noWaive(menu.f) ? " disabled" : ""}`} data-testid="pb-mi-waive" title={noWaive(menu.f) ?? ""}
            onClick={() => { if (!noWaive(menu.f)) startWaive(menu.f); }}>Waive…</div>}
          <div className="mi" data-testid="pb-mi-show" onClick={() => { onOpenFinding(menu.f); setMenu(null); }}>Show in schematic &amp; RTL</div>
          {menu.f.endpoint_path && onTrace && <div className="mi" onClick={() => { onTrace(menu.f.endpoint_path!); setMenu(null); }}>Trace</div>}
          <div className="mi" onClick={() => { navigator.clipboard?.writeText(`${menu.f.check_id} ${menu.f.severity}: ${menu.f.message}`); setMenu(null); }}>Copy</div>
        </div>}
      </div>
    </div>
  );
}

function FindingDetail({ f, help, onClose, onOpen, onTrace, onWaived, cannotWaive, waiveNow, waiverFiles = [], defaultWaiverFile, onAttachFile }: {
  f: Finding; help?: CheckHelp; onClose: () => void; onOpen: () => void; onTrace?: (ep: string) => void;
  onWaived: (n: number, file: string) => void; cannotWaive: string | null; waiveNow: number;
  waiverFiles?: string[]; defaultWaiverFile?: string;
  onAttachFile?: (path: string) => Promise<WaiversInfo | null>;
}) {
  const [waiving, setWaiving] = useState(false);
  const [scope, setScope] = useState<"one" | "inst" | "all">("one");
  const [whereVal, setWhereVal] = useState(f.instance_path ?? f.endpoint_path ?? "");
  const [reason, setReason] = useState("");
  const [by, setBy] = useState("");
  const [until, setUntil] = useState("");
  const [targetFile, setTargetFile] = useState(defaultWaiverFile ?? waiverFiles[0] ?? "");
  const [browseTarget, setBrowseTarget] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setWaiving(false); setErr(null); setReason(""); setScope("one");
    setWhereVal(f.instance_path ?? f.endpoint_path ?? "");
    setUntil("");
  }, [f.id, f.instance_path, f.endpoint_path]);
  useEffect(() => {
    if (!targetFile && (defaultWaiverFile || waiverFiles[0])) setTargetFile(defaultWaiverFile ?? waiverFiles[0] ?? "");
  }, [defaultWaiverFile, waiverFiles, targetFile]);
  useEffect(() => { if (waiveNow && !f.waived && !cannotWaive) setWaiving(true); }, [waiveNow]);  // eslint-disable-line react-hooks/exhaustive-deps
  const submit = () => {
    const w: Waiver = {
      check: f.check_id,
      reason: reason.trim(),
      by: by.trim() || undefined,
      until: until.trim() || undefined,
      file: targetFile.trim() || undefined,
    };
    if (scope === "one") w.fingerprint = f.fingerprint;
    if (scope === "inst" && whereVal.trim()) w.where = whereVal.trim();
    setBusy(true); setErr(null);
    api.addWaiver(w).then((r) => { setWaiving(false); onWaived(r.covered ?? 1, r.file ?? (targetFile || "waivers/waivers.yaml")); }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const ev = Object.keys(f.evidence ?? {});
  return (
    <div className="pb-detail" data-testid="finding-detail">
      <div className="pbd-head">
        <span className={`sev ${f.severity}`}>{f.severity.toUpperCase()}</span> <b>{f.check_id}</b> {f.title}
        <button className="pbd-x" title="Close" onClick={onClose}>×</button>
      </div>
      <div className="pbd-msg">{f.message}</div>
      {f.waived && f.waiver && <div className="pbd-waived" data-testid="finding-waiver">Waived: {f.waiver.reason}{f.waiver.by ? ` (${f.waiver.by})` : ""}{f.waiver.until ? `, until ${f.waiver.until}` : ""}</div>}
      <dl className="pbd-kv">
        {f.instance_path && <><dt>instance</dt><dd>{f.instance_path}</dd></>}
        {f.endpoint_path && <><dt>endpoint</dt><dd>{f.endpoint_path}</dd></>}
        {f.file && <><dt>RTL</dt><dd>{f.file}:{f.line}:{f.column}</dd></>}
        <dt>id</dt><dd className="muted">{f.fingerprint}</dd>
      </dl>
      {help && (help.why || help.fix) && (
        <div className="pbd-help" data-testid="finding-help">
          {help.what && help.what !== help.title && <p><b>What:</b> {help.what}</p>}
          {help.why && <p><b>Why it matters:</b> {help.why}</p>}
          {help.fix && <p><b>How to fix:</b> {help.fix}</p>}
        </div>)}
      {f.suggested_actions.length > 0 && <ul className="pbd-actions">{f.suggested_actions.map((a, i) => <li key={i}>{a}</li>)}</ul>}
      {ev.length > 0 && <details className="pbd-ev"><summary>evidence</summary><pre>{JSON.stringify(f.evidence, null, 1)}</pre></details>}
      <div className="pbd-btns">
        <button data-testid="finding-show" onClick={onOpen}>Show in schematic &amp; RTL</button>
        {f.endpoint_path && onTrace && <button data-testid="finding-trace" onClick={() => onTrace(f.endpoint_path!)}>Trace</button>}
        <button title="Copy a one-line description" onClick={() => navigator.clipboard?.writeText(`${f.check_id} ${f.severity} ${f.endpoint_path ?? f.instance_path ?? ""}: ${f.message} (${f.file ?? ""}:${f.line ?? ""})`)}>Copy</button>
        {!f.waived && <button data-testid="finding-waive" className={waiving ? "primary" : ""} disabled={!!cannotWaive}
          title={cannotWaive ?? "Accept this finding with a reason (waivers/waivers.yaml next to the project)"} onClick={() => setWaiving(!waiving)}>Waive…</button>}
      </div>
      {waiving && (
        <div className="pbd-waive" data-testid="waive-form">
          <label><input type="radio" checked={scope === "one"} onChange={() => setScope("one")} /> this finding only</label>
          {f.instance_path && <label><input type="radio" checked={scope === "inst"} onChange={() => setScope("inst")} /> every {f.check_id} in {f.instance_path} and below</label>}
          {!f.instance_path && <label><input type="radio" checked={scope === "inst"} onChange={() => setScope("inst")} /> matching path / pattern</label>}
          <label><input type="radio" checked={scope === "all"} onChange={() => setScope("all")} /> every {f.check_id} in the design</label>
          {scope === "inst" && (
            <input data-testid="waive-where" placeholder="Where (instance / endpoint path or glob)" value={whereVal}
                   onChange={(e) => setWhereVal(e.target.value)} />
          )}
          <input data-testid="waive-reason" autoFocus placeholder="Reason (required): why this is acceptable" value={reason} onChange={(e) => setReason(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter" && reason.trim() && !busy) submit(); }} />
          <div className="pbd-waive-row">
            <input data-testid="waive-by" placeholder="Reviewed by (optional)" value={by} onChange={(e) => setBy(e.target.value)} />
            <input data-testid="waive-until" type="date" title="Optional expiry date (YYYY-MM-DD)" value={until} onChange={(e) => setUntil(e.target.value)} />
          </div>
          {(waiverFiles.length > 0 || onAttachFile) && (
            <div className="pbd-file-row small">
              <span>Target file</span>
              {waiverFiles.length > 0 && (
                <select data-testid="waive-file" value={targetFile} onChange={(e) => setTargetFile(e.target.value)}>
                  {waiverFiles.map((wf) => <option key={wf} value={wf}>{wf}</option>)}
                </select>
              )}
              {onAttachFile && (
                <button type="button" className="small" data-testid="waive-file-browse"
                        title="Browse disk for another waiver .yaml/.yml file to attach and target"
                        onClick={() => setBrowseTarget(true)}>Browse…</button>
              )}
            </div>
          )}
          <div><button data-testid="waive-ok" className="primary" disabled={!reason.trim() || busy} onClick={submit}>Waive</button>
            <span className="muted small"> recorded in {targetFile || "waivers/waivers.yaml"}; no recompile needed</span></div>
          {err && <div className="error small" data-testid="waive-error">{err}</div>}
          {browseTarget && onAttachFile && (
            <PathBrowser
              mode="file"
              exts={[".yaml", ".yml"]}
              title="Choose target waiver file"
              subtitle="Pick an existing waiver .yaml/.yml file to attach and record this waiver into."
              confirmLabel="Use file"
              onPick={(p, info) => {
                setBrowseTarget(false);
                const chosen = relOrFullPath(p, info?.projectRoot);
                onAttachFile(chosen).then((res) => {
                  if (res?.files?.length) {
                    const matched = res.files.find((x) => x.replace(/\\/g, "/").endsWith(chosen.replace(/\\/g, "/"))) ?? res.added ?? chosen;
                    setTargetFile(matched);
                  } else if (res?.added) {
                    setTargetFile(res.added);
                  }
                });
              }}
              onClose={() => setBrowseTarget(false)}
            />
          )}
        </div>)}
    </div>
  );
}
