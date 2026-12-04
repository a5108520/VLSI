import { anyMatcher, isPattern, patternError, PATTERN_HELP } from "../pattern";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type PathsResult } from "../api";
import { sortFindings } from "../model";
import type { Finding, HierarchyRow, InstanceDetail, PortInfo, Summary, TraceResult } from "../types";
import { Icon } from "./Icons";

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
  const [files, setFiles] = useState<{ rel_path: string; language: string }[]>([]);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    api.hierarchy(undefined, 64).then(setInsts).catch(() => setInsts([]));
    api.files().then(setFiles).catch(() => setFiles([]));
  }, []);
  const items = useMemo<PItem[]>(() => {
    const cmd = q.startsWith(">");
    const t = (cmd ? q.slice(1) : q).trim();
    const out: PItem[] = [];
    if (cmd) {
      for (const c of commands) {
        if (c.disabled) continue;
        const s = fuzzy(t, c.label);
        if (s >= 0) out.push({ kind: "command", label: c.label, detail: c.hint ?? "", run: c.run, score: s });
      }
    } else {
      for (const r of insts ?? []) {
        const s = fuzzy(t, r.path);
        if (s >= 0) out.push({ kind: "instance", label: r.name, detail: `${r.path} · ${r.definition}`, run: () => onOpenInstance(r.path), score: s + 0.5 });
      }
      for (const f of files) {
        const s = fuzzy(t, f.rel_path);
        if (s >= 0) out.push({ kind: "file", label: f.rel_path.split("/").pop() ?? f.rel_path, detail: f.rel_path, run: () => onOpenFile(f.rel_path), score: s });
      }
    }
    return out.sort((a, b) => a.score - b.score).slice(0, 60);
  }, [q, insts, files, commands, onOpenInstance, onOpenFile]);
  useEffect(() => setSel(0), [q]);
  const go = (it?: PItem) => { if (!it) return; onClose(); it.run(); };
  return (
    <div className="palette-bg" onMouseDown={onClose}>
      <div className="palette" data-testid="palette" onMouseDown={(e) => e.stopPropagation()}>
        <input ref={input} data-testid="palette-input" value={q} spellCheck={false}
               placeholder={q.startsWith(">") ? "Type a command" : "Search instances and files by name — type > for commands"}
               onChange={(e) => setQ(e.target.value)}
               onKeyDown={(e) => {
                 if (e.key === "Escape") onClose();
                 else if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, items.length - 1)); }
                 else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
                 else if (e.key === "Enter") go(items[sel]);
               }} />
        <div className="palette-list">
          {!q.startsWith(">") && insts === null && <div className="palette-empty">indexing the hierarchy…</div>}
          {items.map((it, i) => (
            <div key={`${it.kind}:${it.detail}:${it.label}`} className={`palette-item ${i === sel ? "sel" : ""}`} data-testid="palette-item"
                 onMouseEnter={() => setSel(i)} onClick={() => go(it)}>
              <span className={`pk ${it.kind}`}><Icon name={it.kind === "file" ? "files" : it.kind === "instance" ? "hierarchy" : "chevronRight"} size={14} /></span>
              <span className="pl">{it.label}</span><span className="pd">{it.detail}</span>
            </div>))}
          {items.length === 0 && (insts !== null || q.startsWith(">")) && <div className="palette-empty">No matches.</div>}
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ overview
interface DefRow { name: string; kind: string; language: string; elaborated: boolean; instances: number; ports: number; issues: number; representative: string | null; file: string | null; line: number | null }

export function OverviewView({ summary, findings, onSelectInstance, onOpenFile, onFilterProblems }: {
  summary: Summary; findings: Finding[]; onSelectInstance: (path: string) => void;
  onOpenFile: (rel: string, line: number) => void; onFilterProblems: (text: string) => void;
}) {
  const [defs, setDefs] = useState<DefRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { api.definitions().then(setDefs).catch((e) => setErr(e.message)); }, [summary.snapshot_id]);
  const shown = useMemo(() => { const m = anyMatcher(q); return defs.filter((d) => m([d.name, d.file])); }, [defs, q]);
  const { sorted, th } = useSort<DefRow>(shown, "instances", true);
  const byCheck = useMemo(() => {
    const m: Record<string, { title: string; sev: string; n: number }> = {};
    for (const f of findings) (m[f.check_id] ??= { title: f.title, sev: f.severity, n: 0 }).n++;
    return Object.entries(m).sort((a, b) => b[1].n - a[1].n);
  }, [findings]);
  const langs = useMemo(() => {
    const m: Record<string, number> = {};
    for (const d of defs) if (d.instances) m[d.language] = (m[d.language] ?? 0) + 1;
    return m;
  }, [defs]);
  const used = defs.filter((d) => d.instances > 0).length;
  const card = (label: string, value: string | number, sub?: string, cls = "") => (
    <div className={`ov-card ${cls}`}><div className="ov-val">{value}</div><div className="ov-label">{label}</div>{sub && <div className="ov-sub">{sub}</div>}</div>);
  return (
    <div className="ov" data-testid="overview">
      <div className="ov-head"><h2>{summary.project}</h2><span className="muted">top <code>{summary.top}</code> · snapshot <code>{summary.snapshot_id}</code> · {summary.created_at}</span></div>
      <div className="ov-cards">
        {card("Instances", summary.counts.instances ?? 0)}
        {card("Modules in use", used, `${defs.length - used} unused · ${Object.entries(langs).map(([k, v]) => `${v} ${k}`).join(", ")}`)}
        {card("Ports / nets", summary.counts.endpoints ?? 0)}
        {card("Connections", summary.counts.edges ?? 0)}
        {card("Errors", summary.issues.error ?? 0, undefined, (summary.issues.error ?? 0) ? "bad" : "good")}
        {card("Warnings", summary.issues.warning ?? 0, `${summary.issues.note ?? 0} notes`, (summary.issues.warning ?? 0) ? "warnc" : "")}
        {card("Compile", summary.compile_pass ? "PASS" : "FAIL", undefined, summary.compile_pass ? "good" : "bad")}
      </div>
      {err && <div className="err">{err}</div>}
      <div className="ov-split">
        <section>
          <div className="ov-sec"><b>Modules</b> <span className="muted">{shown.length} of {defs.length}</span>
            <input className={`ov-filter ${patternError(q) ? "bad" : ""}`} data-testid="ov-filter" placeholder="filter modules / files (glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
            <button onClick={() => downloadCsv("modules.csv", [["module", "kind", "language", "instances", "ports", "issues", "file", "line"], ...sorted.map((d) => [d.name, d.kind, d.language, d.instances, d.ports, d.issues, d.file, d.line])])}>CSV</button></div>
          <div className="ov-table"><table className="grid" data-testid="ov-defs">
            <thead><tr>{th("name", "Module")}{th("kind", "Kind")}{th("language", "Lang")}{th("instances", "Instances", "num")}{th("ports", "Ports", "num")}{th("issues", "Issues", "num")}{th("file", "Source")}</tr></thead>
            <tbody>{sorted.map((d) => (
              <tr key={d.name} data-testid={`ov-def-${d.name}`} className={d.instances ? "" : "dim"}>
                <td>{d.representative ? <a onClick={() => onSelectInstance(d.representative!)} title={`go to ${d.representative}`}>{d.name}</a> : d.name}</td>
                <td>{d.kind.replace("SV_", "").replace("VHDL_", "VHDL ").toLowerCase()}</td><td>{d.language === "vhdl" ? "VHDL" : "SV"}</td>
                <td className="num">{d.instances}</td><td className="num">{d.ports}</td>
                <td className="num">{d.issues ? <a onClick={() => onFilterProblems(d.name)}>{d.issues}</a> : ""}</td>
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

export function PortMapView({ path, onSelectEndpoint, onTrace, onOpenSource }: {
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

// ------------------------------------------------------------------------------------------------ path finder
export function PathFinderView({ from, onShow, onSelectEndpoint }: { from: string; onShow: (t: TraceResult) => void; onSelectEndpoint: (p: string) => void }) {
  const [src, setSrc] = useState(from);
  const [dst, setDst] = useState("");
  const [res, setRes] = useState<TraceResult | null>(null);
  const [many, setMany] = useState<PathsResult | null>(null);
  const [pick, setPick] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (from) setSrc(from); }, [from]);
  const find = () => {
    setBusy(true); setErr(null); setRes(null); setMany(null); setPick(0);
    const s = src.trim(), d = dst.trim();
    // a glob / regex on either side: the shortest path of EVERY matching (source, destination) pair
    (isPattern(s) || isPattern(d)
      ? api.paths(s, d).then((r) => { setMany(r); setRes(r.paths[0] ?? null); })
      : api.path(s, d).then(setRes)).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const bits = (lsb: number | null, w: number | null) => (lsb === null || w === null ? "" : w === 1 ? `[${lsb}]` : `[${lsb + w - 1}:${lsb}]`);
  return (
    <div className="pf" data-testid="pathfinder">
      <div className="pf-bar">
        <label>From</label><input data-testid="pf-from" value={src} placeholder="soc_top.dft_en  or  soc_top.u_cpu.m_*" title={PATTERN_HELP} onChange={(e) => setSrc(e.target.value)} />
        <button title="swap" onClick={() => { setSrc(dst); setDst(src); }}>⇄</button>
        <label>To</label><input data-testid="pf-to" value={dst} placeholder="soc_top.u_x.port  or  soc_top.**.scan_*  or  re:irq" title={PATTERN_HELP} onChange={(e) => setDst(e.target.value)}
                                onKeyDown={(e) => { if (e.key === "Enter") find(); }} />
        <button className="primary" data-testid="pf-go" disabled={busy || !src.trim() || !dst.trim()} onClick={find}>Find path</button>
      </div>
      <div className="muted small pf-help">Shortest chain of connections from one port / net to another across the hierarchy (through port bindings, assignments and logic).
        Either side may be a pattern — glob <code>*</code> (one level) <code>**</code> (any levels) <code>?</code>, or regex <code>re:…</code> / <code>/…/</code> — then every matching pair is searched.</div>
      {err && <div className="err" data-testid="pf-error">{err}</div>}
      {many && (
        <div className="pf-many" data-testid="pf-many">
          <div className="pf-sum"><b>{many.found}</b> path{many.found === 1 ? "" : "s"} · {many.sources} source{many.sources === 1 ? "" : "s"}{many.sources_truncated ? "+" : ""} × {many.destinations} destination{many.destinations === 1 ? "" : "s"}{many.destinations_truncated ? "+" : ""} · {many.unconnected_pairs} pair(s) not connected{many.truncated ? " · list truncated" : ""}</div>
          {many.paths.length > 0 && <div className="xtable pf-list"><table className="grid"><thead><tr><th>Source</th><th /><th>Destination</th><th className="num">Hops</th></tr></thead>
            <tbody>{many.paths.map((p, i) => (
              <tr key={i} data-testid={`pf-path-${i}`} className={`click ${i === pick ? "on" : ""}`} onClick={() => { setPick(i); setRes(p); }}>
                <td><code>{p.root}</code></td><td>→</td><td><code>{p.edges.length ? p.edges[p.edges.length - 1].target : p.root}</code></td><td className="num">{p.edges.length}</td>
              </tr>))}</tbody></table></div>}
        </div>)}
      {many && !many.paths.length && <div className="xnote warn" data-testid="pf-none">No connection between any matching pair.</div>}
      {res && (
        <div data-testid="pf-result">
          {res.edges.length === 0 ? <div className="xnote warn">{res.notes.join(" ") || "No connection between these two points."}</div> : (
            <>
              <div className="pf-sum"><b>{res.edges.length}</b> hop{res.edges.length > 1 ? "s" : ""} · {new Set(res.edges.map((e) => e.target.split(".").slice(0, -1).join("."))).size} instance(s) crossed
                <button data-testid="pf-show" onClick={() => onShow(res)}>Highlight on schematic</button></div>
              <table className="grid"><thead><tr><th className="num">#</th><th>From</th><th /><th>To</th><th>Kind</th></tr></thead>
                <tbody>{res.edges.map((e, i) => (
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
  ["connections_changed", "Connections changed"], ["parameters_changed", "Parameters changed"],
  ["signals_added", "Signals added"], ["signals_removed", "Signals removed"], ["files_changed", "Files changed"],
  ["findings_added", "Findings added"], ["findings_removed", "Findings resolved"],
];

export function SnapshotDiffView({ snaps, current }: { snaps: { snapshot_id: string; created_at: string }[]; current: string }) {
  const ids = snaps.map((s) => s.snapshot_id);
  const [a, setA] = useState(ids.length > 1 ? ids[ids.length - 2] : ids[0] ?? current);
  const [b, setB] = useState(ids[ids.length - 1] ?? current);
  const [res, setRes] = useState<any | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const compare = () => { setErr(null); setRes(null); api.snapDiff(a, b).then((r) => { setRes(r); setOpen({}); }).catch((e) => setErr(e.message)); };
  const label = (s: { snapshot_id: string; created_at: string }) => `${s.snapshot_id}  (${s.created_at.replace("T", " ").slice(0, 19)})`;
  const cell = (x: any) => (typeof x === "string" ? <code>{x}</code> : x.port !== undefined && x.old !== undefined
    ? <><code>{x.port}</code>: <span className="del">{x.old ?? "unconnected"}</span> → <span className="add">{x.new ?? "unconnected"}</span></>
    : x.parameter !== undefined ? <><code>{x.parameter}</code>: <span className="del">{x.old ?? "—"}</span> → <span className="add">{x.new ?? "—"}</span></>
    : x.check !== undefined ? <><span className={`sev ${x.severity}`}>{x.check}</span> <code>{x.endpoint ?? ""}</code></> : JSON.stringify(x));
  return (
    <div className="sd" data-testid="snapdiff">
      <div className="pf-bar">
        <label>From</label><select data-testid="sd-a" value={a} onChange={(e) => setA(e.target.value)}>{snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>{label(s)}</option>)}</select>
        <button title="swap" onClick={() => { setA(b); setB(a); }}>⇄</button>
        <label>To</label><select data-testid="sd-b" value={b} onChange={(e) => setB(e.target.value)}>{snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>{label(s)}</option>)}</select>
        <button className="primary" data-testid="sd-go" onClick={compare}>Compare</button>
      </div>
      {snaps.length < 2 && <div className="muted small pf-help">Only one snapshot exists: apply an edit or rebuild after changing files to have something to compare.</div>}
      {err && <div className="err">{err}</div>}
      {res && (
        <div data-testid="sd-result">
          <div className="sd-chips">
            {SECTIONS.map(([k, t]) => res[k]?.length ? <span key={k} className="chip" onClick={() => setOpen({ ...open, [k]: true })}><b>{res[k].length}</b> {t.toLowerCase()}</span> : null)}
            {SECTIONS.every(([k]) => !res[k]?.length) && <span className="muted">No differences.</span>}
          </div>
          {SECTIONS.filter(([k]) => res[k]?.length).map(([k, t]) => (
            <div key={k} className="sd-sec" data-testid={`sd-section-${k}`}>
              <div className="sd-title" onClick={() => setOpen({ ...open, [k]: !open[k] })}>{open[k] === false ? "▸" : "▾"} {t} <span className="muted">({res[k].length})</span></div>
              {open[k] !== false && <div className="sd-list">{res[k].map((x: any, i: number) => <div key={i} className="sd-row">{cell(x)}</div>)}</div>}
            </div>))}
        </div>)}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ problems
export function ProblemsView({ findings, onOpenFinding, filter }: { findings: Finding[]; onOpenFinding: (f: Finding) => void; filter?: string }) {
  const [sev, setSev] = useState<Record<string, boolean>>({ error: true, warning: true, note: true });
  const [q, setQ] = useState(filter ?? "");
  const [group, setGroup] = useState("none");
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  useEffect(() => { if (filter !== undefined) setQ(filter); }, [filter]);
  const counts = useMemo(() => {
    const c: Record<string, number> = { error: 0, warning: 0, note: 0 };
    for (const f of findings) c[f.severity === "fatal" ? "error" : f.severity]++;
    return c;
  }, [findings]);
  if (!findings.length) return <div className="empty" data-testid="no-issues">No findings.</div>;
  const fm = anyMatcher(q);
  const rows = sortFindings(findings).filter((f) => sev[f.severity === "fatal" ? "error" : f.severity]
    && fm([f.check_id, f.title, f.message, f.instance_path, f.endpoint_path, f.file]));
  const groups: [string, Finding[]][] = group === "none" ? [["", rows]] : Object.entries(rows.reduce((m: Record<string, Finding[]>, f) => {
    const k = group === "check" ? `${f.check_id} · ${f.title}` : (f.instance_path ?? "(design)");
    (m[k] ??= []).push(f); return m;
  }, {}));
  let idx = 0;
  return (
    <div className="pb" data-testid="problems">
      <div className="pb-bar">
        {(["error", "warning", "note"] as const).map((s) => (
          <button key={s} className={`pb-sev ${s} ${sev[s] ? "on" : ""}`} data-testid={`pb-sev-${s}`} onClick={() => setSev({ ...sev, [s]: !sev[s] })}>
            {s === "error" ? "⊗" : s === "warning" ? "⚠" : "ⓘ"} {counts[s]}</button>))}
        <input data-testid="pb-filter" className={patternError(q) ? "bad" : ""} placeholder="Filter (check, text, instance, file; glob, re:)" title={patternError(q) ?? PATTERN_HELP} value={q} onChange={(e) => setQ(e.target.value)} />
        <select data-testid="pb-group" value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="none">no grouping</option><option value="check">group by check</option><option value="instance">group by instance</option></select>
        <span className="muted small">{rows.length} of {findings.length}</span>
      </div>
      <div className="issues" data-testid="issues-list">
        {groups.map(([g, fs]) => (
          <div key={g || "all"}>
            {g && <div className="pb-group" onClick={() => setClosed({ ...closed, [g]: !closed[g] })}>{closed[g] ? "▸" : "▾"} {g} <span className="muted">({fs.length})</span></div>}
            {!closed[g] && fs.map((f) => {
              const i = idx++;
              return (
                <div key={f.id} className={`issue ${f.severity}`} data-testid={`finding-${f.check_id}-${i}`} onClick={() => onOpenFinding(f)}>
                  <span className={`sev ${f.severity}`}>{f.severity.toUpperCase()}</span>
                  <span className="cid">{f.check_id}</span>
                  <span className="ititle">{f.title}</span>
                  <span className="imsg">{f.message}</span>
                  <span className="iloc">{f.file ? `${f.file}:${f.line}` : ""}</span>
                </div>);
            })}
          </div>))}
        {!rows.length && <div className="empty">No finding matches the filter.</div>}
      </div>
    </div>
  );
}
