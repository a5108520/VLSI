import { useEffect, useMemo, useRef, useState } from "react";
import { api, outputRun } from "../api";
import type { IoDiff, IoLevel, IoLink, IoModule, IoOut, IoReach, IoRow, IoState, IoStructure, IoValidation } from "../api";
import { RecipeText, type IoRecipeDetail } from "./Recipes";

/* IO Studio: one .io definition per module, from the elaborated design + rules + a loaded .io. Nothing is guessed:
   cells show where their value comes from (rtl / loaded / rule / connectivity / user) and its status (ok / proposed /
   unresolved / conflict). Export never writes '-' by itself. */

type Tab = "table" | "compare" | "hierarchy" | "rules" | "validate" | "export" | "recipe";
const TABS: { id: Tab; label: string; help: string }[] = [
  { id: "table", label: "Table", help: "Every record and column; double-click a cell to edit it; filter, select and fill several columns at once" },
  { id: "compare", label: "Compare", help: "RTL vs the loaded .io vs your edits" },
  { id: "hierarchy", label: "Hierarchy", help: "The IO structure (real and virtual levels, repeated copies), its schematic, instance columns, connectivity proposals, TOP records" },
  { id: "rules", label: "Rules", help: "Rulesets in priority order and what each rule does" },
  { id: "validate", label: "Validate", help: "The six validation layers" },
  { id: "export", label: "Export", help: "Write the .io (diff first)" },
  { id: "recipe", label: "Recipe", help: "Save these decisions and re-apply them to a new delivery" },
];
const ACTIONABLE = new Set(["added", "removed", "rename?", "range"]);

export function IoStudio({ instance, onClose, onHelp, recipe, onBack }: { instance: string | null; onClose: () => void; onHelp?: (guide: string) => void;
  recipe?: string; onBack?: () => void }) {
  const [mod, setMod] = useState<IoModule | null>(null);
  const [out, setOut] = useState<IoOut | null>(null);
  const [tab, setTab] = useState<Tab>(recipe ? "recipe" : "table");
  const [jumpTarget, setJumpTarget] = useState<{ port: string; col?: string; seq: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const st = out?.state ?? null;

  useEffect(() => {
    if (!instance) return;
    api.ioModule(instance).then((m) => {
      setMod(m);
      if (m.has_state) api.ioState(m.module).then(setOut).catch((e) => setErr(e.message));
    }).catch((e) => setErr(e.message));
  }, [instance]);

  const run = <T,>(p: Promise<T>, then?: (r: T) => void) => {
    setBusy(true); setErr(null);
    return p.then((r) => { then?.(r); return r; }).catch((e) => { setErr(e.message); return null; }).finally(() => setBusy(false));
  };
  const apply = (p: Promise<IoOut>, msg?: string) => run(p, (r) => { setOut(r); if (msg) setNote(msg); });

  return (
    <div className="xw io" style={{ zIndex: 60 }} data-testid="io-studio" role="dialog" aria-label="IO Studio">
      <div className="xw-title">
        <b>IO Studio</b>
        {st ? <span data-testid="io-module"><code>{st.module}</code> <span className="muted">{st.instances.length} instance(s)
          {st.baseline ? <> · baseline <code>{st.baseline.path || "(uploaded)"}</code></> : " · generated"}</span></span>
          : <span className="muted">{mod ? <code>{mod.module}</code> : instance ?? "select an instance first"}</span>}
        {out && <Summary out={out} />}
        <span className="right">{onBack && <button data-testid="io-back-vsys" title="Back to the IO Virtual System (as you left it)" onClick={onBack}>← Virtual system</button>}
          {" "}{onHelp && <button data-testid="io-guide" title="How IO Studio works, step by step" onClick={() => onHelp("io-studio")}>Guide</button>}
          {" "}<button data-testid="io-close" onClick={onClose}>Close ✕</button></span>
      </div>
      {!instance && <div className="empty">Select an instance (hierarchy or schematic), then open IO Studio.</div>}
      {mod && !st && <Start mod={mod} busy={busy} onOut={(r, m) => { setOut(r); setNote(m); setTab(r.state.baseline ? "compare" : "table"); }} run={run} />}
      {st && <>
        <div className="io-tabs">
          {TABS.map((t) => <button key={t.id} data-testid={`io-tab-${t.id}`} className={tab === t.id ? "primary" : ""} title={t.help} onClick={() => { setTab(t.id); setNote(null); }}>{t.label}</button>)}
          <span className="right small muted">{out?.stale_snapshot && <span className="xnote warn" data-testid="io-stale">built on an older snapshot: Compare to see what changed</span>}
            <button className="small" data-testid="io-restart" disabled={busy} onClick={() => {
              if (!window.confirm(`Discard the working state of ${st.module} and start over?`)) return;
              run(api.ioDeleteState(st.module), () => {
                setOut(null);
                setNote(null);
                setMod((m) => (m ? { ...m, has_state: false } : m));
              });
            }}>Start over</button></span>
        </div>
        {err && <div className="xnote bad" data-testid="io-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}
        {note && <div className="xnote info" data-testid="io-note">{note}</div>}
        {Object.keys(out?.rtl_differences ?? {}).length > 0 && <div className="xnote warn" data-testid="io-rtl-diffs" style={{ cursor: "pointer" }} onClick={() => setTab("compare")}>The saved records differ from the current RTL: {Object.entries(out!.rtl_differences!).map(([k, n]) => `${n} ${k}`).join(", ")}. Nothing is changed for you: open Compare to accept or keep each one (click here).</div>}
        {(out?.new_ports?.length ?? 0) > 0 && <div className="xnote warn" data-testid="io-new-ports">{out!.new_ports!.length} port(s) are new in the RTL and not reviewed yet (added to the table, cells unresolved until you set them or a rule resolves them): {out!.new_ports!.slice(0, 12).join(", ")}{out!.new_ports!.length > 12 ? " ..." : ""}</div>}
        <div className="io-body">
          {tab === "table" && <TableTab st={st} busy={busy} apply={apply} jumpTarget={jumpTarget} />}
          {tab === "compare" && <CompareTab st={st} apply={apply} busy={busy} />}
          {tab === "hierarchy" && <HierarchyTab st={st} mod={mod} apply={apply} run={run} busy={busy} />}
          {tab === "rules" && <RulesTab st={st} apply={apply} busy={busy} onHelp={onHelp} />}
          {tab === "validate" && <ValidateTab st={st} onJumpCell={(port, col) => { setJumpTarget({ port, col, seq: Date.now() }); setTab("table"); }} />}
          {tab === "export" && <ExportTab st={st} run={run} busy={busy} onValidate={() => setTab("validate")} />}
          {tab === "recipe" && <RecipeTab st={st} run={run} busy={busy} onOut={(r) => setOut(r)} focus={recipe} />}
        </div>
      </>}
      {!st && err && <div className="xnote bad" data-testid="io-error">{err}</div>}
    </div>
  );
}

function Summary({ out }: { out: IoOut }) {
  const c = out.summary.cells ?? {};
  return <span className="io-sum small" data-testid="io-summary">{out.summary.rows} records ·
    {(["ok", "proposed", "unresolved", "conflict"] as const).map((k) => c[k] ? <span key={k} className={`io-pill ${k}`}>{c[k]} {k}</span> : null)}
    {out.summary.pending_handoff > 0 && <span className="io-pill proposed">{out.summary.pending_handoff} TOP pending</span>}</span>;
}

type Run = <T>(p: Promise<T>, then?: (r: T) => void) => Promise<T | null>;
type Apply = (p: Promise<IoOut>, msg?: string) => Promise<IoOut | null>;

/* ------------------------------------------------------------------ start: generate or open */
function Start({ mod, busy, onOut, run }: { mod: IoModule; busy: boolean; onOut: (r: IoOut, msg: string) => void; run: Run }) {
  const [sel, setSel] = useState<string[]>(mod.instances.slice(0, 1));
  const [path, setPath] = useState(`io/${mod.module}.io`);
  const [conn, setConn] = useState(false);
  const toggle = (p: string) => setSel((s) => s.includes(p) ? s.filter((x) => x !== p) : [...s, p]);
  const upload = (f: File | undefined) => {
    if (!f) return;
    f.text().then((text) => run(api.ioLoad({ instances: sel, path: f.name, text }), (r) => onOut(r, `opened ${f.name}: ${r.compare.filter((d) => d.kind !== "unchanged").length} difference(s) with the RTL`)));
  };
  return <div className="io-start" data-testid="io-start">
    <p className="muted">One <code>.io</code> describes one module. Choose the instances of <code>{mod.module}</code> it covers (several = instance
      columns such as <code>NET_&lt;suffix&gt;</code>), then generate it from the design or open an existing file.</p>
    <div className="io-insts">
      {mod.instances.map((p) => <label key={p} className="small"><input type="checkbox" data-testid="io-inst" checked={sel.includes(p)} onChange={() => toggle(p)} /> <code>{p}</code></label>)}
      {mod.instances.length > 1 && <button className="small" onClick={() => setSel(sel.length === mod.instances.length ? mod.instances.slice(0, 1) : mod.instances)}>
        {sel.length === mod.instances.length ? "Only the first" : "All instances"}</button>}
    </div>
    <section className="xp">
      <h3>Generate from the design <small>ATTR and PORT from the RTL (bus ranges as declared), other columns from the rules; the rest stays unresolved.</small></h3>
      <label className="small"><input type="checkbox" data-testid="io-gen-conn" checked={conn} onChange={(e) => setConn(e.target.checked)} /> also propose NET / CONNECT / UPTO from the connections (marked for review)</label>
      <div className="dlg-actions"><button className="primary" data-testid="io-generate" disabled={busy || !sel.length}
        onClick={() => run(api.ioGenerate({ instances: sel, connectivity: conn }), (r) => onOut(r, `generated ${r.summary.rows} records`))}>Generate</button></div>
    </section>
    <section className="xp">
      <h3>Open an existing .io <small>Kept byte-exact: unchanged records are written back exactly as they were.</small></h3>
      <div className="xrow"><label>File</label><input data-testid="io-open-path" value={path} onChange={(e) => setPath(e.target.value)} title="Relative to the project folder, or absolute" />
        <button data-testid="io-open" disabled={busy || !sel.length || !path.trim()}
          onClick={() => run(api.ioLoad({ instances: sel, path: path.trim() }), (r) => onOut(r, `opened ${path}: ${r.compare.filter((d) => d.kind !== "unchanged").length} difference(s) with the RTL`))}>Open</button>
        <label className="small io-upload">or upload <input type="file" data-testid="io-upload" accept=".io,.txt" onChange={(e) => upload(e.target.files?.[0])} /></label></div>
    </section>
  </div>;
}

/* ------------------------------------------------------------------ table */
const LINK_FILTERS: { id: string; label: string }[] = [
  { id: "", label: "any connection" }, { id: "peers", label: "to other instances" }, { id: "parent", label: "to the parent's port" },
  { id: "tied", label: "tied (constant)" }, { id: "open", label: "open (unconnected)" }, { id: "floating", label: "floating net" },
  { id: "undriven", label: "input not driven" }, { id: "unloaded", label: "output not used" }, { id: "partial", label: "only part of the bits" },
  { id: "slices", label: "several nets (slices)" }, { id: "logic", label: "through logic" },
  { id: "peers-up", label: "connected to other blocks at a higher level" }, { id: "top", label: "reaches a top-level pin" },
  { id: "open-up", label: "open further up" }, { id: "tied-up", label: "tied further up" }, { id: "#stays", label: "stays in the parent (1 level)" },
];
const LINK_HELP: Record<string, string> = {
  peers: "connected to other instances' ports in the parent", parent: "reaches a port of the parent", tied: "a constant",
  open: "nothing connected", floating: "a net nobody else uses", undriven: "input: nothing drives it", unloaded: "output: nothing reads it",
  partial: "only part of the bits are bound", slices: "bound to several nets / slices", logic: "goes through an expression or a process",
  "peers-up": "connected to other blocks at a higher level (outside its own parent)", top: "reaches a pin of the top module", "open-up": "unconnected at an outer level",
  "tied-up": "tied to a constant at an outer level",
};
const peerHas = (l: IoLink | undefined, rx: RegExp, any: boolean) => !!l && (any ? (l.trace ?? []) : [l as any]).some((h: any) =>
  (h.peers ?? []).some((p: any) => rx.test(`${p.rel ?? p.instance}.${p.port}`) || rx.test(`${p.instance}.${p.port}`)));
const linkHas = (l: IoLink | undefined, f: string) => !!l && (f === "#stays" ? (l.levels ?? 1) === 1 : l.status.includes(f));
const portName = (p: string) => p.split("[")[0];
const EMPTY = "(empty)";
const cellText = (r: IoRow, c: string) => c === "PORT" ? r.port : (r.cells[c]?.value ?? "") || EMPTY;

/* Excel-like header filter: tick the values to keep (several at once), search them, or all / none */
function HeaderFilter({ col, rows, keep, at, onChange, onClose }: { col: string; rows: IoRow[]; keep?: string[]; at: { x: number; y: number };
  onChange: (keep: string[] | null) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      const t = e.target as HTMLElement | null;
      if (ref.current && t && ref.current.contains(t)) return;
      if (t?.closest?.(`[data-testid="io-hf-${CSS.escape(col)}"]`)) return;
      onClose();
    };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("pointerdown", down, true);
    window.addEventListener("mousedown", down, true);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pointerdown", down, true);
      window.removeEventListener("mousedown", down, true);
      window.removeEventListener("keydown", key, true);
    };
  }, [col, onClose]);
  const counts = new Map<string, number>();
  for (const r of rows) { const v = cellText(r, col); counts.set(v, (counts.get(v) ?? 0) + 1); }
  const values = Array.from(counts.keys()).sort((a, b) => a === EMPTY ? -1 : b === EMPTY ? 1 : a.localeCompare(b, undefined, { numeric: true }));
  const shown = values.filter((v) => !q || v.toLowerCase().includes(q.toLowerCase()));
  const cur = new Set(keep ?? values);
  const set = (n: Set<string>) => onChange(n.size === values.length ? null : Array.from(n));
  return <div ref={ref} className="io-hf" data-testid="io-hf-menu" style={{ left: at.x, top: at.y }} onClick={(e) => e.stopPropagation()}>
    <input autoFocus placeholder="search values" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }} />
    <div className="xrow small"><button className="small" onClick={() => set(new Set([...cur, ...shown]))}>all{q ? " shown" : ""}</button>
      <button className="small" onClick={() => set(new Set([...cur].filter((v) => !shown.includes(v))))}>none{q ? " shown" : ""}</button>
      <button className="small" onClick={() => { onChange(null); onClose(); }}>reset</button>
      <span className="right"><button className="small" onClick={onClose}>OK</button></span></div>
    <div className="io-hf-list">{shown.map((v) => <label key={v}><input type="checkbox" data-testid={`io-hf-val-${v}`} checked={cur.has(v)}
      onChange={() => { const n = new Set(cur); if (n.has(v)) n.delete(v); else n.add(v); set(n); }} /><code>{v}</code> <span className="muted">{counts.get(v)}</span></label>)}</div>
  </div>;
}

/* the record filters of the Table (attention, port regex, direction, connection, connected-to): shared with the Hierarchy tab */
function useIoFilters(st: IoState, p: string, wantLinks = false) {
  const [only, setOnly] = useState(false);
  const [rx, setRx] = useState("");
  const [dir, setDir] = useState("");
  const [linkF, setLinkF] = useState("");
  const [peer, setPeer] = useState("");
  const [peerAny, setPeerAny] = useState(false);
  const [links, setLinks] = useState<Record<string, IoLink> | null>(null);
  const [linkErr, setLinkErr] = useState<string | null>(null);
  const need = wantLinks || !!linkF || !!peer;
  useEffect(() => {
    if (!need || links) return;
    api.ioLinks(st.module).then((ls) => setLinks(Object.fromEntries(ls.map((l) => [l.name, l])))).catch((e) => setLinkErr(e.message));
  }, [need, links, st.module]);
  let re: RegExp | null = null, reErr = "", peerRe: RegExp | null = null, peerErr = "";
  try { re = rx ? new RegExp(rx) : null; } catch (e: any) { reErr = e.message; }
  try { peerRe = peer ? new RegExp(peer) : null; } catch (e: any) { peerErr = e.message; }
  const keep = (r: IoRow) => {
    if (only && !st.columns.some((c) => (r.cells[c]?.status ?? "unresolved") !== "ok")) return false;
    if (re && !re.test(portName(r.port))) return false;
    if (dir && r.direction !== dir) return false;
    if (linkF && !linkHas(links?.[portName(r.port)], linkF)) return false;
    if (peerRe && !peerHas(links?.[portName(r.port)], peerRe, peerAny)) return false;
    return true;
  };
  const bar = <>
    <label className="small"><input type="checkbox" data-testid={`${p}-only`} checked={only} onChange={(e) => setOnly(e.target.checked)} /> only records needing attention</label>
    <input data-testid={`${p}-filter-rx`} className={reErr ? "bad" : ""} style={{ width: 130 }} placeholder="port regex, e.g. ^scan_" title={reErr || "Regular expression on the port name"} value={rx} onChange={(e) => setRx(e.target.value)} />
    <select data-testid={`${p}-filter-dir`} value={dir} onChange={(e) => setDir(e.target.value)}>
      <option value="">any direction</option><option value="input">input</option><option value="output">output</option><option value="inout">inout</option></select>
    <select data-testid={`${p}-filter-link`} value={linkF} title="What the port is connected to in the real design (the RTL of this project)" onChange={(e) => setLinkF(e.target.value)}>
      {LINK_FILTERS.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}</select>
    <input data-testid={`${p}-filter-peer`} className={peerErr ? "bad" : ""} style={{ width: 150 }} placeholder="connected to (instance regex)"
      title={peerErr || "Only ports connected to an instance / port matching this regular expression, e.g. u_cpu or u_dma.*irq"} value={peer} onChange={(e) => setPeer(e.target.value)} />
    <label className="small" title="Search the instances met at every level outward, not only in the parent"><input type="checkbox" data-testid={`${p}-filter-peer-any`} checked={peerAny} onChange={(e) => setPeerAny(e.target.checked)} /> any level</label>
  </>;
  /* the records the port regex + direction alone select (over every record): when a selection is exactly these, the
     action is chosen by the regex and an IO recipe replays it by the regex on the next delivery */
  const rxPorts = re && !reErr ? st.rows.filter((r) => re!.test(portName(r.port)) && (!dir || r.direction === dir)).map((r) => r.port) : null;
  const byRegex = (ports: string[]) => !!rxPorts && rxPorts.length > 0 && ports.length === rxPorts.length && ports.every((p) => rxPorts.includes(p));
  const selector = { match: rx, direction: dir || null };
  return { keep, bar, rx, reErr, links, linkErr, rxPorts, byRegex, selector };
}

function TableTab({ st, busy, apply, jumpTarget }: { st: IoState; busy: boolean; apply: Apply; jumpTarget?: { port: string; col?: string; seq: number } | null }) {
  const [edit, setEdit] = useState<{ port: string; col: string; value: string } | null>(null);
  const [fillCol, setFillCol] = useState("");
  const [fillVal, setFillVal] = useState("-");
  const [focus, setFocus] = useState<{ port: string; col: string } | null>(null);
  const [showLinks, setShowLinks] = useState(false);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [bulkCols, setBulkCols] = useState<string[]>([]);
  const [tpl, setTpl] = useState("");
  const [onlyEmpty, setOnlyEmpty] = useState(false);
  const [colFilter, setColFilter] = useState("");
  const [traceOf, setTraceOf] = useState<string | null>(null);
  const [colF, setColF] = useState<Record<string, string[]>>({});       // header filters: column -> the values kept
  const [openF, setOpenF] = useState<{ col: string; x: number; y: number } | null>(null);
  const F = useIoFilters(st, "io", showLinks);
  useEffect(() => {
    if (!jumpTarget) return;
    const col = jumpTarget.col && st.columns.includes(jumpTarget.col) ? jumpTarget.col : (st.columns[0] ?? "PORT");
    setFocus({ port: jumpTarget.port, col });
    setColF({});
    requestAnimationFrame(() => {
      const el = document.querySelector(`[data-testid="io-cell-${CSS.escape(jumpTarget.port)}-${CSS.escape(col)}"]`)
        ?? document.querySelector(`[data-testid="io-row-${CSS.escape(jumpTarget.port)}"]`);
      (el as HTMLElement | null)?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
    });
  }, [jumpTarget?.seq]); // eslint-disable-line react-hooks/exhaustive-deps
  const { rx, reErr, links, linkErr } = F;
  const rows = st.rows.filter((r) => {
    if (!F.keep(r)) return false;
    for (const [c, keep] of Object.entries(colF)) if (!keep.includes(cellText(r, c))) return false;
    return true;
  });
  const unresolvedCols = useMemo(() => st.columns.filter((c) => c !== "PORT" && st.rows.some((r) => !r.cells[c]?.value)), [st]);
  const proposed = st.rows.reduce((n, r) => n + Object.values(r.cells).filter((c) => c.status === "proposed").length, 0);
  const save = () => {
    if (!edit) return;
    apply(api.ioCell(st.module, edit.port, edit.col, edit.value.trim() || null)).then(() => setEdit(null));
  };
  const cur = focus ? st.rows.find((r) => r.port === focus.port)?.cells[focus.col] : null;
  const selVisible = rows.filter((r) => sel.has(r.port));
  const allVisible = rows.length > 0 && selVisible.length === rows.length;
  const toggle = (p: string) => setSel((s) => { const n = new Set(s); if (n.has(p)) n.delete(p); else n.add(p); return n; });
  const fillable = st.columns.filter((c) => c !== "PORT");
  const colChoices = fillable.filter((c) => !colFilter || c.toLowerCase().includes(colFilter.toLowerCase()));
  const selPorts = selVisible.map((r) => r.port);
  const viaRegex = F.byRegex(selPorts);
  const bulk = () => {
    const ports = selPorts;
    apply(viaRegex ? api.ioBulk({ module: st.module, columns: bulkCols, template: tpl.trim(), ports: null, ...F.selector, only_empty: onlyEmpty })
      : api.ioBulk({ module: st.module, columns: bulkCols, template: tpl.trim(), ports, match: rx && !reErr ? rx : null, only_empty: onlyEmpty }),
      `${bulkCols.length} column(s) of ${ports.length} record(s) set from '${tpl.trim()}'${viaRegex ? ` (by the regex /${rx}/: an IO recipe replays it)` : ""}`);
  };
  const linkCell = (r: IoRow) => {
    const l = links?.[portName(r.port)];
    if (!l) return <td className="io-links muted">{links ? "—" : "…"}</td>;
    const peers = l.peers.map((p) => `${p.rel ?? p.instance}.${p.port}${p.direct ? "" : " (via logic)"}`);
    const title = [l.net && `net ${l.net}`, l.parent_port && `parent port ${l.parent_port}`, l.tied && `tied ${l.tied}`,
      peers.length && `peers: ${peers.join(", ")}`, ...l.status.map((s) => `${s}: ${LINK_HELP[s] ?? ""}`)].filter(Boolean).join("\n");
    return <td className="io-links" data-testid={`io-link-${r.port}`} title={title + (l.ends?.length ? `\nends: ${l.ends.join("; ")}` : "") + "\n(click: the trace level by level)"}
      onClick={() => setTraceOf(traceOf === r.port ? null : r.port)} style={{ cursor: "pointer" }}>
      {l.status.map((s) => <span key={s} className={`io-lk ${s}`}>{s}</span>)}{l.levels && l.levels > 1 ? <span className="io-lk lv">{l.levels} levels</span> : null}
      {l.net && <span className="muted"> {l.net}</span>}{l.ends?.length ? <span className="muted"> ⇒ {l.ends.join("; ")}</span> : null}</td>;
  };
  return <>
    <div className="xrow io-tools">
      {F.bar}
      <label className="small"><input type="checkbox" data-testid="io-show-links" checked={showLinks} onChange={(e) => setShowLinks(e.target.checked)} /> show connections</label>
      <span className="small muted">{rows.length}/{st.rows.length} shown</span>
      {Object.keys(colF).length > 0 && <button className="small" data-testid="io-hf-clear" onClick={() => setColF({})}>clear {Object.keys(colF).length} column filter(s)</button>}
    </div>
    <div className="xrow io-tools">
      <span className="small muted">Fill</span>
      <select data-testid="io-fill-col" value={fillCol} onChange={(e) => setFillCol(e.target.value)}>
        <option value="">column…</option>{unresolvedCols.filter((c) => c !== "PORT").map((c) => <option key={c}>{c}</option>)}</select>
      <input data-testid="io-fill-val" style={{ width: 60 }} value={fillVal} onChange={(e) => setFillVal(e.target.value)} />
      <button data-testid="io-fill" disabled={busy || !fillCol || !fillVal.trim()} title="Sets every empty cell of the column (an explicit decision)"
        onClick={() => apply(api.ioFill(st.module, fillCol, fillVal.trim()), `${fillCol}: empty cells set to ${fillVal}`).then(() => setFillCol(""))}>Fill empty</button>
      <button data-testid="io-fill-all-dash" disabled={busy || !unresolvedCols.length}
        title="Every empty cell of every column becomes '-' (an explicit decision; review it)"
        onClick={() => {
          if (!window.confirm(`Set '-' in every empty cell of ${unresolvedCols.length} column(s)?`)) return;
          apply(api.ioBulkFill({ module: st.module, value: "-" }), "All empty cells set to '-'");
        }}>All empty → '-'</button>
      {proposed > 0 && <button data-testid="io-accept-all" disabled={busy} onClick={() => apply(api.ioAccept(st.module), `${proposed} proposed value(s) reviewed`)}>Mark {proposed} proposed as reviewed</button>}
    </div>
    {selVisible.length > 0 && <div className="io-bulk" data-testid="io-bulk">
      <div className="xrow small"><b>{selVisible.length} record(s) selected</b> — set
        <input data-testid="io-bulk-tpl" style={{ width: 180 }} placeholder="value or template, e.g. {name}_{suffix}" value={tpl} onChange={(e) => setTpl(e.target.value)} />
        in the column(s) ticked below
        <label><input type="checkbox" data-testid="io-bulk-empty" checked={onlyEmpty} onChange={(e) => setOnlyEmpty(e.target.checked)} /> only empty cells</label>
        <button className="primary" data-testid="io-bulk-apply" disabled={busy || !bulkCols.length || !tpl.trim()} onClick={bulk}>Set {bulkCols.length} column(s)</button>
        <button className="small" onClick={() => setSel(new Set())}>Clear selection</button></div>
      <div className="xrow small"><input style={{ width: 120 }} placeholder="find column" value={colFilter} onChange={(e) => setColFilter(e.target.value)} />
        <button className="small" onClick={() => setBulkCols(Array.from(new Set([...bulkCols, ...colChoices])))}>tick shown</button>
        <button className="small" onClick={() => setBulkCols([])}>untick all</button>
        <span className="io-bulk-cols" data-testid="io-bulk-cols">{colChoices.map((c) => <label key={c}><input type="checkbox" data-testid={`io-bulk-col-${c}`} checked={bulkCols.includes(c)}
          onChange={() => setBulkCols(bulkCols.includes(c) ? bulkCols.filter((x) => x !== c) : [...bulkCols, c])} />{c}</label>)}</span></div>
      <div className="small muted">Fields: <code>{"{name}"}</code> port name, <code>{"{port}"}</code> as written, <code>{"{msb}"}</code> <code>{"{lsb}"}</code> <code>{"{width}"}</code> <code>{"{dir}"}</code>,
        {" "}<code>{"{suffix}"}</code> the column's instance suffix, <code>{"{inst}"}</code> <code>{"{copies}"}</code>, <code>{"{net}"}</code> / <code>{"{parent_port}"}</code> / <code>{"{top_pin}"}</code> from the real design,
        {" "}<code>{"{1}"}</code> <code>{"{2}"}</code> … groups of the port regex above. Plain text sets the same value everywhere ('-' included: always your explicit choice).</div>
      <ReplayNote viaRegex={viaRegex} rx={rx} rxPorts={F.rxPorts} n={selPorts.length} dir={F.selector.direction} />
    </div>}
    <div className="io-legend small muted"><span className="io-pill ok">ok</span><span className="io-pill proposed">proposed: review</span>
      <span className="io-pill unresolved">unresolved</span><span className="io-pill conflict">conflict</span> · <i>italic</i> = from a rule or the connectivity, <b>bold</b> = your edit
      {linkErr && <span className="bad"> · connections: {linkErr}</span>}</div>
    <div className="io-grid-wrap">
      <table className="io-grid" data-testid="io-grid">
        <thead><tr><th><input type="checkbox" data-testid="io-sel-all" title="Select the shown records" checked={allVisible}
          onChange={() => setSel((s) => { const n = new Set(s); rows.forEach((r) => allVisible ? n.delete(r.port) : n.add(r.port)); return n; })} /></th>
          {showLinks && <th>connections</th>}{st.columns.map((c) => <th key={c} className={colF[c] ? "io-th-f on" : "io-th-f"}>{c}
            <button className="io-fbtn" data-testid={`io-hf-${c}`} title={colF[c] ? `filtered: ${colF[c].length} value(s)` : "filter this column"}
              onClick={(e) => { e.stopPropagation(); const b = (e.currentTarget as HTMLElement).getBoundingClientRect();
                setOpenF(openF?.col === c ? null : { col: c, x: Math.min(b.left, window.innerWidth - 330), y: b.bottom + 2 }); }}>{colF[c] ? "▼" : "▾"}</button>
            {openF?.col === c && <HeaderFilter col={c} rows={st.rows} keep={colF[c]} at={openF} onClose={() => setOpenF(null)}
              onChange={(k) => setColF((f) => { const n = { ...f }; if (k) n[c] = k; else delete n[c]; return n; })} />}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.port} data-testid={`io-row-${r.port}`} className={`${r.in_rtl ? "" : "orphan"}${sel.has(r.port) ? " sel" : ""}`}>
          <td><input type="checkbox" data-testid={`io-sel-${r.port}`} checked={sel.has(r.port)} onChange={() => toggle(r.port)} /></td>
          {showLinks && linkCell(r)}
          {st.columns.map((c) => {
            const cell = r.cells[c];
            const status = cell?.status ?? "unresolved";
            const isEdit = edit?.port === r.port && edit.col === c;
            return <td key={c} className={`io-c ${status} src-${cell?.source ?? "none"}`} data-testid={`io-cell-${r.port}-${c}`}
              title={cell ? `${cell.source}${cell.rule ? " · " + cell.rule : ""}${cell.note ? "\n" + cell.note : ""}` : "unresolved"}
              onClick={() => setFocus({ port: r.port, col: c })}
              onDoubleClick={() => setEdit({ port: r.port, col: c, value: cell?.value ?? "" })}>
              {isEdit ? <input autoFocus data-testid="io-cell-input" value={edit.value} onChange={(e) => setEdit({ ...edit, value: e.target.value })}
                onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEdit(null); }} onBlur={save} />
                : (cell?.value ?? "")}
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
    {focus && cur && <div className="io-cellinfo small" data-testid="io-cellinfo"><b>{focus.port}</b> · {focus.col}: <code>{cur.value ?? "(empty)"}</code> — {cur.status},
      from {cur.source}{cur.rule && <> rule <code>{cur.rule}</code></>}{cur.note && <> · {cur.note}</>}
      {cur.candidates.length > 1 && <div>Candidates: {cur.candidates.map((x: any, i: number) => <button key={i} className="small" disabled={busy}
        onClick={() => apply(api.ioCell(st.module, focus.port, focus.col, x.value, `chose ${x.rule}`))}>{x.value} ({x.rule})</button>)}</div>}</div>}
    {traceOf && links?.[portName(traceOf)]?.trace && <TracePanel port={traceOf} link={links[portName(traceOf)]} onClose={() => setTraceOf(null)} />}
    {st.skipped.length > 0 && <div className="small muted">Not representable in an .io: {st.skipped.map((s) => `${s.port} (${s.reason})`).join(", ")}</div>}
  </>;
}

/* the signal of one port, level by level outward: where it is at each level, who else is on it, where it ends */
function TracePanel({ port, link, onClose }: { port: string; link: IoLink; onClose: () => void }) {
  return <div className="io-trace small" data-testid="io-trace">
    <div className="xrow"><b>{port}</b> <span className="muted">{link.direction}, {link.levels} level(s) · ends: {(link.ends ?? []).join("; ") || "-"}</span>
      <span className="right"><button className="small" onClick={onClose}>✕</button></span></div>
    <table className="xtable small"><thead><tr><th>L</th><th>port</th><th>in</th><th>net</th><th>goes on as</th><th>status</th><th>also on it</th></tr></thead>
      <tbody>{(link.trace ?? []).map((h, i) => <tr key={i} data-testid="io-trace-hop">
        <td>{h.level}</td><td><code title={h.instance}>{h.instance.split(".").pop()}.{h.port}</code></td>
        <td><code>{h.scope ?? "(top)"}</code></td><td><code>{h.net ?? ""}</code></td>
        <td>{h.parent_port ? <code>{h.parent_port}</code> : h.status.includes("top") ? "top-level pin" : <span className="muted">ends here</span>}</td>
        <td>{h.status.map((s) => <span key={s} className={`io-lk ${s}`}>{s}</span>)}{h.tied && <> <code>{h.tied}</code></>}</td>
        <td>{h.peers.map((p) => `${p.rel ?? p.instance}.${p.port}${p.direct ? "" : " (logic)"}`).join(", ")}</td></tr>)}</tbody></table>
  </div>;
}

/* ------------------------------------------------------------------ compare */
function CompareTab({ st, apply, busy }: { st: IoState; apply: Apply; busy: boolean }) {
  const [diffs, setDiffs] = useState<IoDiff[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.ioCompare(st.module).then(setDiffs).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [st]);  // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="xnote bad">{err}</div>;
  if (!diffs) return <div className="empty">comparing…</div>;
  const rest = diffs.filter((d) => d.kind !== "unchanged");
  const batchable = rest.filter((d) => d.kind === "added" || d.kind === "removed" || d.kind === "range");
  const acceptBatch = async (items: IoDiff[], label: string) => {
    if (!items.length || !window.confirm(`Accept ${items.length} ${label} difference(s)?`)) return;
    let last: IoOut | null = null;
    for (const d of items) {
      last = await apply(api.ioResolve(st.module, d, true));
      if (!last) break;
    }
    if (last) load();
  };
  return <div data-testid="io-compare">
    <div className="xrow small">
      <span className="muted">{diffs.length - rest.length} port(s) match the RTL; {rest.length} difference(s). Nothing is changed until you accept it;
        a rename is only a suggestion (same direction and width, similar name).</span>
      {batchable.length > 1 && <span className="right">
        <button className="small primary" data-testid="io-diff-accept-all" disabled={busy}
          title="Accept all added, removed, and bus-range differences (rename suggestions are kept for individual review)"
          onClick={() => acceptBatch(batchable, "added/removed/range")}>Accept all ({batchable.length})</button>
      </span>}
    </div>
    <table className="xtable"><tbody>{rest.map((d, i) => <tr key={i} data-testid={`io-diff-${d.kind}`}>
      <td><span className={`io-pill ${d.kind === "unchanged" ? "ok" : d.kind === "rename?" ? "proposed" : "conflict"}`}>{d.kind}</span></td>
      <td>{d.message}</td>
      <td className="nowrap">{ACTIONABLE.has(d.kind) && <button className="small" data-testid="io-diff-accept" disabled={busy}
        onClick={() => apply(api.ioResolve(st.module, d, true))}>{d.kind === "removed" ? "Remove record" : d.kind === "added" ? "Add record" : d.kind === "range" ? "Use RTL range" : "Rename"}</button>}</td>
    </tr>)}</tbody></table>
  </div>;
}

/* ------------------------------------------------------------------ hierarchy: the IO structure */
const LEVEL_KINDS = ["none", "ordinary", "repeated", "multi", "layout", "custom"];
const KIND_HELP: Record<string, string> = {
  none: "plain hierarchy: not an IO boundary", ordinary: "an IO boundary", repeated: "an IO boundary repeated N times (copies): HI* columns per copy",
  multi: "an IO boundary with several instances that is NOT repeated: its instance names multiply NET_<instance> / CONNECT_<instance> (no HI* per copy)",
  layout: "a layout unit: annotation only, never an IO boundary", custom: "an IO boundary of its own kind",
};

/* copies: "g0 g1 g2" / "g0,g1" / "4:g" (= g0..g3) */
function parseCopies(t: string): string[] {
  const m = t.trim().match(/^(\d+)\s*:\s*(\w*)$/);
  if (m) return Array.from({ length: Math.min(+m[1], 512) }, (_, i) => `${m[2] || "c"}${i}`);
  return t.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);
}

/* signal reach: how far a signal / a group of signals goes through the IO boundaries; then fill the columns it needs.
   The selection and the chosen level live in the Hierarchy tab: the schematic shows them and picks the level. */
type ReachUi = { sel: Set<string>; setSel: (f: (s: Set<string>) => Set<string>) => void; level: number; setLevel: (k: number) => void };
function ReachSection({ st, apply, busy, ui, dirty, draftIo, onApplyStructure }: { st: IoState; apply: Apply; busy: boolean; ui: ReachUi;
  dirty: boolean; draftIo: number; onApplyStructure: () => void }) {
  const [info, setInfo] = useState<IoReach | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reachF, setReachF] = useState("");
  const [fill, setFill] = useState<{ ports: string[]; cols: string[]; level: number; sel: { match: string; direction: string | null } | null } | null>(null);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [onlyEmpty, setOnlyEmpty] = useState(true);
  const F = useIoFilters(st, "io-reach");
  useEffect(() => { api.ioReach(st.module).then(setInfo).catch((e) => setErr(e.message)); }, [st]);
  const { sel, setSel, level, setLevel } = ui;
  const banner = dirty && <div className="xnote warn small" data-testid="io-reach-dirty">The structure above has changes that are not applied yet
    ({draftIo} IO boundar{draftIo === 1 ? "y" : "ies"} → {draftIo ? draftIo + 1 : 0} reach levels); the reach below still uses the applied structure
    ({info?.levels.length ?? 0} levels). <button className="small primary" data-testid="io-reach-apply-structure" disabled={busy} onClick={onApplyStructure}>Apply structure</button></div>;
  if (err) return <section className="xp"><h3>Signal reach</h3><div className="xnote bad">{err}</div></section>;
  if (!info) return null;
  if (!info.levels.length) return <section className="xp" data-testid="io-reach"><h3>Signal reach</h3>{banner}<div className="small muted">Mark an IO boundary in the structure first.</div></section>;
  const lvName = (k?: number | null) => k ? (info.levels.find((l) => l.level === k)?.label ?? String(k)) : "—";
  const rows = st.rows.filter((r) => {
    if (!F.keep(r)) return false;
    const k = (r as any).reach as number | undefined;
    if (reachF === "unset") return !k;
    if (reachF === "set") return !!k;
    if (reachF.startsWith("rtl:")) return (info.rtl[portName(r.port)]?.level ?? 0) === +reachF.slice(4);
    if (reachF) return k === +reachF;
    return true;
  });
  const picked = rows.filter((r) => sel.has(r.port)).map((r) => r.port);
  const toggle = (p: string) => setSel((s) => { const n = new Set(s); if (n.has(p)) n.delete(p); else n.add(p); return n; });
  const setReach = (ports: string[], k: number, viaRegex = false) => apply(viaRegex ? api.ioSetReach(st.module, null, k, F.selector.match, F.selector.direction)
      : api.ioSetReach(st.module, ports, k), `${ports.length} signal(s): reach level ${k}${viaRegex ? ` (by the regex /${F.rx}/: an IO recipe replays it)` : ""}`)
    .then((r) => { if (r?.result) { setFill({ ports, cols: r.result.fill, level: k, sel: viaRegex ? { ...F.selector } : null }); setVals({}); } });
  const useRtl = async () => {
    const groups: Record<number, string[]> = {};
    for (const p of picked) { const k = info.rtl[portName(p)]?.level ?? 1; (groups[k] ??= []).push(p); }
    for (const [k, ps] of Object.entries(groups)) await setReach(ps, +k);
  };
  const applyFill = async () => {
    if (!fill) return;
    const byTpl: Record<string, string[]> = {};
    for (const c of fill.cols) if ((vals[c] ?? "").trim()) (byTpl[vals[c].trim()] ??= []).push(c);
    for (const [tpl, cols] of Object.entries(byTpl))
      await apply(fill.sel ? api.ioBulk({ module: st.module, columns: cols, template: tpl, ports: null, ...fill.sel, only_empty: onlyEmpty })
        : api.ioBulk({ module: st.module, columns: cols, template: tpl, ports: fill.ports, only_empty: onlyEmpty }), `filled ${cols.length} column(s) of ${fill.ports.length} signal(s)`);
  };
  const lv = Math.min(Math.max(level, 1), info.levels.length);
  return <section className="xp" data-testid="io-reach"><h3>Signal reach <small>How far a signal goes through the IO boundaries above. Choose signals, set their reach
    (here, or click a boundary in the schematic): UPTO / HIUPTO follow, the HI* columns of boundaries they do not reach become '-', boundaries beyond HIHINET go to the
    TOP list; then fill the columns that reach needs.</small></h3>
    {banner}
    <div className="io-reach-levels small">{info.levels.map((l) => <span key={l.level} className={`io-pill ${l.level === lv ? "ok" : "unresolved"}`} style={{ cursor: "pointer" }}
      data-testid={`io-reach-pill-${l.level}`} onClick={() => setLevel(l.level)}
      title={`fill: ${l.fill.join(" ")}${l.top.length ? "\nTOP list: " + l.top.join(", ") : ""}`}>{l.label}</span>)}</div>
    <div className="xrow io-tools">{F.bar}
      <select data-testid="io-reach-filter" value={reachF} title="Filter by the reach you set, or by the reach in the RTL" onChange={(e) => setReachF(e.target.value)}>
        <option value="">any reach</option><option value="unset">reach not set</option><option value="set">reach set</option>
        {info.levels.map((l) => <option key={l.level} value={String(l.level)}>set: {l.label}</option>)}
        {info.levels.map((l) => <option key={"r" + l.level} value={`rtl:${l.level}`}>in the RTL: {l.label}</option>)}</select>
      <span className="small muted">{rows.length}/{st.rows.length} shown</span></div>
    <div className="xrow small io-tools">
      <button className="small" data-testid="io-reach-sel-shown" onClick={() => setSel((s) => new Set([...s, ...rows.map((r) => r.port)]))}>select shown</button>
      <button className="small" onClick={() => setSel(() => new Set())}>clear</button>
      <span className="muted">{picked.length} selected · reach</span>
      <select data-testid="io-reach-level" value={lv} onChange={(e) => setLevel(+e.target.value)}>
        {info.levels.map((l) => <option key={l.level} value={l.level}>{l.label}</option>)}</select>
      <button className="primary" data-testid="io-reach-set" disabled={busy || !picked.length || dirty} title={dirty ? "Apply the structure first" : ""} onClick={() => setReach(picked, lv, F.byRegex(picked))}>Set reach</button>
      <button data-testid="io-reach-rtl" disabled={busy || !picked.length || dirty} title="Each selected signal gets its reach in the real design" onClick={useRtl}>Use the RTL reach</button>
    </div>
    {picked.length > 0 && <ReplayNote viaRegex={F.byRegex(picked)} rx={F.rx} rxPorts={F.rxPorts} n={picked.length} dir={F.selector.direction} testid="io-reach-replay" />}
    <div className="io-grid-wrap" style={{ maxHeight: "28vh" }}><table className="xtable small" data-testid="io-reach-table">
      <thead><tr><th><input type="checkbox" title="Select the shown signals" checked={rows.length > 0 && picked.length === rows.length}
        onChange={() => setSel((s) => { const n = new Set(s); const all = rows.length > 0 && picked.length === rows.length; rows.forEach((r) => all ? n.delete(r.port) : n.add(r.port)); return n; })} /></th>
        <th>signal</th><th>dir</th><th>in the RTL</th><th>set</th></tr></thead>
      <tbody>{rows.map((r) => { const x = info.rtl[portName(r.port)]; return <tr key={r.port} className={sel.has(r.port) ? "sel" : ""}>
        <td><input type="checkbox" data-testid={`io-reach-sel-${r.port}`} checked={sel.has(r.port)} onChange={() => toggle(r.port)} /></td>
        <td><code>{r.port}</code></td><td>{r.direction}</td>
        <td title={x && !x.exact ? "a virtual level is in the way: beyond it the RTL does not say" : ""}>{x ? `${lvName(x.level)}${x.exact ? "" : " (+?)"}${x.how !== "net" ? ` · ${x.how}` : ""}` : "—"}</td>
        <td data-testid={`io-reach-of-${r.port}`}>{lvName((r as any).reach)}</td></tr>; })}</tbody></table></div>
    {F.linkErr && <div className="small bad">connections: {F.linkErr}</div>}
    {fill && <div className="io-bulk" data-testid="io-reach-fill">
      <div className="xrow small"><b>Fill for {fill.ports.length} signal(s) at reach {fill.level}</b>
        <label><input type="checkbox" checked={onlyEmpty} onChange={(e) => setOnlyEmpty(e.target.checked)} /> only empty cells</label>
        <span className="right"><button className="small" onClick={() => setFill(null)}>✕</button></span></div>
      <div className="io-reach-grid">{fill.cols.map((c) => <label key={c} className="small"><code>{c}</code>
        <input data-testid={`io-reach-val-${c}`} placeholder={c.startsWith("NET") || c.includes("NET_") ? "{name} or {net}" : "-"} value={vals[c] ?? ""}
          onChange={(e) => setVals({ ...vals, [c]: e.target.value })} /></label>)}</div>
      <div className="small muted">Values or templates ({"{name}"}, {"{net}"}, {"{suffix}"} = the column's instance / copy, {"{top_pin}"}, …); empty = left as is.</div>
      <div className="dlg-actions"><button className="primary" data-testid="io-reach-apply" disabled={busy || !fill.cols.some((c) => (vals[c] ?? "").trim())} onClick={applyFill}>Fill</button></div>
    </div>}
  </section>;
}

/* the columns each level gives, computed here so an unsaved draft shows them too */
function planColumns(levels: IoLevel[], copiesOf: (i: number) => string[]): string[] {
  // same rule as the engine: once a repeated IO boundary is seen (the first counts), the next boundaries of any kind use
  // HINET, then HIHINET - no second repeated level needed; beyond that (or before any repeated one): the TOP list
  let first = true, seen = false;
  const slots = ["HINET", "HIHINET"];
  return levels.map((l, i) => {
    if (!IO_KINDS.includes(l.kind)) return l.kind === "layout" ? "layout annotation" : "not an IO boundary";
    const rep = l.kind === "repeated";
    const mult = l.kind === "multi" ? ` · ×${copiesOf(i).length} → NET_<${copiesOf(i).slice(0, 2).join("|")}${copiesOf(i).length > 2 ? "|…" : ""}>` : "";
    if (first) { first = false; seen = rep; return "NET / CONNECT / UPTO" + mult; }
    const take = (seen || rep) && slots.length > 0;
    seen = seen || rep;
    if (take) {
      const base = slots.shift()!;
      const sfx = copiesOf(i).length ? copiesOf(i) : [l.name.replace(/\W+/g, "_").replace(/^_|_$/g, "")];
      const one = l.kind === "multi" ? [l.name.replace(/\W+/g, "_").replace(/^_|_$/g, "")] : sfx;   // multi: its own name
      return one.slice(0, 4).map((x) => `${base}_${x}`).join(" ") + (one.length > 4 ? ` … (${one.length})` : "") + mult;
    }
    return (seen ? "TOP list (beyond HIHINET)" : "TOP list (no repeated IO boundary yet)") + mult;
  });
}

function HierarchyTab({ st, apply, run, busy }: { st: IoState; mod: IoModule | null; apply: Apply; run: Run; busy: boolean }) {
  const [sv, setSv] = useState<IoStructure | null>(null);
  const [draft, setDraft] = useState<IoStructure | null>(null);
  const [copyText, setCopyText] = useState<Record<number, string>>({});
  const [names, setNames] = useState("");
  const [real, setReal] = useState<string[]>([]);
  const [sfx, setSfx] = useState<Record<string, string>>({});
  const [ho, setHo] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reachSel, setReachSel] = useState<Set<string>>(new Set());
  const [reachLevel, setReachLevel] = useState(1);
  // an edit elsewhere (reach, fill, a cell) refreshes the state: the structure is reloaded but an unapplied draft is kept;
  // it is reset only after Apply / Discard or for another module
  const resetNext = useRef(true);
  const loadedFor = useRef("");
  useEffect(() => {
    api.ioStructure(st.module).then((s) => {
      setSv(s);
      if (resetNext.current || loadedFor.current !== st.module) {
        resetNext.current = false; loadedFor.current = st.module;
        setDraft(null); setCopyText({}); setNames(s.module_names.join(" ")); setReal(s.selected ?? []);
      }
    }).catch((e) => setErr(e.message));
  }, [st]);
  if (!sv) return err ? <div className="xnote bad">{err}</div> : <div className="empty">loading the structure…</div>;
  const d = draft ?? sv;
  const dirty = draft !== null;
  const touch = () => { resetNext.current = false; setDraft(JSON.parse(JSON.stringify(d))); };
  const edit = (f: (x: IoStructure) => IoStructure) => { resetNext.current = false; setDraft(f(JSON.parse(JSON.stringify(d)))); };
  const setLevel = (i: number, patch: Partial<IoLevel>) => edit((x) => { x.levels[i] = { ...x.levels[i], ...patch }; return x; });
  const insert = (i: number) => edit((x) => {
    let n = 1; while (x.levels.some((l) => l.name === `level${n}`)) n++;
    x.levels.splice(i, 0, { name: `level${n}`, kind: "repeated", copies: ["g0", "g1"], rtl: null }); return x;
  });
  const move = (i: number, by: number) => edit((x) => { const j = i + by; if (j < 0 || j >= x.levels.length) return x; [x.levels[i], x.levels[j]] = [x.levels[j], x.levels[i]]; return x; });
  const leaf = (p: string) => p.split(".").pop()!.replace(/\W+/g, "_").replace(/^_|_$/g, "");
  const setMode = (mode: "rtl" | "virtual") => {
    if (mode === d.mode) return;
    if (mode === "virtual") {
      if (!names.trim()) setNames(leaf(sv.prototype ?? "inst"));
      edit((x) => ({ ...x, mode, levels: x.levels.map((l) => ({ ...l, rtl: null })) }));
    } else {
      setNames("");
      edit((x) => ({ ...x, mode, module_names: [], levels: (sv.rtl_parents ?? []).map((p, i) => ({ name: p.split(".").pop()!, kind: i === 0 ? "ordinary" : "none", copies: [], rtl: p })) }));
    }
  };
  const copiesOf = (i: number) => copyText[i] !== undefined ? parseCopies(copyText[i]) : d.levels[i].copies;
  const nameList = names.split(/[\s,]+/).filter(Boolean);
  const targets = nameList.length ? nameList : real.map(leaf);
  const cols = planColumns(d.levels, copiesOf);
  // the .io instances: the module's, times the instances of each multi level (same rule as the engine)
  let ioInsts = targets;
  d.levels.forEach((l, i) => {
    if (l.kind !== "multi") return;
    const one = ioInsts.length === 1;
    ioInsts = copiesOf(i).flatMap((c) => ioInsts.map((t) => one ? c : `${c}_${t}`));
  });
  const save = () => {
    const body: any = { mode: d.mode, module_names: nameList,
      levels: d.levels.map((l, i) => ({ name: l.name, kind: l.kind, rtl: l.rtl, copies: copiesOf(i) })) };
    if (d.mode === "rtl" && !nameList.length) body.instances = real;
    setErr(null);
    resetNext.current = true;
    apply(api.ioSetStructure(st.module, body), "structure applied: module instances and columns follow it")
      .then((r) => { if (!r) resetNext.current = false; });
  };
  const draftIo = d.levels.filter((l) => IO_KINDS.includes(l.kind)).length;
  const counts: Record<number, number> = {};
  for (const r of st.rows) { const k = (r as any).reach as number | undefined; if (k) counts[k] = (counts[k] ?? 0) + 1; }
  const selRows = st.rows.filter((r) => reachSel.has(r.port));
  const bySet: Record<number, number> = {};
  for (const r of selRows) { const k = (r as any).reach as number | undefined; if (k) bySet[k] = (bySet[k] ?? 0) + 1; }
  const schReach = {
    counts, onPick: (k: number) => setReachLevel(k), off: dirty ? "apply the structure to use the reach" : undefined,
    lines: dirty ? [] : [...Object.entries(bySet).map(([k, nn]) => ({ level: +k, n: nn })),
      ...(selRows.length && !bySet[reachLevel] ? [{ level: reachLevel, n: selRows.length, preview: true }] : [])],
  };
  const toggleReal = (p: string) => { setReal(real.includes(p) ? real.filter((x) => x !== p) : [...real, p]); touch(); };
  const all = sv.module_instances ?? [];
  return <div data-testid="io-hierarchy">
    <section className="xp"><h3>IO structure <small>From the module outward. An annotation only: the RTL is not changed. One module instance = <code>NET</code> / <code>CONNECT</code>,
      several = <code>NET_&lt;instance&gt;</code>. The first IO boundary gives NET / CONNECT / UPTO; once a <b>repeated</b> one is seen, the next IO boundaries give HINET / HICONNECT / HIUPTO,
      then HIHINET / HIHICONNECT, suffixed with its copy names (<code>HINET_g0</code>, <code>HINET_g1</code>) or its own name; anything further becomes a TOP record.
      A <b>multi</b> level (several instances, not repeated) multiplies the instance columns instead: <code>NET_grp0</code>, <code>NET_grp1</code>.</small></h3>
      <div className="xrow small io-mode">
        <label><input type="radio" data-testid="io-mode-rtl" checked={d.mode === "rtl"} onChange={() => setMode("rtl")} /> from the RTL
          <span className="muted"> (real parents; add virtual levels for what is not in the RTL yet)</span></label>
        <label><input type="radio" data-testid="io-mode-virtual" checked={d.mode === "virtual"} onChange={() => setMode("virtual")} /> fully virtual
          <span className="muted"> (only the ports come from the RTL; fill NET / HINET yourself)</span></label>
      </div>
      <div className="io-struct">
        <table className="xtable small" data-testid="io-levels"><thead><tr><th>#</th><th>Level</th><th>Kind</th><th>Copies (repeated) / instances (multi)</th><th>Columns</th><th></th></tr></thead>
          <tbody>
            <tr className="io-target" data-testid="io-target"><td>0</td><td colSpan={4}>
              <div><b>{st.module}</b> <span className="muted">(the target) · {targets.length} instance(s){ioInsts.length !== targets.length ? ` × multi levels = ${ioInsts.length}` : ""} → <span data-testid="io-target-cols">{ioInsts.length === 1 ? "NET / CONNECT" : ioInsts.slice(0, 4).map((t) => `NET_${t}`).join(" ") + (ioInsts.length > 4 ? " …" : "")}</span></span></div>
              {d.mode === "rtl" && all.length > 1 && !nameList.length && <div className="io-target-insts">real instances:
                {all.map((p) => <label key={p} title={p}><input type="checkbox" data-testid="io-target-inst" checked={real.includes(p)} onChange={() => toggleReal(p)} /><code>{p.split(".").slice(-2).join(".")}</code></label>)}</div>}
              <div className="xrow"><span className="muted">{d.mode === "virtual" ? "instance names" : "or copies of it (not in the RTL yet)"}</span>
                <input data-testid="io-names" style={{ maxWidth: 240 }} value={names} placeholder={d.mode === "virtual" ? "inst1 inst2" : "e.g. inst1 inst2 (empty = the real ones)"}
                  onChange={(e) => { setNames(e.target.value); touch(); }} />
                <span className="muted">ports from <code>{sv.prototype}</code></span></div></td>
              <td><button className="small" data-testid="io-level-add-0" disabled={busy} title="Insert a virtual level just around the module" onClick={() => insert(0)}>+ level</button></td></tr>
            {d.levels.map((l, i) => <tr key={i} data-testid="io-level-row" className={l.rtl ? "" : "io-virtual"}>
              <td>{i + 1}</td>
              <td>{l.rtl ? <span title={l.rtl}><code>{l.name}</code> <span className="io-pill ok">RTL</span></span>
                : <><input data-testid={`io-level-name-${i}`} style={{ width: 110 }} value={l.name} onChange={(e) => setLevel(i, { name: e.target.value })} /> <span className="io-pill proposed">virtual</span></>}</td>
              <td><select data-testid={`io-level-kind-${i}`} value={l.kind} disabled={busy} title={KIND_HELP[l.kind]} onChange={(e) => setLevel(i, { kind: e.target.value })}>
                {LEVEL_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}</select></td>
              <td>{l.kind === "repeated" || l.kind === "multi" ? <input data-testid={`io-level-copies-${i}`} style={{ width: 150 }}
                placeholder={l.kind === "multi" ? "grp0 grp1  or  2:grp" : l.rtl ? `(none: HINET_${leaf(l.name)})` : "g0 g1 g2 g3  or  4:g"}
                value={copyText[i] ?? l.copies.join(" ")} onChange={(e) => { setCopyText({ ...copyText, [i]: e.target.value }); touch(); }} /> : <span className="muted">—</span>}</td>
              <td className="muted" data-testid={`io-level-cols-${i}`}>{cols[i]}</td>
              <td className="nowrap">
                <button className="small" data-testid={`io-level-add-${i + 1}`} disabled={busy} title="Insert a virtual level outside this one" onClick={() => insert(i + 1)}>+</button>
                {!l.rtl && <>
                  <button className="small" disabled={busy || i === 0} title="Move inward" onClick={() => move(i, -1)}>↑</button>
                  <button className="small" disabled={busy || i === d.levels.length - 1} title="Move outward" onClick={() => move(i, 1)}>↓</button>
                  <button className="small" data-testid={`io-level-del-${i}`} disabled={busy} title="Remove this virtual level" onClick={() => edit((x) => { x.levels.splice(i, 1); return x; })}>✕</button></>}
              </td></tr>)}
          </tbody></table>
        <StructureSchematic d={d} names={targets} copies={copiesOf} cols={cols} module={st.module} reach={schReach} />
      </div>
      <div className="dlg-actions">
        {d.mode === "rtl" && !nameList.length && !real.length && <span className="small bad">select at least one real instance</span>}
        <button data-testid="io-structure-reset" disabled={busy || !dirty} onClick={() => { setDraft(null); setCopyText({}); setNames(sv.module_names.join(" ")); setReal(sv.selected ?? []); }}>Discard changes</button>
        <button className="primary" data-testid="io-structure-apply" disabled={busy || !dirty || (d.mode === "rtl" && !nameList.length && !real.length)} onClick={save}>Apply structure</button>
      </div>
      <div className="dlg-actions"><button data-testid="io-connectivity" disabled={busy || dirty}
        title={d.mode === "virtual" ? "Fully virtual: nothing to trace in the RTL" : "Traces the real instances; virtual levels stay for you to fill"}
        onClick={() => apply(api.ioConnectivity(st.module), "connectivity proposals added (marked proposed: review them in the Table)")}>Propose NET / CONNECT / UPTO from the connections</button></div>
    </section>
    <ReachSection st={st} apply={apply} busy={busy} dirty={dirty} draftIo={draftIo} onApplyStructure={save}
      ui={{ sel: reachSel, setSel: setReachSel, level: reachLevel, setLevel: setReachLevel }} />
    {st.instances.length > 1 && <section className="xp"><h3>Instance columns <small>NET_&lt;suffix&gt;, CONNECT_&lt;suffix&gt;, …: rename a suffix (alias)</small></h3>
      <div className="io-insts-grid">{st.instances.map((i) => <div key={i.path} className="xrow small"><code title={i.real ?? "virtual"}>{i.path}</code>
        <input data-testid="io-suffix" style={{ width: 140 }} value={sfx[i.path] ?? i.suffix} onChange={(e) => setSfx({ ...sfx, [i.path]: e.target.value })} />
        {(sfx[i.path] ?? i.suffix) !== i.suffix && <button className="small" disabled={busy} onClick={() => apply(api.ioSuffix(st.module, i.path, sfx[i.path]))}>Rename</button>}</div>)}</div>
    </section>}
    <section className="xp"><h3>TOP manual-support list <small>Crossings beyond HIHINET: one record per IO boundary per signal / instance (there is no HIHIHINET).</small></h3>
      {st.handoff.length === 0 ? <div className="small muted">none (needs IO boundaries beyond HIHINET, then the connectivity proposal)</div> :
        <div className="io-grid-wrap"><table className="xtable small" data-testid="io-handoff"><thead><tr>
          {["PORT", "INSTANCE_PATH", "SOURCE_NET", "IO_BOUNDARY", "DESTINATION_HIERARCHY", "DESTINATION_NET", "TOP_ACTION_STATUS"].map((k) => <th key={k}>{k}</th>)}</tr></thead>
          <tbody>{st.handoff.map((h, i) => <tr key={i}>{["PORT", "INSTANCE_PATH", "SOURCE_NET", "IO_BOUNDARY", "DESTINATION_HIERARCHY", "DESTINATION_NET", "TOP_ACTION_STATUS"].map((k) => <td key={k}>{h[k]}</td>)}</tr>)}</tbody></table></div>}
      {st.handoff.length > 0 && <div className="dlg-actions">
        <button data-testid="io-handoff-csv" disabled={busy} onClick={() => run(api.ioHandoff(st.module, "csv"), (r) => setHo(`written ${r.path}`))}>Write CSV</button>
        <button data-testid="io-handoff-md" disabled={busy} onClick={() => run(api.ioHandoff(st.module, "md"), (r) => setHo(`written ${r.path}`))}>Write Markdown</button></div>}
      {ho && <div className="xnote ok small">{ho}</div>}
    </section>
  </div>;
}

/* nested boxes, outermost first; a repeated level is drawn as a stack with its copies; each box says which columns describe it.
   ``reach``: how far signals go - the number of signals that stay inside each IO boundary, arrows for the selected signals
   (solid: their reach, dashed: the level chosen), and a click on a boundary (or above the outermost) picks that reach level. */
type SchReach = { counts: Record<number, number>; lines: { level: number; n: number; preview?: boolean }[]; onPick?: (k: number) => void; off?: string };
const IO_KINDS = ["ordinary", "repeated", "multi", "custom"];
function StructureSchematic({ d, names, copies, cols, module, reach }: { d: IoStructure; names: string[]; copies: (i: number) => string[];
  cols: string[]; module: string; reach?: SchReach }) {
  const n = d.levels.length;
  const PAD = n > 8 ? 8 : 14, HEAD = 32, W = 460;
  const TOPM = reach ? 22 : 0;                       // the band above the outermost box: "leaves it too"
  const innerH = 30 + 18 * Math.min(names.length, 4);
  const H = n * HEAD + innerH + n * PAD;
  const colors: Record<string, string> = { none: "var(--io-k-none, #8a8f98)", ordinary: "var(--io-k-ord, #2f7de1)", repeated: "var(--io-k-rep, #c26a00)", multi: "var(--io-k-mul, #d63384)",
    layout: "var(--io-k-lay, #7a52b3)", custom: "var(--io-k-cus, #1b8f5a)" };
  const map = d.levels.map((l, k) => IO_KINDS.includes(l.kind) ? cols[k] : l.kind === "layout" ? "layout" : "");
  let j = 0;
  const ioIdx = d.levels.map((l) => IO_KINDS.includes(l.kind) ? ++j : 0);   // reach level of each box (0 = not an IO boundary)
  const nIO = j;
  const pick = reach?.onPick && !reach.off ? reach.onPick : undefined;
  const boxY = (k: number) => TOPM + HEAD * (n - 1 - k);
  const boxes = [];
  for (let k = n - 1; k >= 0; k--) {               // outermost first
    const depth = n - 1 - k;
    const x = PAD * depth, y = boxY(k);
    const w = W - 2 * PAD * depth, h = H - HEAD * depth - PAD * depth;
    const l = d.levels[k];
    const cp = l.kind === "repeated" || l.kind === "multi" ? copies(k) : [];
    const col = colors[l.kind] ?? colors.none;
    const dash = l.rtl ? undefined : "5 3";
    const rl = ioIdx[k];
    const cnt = reach && rl ? reach.counts[rl] ?? 0 : 0;
    boxes.push(<g key={k} data-testid={`io-sch-level-${k}`} style={pick && rl ? { cursor: "pointer" } : undefined}
      onClick={pick && rl ? (e) => { e.stopPropagation(); pick(rl); } : undefined}>
      {pick && rl ? <title>{`reach ${rl}: the selected signals stay inside ${l.name} (click to choose)`}</title> : null}
      {cp.length > 1 && <rect x={x + 6} y={y + 6} width={w} height={h} rx={6} fill="none" stroke={col} strokeOpacity={0.45} strokeDasharray={dash} />}
      {cp.length > 2 && <rect x={x + 3} y={y + 3} width={w} height={h} rx={6} fill="none" stroke={col} strokeOpacity={0.65} strokeDasharray={dash} />}
      <rect x={x} y={y} width={w} height={h} rx={6} fill="var(--panel, #fff)" fillOpacity={0.6} stroke={col} strokeWidth={l.kind === "none" ? 1 : 2} strokeDasharray={dash} />
      <text x={x + 8} y={y + 16} fontSize={12} fill={col} fontWeight={600}>{reach && rl ? `${rl}· ` : ""}{l.name}{cp.length ? ` ×${cp.length}` : ""}
        <tspan fontWeight={400} fill="var(--muted, #777)"> {l.kind}{l.rtl ? "" : " · virtual"}</tspan></text>
      {map[k] && <text x={x + w - 8} y={y + 16} fontSize={11} textAnchor="end" fill={col}>{map[k].length > 44 ? map[k].slice(0, 42) + "…" : map[k]}</text>}
      {cp.length > 0 && <text x={x + 8} y={y + 28} fontSize={10} fill="var(--muted, #777)">{cp.slice(0, 8).join(" ")}{cp.length > 8 ? " …" : ""}</text>}
      {reach && rl > 0 && cnt > 0 && <text x={x + w - 8} y={y + 28} fontSize={10} textAnchor="end" fill="var(--ok, #1b8f5a)" data-testid={`io-sch-count-${rl}`}>{cnt} signal(s) stay inside</text>}
    </g>);
  }
  const ix = PAD * n, iy = TOPM + HEAD * n, iw = W - 2 * PAD * n;
  // arrows: from the module up to the boundary the signals stay inside (beyond = above the outermost box)
  const arrows = (reach?.lines ?? []).map((ln, i, all) => {
    const k = ioIdx.indexOf(ln.level);
    const yEnd = ln.level > nIO || k < 0 ? 4 : boxY(k) + HEAD - 6;
    const x = ix + iw / 2 + (i - (all.length - 1) / 2) * 26;
    const c = ln.preview ? "var(--accent, #2f7de1)" : "var(--ok, #1b8f5a)";
    return <g key={i} data-testid={`io-sch-reach-${ln.preview ? "preview" : "set"}-${ln.level}`}>
      <line x1={x} y1={iy} x2={x} y2={yEnd + 6} stroke={c} strokeWidth={2.5} strokeDasharray={ln.preview ? "6 4" : undefined} />
      <path d={`M ${x - 5} ${yEnd + 8} L ${x} ${yEnd} L ${x + 5} ${yEnd + 8} Z`} fill={c} />
      <text x={x + 6} y={yEnd + 12} fontSize={10} fill={c} fontWeight={600}>{ln.n}</text>
    </g>;
  });
  const beyond = reach ? reach.counts[nIO + 1] ?? 0 : 0;
  return <svg className="io-schematic" data-testid="io-schematic" width={W + 12} height={H + TOPM + 12} viewBox={`0 0 ${W + 12} ${H + TOPM + 12}`}>
    {reach && nIO > 0 && <g data-testid="io-sch-beyond" style={pick ? { cursor: "pointer" } : undefined} onClick={pick ? () => pick(nIO + 1) : undefined}>
      <rect x={0} y={0} width={W + 12} height={TOPM - 2} fill="transparent" />
      {pick && <title>{`reach ${nIO + 1}: the selected signals leave every IO boundary (click to choose)`}</title>}
      <text x={6} y={14} fontSize={10} fill="var(--muted, #777)">{nIO + 1}· beyond the outermost IO boundary{beyond ? ` — ${beyond} signal(s)` : ""}
        {reach.off ? ` · ${reach.off}` : pick ? " · click a boundary to choose the reach" : ""}</text></g>}
    {boxes}
    <rect x={ix} y={iy} width={iw} height={innerH} rx={4} fill="rgba(77,170,252,.12)" stroke="var(--accent, #2f7de1)" strokeWidth={2} />
    <text x={ix + iw / 2} y={iy + 18} fontSize={12} textAnchor="middle" fontWeight={700} fill="var(--ink, #333)">{module}</text>
    {names.slice(0, 4).map((nm, i) => <text key={nm} x={ix + iw / 2} y={iy + 36 + i * 18} fontSize={11} textAnchor="middle" fill="var(--muted, #555)">{nm}</text>)}
    {names.length > 4 && <text x={ix + iw - 6} y={iy + innerH - 6} fontSize={10} textAnchor="end" fill="var(--muted, #777)">+{names.length - 4} more</text>}
    {arrows}
  </svg>;
}

/* ------------------------------------------------------------------ rules */
function RulesTab({ st, apply, busy, onHelp }: { st: IoState; apply: Apply; busy: boolean; onHelp?: (guide: string) => void }) {
  const [avail, setAvail] = useState<any[]>([]);
  const [info, setInfo] = useState<any[]>([]);
  const [path, setPath] = useState("");
  const [reapply, setReapply] = useState(false);
  useEffect(() => { api.ioRulesets().then(setAvail).catch(() => undefined); api.ioState(st.module).then((r) => setInfo(r.rulesets)).catch(() => undefined); }, [st]);
  const cur = st.rulesets;
  const key = (r: any) => r.builtin ?? r.path ?? r.name ?? "inline";
  const set = (rs: any[]) => apply(api.ioSetRulesets(st.module, rs, reapply), "rules re-evaluated (your edits stay)");
  return <div data-testid="io-rules">
    <div className="small muted">Priority: your edits &gt; instance &gt; module / boundary &gt; project &gt; baseline. Different values at the same level are a conflict you resolve.
      A loaded or edited value is never replaced by a rule (a disagreeing rule adds a note){reapply ? "; with re-apply, loaded values are re-evaluated too" : ""}.</div>
    {onHelp && <div className="small">Your own rules: a YAML file - <a href="#" data-testid="io-rules-guide" onClick={(e) => { e.preventDefault(); onHelp("io-rulesets"); }}>how to write a ruleset (keys, conditions, actions, a complete example)</a>
      {" · "}<a href="#" onClick={(e) => { e.preventDefault(); onHelp("io-rules"); }}>Renesas IO rules</a></div>}
    <label className="small"><input type="checkbox" checked={reapply} onChange={(e) => setReapply(e.target.checked)} /> re-apply to loaded values too</label>
    <table className="xtable"><tbody>{cur.map((r, i) => {
      const inf = info.find((x) => key(x.spec) === key(r));
      return <tr key={i} data-testid="io-ruleset"><td><code>{key(r)}</code></td><td className="small">{inf?.error ?? `${inf?.level ?? ""} · ${inf?.rules ?? "?"} rules · ${inf?.description ?? ""}`}</td>
        <td>{key(r) !== "baseline.yaml" && <button className="small" disabled={busy} onClick={() => set(cur.filter((_, j) => j !== i))}>Remove</button>}</td></tr>;
    })}</tbody></table>
    <div className="xrow"><select data-testid="io-ruleset-add" value="" disabled={busy} onChange={(e) => e.target.value && set([...cur, { builtin: e.target.value }])}>
      <option value="">add a shipped ruleset…</option>{avail.filter((a) => !cur.some((c) => c.builtin === a.builtin)).map((a) => <option key={a.builtin} value={a.builtin}>{a.builtin} ({a.level})</option>)}</select>
      <input placeholder="or a ruleset file (.yaml)" value={path} onChange={(e) => setPath(e.target.value)} />
      <button disabled={busy || !path.trim()} onClick={() => set([...cur, { path: path.trim() }]).then(() => setPath(""))}>Add file</button></div>
    {info.map((rs, i) => rs.rule_list && <details key={i} className="small"><summary>{rs.id} — {rs.rule_list.length} rules</summary>
      <table className="xtable small"><tbody>{rs.rule_list.map((r: any) => <tr key={r.id}><td><code>{r.id}</code></td><td>{r.column}</td><td>{r.action}</td>
        <td><code>{JSON.stringify(r.arg)}</code></td><td>{Object.keys(r.when ?? {}).length ? <code>{JSON.stringify(r.when)}</code> : ""}</td><td className="muted">{r.reason}{r.requires_review ? " (review)" : ""}</td></tr>)}</tbody></table></details>)}
  </div>;
}

/* ------------------------------------------------------------------ validate */
function ValidateTab({ st, onJumpCell }: { st: IoState; onJumpCell?: (row: string, col?: string) => void }) {
  const [v, setV] = useState<IoValidation | null>(null);
  const [sev, setSev] = useState("error");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.ioValidate(st.module).then(setV).catch((e) => setErr(e.message)); }, [st]);
  if (err) return <div className="xnote bad">{err}</div>;
  if (!v) return <div className="empty">validating…</div>;
  const names = ["", "syntax & cells", "RTL coverage", "column grammar (rules)", "hierarchy & instances", "TOP handoff", "official checkers"];
  const fs = v.findings.filter((f) => !sev || f.severity === sev);
  return <div data-testid="io-validate">
    <div className={`xnote ${v.ok ? "ok" : "bad"}`} data-testid="io-valid-status">{v.ok ? "No errors" : "Errors"}: {v.counts.error} error(s), {v.counts.warning} warning(s), {v.counts.unverified} unverified.
      {" "}Unverified = a rule source is not available here (never counted as passed).</div>
    <table className="xtable small"><tbody>{[1, 2, 3, 4, 5, 6].map((l) => { const c = v.layers[l] ?? {}; return <tr key={l}><td>L{l}</td><td>{names[l]}</td>
      <td>{c.error ? <span className="io-pill conflict">{c.error} error</span> : null}{c.warning ? <span className="io-pill proposed">{c.warning} warning</span> : null}
        {c.unverified ? <span className="io-pill unresolved">{c.unverified} unverified</span> : null}{!c.error && !c.warning && !c.unverified ? <span className="io-pill ok">ok</span> : null}</td></tr>; })}</tbody></table>
    <div className="xrow small">{["error", "warning", "unverified", ""].map((s) => <button key={s} className={sev === s ? "primary small" : "small"} onClick={() => setSev(s)}>{s || "all"}</button>)}</div>
    <table className="xtable small"><tbody>{fs.slice(0, 500).map((f, i) => <tr key={i}
      style={onJumpCell && f.row ? { cursor: "pointer" } : undefined}
      title={onJumpCell && f.row ? `Jump to ${f.row}${f.column ? ` · ${f.column}` : ""} in Table` : undefined}
      onClick={onJumpCell && f.row ? () => onJumpCell(f.row!, f.column ?? undefined) : undefined}>
      <td>L{f.layer}</td><td>{f.row ? <code>{f.row}</code> : ""}</td><td>{f.column ?? ""}</td><td>{f.message}</td>
      {onJumpCell && f.row && <td><button className="small" data-testid={`io-val-jump-${i}`} onClick={(e) => { e.stopPropagation(); onJumpCell(f.row!, f.column ?? undefined); }}>Go to cell</button></td>}
    </tr>)}</tbody></table>
    {fs.length > 500 && <div className="small muted">… {fs.length - 500} more</div>}
  </div>;
}

/* ------------------------------------------------------------------ export */
function ExportTab({ st, run, busy, onValidate }: { st: IoState; run: Run; busy: boolean; onValidate?: () => void }) {
    // a loaded .io is written back to its own path; otherwise empty = the current output run (out/out_.../io/), else io/<module>.io
  const [path, setPath] = useState(st.baseline?.path && !st.baseline.path.includes("/") && !st.baseline.path.includes("\\") ? `io/${st.baseline.path}` : st.baseline?.path || "");
  const [pv, setPv] = useState<{ path: string; exists: boolean; changed: boolean; diff: string; written: boolean } | null>(null);
  const [val, setVal] = useState<IoValidation | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const preview = () => { setErr(null); api.ioExport({ module: st.module, path, dry_run: true }).then(setPv).catch((e) => { setPv(null); setErr(e.message); }); };
  useEffect(() => {
    preview();
    api.ioValidate(st.module).then(setVal).catch(() => setVal(null));
  }, [st]);  // eslint-disable-line react-hooks/exhaustive-deps
  return <div data-testid="io-export">
    {val && val.counts.error > 0 && (
      <div className="xnote warn" data-testid="io-export-val-warn">
        Validation currently reports <b>{val.counts.error} error(s)</b>{val.counts.warning ? ` and ${val.counts.warning} warning(s)` : ""}.
        Review them before exporting.
        {onValidate && <> <button className="small" data-testid="io-export-open-val" onClick={onValidate}>Open Validate tab</button></>}
      </div>
    )}
    <div className="xrow"><label>File</label><input data-testid="io-export-path" value={path} placeholder={outputRun.get() ? "empty = the current output run (out/…/io/)" : `empty = io/${st.module}.io`} onChange={(e) => setPath(e.target.value)} />
      <button data-testid="io-export-preview" onClick={preview}>Preview</button></div>
    {err && <div className="xnote bad" data-testid="io-export-error">{err}</div>}
    {pv && <>
      <div className="small muted">{pv.exists ? (pv.changed ? "The file exists: these lines change (unchanged records keep their exact original text)." : "The file already has exactly this content.") : "A new file."}</div>
      <pre className="io-diff" data-testid="io-diff">{pv.diff}</pre>
      {pv.changed && <div className="dlg-actions"><button className="primary" data-testid="io-export-write" disabled={busy}
        onClick={() => { if (pv.exists && !window.confirm(`Overwrite ${pv.path}?`)) return;
          run(api.ioExport({ module: st.module, path, overwrite: pv.exists }), (r) => setPv({ ...r, diff: `written ${r.path}\n` }) ); }}>{pv.exists ? "Overwrite" : "Write"}</button></div>}
      {pv.written && <div className="xnote ok" data-testid="io-export-done">written <code>{pv.path}</code>. Validation status is not part of the file: re-validate after edits.</div>}
    </>}
  </div>;
}

/* ------------------------------------------------------------------ recipe */
/* how a selection is kept in an IO recipe: by the port regex (replayed on the next delivery) or as cell values */
function ReplayNote({ viaRegex, rx, rxPorts, n, dir, testid = "io-bulk-replay" }: { viaRegex: boolean; rx: string; rxPorts: string[] | null; n: number;
  dir: string | null; testid?: string }) {
  if (viaRegex) return <div className="small io-replay ok" data-testid={testid}>⟳ The selection is every port matching <code>/{rx}/</code>{dir ? ` (${dir})` : ""}:
    recorded by the regex - an IO recipe re-applies it to the ports that match on the next delivery (new ports included).</div>;
  if (rxPorts) return <div className="small io-replay muted" data-testid={testid}>{n} of the {rxPorts.length} port(s) matching <code>/{rx}/</code> selected: an IO recipe keeps
    the cell values, not the regex. Select every port the regex shows (no other filter) to record the regex.</div>;
  return <div className="small io-replay muted" data-testid={testid}>Explicit records: an IO recipe keeps the cell values. Filter with a port regex and select all it shows to record the regex instead.</div>;
}

function RecipeTab({ st, run, busy, onOut, focus }: { st: IoState; run: Run; busy: boolean; onOut: (r: IoOut) => void; focus?: string }) {
  const [list, setList] = useState<any[]>([]);
  const [shown, setShown] = useState<IoRecipeDetail | null>(null);
  const show = (n: string) => api.ioRecipe(n).then(setShown).catch(() => setShown(null));
  useEffect(() => { if (focus) show(focus); }, [focus]);
  const [name, setName] = useState(`${st.module}_io`);
  const [desc, setDesc] = useState("");
  const [pv, setPv] = useState<{ name: string; items: any[]; counts: Record<string, number> } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = () => api.ioRecipes().then((r) => setList(r.recipes)).catch(() => undefined);
  useEffect(() => { load(); }, []);
  return <div data-testid="io-recipe">
    <section className="xp"><h3>Save as an IO recipe <small>Rulesets, columns, boundaries, instance suffixes and your cell values - never RTL facts.
      Re-apply it when a new version of the design arrives.</small></h3>
      <div className="xrow"><label>Name</label><input data-testid="io-recipe-name" value={name} onChange={(e) => setName(e.target.value)} />
        <input placeholder="description" value={desc} onChange={(e) => setDesc(e.target.value)} />
        <button data-testid="io-recipe-save" disabled={busy || !name.trim()} onClick={() => {
          const exists = list.some((r) => r.name === name.trim());
          if (exists && !window.confirm(`Replace the IO recipe ${name}?`)) return;
          run(api.ioSaveRecipe(st.module, name.trim(), desc, exists), (r) => { setMsg(`saved ${r.path}`); load(); });
        }}>Save</button></div></section>
    <section className="xp"><h3>Re-apply <small>A preview first: applied / already so / stale (a port or column that no longer exists: not applied).</small></h3>
      <table className="xtable small"><tbody>{list.map((r) => <tr key={r.name} className={shown?.name === r.name ? "sel" : ""}><td><code>{r.name}</code></td><td>{r.module}</td>
        <td>{r.error ?? `${r.edits} decision(s)${r.operations ? ` + ${r.operations} by regex` : ""}`}</td><td>{r.description}</td>
        <td><button className="small" data-testid="io-recipe-show" disabled={!!r.error} onClick={() => shown?.name === r.name ? setShown(null) : show(r.name)}>{shown?.name === r.name ? "Hide file" : "Show"}</button>
          {" "}<button className="small" data-testid="io-recipe-preview" disabled={busy || !!r.error}
          onClick={() => { show(r.name); run(api.ioRunRecipe(r.name, false), (x) => setPv({ name: r.name, items: x.items, counts: x.counts })); }}>Preview</button></td></tr>)}</tbody></table>
      {shown && <div className="io-recipe-file" data-testid="io-recipe-file">
        {shown.operations.length > 0 && <><div className="small"><b>Replayed by regex</b> (before the cell decisions):</div>
          <ol className="small" data-testid="io-recipe-ops">{shown.operations.map((o, i) => <li key={i}>{o.text}</li>)}</ol></>}
        <RecipeText text={shown.text} file={shown.file} onSave={(t) => api.ioSaveRecipeText(shown.name, t).then((x) => { setShown(x); setPv(null); load(); })} /></div>}
      {pv && <div data-testid="io-recipe-items"><div className="small">{pv.counts.applied} applied, {pv.counts.same} already so, {pv.counts.stale} stale</div>
        <table className="xtable small"><tbody>{pv.items.filter((i) => i.status !== "same").map((i, k) => <tr key={k}>
          <td><span className={`io-pill ${i.status === "stale" ? "conflict" : "ok"}`}>{i.status}</span></td><td><code>{i.target}</code></td><td>{i.message}</td></tr>)}</tbody></table>
        <div className="dlg-actions"><button className="primary" data-testid="io-recipe-apply" disabled={busy}
          onClick={() => { if (!window.confirm(`Replace the working state of ${st.module} with the result of ${pv.name}?`)) return;
            run(api.ioRunRecipe(pv.name, true), (x) => { onOut(x); setMsg(`applied ${pv.name}`); setPv(null); }); }}>Apply</button></div></div>}
    </section>
    {msg && <div className="xnote ok small" data-testid="io-recipe-msg">{msg}</div>}
  </div>;
}
