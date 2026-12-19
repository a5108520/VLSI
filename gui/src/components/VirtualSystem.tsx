import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";

/* Virtual Design Studio: several instances (any modules, anywhere in the design) placed in a virtual hierarchy of your own.
   The RTL is not changed. The connections between the instances are those of the real design; "Build IO" makes one IO
   Studio state per module: its structure = its chain of virtual levels, reach / UPTO / HIUPTO / HI* from the lowest level
   that holds both ends of each connection, NET = the RTL net name - all proposed for review in IO Studio. */
/* eslint-disable @typescript-eslint/no-explicit-any */

type Node = { name: string; kind: string; copies: string[]; members: string[]; children: Node[] };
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
const DRAFT = "socbuilder.vsysDraft";
const loadDraft = (): { spec: Spec; savedAs: string | null } | null => { try { return JSON.parse(localStorage.getItem(DRAFT) ?? "null"); } catch { return null; } };
const COLORS: Record<string, string> = { none: "#8a8f98", ordinary: "#2f7de1", repeated: "#c26a00", multi: "#d63384", layout: "#7a52b3", custom: "#1b8f5a" };

const blank = (name: string, members: string[]): Spec => ({ name, root: { name: "SYS", kind: "ordinary", copies: [], members, children: [] } });
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const norm = (n: any): Node => ({ name: n.name ?? "", kind: n.kind ?? "none", copies: n.copies ?? [], members: n.members ?? [], children: (n.children ?? []).map(norm) });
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

export function VirtualSystem({ start, onClose, onIoStudio, onHelp, hidden }: { start?: string; onClose: () => void; onIoStudio: (instance: string) => void;
  onHelp?: (g: string) => void; hidden?: boolean }) {
  const [list, setList] = useState<any[]>([]);
  // the work in progress is kept: while IO Studio is open (this window stays, hidden) and in the browser between sessions
  const [spec, setSpec] = useState<Spec>(() => { const d = loadDraft(); return d?.spec ? { ...d.spec, root: norm(d.spec.root) } : blank("sys1", start ? [start] : []); });
  const [savedAs, setSavedAs] = useState<string | null>(() => loadDraft()?.savedAs ?? null);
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

  const [hl, setHl] = useState<string | null>(null);
  const [mods, setMods] = useState<Record<string, string>>({});
  const timer = useRef<number | undefined>(undefined);
  const loadList = () => api.vsysList().then(setList).catch(() => undefined);
  useEffect(() => { loadList(); }, []);
  // check the tree as you edit it (connections are traced in the real design)
  useEffect(() => { localStorage.setItem(DRAFT, JSON.stringify({ spec, savedAs })); }, [spec, savedAs]);
  useEffect(() => {
    window.clearTimeout(timer.current);
    setResStale(true);
    timer.current = window.setTimeout(() => {
      if (!all(spec.root).some((n) => n.members.length)) { setChk(null); setChkErr("place at least one instance"); return; }
      api.vsysCheck(spec).then((x) => { setChk(x); setChkErr(null); }).catch((e) => { setChk(null); setChkErr(e.message); });
    }, 400);
    return () => window.clearTimeout(timer.current);
  }, [spec]);
  const edit = (f: (s: Spec) => void) => setSpec((s) => { const n = clone(s); f(n); return n; });
  const members = all(spec.root).flatMap((n) => n.members);
  const open = (name: string) => api.vsysGet(name).then((d) => { setSpec({ ...d, root: norm(d.root) }); setSavedAs(name); setTarget(""); setMsg(null); setErr(null); })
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
  const derive = async (dry: boolean, overwrite = false) => {
    if (!dry && !overwrite && !(await save())) return;            // Build IO keeps the virtual system: it is saved first
    setBusy(true); setErr(null);
    api.vsysDerive(spec.name, spec, { dry_run: dry, overwrite, modules: chosen }).then((r) => {
      setRes((old: any) => ({ ...r, dry, modules: [...r.modules, ...(old?.modules ?? []).filter((m: any) => !r.modules.some((x: any) => x.module === m.module))] }));
      setResStale(false);
      const kept = r.modules.filter((m: any) => m.status === "kept");
      if (!dry && kept.length && window.confirm(`${kept.map((m: any) => m.module).join(", ")} already ha${kept.length === 1 ? "s" : "ve"} a working state in IO Studio. Replace ${kept.length === 1 ? "it" : "them"}?`)) derive(false, true);
    }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  // real SystemVerilog wrappers, one module per virtual level: planned as a change set and validated by a recompile
  const wrap = () => {
    setWrBusy(true); setErr(null); setMsg(null);
    api.vsysWrappers(spec.name, spec, { plan: true }).then((r) => setWr(r)).catch((e) => { setWr(null); setErr(e.message); }).finally(() => setWrBusy(false));
  };
  const applyWrap = () => {
    if (!wr?.plan?.plan_id) return;
    setWrBusy(true); setErr(null);
    api.apply(wr.plan.plan_id).then(() => { setMsg(`wrappers written to ${wr.directory}/ and listed in project.yaml: rebuild (Build & Check) to see them in the design`); setWr(null); })
      .catch((e) => setErr(e.message)).finally(() => setWrBusy(false));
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
    {err && <div className="xnote bad" data-testid="vsys-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}
    <div className="vsys-body">
      <section className="xp vsys-pick"><h3>Instances <small>add to the level <b>{(nodeAt(spec.root, pathOf(target)) ?? spec.root).name}</b> (click a level to choose)</small></h3>
        <Picker taken={members} onAdd={(p, mod) => { setMods((m) => ({ ...m, [p]: mod })); edit((s) => { (nodeAt(s.root, pathOf(target)) ?? s.root).members.push(p); }); }} />
      </section>
      <section className="xp vsys-tree"><h3>Virtual hierarchy <small>levels and the instances inside. <b>IO boundary</b> (solid): the level holding an instance,
        and every layout / repeated level; the others are hierarchy only (dashed)</small></h3>
        <NodeEd n={spec.root} path={[]} target={target} setTarget={setTarget} edit={edit} root={spec.root} modOf={modOf} hl={hl} setHl={setHl} hlPeers={hlPeers} chains={chk?.chains} />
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
          <button data-testid="vsys-wrappers" disabled={wrBusy || !!chkErr || !members.length}
            title="Write one real .sv module per virtual level (each instantiates its instances and child levels, connections from the real design) as a validated change set"
            onClick={wrap}>Generate SV wrappers…</button></div>
        {wrBusy && <div className="small muted">generating the wrappers and validating them with a recompile…</div>}
        {wr && <div data-testid="vsys-wrap-result" className="small">
          <div>{wr.files.length} module(s) in <code>{wr.directory}/</code>, top <code>{wr.root}</code> - change set <b data-testid="vsys-wrap-status">{wr.plan?.status}</b></div>
          {wr.warnings?.map((w: string) => <div key={w} className="muted">warning: {w}</div>)}
          <table className="xtable small"><tbody>{wr.files.map((f: any) => <tr key={f.path}><td><code>{f.module}</code></td><td>level {f.level}</td><td>{f.ports.length} port(s)</td></tr>)}</tbody></table>
          {wr.plan && wr.plan.status !== "VALIDATED" && <div className="xnote bad">{[...(wr.plan.preconditions ?? []).filter((p: any) => !p.ok).map((p: any) => p.detail || p.description), ...(wr.plan.validation?.semantic_failures ?? []), ...(wr.plan.validation?.new_errors ?? [])].join("; ") || "the change set did not validate"}</div>}
          <div className="dlg-actions"><button className="primary" data-testid="vsys-wrap-apply" disabled={wrBusy || wr.plan?.status !== "VALIDATED"} onClick={applyWrap}>Add to the project</button>
            <button onClick={() => setWr(null)}>Discard</button></div>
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
    </div>
  </div>;
}

function NodeEd({ n, path, target, setTarget, edit, root, modOf, hl, setHl, hlPeers, chains }: { n: Node; path: number[]; target: string; setTarget: (s: string) => void;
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
      <button className="small" title="Remove from the system" onClick={() => edit((s) => { at(s).members = at(s).members.filter((x) => x !== m); })}>✕</button>
    </div>)}
    <div className="vsys-children">{n.children.map((c, i) => <NodeEd key={i} n={c} path={[...path, i]} target={target} setTarget={setTarget} edit={edit} root={root}
      modOf={modOf} hl={hl} setHl={setHl} hlPeers={hlPeers} chains={chains} />)}</div>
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
