import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { PlanView, usePlan } from "./ConnectPanel";

/* Virtual Design Studio: several instances (any modules, anywhere in the design) placed in a virtual hierarchy of your own.
   The RTL is not changed. The connections between the instances are those of the real design; "Build IO" makes one IO
   Studio state per module: its structure = its chain of virtual levels, reach / UPTO / HIUPTO / HI* from the lowest level
   that holds both ends of each connection, NET = the RTL net name - all proposed for review in IO Studio. */
/* eslint-disable @typescript-eslint/no-explicit-any */

type Node = { name: string; kind: string; copies: string[]; members: string[]; children: Node[]; ips?: any[]; clones?: any[]; opts?: Record<string, any> };
type Spec = { name: string; description?: string; root: Node; rulesets?: any[] };
const KINDS = ["none", "ordinary", "repeated", "multi", "layout", "custom"];   // as in IO Studio
/* IO boundaries of a virtual system: the level holding an instance (its first hierarchy level), and layout / repeated /
   multi levels; the others are hierarchy only (drawn dashed) */
const IO_LEVEL_KINDS = ["layout", "repeated", "multi"];
const KIND_TIP: Record<string, string> = {
  none: "hierarchy only: not an IO boundary",
  ordinary: "an IO boundary when it holds the instances; above that, hierarchy only",
  repeated: "an IO boundary repeated as copies (g0 g1 ...): HI* columns per copy",
  multi: "an IO boundary with several instances that is NOT repeated: its instance names multiply NET_<instance> / CONNECT_<instance> (no HI* per copy)",
  layout: "an IO boundary of its own (kind custom in IO Studio, shown with its name)",
  custom: "hierarchy only above the first level (as none)",
};
const DRAFT_PREFIX = "socbuilder.vsysDraft";
const draftKeyFor = (projKey?: string | null) => (projKey ? `${DRAFT_PREFIX}:${projKey}` : DRAFT_PREFIX);
const loadDraft = (projKey?: string | null): { spec: Spec; savedAs: string | null } | null => {
  try { return JSON.parse(localStorage.getItem(draftKeyFor(projKey)) ?? "null"); } catch { return null; }
};
const COLORS: Record<string, string> = { none: "#8a8f98", ordinary: "#2f7de1", repeated: "#c26a00", multi: "#d63384", layout: "#7a52b3", custom: "#1b8f5a" };

const blank = (name: string, members: string[]): Spec => ({ name, root: { name: "SYS", kind: "ordinary", copies: [], members, children: [] } });
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const norm = (n: any): Node => ({ name: n.name ?? "", kind: n.kind ?? "none", copies: n.copies ?? [], members: n.members ?? [], children: (n.children ?? []).map(norm), ips: n.ips ?? [], clones: n.clones ?? [], opts: n.opts ?? {} });
function all(n: Node, out: Node[] = []): Node[] { out.push(n); n.children.forEach((c) => all(c, out)); return out; }
function find(n: Node, name: string): Node | null { if (n.name === name) return n; for (const c of n.children) { const f = find(c, name); if (f) return f; } return null; }
/* levels are addressed by their position in the tree ("" = the root, "0.1" = 2nd child of the 1st child), never by name:
   while a name is typed it can equal another level's name for a moment */
const keyOf = (path: number[]) => path.join(".");
const pathOf = (key: string) => (key === "" ? [] : key.split(".").map(Number));
function nodeAt(root: Node, path: number[]): Node | undefined { let n: Node | undefined = root; for (const i of path) n = n?.children[i]; return n; }
function allPaths(n: Node, path: number[] = [], out: { key: string; node: Node }[] = []) {
  out.push({ key: keyOf(path), node: n }); n.children.forEach((c, i) => allPaths(c, [...path, i], out)); return out; }
const short = (p: string) => p.split(".").slice(-2).join(".");
function freshName(root: Node, base: string) { let i = 1; while (find(root, `${base}${i}`)) i++; return `${base}${i}`; }

export function VirtualSystem({ start, onClose, onIoStudio, onHelp, hidden, onApplied, projectKey, readOnly }: { start?: string; onApplied?: () => void; onClose: () => void; onIoStudio: (instance: string) => void;
  onHelp?: (g: string) => void; hidden?: boolean; projectKey?: string; readOnly?: boolean }) {
  const [list, setList] = useState<any[]>([]);
  const [projKey, setProjKey] = useState<string | null>(projectKey ?? null);
  const touched = useRef(false);
  // the work in progress is kept per project: while IO Studio is open (this window stays, hidden) and in the browser between sessions
  const [spec, setSpec] = useState<Spec>(() => { const d = loadDraft(projectKey); return d?.spec ? { ...d.spec, root: norm(d.spec.root) } : blank("sys1", start ? [start] : []); });
  const [savedAs, setSavedAs] = useState<string | null>(() => loadDraft(projectKey)?.savedAs ?? null);
  const [pick, setPick] = useState<Set<string> | null>(null);     // modules to build (null = every buildable one)
  const [resStale, setResStale] = useState(false);
  const [target, setTarget] = useState("");          // the level instances are added to (its position)
  const [chk, setChk] = useState<any>(null);
  const [chkErr, setChkErr] = useState<string | null>(null);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [wr, setWr] = useState<any>(null);          // the generated SV wrappers (+ their validated change set)
  const [wrBusy, setWrBusy] = useState(false);
  const WP = usePlan(() => {
    setMsg(`wrappers written to ${wr?.directory ?? "rtl"}/ and listed in project.yaml; the design was recompiled`);
    setWr(null);
    onApplied?.();
  });

  const [hl, setHl] = useState<string | null>(null);
  const [mods, setMods] = useState<Record<string, string>>({});
  const timer = useRef<number | undefined>(undefined);
  const loadList = () => api.vsysList().then(setList).catch(() => undefined);
  useEffect(() => { loadList(); }, []);
  useEffect(() => {
    if (projectKey) { setProjKey(projectKey); return; }
    api.summary().then((s) => {
      const k = (s as any).project_dir || s.project || null;
      if (!k) return;
      setProjKey(k);
      if (!touched.current) {
        const d = loadDraft(k);
        if (d?.spec) { setSpec({ ...d.spec, root: norm(d.spec.root) }); setSavedAs(d.savedAs ?? null); }
      }
    }).catch(() => undefined);
  }, [projectKey]);
  // check the tree as you edit it (connections are traced in the real design)
  useEffect(() => {
    if (projKey !== null || projectKey !== undefined) {
      localStorage.setItem(draftKeyFor(projKey), JSON.stringify({ spec, savedAs }));
    }
  }, [spec, savedAs, projKey, projectKey]);
  useEffect(() => {
    window.clearTimeout(timer.current);
    setResStale(true);
    timer.current = window.setTimeout(() => {
      if (!all(spec.root).some((n) => n.members.length || n.ips?.length || n.clones?.length)) { setChk(null); setChkErr("place at least one instance"); return; }
      api.vsysCheck(spec).then((x) => { setChk(x); setChkErr(null); }).catch((e) => { setChk(null); setChkErr(e.message); });
    }, 400);
    return () => window.clearTimeout(timer.current);
  }, [spec]);
  const edit = (f: (s: Spec) => void) => { touched.current = true; setSpec((s) => { const n = clone(s); f(n); all(n.root).forEach((x) => { if (x.opts) for (const k of Object.keys(x.opts)) if (!x.members.includes(k)) delete x.opts[k]; }); return n; }); };
  const members = all(spec.root).flatMap((n) => n.members);
  const open = (name: string) => api.vsysGet(name).then((d) => { touched.current = true; setSpec({ ...d, root: norm(d.root) }); setSavedAs(name); setTarget(""); setMsg(null); setErr(null); })
    .catch((e) => setErr(e.message));
  const save = (): Promise<boolean> => {
    setErr(null);
    const over = savedAs === spec.name;
    const done = (r: any) => { setSavedAs(r.name); setMsg(`saved ${r.file}`); loadList(); return true; };
    return api.vsysSave(spec, over, savedAs).then(done)
      .catch((e) => { if (!over && /exists/.test(e.message) && window.confirm(`${spec.name} exists: replace it?`)) return api.vsysSave(spec, true, savedAs).then(done).catch((x) => { setErr(x.message); return false; });
        setErr(e.message); return false; });
  };
  const buildable: string[] = (chk?.modules ?? []).filter((g: any) => !g.error).map((g: any) => g.module);
  const chosen = buildable.filter((m) => !pick || pick.has(m));
  const derive = async (dry: boolean, overwrite = false): Promise<boolean> => {
    if (!dry && !overwrite && !(await save())) return false;            // Build IO keeps the virtual system: it is saved first
    setBusy(true); setErr(null);
    try {
      const r = await api.vsysDerive(spec.name, spec, { dry_run: dry, overwrite, modules: chosen });
      setRes((old: any) => ({ ...r, dry, modules: [...r.modules, ...(old?.modules ?? []).filter((m: any) => !r.modules.some((x: any) => x.module === m.module))] }));
      setResStale(false);
      const kept = r.modules.filter((m: any) => m.status === "kept");
      if (!dry && kept.length) {
        if (window.confirm(`${kept.map((m: any) => m.module).join(", ")} already ha${kept.length === 1 ? "s" : "ve"} a working state in IO Studio. Replace ${kept.length === 1 ? "it" : "them"}?`)) {
          return await derive(false, true);
        }
        return false;
      }
      return true;
    } catch (e: any) {
      setErr(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  };
  // real SystemVerilog wrappers, one module per virtual level: planned as a change set and reviewed via PlanView
  const wrap = () => {
    setWrBusy(true); setErr(null); setMsg(null); WP.reset();
    return api.vsysWrappers(spec.name, spec, { plan: true }).then((r) => {
      setWr(r);
      if (r?.plan) WP.adopt(r.plan, r.operations);
    }).catch((e) => { setWr(null); setErr(e.message); }).finally(() => setWrBusy(false));
  };
  // ---- IP / clone members, auto-connect, create
  const [cat, setCat] = useState<any[]>([]);
  const [instPaths, setInstPaths] = useState<string[]>([]);
  useEffect(() => {
    api.ipList().then((r) => setCat(r.ips)).catch(() => setCat([]));
    api.ioInstances("").then((r) => setInstPaths(r.map((x) => x.path))).catch(() => setInstPaths([]));
  }, []);
  const hasAny = all(spec.root).some((x) => x.members.length || x.ips?.length || x.clones?.length);
  const [auto, setAuto] = useState<any>(null);
  const [autoPick, setAutoPick] = useState<Set<string>>(new Set());
  const [autoBusy, setAutoBusy] = useState(false);
  const runAuto = () => {
    setAutoBusy(true); setErr(null);
    api.vsysAutoconnect(spec.name, spec, {}).then((r) => {
      setAuto(r); setAutoPick(new Set(r.decisions.filter((d: any) => d.status === "proposed" && d.confidence >= 0.8).map((d: any) => d.id)));
    }).catch((e) => { setAuto(null); setErr(e.message); }).finally(() => setAutoBusy(false));
  };
  const acceptAuto = () => {
    setAutoBusy(true); setErr(null);
    api.vsysAutoconnect(spec.name, spec, { accept: [...autoPick] }).then((r) => {
      setSpec({ ...r.spec, root: norm(r.spec.root) }); setAuto(null);
      setMsg(`${autoPick.size} decision(s) written into the draft (their members are now "connect now")`);
    }).catch((e) => setErr(e.message)).finally(() => setAutoBusy(false));
  };
  const [mkIo, setMkIo] = useState(true);
  const [mkRtl, setMkRtl] = useState(true);
  const [ioOk, setIoOk] = useState(false);
  const [newProj, setNewProj] = useState(false);
  const [projFolder, setProjFolder] = useState("");
  const [projStart, setProjStart] = useState<"scratch" | "inherit">("scratch");
  const [projRes, setProjRes] = useState<any>(null);
  const [crMsg, setCrMsg] = useState<string | null>(null);
  const [crBusy, setCrBusy] = useState(false);
  const rtlBlocked = mkRtl && mkIo && chosen.length > 0 && !ioOk;
  const create = async () => {
    setErr(null); setCrMsg(null); setProjRes(null); setCrBusy(true);
    const ran: string[] = [];
    try {
      if (!(await save())) return;
      if (mkIo && chosen.length) {
        const ok = await derive(false);
        if (!ok) { setCrMsg("IO states overwrite was cancelled or failed; remaining steps were not run."); return; }
        ran.push("IO states");
      }
      if (mkRtl) { await wrap(); ran.push("RTL wrappers (a validated change set: check it above, then Add to the project)"); }
      if (newProj) { const r = await api.vsysProject(spec.name, spec, { folder: projFolder.trim(), inherit: projStart === "inherit" }); setProjRes(r); ran.push(`new project ${r.folder}`); }
      setCrMsg(ran.length ? `Ran: ${ran.join("; ")}. Errors, if any, are shown at the top.` : "Nothing to make: tick something.");
    } catch (e: any) { setErr(e.message); } finally { setCrBusy(false); }
  };
  const modOf = (p: string) => mods[p] ?? chk?.modules?.find((g: any) => g.instances.includes(p))?.module ?? "";
  const conns: any[] = chk?.connections ?? [];
  const pairs = useMemo(() => {
    const m: Record<string, { a: string; b: string; n: number; inside: Set<string>; logic: number }> = {};
    for (const c of conns) {
      const [a, b] = [c.a, c.b].sort(); const k = `${a}|${b}`;
      const x = (m[k] ??= { a, b, n: 0, inside: new Set(), logic: 0 }); x.n++; if (c.inside) x.inside.add(c.inside); if (!c.direct) x.logic++;
    }
    return Object.values(m).sort((x, y) => y.n - x.n);
  }, [conns]);
  const peersOf = (p: string) => new Set(pairs.filter((x) => x.a === p || x.b === p).map((x) => (x.a === p ? x.b : x.a)));
  const hlPeers = hl ? peersOf(hl) : new Set<string>();

  return <div className="xw io vsys" data-testid="vsys" role="dialog" aria-label="Virtual Design Studio" style={hidden ? { display: "none" } : undefined}>
    <div className="xw-title"><b>Virtual Design Studio</b>
      <span className="muted small">several instances in a virtual hierarchy of your own → one .io per module (the RTL is not changed)</span>
      <span className="right">{onHelp && <button onClick={() => onHelp("io-studio")}>Guide</button>} <button data-testid="vsys-close" onClick={onClose}>Close ✕</button></span></div>
    <div className="xrow io-tools">
      <label>Name</label><input data-testid="vsys-name" style={{ width: 140 }} value={spec.name} onChange={(e) => edit((s) => { s.name = e.target.value; })} />
      <input placeholder="description" style={{ width: 220 }} value={spec.description ?? ""} onChange={(e) => edit((s) => { s.description = e.target.value; })} />
      <button className="primary" data-testid="vsys-save" disabled={!!chkErr} onClick={save}>Save</button>
      <select data-testid="vsys-open" value="" onChange={(e) => e.target.value && open(e.target.value)}>
        <option value="">open saved… ({list.length})</option>{list.map((x) => <option key={x.name} value={x.name} disabled={!!x.error}>{x.name}{x.error ? " (error)" : ` · ${x.members} instance(s)`}</option>)}</select>
      <button onClick={() => { if (!window.confirm("Start a new virtual system? (save this one first if you need it)")) return; setSpec(blank(`sys${list.length + 1}`, [])); setSavedAs(null); setTarget(""); setRes(null); }}>New</button>
      {savedAs && <button className="danger small" onClick={() => { if (window.confirm(`Delete virtual system ${savedAs}?`)) api.vsysDelete(savedAs).then(() => { setSavedAs(null); loadList(); }); }}>Delete</button>}
      {msg && <span className="small ok" data-testid="vsys-msg">{msg}</span>}
    </div>
    <datalist id="vs-inst-paths">{instPaths.map((p) => <option key={p} value={p} />)}</datalist>
    {err && <div className="xnote bad" data-testid="vsys-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}
    <div className="vsys-body">
      <section className="xp vsys-pick"><h3>Instances <small>add to the level <b>{(nodeAt(spec.root, pathOf(target)) ?? spec.root).name}</b> (click a level to choose)</small></h3>
        <Picker taken={members} onAdd={(p, mod) => { setMods((m) => ({ ...m, [p]: mod })); edit((s) => { (nodeAt(s.root, pathOf(target)) ?? s.root).members.push(p); }); }} />
      </section>
      <section className="xp vsys-tree"><h3>Virtual hierarchy <small>levels and the instances inside. <b>IO boundary</b> (solid): the level holding an instance,
        and every layout / repeated level; the others are hierarchy only (dashed)</small></h3>
        <NodeEd n={spec.root} path={[]} target={target} setTarget={setTarget} edit={edit} root={spec.root} modOf={modOf} hl={hl} setHl={setHl} hlPeers={hlPeers} chains={chk?.chains} cat={cat} />
      </section>
      <section className="xp vsys-check"><h3>Check <small>chains, modules, connections kept (from the real design)</small></h3>
        {chkErr && <div className="xnote warn small" data-testid="vsys-check-error">{chkErr}</div>}
        {chk && <>
          <table className="xtable small" data-testid="vsys-modules"><thead><tr><th title="Build the IO of these modules (one by one or all)">build</th><th>module</th><th>instances</th><th>levels (inner → outer)</th></tr></thead>
            <tbody>{chk.modules.map((g: any) => <tr key={g.module} className={g.error ? "bad" : ""}>
              <td><input type="checkbox" data-testid={`vsys-pick-${g.module}`} disabled={!!g.error} checked={!g.error && (!pick || pick.has(g.module))}
                onChange={(e) => setPick(() => { const n = new Set(pick ?? buildable); if (e.target.checked) n.add(g.module); else n.delete(g.module); return n; })} /></td>
              <td><code>{g.module}</code></td><td>{g.instances.map(short).join(", ")}</td>
              <td>{g.error ? <span className="bad">{g.error}</span> : g.chain.join(" < ")}</td></tr>)}</tbody></table>
          <div className="xtable-title">{conns.length} connection(s) between the instances</div>
          <table className="xtable small" data-testid="vsys-conns"><tbody>{pairs.map((x) => <tr key={x.a + x.b} onMouseEnter={() => setHl(x.a)} onMouseLeave={() => setHl(null)}>
            <td><code>{short(x.a)}</code> ↔ <code>{short(x.b)}</code></td><td>{x.n} signal(s){x.logic ? ` (${x.logic} through logic)` : ""}</td><td>inside {[...x.inside].join(", ")}</td></tr>)}</tbody></table>
          {!pairs.length && <div className="small muted">No connection between the selected instances: their signals meet only instances outside the system (the RTL net is proposed, the reach is yours).</div>}
        </>}
        <div className="dlg-actions">
          <button data-testid="vsys-preview" disabled={busy || !chosen.length} onClick={() => derive(true)}>Build IO (preview)</button>
          <button className="primary" data-testid="vsys-derive" disabled={busy || !chosen.length} title="Save this virtual system, then write the IO Studio working state of each ticked module (review it there)"
            onClick={() => derive(false)}>Build IO ({chosen.length} module{chosen.length === 1 ? "" : "s"})</button></div>
        {busy && <div className="small muted">tracing the connections, building the .io states…</div>}
        <div className="dlg-actions">
          <button data-testid="vsys-wrappers" disabled={wrBusy || !!chkErr || !hasAny}
            title="Write one real .sv module per virtual level (each instantiates its instances and child levels, connections from the real design) as a validated change set"
            onClick={wrap}>Generate SV wrappers…</button></div>
        {wrBusy && <div className="small muted">generating the wrappers and validating them with a recompile…</div>}
        {wr && <div data-testid="vsys-wrap-result" className="small">
          <div>{wr.files.length} module(s) in <code>{wr.directory}/</code>, top <code>{wr.root}</code> - change set <b data-testid="vsys-wrap-status">{wr.plan?.status}</b>
            {" "}<button className="small" onClick={() => { setWr(null); WP.reset(); }}>Discard</button></div>
          {wr.warnings?.map((w: string) => <div key={w} className="muted">warning: {w}</div>)}
          <table className="xtable small"><tbody>{wr.files.map((f: any) => <tr key={f.path}><td><code>{f.module}</code></td><td>level {f.level}</td><td>{f.ports.length} port(s)</td></tr>)}</tbody></table>
          {WP.err && <div className="err">{WP.err}</div>}
          {WP.done && <div className="okbox">{WP.done}</div>}
          {WP.plan && <PlanView plan={WP.plan} busy={WP.busy || wrBusy} onApply={WP.apply} progressText={WP.progressText} readOnly={readOnly} />}
        </div>}

        {res && <table className="xtable small" data-testid="vsys-result"><thead><tr><th>module</th><th>status</th><th>result</th><th></th></tr></thead>
          <tbody>{res.modules.map((m: any) => <tr key={m.module} data-testid={`vsys-res-${m.module}`}><td><code>{m.module}</code><div className="muted">{(m.instance_names ?? m.instances ?? []).join(", ")}</div></td>
            <td><span className={`io-pill ${m.status === "written" ? "ok" : m.status === "refused" ? "conflict" : "unresolved"}`}>{m.status}</span></td>
            <td>{m.error ?? <>{m.counts.reach} signal(s) with a reach, {m.counts.outside} meet only outside instances (yours), {m.counts.conflict} conflict(s)
              {m.counts.logic ? `, ${m.counts.logic} through logic` : ""}; {m.summary?.cells?.unresolved ?? 0} empty cell(s) left
              {m.notes?.length ? <div className="muted" title={m.notes.join("\n")}>{m.notes.length} note(s): {m.notes[0]}</div> : null}</>}</td>
            <td>{m.status === "written" && <button className="small primary" data-testid={`vsys-open-${m.module}`} onClick={() => onIoStudio(m.instances[0])}>Open in IO Studio</button>}</td></tr>)}</tbody></table>}
        {res && resStale && <div className="small muted" data-testid="vsys-res-stale">The tree changed since this build: build again to update.</div>}
        {res?.dry && <div className="small muted">Preview: nothing written. <b>Build IO</b> writes the working states; review and export them in IO Studio.</div>}
      </section>
      <section className="xp vsys-create" data-testid="vsys-create"><h3>Create <small>IO, RTL wrappers and, optionally, a new project (your design is not changed)</small></h3>
        <div className="dlg-actions"><button data-testid="vsys-auto" disabled={autoBusy || !!chkErr || !hasAny} onClick={runAuto}
          title="Proposes decisions (a clock / reset / DFT / IRQ domain, output-to-input pairs, inputs for the new top) for the IPs and clones; nothing changes until you accept">Auto-connect IPs / clones…</button></div>
        {autoBusy && <div className="small muted">working…</div>}
        {auto && <div className="small" data-testid="vsys-auto-result">
          <div>{auto.summary.decisions} decision(s): {auto.summary.high_confidence} high confidence (ticked), {auto.summary.needs_review} to review, {auto.summary.ambiguous} ambiguous (never automatic); {auto.summary.unresolved_outputs} output(s) stay open</div>
          <table className="xtable small"><thead><tr><th></th><th>kind</th><th>net</th><th>members</th><th>conf.</th><th>why</th></tr></thead>
            <tbody>{auto.decisions.map((d: any) => <tr key={d.id} className={d.status === "ambiguous" ? "bad" : ""}>
              <td><input type="checkbox" data-testid={`vsys-auto-${d.id}`} disabled={d.status !== "proposed"} checked={autoPick.has(d.id)}
                onChange={(e) => setAutoPick((p) => { const q = new Set(p); if (e.target.checked) q.add(d.id); else q.delete(d.id); return q; })} /></td>
              <td>{d.kind}</td><td><code>{d.net ?? "-"}</code></td><td>{d.members.map((x: any) => `${x.member}.${x.port}`).join(", ")}</td><td>{Math.round(d.confidence * 100)}%</td><td>{d.reason}</td></tr>)}</tbody></table>
          <div className="dlg-actions"><button className="primary" data-testid="vsys-auto-accept" disabled={autoBusy || !autoPick.size} onClick={acceptAuto}>Write {autoPick.size} ticked decision(s) into the draft</button>
            <button onClick={() => setAuto(null)}>Discard</button></div></div>}
        <label className="chk"><input type="checkbox" data-testid="vsys-mk-io" checked={mkIo} onChange={(e) => setMkIo(e.target.checked)} /> IO states (one IO Studio working state per module)</label>
        <label className="chk"><input type="checkbox" data-testid="vsys-mk-rtl" checked={mkRtl} onChange={(e) => setMkRtl(e.target.checked)} /> RTL wrappers (a validated change set: your project changes only when you apply it)</label>
        {mkRtl && mkIo && chosen.length > 0 && <label className="chk" style={{ marginLeft: 22 }}><input type="checkbox" data-testid="vsys-io-ok" checked={ioOk} onChange={(e) => setIoOk(e.target.checked)} /> I reviewed the IO in IO Studio: the RTL wrappers may be made</label>}
        <label className="chk"><input type="checkbox" data-testid="vsys-mk-proj" checked={newProj} onChange={(e) => setNewProj(e.target.checked)} /> Also write a NEW project (project.yaml, RTL, IP files, filelist; never overwrites a project.yaml)</label>
        {newProj && <>
          <div className="xrow"><label>Folder</label><input data-testid="vsys-proj-folder" style={{ flex: 1 }} value={projFolder} placeholder="a new folder on this machine, e.g. /proj/new_top" onChange={(e) => setProjFolder(e.target.value)} /></div>
          <div className="xrow"><label>Start from</label><select data-testid="vsys-proj-start" value={projStart} onChange={(e) => setProjStart(e.target.value as "scratch" | "inherit")}>
            <option value="scratch">scratch: only the wrappers, the IPs and the design files they use</option>
            <option value="inherit">inherit everything: the whole current design (as it is now, with its applied changes) + the new wrappers</option></select></div></>}
        <div className="dlg-actions"><button className="primary" data-testid="vsys-create-go" disabled={crBusy || busy || wrBusy || !!chkErr || !hasAny || (!mkIo && !mkRtl && !newProj) || rtlBlocked || (newProj && !projFolder.trim())} onClick={create}>Create</button>
          {rtlBlocked && <span className="muted small" data-testid="vsys-rtl-why"> RTL: review the IO first (or untick IO states)</span>}</div>
        {crBusy && <div className="small muted">working…</div>}
        {crMsg && <div className="xnote ok small" data-testid="vsys-create-msg">{crMsg}</div>}
        {projRes && <div className="small" data-testid="vsys-proj-result"><div>New project <code>{projRes.project}</code>: top <code>{projRes.top}</code>, {projRes.files.length} source file(s), filelist <code>{projRes.filelist}</code></div>
          <div className={projRes.validation?.status === "ok" ? "ok" : "bad"}>It builds: {projRes.validation?.status ?? "not checked"}{(projRes.validation?.errors ?? []).map((x: string, i: number) => <div key={i} className="bad">{x}</div>)}</div>
          {(projRes.warnings ?? []).map((w: string, i: number) => <div key={i} className="muted">warning: {w}</div>)}</div>}
      </section>
    </div>
  </div>;
}

function NodeEd({ n, path, target, setTarget, edit, root, modOf, hl, setHl, hlPeers, chains, cat }: { cat?: any[]; n: Node; path: number[]; target: string; setTarget: (s: string) => void;
  edit: (f: (s: Spec) => void) => void; root: Node; modOf: (p: string) => string; hl: string | null; setHl: (p: string | null) => void; hlPeers: Set<string>; chains?: Record<string, string[]> }) {
  const depth = path.length, me = keyOf(path);
  const levels = allPaths(root);
  const at = (s: Spec) => nodeAt(s.root, path)!;
  const isIo = n.members.length > 0 || IO_LEVEL_KINDS.includes(n.kind);
  return <div className={`vsys-node${target === me ? " sel" : ""}`} style={{ borderColor: COLORS[n.kind], borderStyle: isIo ? "solid" : "dashed" }} data-testid={`vsys-node-${n.name}`}
    data-io={isIo ? "1" : "0"} title={isIo ? (n.members.length ? "IO boundary: the first level of its instances" : `IO boundary (${n.kind})`) : "hierarchy only: not an IO boundary"}>
    <div className="xrow small vsys-node-head" onClick={() => setTarget(me)}>
      <input className="vsys-lname" data-testid={`vsys-lname-${n.name}`} value={n.name} onClick={(e) => e.stopPropagation()}
        onChange={(e) => { const v = e.target.value; edit((s) => { at(s).name = v; }); }} />
      <select data-testid={`vsys-kind-${n.name}`} value={n.kind} title={KIND_TIP[n.kind]} onClick={(e) => e.stopPropagation()} onChange={(e) => edit((s) => { at(s).kind = e.target.value; })}>
        {KINDS.map((k) => <option key={k} title={KIND_TIP[k]}>{k}</option>)}</select>
      {(n.kind === "repeated" || n.kind === "multi") && <CopiesInput name={n.name} copies={n.copies} multi={n.kind === "multi"} onChange={(c) => edit((s) => { at(s).copies = c; })} />}
      <button className="small" data-testid={`vsys-addlevel-${n.name}`} title="A new level inside this one" onClick={(e) => { e.stopPropagation();
        const nm = freshName(root, "L"); edit((s) => { at(s).children.push({ name: nm, kind: "ordinary", copies: [], members: [], children: [] }); });
        setTarget(keyOf([...path, n.children.length])); }}>+ level</button>
      {depth > 0 && <button className="small" title="Remove this level (its instances and levels move up)" onClick={(e) => { e.stopPropagation();
        edit((s) => { const p = nodeAt(s.root, path.slice(0, -1))!; const x = at(s); p.children.splice(path[depth - 1], 1, ...x.children); p.members.push(...x.members); });
        setTarget(""); }}>✕</button>}
      {depth === 0 && <button className="small" title="Wrap everything in a new outer level" onClick={(e) => { e.stopPropagation();
        const nm = freshName(root, "TOP"); edit((s) => { s.root = { name: nm, kind: "none", copies: [], members: [], children: [s.root] }; }); setTarget(""); }}>+ outer level</button>}
    </div>
    {n.members.map((m) => <div key={m} className={`vsys-member small${hl === m ? " hl" : hlPeers.has(m) ? " peer" : ""}`} data-testid={`vsys-member-${m}`}
      onMouseEnter={() => setHl(m)} onMouseLeave={() => setHl(null)} title={chains?.[m] ? `levels: ${chains[m].join(" < ")}` : m}>
      <code>{short(m)}</code> <span className="muted">{modOf(m)}</span>
      <select value={me} title="Move to another level" data-testid={`vsys-move-${m}`} onChange={(e) => { const to = pathOf(e.target.value);
        edit((s) => { at(s).members = at(s).members.filter((x) => x !== m); nodeAt(s.root, to)!.members.push(m); }); }}>
        {levels.map((x) => <option key={x.key} value={x.key}>{x.key === me ? `in ${x.node.name}` : `→ ${x.node.name}`}</option>)}</select>
      <MemberOpts m={m} n={n} at={at} edit={edit} />
      <button className="small" title="Remove from the system" onClick={() => edit((s) => { at(s).members = at(s).members.filter((x) => x !== m); })}>✕</button>
    </div>)}
    <Extras n={n} at={at} edit={edit} cat={cat ?? []} />
    <div className="vsys-children">{n.children.map((c, i) => <NodeEd key={i} n={c} path={[...path, i]} target={target} setTarget={setTarget} edit={edit} root={root}
      modOf={modOf} hl={hl} setHl={setHl} hlPeers={hlPeers} chains={chains} cat={cat} />)}</div>
  </div>;
}

/* the copies of a repeated level / instance names of a multi level as typed ("g0 g1 g2", "g0,g1", or "4:g" = g0 .. g3);
   the text is kept while you type */
function CopiesInput({ name, copies, onChange, multi }: { name: string; copies: string[]; onChange: (c: string[]) => void; multi?: boolean }) {
  const [text, setText] = useState(copies.join(" "));
  const parse = (t: string) => { const m = /^\s*(\d+)\s*:\s*(\w+)\s*$/.exec(t);
    return m ? Array.from({ length: Math.min(+m[1], 512) }, (_, i) => `${m[2]}${i}`) : t.split(/[\s,]+/).filter(Boolean); };
  useEffect(() => { if (parse(text).join(" ") !== copies.join(" ")) setText(copies.join(" ")); }, [copies.join(" ")]);   // changed elsewhere
  const n = parse(text).length;
  if (multi) return <><input data-testid={`vsys-copies-${name}`} placeholder="instances: grp0 grp1, or 2:grp" style={{ width: 150 }} value={text}
    title="instance names of this multi level, separated by spaces or commas; 2:grp = grp0 grp1 (columns NET_grp0 NET_grp1 ...)"
    onClick={(e) => e.stopPropagation()} onChange={(e) => { setText(e.target.value); onChange(parse(e.target.value)); }} />
    <span className="small muted">{n} instance{n === 1 ? "" : "s"}</span></>;
  return <><input data-testid={`vsys-copies-${name}`} placeholder="copies: g0 g1 g2, or 4:g" style={{ width: 150 }} value={text} title="copy names separated by spaces or commas; 4:g = g0 g1 g2 g3"
    onClick={(e) => e.stopPropagation()} onChange={(e) => { setText(e.target.value); onChange(parse(e.target.value)); }} />
    <span className="small muted">{n} cop{n === 1 ? "y" : "ies"}</span></>;
}

function Picker({ taken, onAdd }: { taken: string[]; onAdd: (p: string, module: string) => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<{ path: string; module: string }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    const t = window.setTimeout(() => api.ioInstances(q).then((r) => { setRows(r); setErr(null); }).catch((e) => setErr(e.message)), 250);
    return () => window.clearTimeout(t);
  }, [q]);
  return <>
    <input data-testid="vsys-find" placeholder="instance or module regex, e.g. u_cpu|gpc" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%" }} />
    {err && <div className="small bad">{err}</div>}
    <div className="vsys-list">{rows.map((r) => <div key={r.path} className="small vsys-pick-row">
      <button className="small" data-testid={`vsys-add-${r.path}`} disabled={taken.includes(r.path)} onClick={() => onAdd(r.path, r.module)}>+</button>
      <code title={r.path}>{r.path}</code> <span className="muted">{r.module}</span></div>)}</div>
  </>;
}


function KV({ value, onChange, placeholder, testid, title }: { value: Record<string, string>; onChange: (v: Record<string, string>) => void; placeholder: string; testid?: string; title?: string }) {
  const ser = (o: Record<string, string>) => Object.entries(o).map(([k, v]) => `${k}=${v}`).join(", ");
  const parse = (t: string) => { const o: Record<string, string> = {}; t.split(/[,;\n]+/).forEach((p) => { const i = p.indexOf("="); if (i > 0 && p.slice(i + 1).trim()) o[p.slice(0, i).trim()] = p.slice(i + 1).trim(); }); return o; };
  const [text, setText] = useState(ser(value));
  useEffect(() => { if (ser(parse(text)) !== ser(value)) setText(ser(value)); }, [ser(value)]);   // changed elsewhere
  return <input data-testid={testid} title={title} placeholder={placeholder} style={{ width: 190 }} value={text}
    onChange={(e) => { setText(e.target.value); onChange(parse(e.target.value)); }} />;
}

/* how a real member of a level is taken over: its connections as in the design, or left open (connect later);
   its parameters as in the design or the module's defaults */
function MemberOpts({ m, n, at, edit }: { m: string; n: Node; at: (s: Spec) => Node; edit: (f: (s: Spec) => void) => void }) {
  const o = n.opts?.[m] ?? {};
  const set = (k: "connect" | "params", v: string) => edit((s) => { const nd = at(s); nd.opts = nd.opts ?? {}; const cur = (nd.opts[m] ??= { connect: "inherit", params: "inherit", set: {} }); cur[k] = v; });
  return <>
    <select data-testid={`vsys-conn-${m}`} value={o.connect ?? "inherit"} title="its connections in the wrapper" onChange={(e) => set("connect", e.target.value)}>
      <option value="inherit">connect: as in the design</option><option value="later">connect: later (left open)</option></select>
    <select data-testid={`vsys-par-${m}`} value={o.params ?? "inherit"} title="its parameters in the wrapper" onChange={(e) => set("params", e.target.value)}>
      <option value="inherit">params: as in the design</option><option value="default">params: module defaults</option></select>
  </>;
}

/* catalog IPs and clones of design instances placed in a level; connections and parameters now or later */
function Extras({ n, at, edit, cat }: { n: Node; at: (s: Spec) => Node; edit: (f: (s: Spec) => void) => void; cat: any[] }) {
  const names = Array.from(new Set(cat.map((c: any) => c.name as string)));
  const vers = (nm: string) => cat.filter((c: any) => c.name === nm).map((c: any) => c.version as string);
  const add = (kind: "ips" | "clones") => edit((s) => {
    const taken = new Set(all(s.root).flatMap((x) => [...(x.ips ?? []), ...(x.clones ?? [])].map((y: any) => y.name)));
    const base = kind === "ips" ? "u_ip" : "u_clone";
    let i = 1; while (taken.has(`${base}${i}`)) i++;
    const nd = at(s); const nm = `${base}${i}`;
    (nd[kind] ??= []).push(kind === "ips" ? { name: nm, ip: names[0] ?? "", version: "", connect: "later", params: {}, connections: {} }
      : { name: nm, of: "", params_mode: "inherit", connect: "later", params: {}, connections: {} });
  });
  const upd = (kind: "ips" | "clones", i: number, f: (x: any) => void) => edit((s) => { f(at(s)[kind]![i]); });
  const del = (kind: "ips" | "clones", i: number) => edit((s) => { at(s)[kind]!.splice(i, 1); });
  const row = (kind: "ips" | "clones", x: any, i: number) => <div key={`${kind}${i}`} className="vsys-member small" data-testid={`vsys-${kind}-${x.name}`}>
    <b>{kind === "ips" ? "IP" : "clone of"}</b>
    {kind === "ips" ? <>
      <select data-testid={`vsys-ip-${x.name}`} value={x.ip} onChange={(e) => upd(kind, i, (y) => { y.ip = e.target.value; y.version = ""; })}>
        {!names.includes(x.ip) && <option value={x.ip}>{x.ip || "(pick an IP)"}</option>}{names.map((nm) => <option key={nm}>{nm}</option>)}</select>
      <select value={x.version ?? ""} title="version (empty = the newest)" onChange={(e) => upd(kind, i, (y) => { y.version = e.target.value; })}>
        <option value="">latest</option>{vers(x.ip).map((v) => <option key={v}>{v}</option>)}</select></> : <>
      <input data-testid={`vsys-of-${x.name}`} list="vs-inst-paths" style={{ width: 230 }} value={x.of} placeholder="instance path in the design" onChange={(e) => upd(kind, i, (y) => { y.of = e.target.value; })} />
      <select value={x.params_mode ?? "inherit"} title="parameters of the clone" onChange={(e) => upd(kind, i, (y) => { y.params_mode = e.target.value; })}>
        <option value="inherit">params: copy the original's</option><option value="default">params: module defaults</option></select></>}
    <input data-testid={`vsys-xname-${x.name}`} style={{ width: 110 }} value={x.name} title="instance name in the wrapper" onChange={(e) => upd(kind, i, (y) => { y.name = e.target.value; })} />
    <select data-testid={`vsys-xconn-${x.name}`} value={x.connect} title="connections: set now, or later (left open)" onChange={(e) => upd(kind, i, (y) => { y.connect = e.target.value; })}>
      <option value="later">connect: later (open)</option><option value="now">connect: now</option></select>
    <KV value={x.params ?? {}} placeholder="param=value, ..." title="parameter overrides" onChange={(v) => upd(kind, i, (y) => { y.params = v; })} />
    {x.connect === "now" && <KV value={x.connections ?? {}} placeholder="port=net, ..." title="port = net name or constant (Auto-connect fills this)" onChange={(v) => upd(kind, i, (y) => { y.connections = v; })} />}
    <button className="small" title="Remove" onClick={() => del(kind, i)}>✕</button>
  </div>;
  return <div className="vsys-extras">
    {(n.ips ?? []).map((x, i) => row("ips", x, i))}{(n.clones ?? []).map((x, i) => row("clones", x, i))}
    <div className="xrow small"><button className="small" data-testid={`vsys-addip-${n.name}`} disabled={!cat.length} title={cat.length ? "Add an IP of the catalog to this level" : "no IP catalog (ip.catalogs in project.yaml)"} onClick={() => add("ips")}>+ IP</button>
      <button className="small" data-testid={`vsys-addclone-${n.name}`} title="Add a copy of a design instance (its module and parameters)" onClick={() => add("clones")}>+ clone</button></div>
  </div>;
}
