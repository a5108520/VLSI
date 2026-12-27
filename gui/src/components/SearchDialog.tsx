import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { PlanView, usePlan } from "./ConnectPanel";

/* Pattern Search & Bulk Selection (mockup "Restructuring & deep bulk editing", panels 1 and 4).
   kind:port name:scan_* scope:... dir:input state:open width:1 def:module -> elaborated objects grouped by hierarchy group,
   each with the RTL statement it comes from; a partial selection of a shared statement is flagged and NEVER broadened silently. */
/* eslint-disable @typescript-eslint/no-explicit-any */

interface Group { group: string; count: number; states: Record<string, number>; paths: string[]; paths_truncated?: boolean }
interface Result { query: string; total: number; truncated: boolean; groups: Group[]; hits: any[]; templates: any[] }
interface Impact { selected: number; any_shared: boolean; templates: { key: string; file: string; line: number; text: string; selected: number; affected: number; shared: boolean; unselected_sample: string[] }[]; no_template: string[] }

type GroupBy = "hierarchy" | "module" | "name" | "statement";
const GROUP_LABEL: Record<GroupBy, string> = { hierarchy: "Hierarchy group (elaborated instances)", module: "Module (definition)", name: "Port / net name", statement: "RTL statement" };

const HISTORY_KEY = "sb.search.history";
const MAX_HISTORY = 15;
function loadSearchHistory(): string[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter((x): x is string => typeof x === "string" && x.trim().length > 0).slice(0, MAX_HISTORY) : [];
  } catch { return []; }
}
function pushSearchHistory(query: string): string[] {
  const q = query.trim();
  if (!q) return loadSearchHistory();
  const next = [q, ...loadSearchHistory().filter((x) => x !== q)].slice(0, MAX_HISTORY);
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(next)); } catch { /* ignore storage quota */ }
  return next;
}
function clearSearchHistory(): void {
  try { localStorage.removeItem(HISTORY_KEY); } catch { /* ignore */ }
}

let lastQuery = "kind:port dir:input state:open";

// the query language, shown in the dialog (? Syntax); every example is clickable
const SYNTAX: { f: string; values: string; means: string; ex: string }[] = [
  { f: "kind:", values: "port | net | variable | signal | instance", means: "what to find (signal = ports + nets + variables); default port", ex: "kind:instance def:gpc_top" },
  { f: "name:", values: "text, glob, re:regex (prefix - to negate)", means: "object name (exact; * ? glob; re: or /…/ regex, case-insensitive)", ex: "kind:port name:scan_*" },
  { f: "scope:", values: "path, glob, re:regex", means: "where in the hierarchy (a literal path is a prefix; * one level, ** any levels)", ex: "kind:port scope:soc_top.u_cluster.** name:clk" },
  { f: "dir:", values: "input | output | inout (comma = OR)", means: "port direction", ex: "kind:port dir:output state:open" },
  { f: "state:", values: "open | connected | driven | undriven", means: "ports: bound or not in the parent; nets: fully driven or not", ex: "kind:port dir:input state:open" },
  { f: "width:", values: "N, >N, >=N, <N, <=N, lo..hi", means: "bit width (exact or range)", ex: "kind:port width:8..32" },
  { f: "loads: / drivers:", values: "N, >N, >=N, lo..hi (prefix - to negate)", means: "fanout load count or driver count", ex: "kind:port dir:output loads:0" },
  { f: "def:", values: "module name, glob, re:", means: "the module (definition) the object belongs to", ex: "kind:signal def:cpu driver:ff" },
  { f: "driver:", values: "ff | comb | latch | always | assign | none", means: "what assigns it, from the compiled processes (ff = always_ff; always = plain always / VHDL process, clocked or not is not decided)", ex: "kind:signal driver:ff" },
  { f: "unconnected", values: "(word)", means: "same as state:open", ex: "kind:port dir:input unconnected" },
  { f: "free words", values: "text, glob, re: (prefix - to exclude)", means: "every word must match the name (literal = substring)", ex: "kind:signal rst -name:*_test*" },
];

// ready-made extractions (each is an ordinary query: edit it freely); driver: comes from the compiled processes
const PRESETS: { label: string; q: string; file: string }[] = [
  { label: "Flip-flops (assigned in always_ff)", q: "kind:signal driver:ff", file: "flops" },
  { label: "Latches (always_latch)", q: "kind:signal driver:latch", file: "latches" },
  { label: "Combinational (always_comb)", q: "kind:signal driver:comb", file: "comb" },
  { label: "Plain always / VHDL process (clocked or not: not decided)", q: "kind:signal driver:always", file: "always" },
  { label: "Reset signals (by name)", q: "kind:signal name:re:rst|reset", file: "resets" },
  { label: "Clock signals (by name)", q: "kind:signal name:re:clk|clock", file: "clocks" },
  { label: "Unconnected input ports", q: "kind:port dir:input state:open", file: "open_inputs" },
  { label: "Undriven nets / variables", q: "kind:signal driver:none state:undriven", file: "undriven" },
  { label: "Every instance", q: "kind:instance", file: "instances" },
];

export function SearchDialog({ onClose, onTrace, onSelectObject, onOpenFile, scope, onApplied, readOnly, init }: {
  onClose: () => void;
  onTrace: (endpoint: string) => void;
  onSelectObject?: (path: string, kind: string) => void;
  onOpenFile?: (rel_path: string, line: number) => void;
  scope: string;
  onApplied: () => void;
  readOnly?: boolean;
  init?: { query?: string; source: string };
}) {
  const [q, setQ] = useState(init?.query ?? lastQuery);
  const [history, setHistory] = useState<string[]>(() => loadSearchHistory());
  const [groupBy, setGroupBy] = useState<GroupBy>("hierarchy");
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [groupPaths, setGroupPaths] = useState<Record<string, string[]>>({});
  const [loadingGroup, setLoadingGroup] = useState<string | null>(null);
  const [impact, setImpact] = useState<Impact | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [ranQuery, setRanQuery] = useState<string | null>(null);   // the query the shown results came from
  const [keepPattern, setKeepPattern] = useState(true);
  const [busy, setBusy] = useState(false);
  const [expMenu, setExpMenu] = useState(false);
  const [help, setHelp] = useState(false);
  const [expFile, setExpFile] = useState("search");
  const doExport = (format: string, selectedOnly: boolean) => {
    setExpMenu(false); setErr(null); setSaved(null);
    api.exportSearch(q, format, selectedOnly ? [...sel] : null, expFile.replace(/[^A-Za-z0-9_.-]/g, "_") || "search")
      .then((n) => setSaved(`Exported ${n} row${n === 1 ? "" : "s"} to ${expFile}.${format}`)).catch((e) => setErr(e.message));
  };
  const [bulk, setBulk] = useState(!!init?.source);
  const [bSource, setBSource] = useState(init?.source ?? "");
  const [bStrategy, setBStrategy] = useState("AUTO");   // AUTO: route through ports when the source is a hierarchical path
  const [bMode, setBMode] = useState("connect");
  const [bBits, setBBits] = useState("");
  const [bPer, setBPer] = useState("none");          // none | bit | slice  (copies of a generate statement)
  const [bGenvar, setBGenvar] = useState("i");
  const [bSlice, setBSlice] = useState("");
  const [bTie, setBTie] = useState("");
  const [bOp, setBOp] = useState("connect");   // ports: connect | tie | disconnect; instances: set_parameter | remove | flatten | move_out | move_into | group | convert_named
  const [bTieVal, setBTieVal] = useState("'0");
  const [bTieCustom, setBTieCustom] = useState("");
  const [bInto, setBInto] = useState("");
  const [bModule, setBModule] = useState("");
  const [bInstName, setBInstName] = useState("");
  const [bRemoveSrc, setBRemoveSrc] = useState(false);
  const [bParam, setBParam] = useState("");
  const [bValue, setBValue] = useState("");
  const P = usePlan(onApplied);
  // the new ports a routed plan adds, once per module (the route is shared by all destinations)
  const routes = useMemo(() => [...new Set(((P.plan?.report as any)?.promotions ?? [])
    .flatMap((p: any) => (p.ports_added ?? []).map((a: any) => `${a.module}.${a.name} (${a.direction})`)))] as string[], [P.plan]);
  const bulkReport = ((P.plan?.report as any)?.bulk_connect ?? (P.plan?.report as any)?.bulk_disconnect ?? (P.plan?.report as any)?.bulk_set_parameter) as { kind: string; destinations: string[]; statement: string; shared_by: number }[] | undefined;

  // a search on a big design can take long: the newest query always wins (a slow older answer is ignored), the button
  // stays usable, the elapsed time is shown and Cancel frees the dialog (the server may still finish the old one)
  const searchSeq = useRef(0);
  const [elapsed, setElapsed] = useState(0);
  const runQuery = (query: string) => {
    const n = ++searchSeq.current;
    setBusy(true); setErr(null); setSaved(null);
    lastQuery = query;   // the dialog reopens on the last query
    setHistory(pushSearchHistory(query));
    api.search(query).then((r) => { if (n !== searchSeq.current) return; setRes(r); setRanQuery(query); setSel(new Set()); setImpact(null); setOpen({}); setGroupPaths({}); setLoadingGroup(null); })
      .catch((e) => { if (n !== searchSeq.current) return; setRes(null); setErr(e.message); })
      .finally(() => { if (n === searchSeq.current) setBusy(false); });
  };
  const search = () => runQuery(q);
  const cancelSearch = () => {
    searchSeq.current++; setBusy(false);
    setErr("Search cancelled. The server may still finish it in the background; its result is ignored.");
  };
  useEffect(() => {
    if (!busy) { setElapsed(0); return; }
    const t0 = Date.now();
    const id = setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, [busy]);
  // no automatic search on open (on a big design the last query can run for minutes); only a query handed in by another
  // view (e.g. the schematic filter) runs at once
  useEffect(() => { if (init?.query) search(); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  // the rows of the table, grouped as the engineer chooses (client side, from the hits)
  const groups: Group[] = useMemo(() => {
    if (!res) return [];
    if (groupBy === "hierarchy") return res.groups;
    const m = new Map<string, Group>();
    for (const h of res.hits) {
      const k = groupBy === "module" ? (h.definition ?? "?") : groupBy === "name" ? h.name : (h.template ? `${h.template.file}:${h.template.line}  ${h.template.text}` : "(no statement)");
      const g: Group = m.get(k) ?? { group: k, count: 0, states: {}, paths: [] };
      g.count++; g.paths.push(h.path); g.states[h.state] = (g.states[h.state] ?? 0) + 1;
      m.set(k, g);
    }
    return [...m.values()].sort((a, b) => a.group.localeCompare(b.group));
  }, [res, groupBy]);
  const hitByPath = useMemo(() => {
    const m = new Map<string, any>();
    for (const h of res?.hits ?? []) m.set(h.path, h);
    return m;
  }, [res]);
  const strategy = bStrategy === "AUTO" ? (bSource.includes(".") ? "PROMOTE_THROUGH_PORTS" : "SAME_SCOPE") : bStrategy;

  const seq = useRef(0);
  useEffect(() => {
    if (!sel.size) { setImpact(null); return; }
    const n = ++seq.current;
    const t = setTimeout(() => api.impact([...sel]).then((r) => { if (n === seq.current) setImpact(r); }).catch(() => { if (n === seq.current) setImpact(null); }), 150);
    return () => clearTimeout(t);
  }, [sel]);

  const toggle = (paths: string[], on: boolean) => {
    setSel((prev) => {
      const s = new Set(prev);
      paths.forEach((p) => (on ? s.add(p) : s.delete(p)));
      return s;
    });
  };
  const resolvedPaths = (g: Group) => groupPaths[g.group] ?? g.paths;
  const isCapped = (g: Group) => groupBy === "hierarchy" && (g.paths_truncated || g.count > resolvedPaths(g).length);
  const fetchFullGroup = async (g: Group): Promise<string[]> => {
    const cur = resolvedPaths(g);
    if (!isCapped(g) || !ranQuery) return cur;
    setLoadingGroup(g.group);
    try {
      const r = await api.searchGroupPaths(ranQuery, g.group);
      setGroupPaths((prev) => ({ ...prev, [g.group]: r.paths }));
      return r.paths;
    } catch (e: any) {
      setErr(e?.message ?? "Failed to fetch all paths for group");
      return cur;
    } finally {
      setLoadingGroup((curG) => (curG === g.group ? null : curG));
    }
  };
  const toggleGroup = (g: Group, on: boolean) => {
    if (isCapped(g) && ranQuery) {
      fetchFullGroup(g).then((all) => toggle(all, on));
    } else {
      toggle(resolvedPaths(g), on);
    }
  };
  const groupState = (g: Group) => {
    const ps = resolvedPaths(g);
    const n = ps.filter((p) => sel.has(p)).length;
    if (n === 0) return "none";
    if (n >= g.count && !isCapped(g)) return "all";
    return n === ps.length && !isCapped(g) ? "all" : "some";
  };
  const stateText = (g: Group) => Object.entries(g.states).map(([k, v]) => `${k} ${v}`).join(", ");

  // explicit expansion: every object that the shared statements drive (the user asked for it; never automatic)
  const expand = () => {
    if (!impact || !res) return;
    const s = new Set(sel);
    for (const t of impact.templates) if (t.shared) res.hits.filter((h) => h.template?.key === t.key).forEach((h) => s.add(h.path));
    setSel(s);
  };
  const saveSel = () => {
    const name = window.prompt("Save the selected objects as:", "");
    if (!name) return;
    api.saveBulk(name, [...sel], q).then((r) => setSaved(`Saved “${r.name}” (${r.count} objects)`)).catch((e) => setErr(e.message));
  };
  const shared = useMemo(() => impact?.templates.filter((t) => t.shared) ?? [], [impact]);
  // instance operations: an instance inside another selected one is left out (the outer edit already covers it)
  const selList = [...sel];
  const tops = selList.filter((p) => !selList.some((o) => o !== p && p.startsWith(o + ".")));
  const parentOf = (p: string) => p.slice(0, Math.max(0, p.lastIndexOf(".")));
  const sameParent = tops.length > 0 && tops.every((p) => parentOf(p) === parentOf(tops[0]));
  const IDENT_RX = /^[A-Za-z_][A-Za-z0-9_$]*$/;
  // keep the SEARCH (not the ticked paths) in the operation: it is re-run on every replay of a recipe. Only offered when every
  // match is ticked (the pattern and the selection are then the same set); never widens a partial selection.
  const canKeep = !!res && ranQuery !== null && !res.truncated && res.hits.length > 0 && sel.size === res.hits.length && res.hits.every((h: any) => sel.has(h.path));
  const pat = keepPattern && canKeep ? { select: ranQuery } : null;
  const pick = (key: string, list: string[]): Record<string, unknown> => (pat ?? { [key]: list });
  const previewEach = (list: string[], mk: (p: string) => any) => P.preview(list.map(mk));

  return (
    <div className="xmodal-bg" onClick={onClose}>
      <div className="xmodal dlg wide" data-testid="dlg-search" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>Pattern Search &amp; Bulk Selection</h4><button data-testid="dlg-close" onClick={onClose}>✕</button></div>
        <div className="muted dlg-sub">Find and select many elaborated objects across the hierarchy. Scope hint: you are viewing <code>{scope}</code> (add <code>scope:{scope}</code> to limit).</div>
        <div className="xrow"><label>Query:</label>
          <input data-testid="sr-query" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") search(); }}
                 placeholder="kind:port|net|variable|signal|instance name:scan_* scope:soc_top.u_cluster dir:input state:open width:1 def:gpc_top driver:ff|comb|latch|always|assign|none" />
          <button className="primary" data-testid="sr-go" onClick={search} title={busy ? "Run this query instead of the one still running" : "Run the query (Enter)"}>Search</button>
          {busy && <><span className="muted small" data-testid="sr-busy"><span className="spin" /> Searching… {elapsed}s</span>
            <button data-testid="sr-cancel" onClick={cancelSearch} title="Stop waiting for this search">Cancel</button></>}
          <select data-testid="sr-preset" value="" title="Ready-made extractions (flip-flops, resets, ...)"
                  onChange={(e) => { const p = PRESETS[Number(e.target.value)]; if (p) { setQ(p.q); setExpFile(p.file);
                    runQuery(p.q); } }}>
            <option value="">Presets…</option>{PRESETS.map((p, i) => <option key={p.file} value={i}>{p.label}</option>)}</select>
          <button data-testid="sr-help" className={help ? "primary" : ""} title="Supported filters and examples" onClick={() => setHelp((v) => !v)}>? Syntax</button></div>
        {history.length > 0 && (
          <div className="xrow small sr-history" data-testid="sr-history">
            <span className="muted">Recent:</span>
            <div className="sr-history-chips">
              {history.slice(0, 6).map((hq, idx) => (
                <button key={hq} className={`sr-hist-chip${hq === q ? " on" : ""}`} data-testid={`sr-hist-${idx}`}
                        title={`Run: ${hq}`} onClick={() => { setQ(hq); runQuery(hq); }}>
                  <code>{hq}</code>
                </button>
              ))}
              {history.length > 6 && (
                <select className="sr-hist-more" data-testid="sr-hist-more" value="" title="More recent queries"
                        onChange={(e) => { if (e.target.value) { setQ(e.target.value); runQuery(e.target.value); } }}>
                  <option value="">+{history.length - 6} more…</option>
                  {history.slice(6).map((hq) => <option key={hq} value={hq}>{hq}</option>)}
                </select>
              )}
            </div>
            <button className="small sr-hist-clear" data-testid="sr-hist-clear" title="Clear saved query history"
                    onClick={() => { clearSearchHistory(); setHistory([]); }}>Clear</button>
          </div>
        )}
        {help && <div className="xtable small sr-syntax" data-testid="sr-syntax" style={{ maxHeight: 220 }}>
          <table className="grid"><thead><tr><th>Filter</th><th>Values</th><th>Meaning</th><th>Example (click to use)</th></tr></thead><tbody>
            {SYNTAX.map((s) => <tr key={s.f}><td><code>{s.f}</code></td><td>{s.values}</td><td>{s.means}</td>
              <td><a href="#" data-testid={`sr-ex-${s.f.replace(/\W/g, "")}`} onClick={(e) => { e.preventDefault(); setQ(s.ex); }}><code>{s.ex}</code></a></td></tr>)}
          </tbody></table>
          <div className="muted" style={{ padding: "4px 6px" }}>Filters combine with AND; quote a value with spaces (<code>name:"a b"</code>). Results can be exported (Export ▾) as csv / tsv / txt / json, or from the CLI: <code>socbuilder search "kind:signal driver:ff" -o flops.csv</code>.</div>
        </div>}
        {err && <div className="err" data-testid="sr-error">{err}</div>}
        {!res && !busy && !err && <div className="muted" data-testid="sr-idle">Press Search or Enter to run the query.</div>}
        {res && <div className="muted" data-testid="sr-summary">{res.total} elaborated object{res.total === 1 ? "" : "s"} · {res.templates.length} source statement{res.templates.length === 1 ? "" : "s"} · {res.groups.length} hierarchy group{res.groups.length === 1 ? "" : "s"}{res.truncated ? " · list truncated" : ""}</div>}
        <div className="xrow small"><label>Group by:</label>
          {(Object.keys(GROUP_LABEL) as GroupBy[]).map((g) => (
            <button key={g} data-testid={`sr-groupby-${g}`} className={groupBy === g ? "primary" : ""} onClick={() => { setGroupBy(g); setOpen({}); }}>
              {g === "hierarchy" ? "Hierarchy" : g === "module" ? "Module" : g === "name" ? "Name" : "RTL statement"}</button>))}
          {res && res.hits.length > 0 && <>
            <button data-testid="sr-all" style={{ marginLeft: "auto" }} onClick={() => setSel(new Set(res.hits.map((h: any) => h.path)))}>Select all {res.hits.length}</button>
            <button data-testid="sr-none" onClick={() => setSel(new Set())}>Clear</button></>}
        </div>
        <div className="xtable" style={{ maxHeight: 230 }}>
          <table className="grid" data-testid="sr-groups"><thead><tr><th style={{ width: 28 }} /><th>{GROUP_LABEL[groupBy]}</th><th style={{ width: 70 }}>Count</th><th>State</th></tr></thead>
            <tbody>{groups.map((g, i) => {
              const gPaths = resolvedPaths(g);
              const capped = isCapped(g);
              const isBusyG = loadingGroup === g.group;
              return (
              <Fragment key={g.group}>
                <tr data-testid={`sr-group-${i}`}>
                  <td><input type="checkbox" data-testid={`sr-gcheck-${i}`} disabled={isBusyG} checked={groupState(g) === "all"} ref={(el) => { if (el) el.indeterminate = groupState(g) === "some"; }}
                             onChange={(e) => toggleGroup(g, e.target.checked)} /></td>
                  <td><span className="twisty" onClick={() => setOpen({ ...open, [g.group]: !open[g.group] })}>{open[g.group] ? "▾" : "▸"}</span> <code>{g.group}</code>
                    {isBusyG && <span className="muted small"> loading all {g.count}…</span>}
                    {!isBusyG && capped && <span className="warnicon small" data-testid={`sr-group-cap-${i}`} title={`Showing ${gPaths.length} of ${g.count}; ticking the group checkbox fetches all ${g.count} paths`}> ⚠ {gPaths.length}/{g.count} (tick fetches all)</span>}</td>
                  <td>{g.count}</td><td>{stateText(g)}</td></tr>
                {open[g.group] && gPaths.map((p) => {
                  const h = hitByPath.get(p);
                  const drvArr = Array.isArray(h?.driver) ? h.driver : h?.driver ? [String(h.driver)] : [];
                  const widthLabel = h?.range ? `${h.range} (${h.width}b)` : h?.width != null ? `${h.width}b` : null;
                  const loc = h?.declared ?? h?.template;
                  const meta = [
                    h?.direction,
                    widthLabel,
                    h?.state,
                    drvArr.length ? `drv:${drvArr.join(",")}` : null,
                    h?.kind === "instance" && h?.definition ? h.definition : null,
                  ].filter(Boolean);
                  return (
                    <tr key={p} className="sub" data-testid={`sr-item`}>
                      <td><input type="checkbox" checked={sel.has(p)} onChange={(e) => toggle([p], e.target.checked)} /></td>
                      <td colSpan={2}>
                        <div className="sr-hit-row">
                          {onSelectObject ? (
                            <a href="#" className="click" title="Jump to this object in the schematic & inspector"
                               onClick={(e) => { e.preventDefault(); onSelectObject(p, h?.kind ?? "port"); onClose(); }}><code>{p}</code></a>
                          ) : <code>{p}</code>}
                          {loc?.file && (
                            onOpenFile ? (
                              <a href="#" className="sr-hit-rtl muted small" data-testid="sr-hit-rtl"
                                 title={`Open RTL ${loc.file}:${loc.line ?? 1}`}
                                 onClick={(e) => { e.preventDefault(); onOpenFile(loc.file, loc.line ?? 1); onClose(); }}>
                                {String(loc.file).split(/[\\/]/).pop()}:{loc.line ?? 1}
                              </a>
                            ) : <span className="sr-hit-rtl muted small">{String(loc.file).split(/[\\/]/).pop()}:{loc.line ?? 1}</span>
                          )}
                        </div>
                      </td>
                      <td className="muted small sr-hit-meta" data-testid="sr-hit-meta">{meta.join(" · ")}</td>
                    </tr>
                  );
                })}
                {open[g.group] && capped && (
                  <tr key={`${g.group}:cap`} className="sub">
                    <td />
                    <td colSpan={3} className="warnicon small">
                      ⚠ Showing {gPaths.length} of {g.count} objects in this group.{" "}
                      <button className="small" data-testid={`sr-group-load-${i}`} disabled={isBusyG}
                              onClick={() => { fetchFullGroup(g); }}>
                        {isBusyG ? "Loading…" : `Load all ${g.count} paths`}
                      </button>
                    </td>
                  </tr>
                )}
              </Fragment>);
            })}
              {res && !groups.length && <tr><td colSpan={4} className="muted">Nothing matches.</td></tr>}</tbody></table>
        </div>
        <div className="xtable-title">Source template for the selected objects</div>
        <div className="xtable small" data-testid="sr-templates">
          <table className="grid"><thead><tr><th>Statement</th><th>RTL</th><th>Selected</th><th>Affected by editing it</th></tr></thead><tbody>
            {(impact?.templates ?? []).map((t) => (
              <tr key={t.key}><td><code>{t.file}:{t.line}</code></td><td><code>{t.text}</code></td><td>{t.selected}</td>
                <td>{t.affected}{t.shared && <span className="warnicon"> ⚠ shared</span>}</td></tr>))}
            {!impact && <tr><td colSpan={4} className="muted">Select objects to see the RTL statements they come from.</td></tr>}
          </tbody></table>
        </div>
        {shared.length > 0 && (
          <div className="xnote warn" data-testid="sr-shared-warning">
            <b>Selected objects share RTL.</b> {shared.map((t) => `${t.selected} selected / ${t.affected} affected by a direct edit of ${t.file}:${t.line}`).join("; ")}.
            Editing this binding directly would change all of them. Nothing is broadened automatically.
            <div className="xrow" style={{ marginTop: 6 }}>
              <button data-testid="sr-expand" onClick={expand}>Expand selection to all {shared.reduce((n, t) => n + t.affected, 0)} affected objects</button>
              <button data-testid="sr-keep" onClick={() => setImpact({ ...impact!, templates: impact!.templates.map((t) => ({ ...t, shared: false })), any_shared: false })}>Keep my selection (read-only use)</button>
              <span className="muted small">Conditional mapping (parameter / generate-if) is NOT IMPLEMENTED.</span>
            </div>
          </div>)}
        {saved && <div className="xnote ok" data-testid="sr-saved">{saved}</div>}
        <div className="dlg-actions" style={{ gap: 8 }}>
          <span className="muted" style={{ marginRight: "auto" }} data-testid="sr-selcount">{sel.size} selected</span>
          <span className="sr-export" style={{ position: "relative" }}>
            <button data-testid="sr-export" disabled={!res || !res.total} onClick={() => setExpMenu((v) => !v)}
                    title="Write the results to a file: every match, or only the selected objects">Export ▾</button>
            {expMenu && <div className="menu sr-export-menu" data-testid="sr-export-menu" style={{ position: "absolute", bottom: "100%", right: 0, zIndex: 50, minWidth: 260, padding: 6 }}>
              <div className="xrow small"><label>File name:</label><input data-testid="sr-export-name" style={{ width: 120 }} value={expFile} onChange={(e) => setExpFile(e.target.value)} /></div>
              {(["csv", "tsv", "txt", "json"] as const).map((f) => (
                <div key={f} className="xrow small">
                  <button data-testid={`sr-export-all-${f}`} onClick={() => doExport(f, false)}>All {res?.total} → .{f}</button>
                  <button data-testid={`sr-export-sel-${f}`} disabled={!sel.size} onClick={() => doExport(f, true)}>Selected {sel.size} → .{f}</button>
                </div>))}
              <div className="muted small">csv / tsv: path, name, kind, direction, width, range, module, state, driver, declaration and statement. txt: one path per line.</div>
            </div>}
          </span>
          <button data-testid="sr-save" disabled={!sel.size} onClick={saveSel}>Save Selection…</button>
          <button data-testid="sr-trace" disabled={!sel.size} onClick={() => { onTrace([...sel][0]); onClose(); }}>Trace first selected</button>
          <button data-testid="sr-connect" disabled={!sel.size || readOnly} title={readOnly ? "read-only: older snapshot" : "Connect, tie, float, set parameters, remove, flatten, move, group… the selection in ONE validated plan"}
                  onClick={() => { setBulk(true); P.reset(); }}>Edit Selected…</button>
        </div>
        {bulk && (
          <div className="bulkbox" data-testid="sr-bulk">
            <div className="xtable-title">Apply to {sel.size} selected object(s)</div>
            <label className="chk small" data-testid="sr-keep-pattern" title={canKeep ? "The change set stores the search; a recipe re-runs it on every new delivery (new matches included)" : "Tick every match to keep the search as a pattern"}>
              <input type="checkbox" data-testid="sr-keep-pattern-box" checked={keepPattern && canKeep} disabled={!canKeep} onChange={(e) => { setKeepPattern(e.target.checked); P.reset(); }} />
              {" "}Keep the search as a pattern (a recipe re-runs <code>{ranQuery ?? q}</code> on the new design){!canKeep && res && res.hits.length > 0 && <span className="muted"> - {res.truncated ? "the list is truncated" : `you ticked ${sel.size} of ${res.hits.length}: the pattern would match all ${res.hits.length}, so the ticked paths are stored`}</span>}</label>
            <div className="xrow"><label>Operation:</label>
              <select data-testid="sr-bulk-op" value={bOp} onChange={(e) => { setBOp(e.target.value); P.reset(); }}>
                <optgroup label="Ports">
                  <option value="connect">Connect ports to one source</option>
                  <option value="tie">Tie ports to a constant</option>
                  <option value="disconnect">Leave ports floating (disconnect)</option></optgroup>
                <optgroup label="Instances">
                  <option value="set_parameter">Set a parameter on instances</option>
                  <option value="remove">Remove instances</option>
                  <option value="flatten">Flatten instances (ungroup one level)</option>
                  <option value="move_out">Move instances out one level</option>
                  <option value="move_into">Move instances into a sibling instance</option>
                  <option value="group">Group instances into a new module</option>
                  <option value="convert_named">Convert connections to named ports</option></optgroup></select>
              <span className="muted small">Ports and instances: pick the group that matches what you selected; anything else is refused in the preview with the reason.</span></div>
            {bOp === "tie" && <div className="xrow"><label>Constant:</label>
              <select data-testid="sr-bulk-tieval" value={bTieVal} onChange={(e) => { setBTieVal(e.target.value); P.reset(); }}>
                <option value="'0">'0 (every bit low)</option><option value="'1">'1 (every bit high)</option>
                <option value="1'b0">1'b0</option><option value="1'b1">1'b1</option><option value="custom">other…</option></select>
              {bTieVal === "custom" && <input data-testid="sr-bulk-tiecustom" style={{ width: 120 }} value={bTieCustom} placeholder="8'hA5" onChange={(e) => setBTieCustom(e.target.value)} />}
              <label>Existing connections:</label>
              <select data-testid="sr-bulk-tiemode" value={bMode} onChange={(e) => setBMode(e.target.value)}>
                <option value="connect">only unconnected ports</option><option value="reconnect">replace what is there</option></select>
              <button className="primary" data-testid="sr-bulk-preview-tie" disabled={P.busy || !sel.size || (bTieVal === "custom" && !bTieCustom.trim())}
                onClick={() => P.preview([{ operation: "bulk_connect", ...pick("destinations", selList), source: bTieVal === "custom" ? bTieCustom.trim() : bTieVal,
                  mode: bMode, strategy: "SAME_SCOPE", per_copy: "none" }])}>Preview RTL…</button></div>}
            {["remove", "flatten", "move_out", "convert_named"].includes(bOp) && <div className="xrow">
              {bOp === "remove" && <label className="chk"><input type="checkbox" data-testid="sr-bulk-rmsrc" checked={bRemoveSrc} onChange={(e) => setBRemoveSrc(e.target.checked)} /> also unlist source files that become unused (files stay on disk)</label>}
              <span className="muted small" data-testid="sr-bulk-tops">{tops.length} instance(s){tops.length < sel.size ? ` · ${sel.size - tops.length} inside another selected instance left out` : ""}</span>
              <button className="primary" data-testid="sr-bulk-preview-inst" disabled={P.busy || !tops.length}
                onClick={() => previewEach(tops, (p) => bOp === "remove" ? { operation: "remove_ip", instance: p, remove_sources: bRemoveSrc }
                  : bOp === "flatten" ? { operation: "flatten_instance", instance: p }
                  : bOp === "move_out" ? { operation: "move_instance_out", instance: p }
                  : { operation: "convert_named", instance: p })}>Preview RTL…</button></div>}
            {bOp === "move_into" && <div className="xrow"><label>Into instance:</label>
              <input data-testid="sr-bulk-into" value={bInto} placeholder="soc_top.u_sibling (same parent)" onChange={(e) => setBInto(e.target.value)} />
              <button className="primary" data-testid="sr-bulk-preview-into" disabled={P.busy || !bInto.trim() || !tops.filter((p) => p !== bInto.trim()).length}
                onClick={() => previewEach(tops.filter((p) => p !== bInto.trim()), (p) => ({ operation: "move_instance", instance: p, into: bInto.trim() }))}>Preview RTL…</button></div>}
            {bOp === "group" && <div className="xrow"><label>New module:</label>
              <input data-testid="sr-bulk-module" style={{ width: 150 }} value={bModule} placeholder="my_cluster" onChange={(e) => setBModule(e.target.value)} />
              <label>Instance name:</label>
              <input data-testid="sr-bulk-instname" style={{ width: 150 }} value={bInstName} placeholder="u_my_cluster" onChange={(e) => setBInstName(e.target.value)} />
              <button className="primary" data-testid="sr-bulk-preview-group" disabled={P.busy || !sameParent || !IDENT_RX.test(bModule.trim()) || !IDENT_RX.test(bInstName.trim())}
                onClick={() => P.preview([{ operation: "extract_hierarchy", instances: tops, module: bModule.trim(), instance_name: bInstName.trim() }])}>Preview RTL…</button>
              {tops.length > 0 && !sameParent && <span className="warnicon" data-testid="sr-bulk-parent">⚠ all selected instances must have the same parent</span>}</div>}
            {bOp === "set_parameter" && <div className="xrow"><label>Parameter:</label>
              <input data-testid="sr-bulk-param" value={bParam} placeholder="NAME" onChange={(e) => setBParam(e.target.value)} />
              <label>Value:</label><input data-testid="sr-bulk-value" value={bValue} placeholder="constant expression" onChange={(e) => setBValue(e.target.value)} />
              <button className="primary" data-testid="sr-bulk-preview-param" disabled={P.busy || !bParam.trim() || !bValue.trim()}
                onClick={() => P.preview([{ operation: "bulk_set_parameter", ...pick("instances", [...sel]), name: bParam.trim(), value: /^-?\d+$/.test(bValue.trim()) ? Number(bValue.trim()) : bValue.trim() }])}>Preview RTL…</button></div>}
            {bOp === "disconnect" && <div className="xrow">
              <button className="primary" data-testid="sr-bulk-preview-disc" disabled={P.busy}
                onClick={() => P.preview([{ operation: "bulk_disconnect", ...pick("ports", [...sel]) }])}>Preview RTL…</button></div>}
            {bOp === "connect" && <><div className="xrow"><label>Source:</label>
              <input data-testid="sr-bulk-source" value={bSource} placeholder="signal name in the destinations' scope, or soc_top.scan_mode, or 1'b0" onChange={(e) => setBSource(e.target.value)} />
              <label>Bits:</label><input style={{ width: 70 }} data-testid="sr-bulk-bits" value={bBits} placeholder="7:0" onChange={(e) => setBBits(e.target.value)} /></div>
            <div className="xrow"><label>Existing connections:</label>
              <select data-testid="sr-bulk-mode" value={bMode} onChange={(e) => setBMode(e.target.value)}>
                <option value="connect">only unconnected ports</option><option value="reconnect">replace what is there</option></select>
              <label>Route:</label>
              <select data-testid="sr-bulk-strategy" value={bStrategy} onChange={(e) => setBStrategy(e.target.value)}>
                <option value="AUTO">auto: route through new ports when needed</option>
                <option value="SAME_SCOPE">source visible in each parent</option><option value="PROMOTE_THROUGH_PORTS">promote through ports (shared routes built once)</option></select>
              <button className="primary" data-testid="sr-bulk-preview" disabled={P.busy || !bSource.trim()}
                onClick={() => P.preview([{ operation: "bulk_connect", ...pick("destinations", [...sel]), source: bSource.trim(), bits: bPer === "none" ? (bBits.trim() || null) : null,
                  mode: bMode, strategy, per_copy: bPer, genvar: bPer === "none" ? null : (bGenvar.trim() || null),
                  slice_width: bPer === "slice" && bSlice.trim() ? Number(bSlice) : null, shared_tie: bTie.trim() || null }])}>Preview RTL…</button></div>
            <div className="xrow"><label>Generate copies:</label>
              <select data-testid="sr-bulk-per" value={bPer} onChange={(e) => setBPer(e.target.value)}>
                <option value="none">same source for every copy</option><option value="bit">copy i ← source[i]</option><option value="slice">copy i ← source[i*W +: W]</option></select>
              {bPer !== "none" && <><label>Loop variable:</label><input style={{ width: 60 }} data-testid="sr-bulk-genvar" value={bGenvar} onChange={(e) => setBGenvar(e.target.value)} title="the genvar of the generate loop, as written in the RTL" /></>}
              {bPer === "slice" && <><label>W:</label><input style={{ width: 50 }} data-testid="sr-bulk-slice" value={bSlice} placeholder="port" onChange={(e) => setBSlice(e.target.value)} /></>}
              {strategy === "PROMOTE_THROUGH_PORTS" && <><label>Tie for other instances:</label><input style={{ width: 70 }} data-testid="sr-bulk-tie" value={bTie} placeholder="1'b0" onChange={(e) => setBTie(e.target.value)} title="needed when a module on the route has other instances: they get this constant on the new port" /></>}
            </div></>}
            <div className="muted small">Ports that are copies of ONE generate/array statement are edited once, and only if you selected every copy; a partial selection is refused, never widened.</div>
            {P.err && <div className="err" data-testid="sr-bulk-error">{P.err}</div>}
            {P.done && <div className="xnote ok" data-testid="sr-bulk-done">{P.done}</div>}
            {bulkReport && <div className="xnote info small" data-testid="sr-bulk-report">
              {routes.length > 0 && <div data-testid="sr-bulk-routes"><b>Route:</b> {routes.join(" · ")}</div>}
              {bulkReport.map((b, i) => <div key={i}>{b.kind === "template" ? `shared statement ${b.statement}: ONE edit changes ${b.shared_by} instances${(b as any).routed ? " (fed through new ports)" : ""}` : `${b.destinations[0]} (${b.statement})`}</div>)}</div>}
            {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} readOnly={readOnly} />}
          </div>)}
      </div>
    </div>
  );
}
