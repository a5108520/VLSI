import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ExportOut, type FilelistOut } from "../api";

/* "RTL Export & Filelist Generation": four panels on one screen.
   1 Export modified RTL (Changed / Selected / Standalone / Full)   2 Generate filelist from selection
   3 Standalone subsystem export (wrapper + boundary review)          4 Full candidate export (+ validation)
   Every action is a plan first (nothing is written); Export writes atomically and validates by compiling the result. */

/* eslint-disable @typescript-eslint/no-explicit-any */
type Plan = any;
type Val = any;
type Snap = { snapshot_id: string; status: string; created_at: string };
type Act = { action: string; tie: string };
type Viewer = { title: string; text: string } | null;

const ACTIONS: [string, string][] = [["EXPOSE_AS_PORT", "Make it a port"], ["EXPLICIT_TIE", "Tie to a constant"], ["EXCLUDE", "Leave out"]];
const DIRECTION: Record<string, string> = { INBOUND: "into the blocks", OUTBOUND: "out of the blocks", INTERNAL: "between them", BIDIRECTIONAL: "both ways" };
/** A design version as people read it: its build date / time (the id stays in the tooltip). */
const when = (iso: string) => { const d = new Date(iso); const p = (n: number) => String(n).padStart(2, "0");
  return isNaN(d.getTime()) ? iso : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; };
const KIND_LABEL: Record<string, string> = { clock: "Clock", reset: "Reset", interrupt: "IRQ", dft: "DFT", interface: "Bus (interface)", signal: "Signal" };
const STATUS_CLASS: Record<string, string> = { M: "st-m", A: "st-a", D: "st-d" };

const REVIEW = "Signals at the edge of the blocks";

function errText(e: unknown): string { return e instanceof Error ? e.message : String(e); }

function Tree({ paths }: { paths: string[] }) {
  const root: any = {};
  for (const p of paths) {
    let n = root;
    for (const part of p.split("/")) n = (n[part] ??= {});
  }
  const draw = (n: any, depth: number): JSX.Element[] =>
    Object.keys(n).sort((a, b) => Number(Object.keys(n[b]).length > 0) - Number(Object.keys(n[a]).length > 0) || a.localeCompare(b))
      .flatMap((k) => [
        <div key={`${depth}-${k}`} className="xtree-row" style={{ paddingLeft: 6 + depth * 14 }}>
          {Object.keys(n[k]).length ? "▾ 📁" : "📄"} {k}
        </div>,
        ...draw(n[k], depth + 1),
      ]);
  return <div className="xtree" data-testid="xw-tree">{draw(root, 0)}</div>;
}

export function ExportWorkspace({ onClose, initialRoot, defaultSnapshot, focus, scope, schematic }: {
  onClose: () => void; initialRoot: string | null; defaultSnapshot: string; scope?: string | null; schematic?: import("./Schematic").DossierSchematic | null; focus?: number;
}) {
  // ---------------------------------------------------------------- shared
  const [snaps, setSnaps] = useState<Snap[]>([]);
  const [source, setSource] = useState(defaultSnapshot);
  const [roots, setRoots] = useState<string[]>(initialRoot ? [initialRoot] : []);
  const [adding, setAdding] = useState("");
  const [pickRoot, setPickRoot] = useState<string | null>(null);
  const [paths, setPaths] = useState<string[]>([]);
  const [sets, setSets] = useState<{ name: string; entries: string[] }[]>([]);
  const [viewer, setViewer] = useState<Viewer>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    api.snapshots().then(setSnaps).catch(() => setSnaps([]));
    api.hierarchy(undefined, 6).then((r) => setPaths(r.map((x) => x.path))).catch(() => setPaths([]));
    api.selectionSets().then(setSets).catch(() => setSets([]));
  }, []);

  const baselineDefault = useMemo(() => {
    const ids = snaps.map((s) => s.snapshot_id);
    const i = ids.indexOf(source);
    return i > 0 ? ids[i - 1] : ids.find((x) => x !== source) ?? "";
  }, [snaps, source]);

  // ---------------------------------------------------------------- panel 1: export modified RTL
  const [mode1, setMode1] = useState<"CHANGED" | "SELECTION" | "STANDALONE" | "FULL">("CHANGED");
  const [baseline, setBaseline] = useState("");
  const [baselineDir, setBaselineDir] = useState("");
  const [out1, setOut1] = useState("./out/change_0001");
  const [patch, setPatch] = useState(true);
  const [prov, setProv] = useState(true);
  const [r1, setR1] = useState<ExportOut | null>(null);
  const [e1, setE1] = useState<string | null>(null);
  useEffect(() => { if (!baseline) setBaseline(baselineDefault); }, [baselineDefault, baseline]);

  // ---------------------------------------------------------------- panel 2: filelist
  const [fmt, setFmt] = useState("F_FILELIST");
  const [closure, setClosure] = useState("COMPILATION");
  const [fl, setFl] = useState<FilelistOut | null>(null);
  const [e2, setE2] = useState<string | null>(null);
  const [selRow, setSelRow] = useState<number | null>(null);
  const [flPending, setFlPending] = useState(false);

  // ---------------------------------------------------------------- panel 3: standalone subsystem
  const [strategy, setStrategy] = useState("GENERATED_WRAPPER");
  const [topName, setTopName] = useState("");
  const [acts, setActs] = useState<Record<string, Act>>({});
  const [reviewed, setReviewed] = useState(false);
  const [out3, setOut3] = useState("./out/subsystem_0001");
  const [r3, setR3] = useState<ExportOut | null>(null);
  const [e3, setE3] = useState<string | null>(null);
  const [validatedKey, setValidatedKey] = useState<string | null>(null);

  // ---------------------------------------------------------------- panel 4: full candidate
  const [mat4, setMat4] = useState<"COPY" | "HYBRID">("COPY");
  const [out4, setOut4] = useState("./out/candidate_0001");
  const [r4, setR4] = useState<ExportOut | null>(null);
  const [e4, setE4] = useState<string | null>(null);

  const common = { snapshot: source || undefined };
  const netActions = useCallback((plan: Plan | null) => {
    const out: Record<string, Record<string, string>> = {};
    for (const b of plan?.boundary ?? []) {
      const a = acts[b.kind ?? "signal"];
      if (a && a.action !== "EXPOSE_AS_PORT") out[b.net] = a.action === "EXPLICIT_TIE" ? { action: a.action, tie: a.tie || "0" } : { action: a.action };
    }
    return out;
  }, [acts]);

  const body1 = (): Record<string, unknown> => ({
    ...common, mode: mode1, selection: mode1 === "FULL" || mode1 === "CHANGED" ? [] : roots, output_directory: out1,
    baseline_snapshot_id: mode1 === "CHANGED" ? baseline : undefined, baseline_directory: baselineDir || undefined,
    include_patch: patch, include_provenance: prov, wrapper_name: topName || undefined, top_strategy: strategy,
    boundary_reviewed: reviewed, boundary_actions: netActions(r3?.plan ?? null),
  });
  const body3 = (): Record<string, unknown> => ({
    ...common, mode: "STANDALONE", selection: roots, output_directory: out3, wrapper_name: topName || undefined,
    top_strategy: strategy, boundary_reviewed: reviewed, boundary_actions: netActions(r3?.plan ?? null),
  });
  const body4 = (): Record<string, unknown> => ({ ...common, mode: "FULL", selection: [], output_directory: out4, materialization: mat4 });
  const key3 = () => JSON.stringify(body3());

  const run = async <T,>(tag: string, fn: () => Promise<T>, ok: (x: T) => void, bad: (m: string | null) => void) => {
    setBusy(tag); bad(null);
    try { ok(await fn()); } catch (e) { bad(errText(e)); } finally { setBusy(null); }
  };

  // panel 2 refreshes on every change of its inputs
  const flKey = JSON.stringify([source, roots, fmt, closure]);
  const flSeq = useRef(0);
  useEffect(() => {
    if (!roots.length) { setFl(null); setFlPending(false); return; }
    const n = ++flSeq.current;
    setFlPending(true);
    const t = setTimeout(() => {
      api.filelist({ ...common, selection: roots, output_format: fmt, closure_mode: closure, top_strategy: roots.length > 1 ? "NO_TOP" : undefined,
                     boundary_reviewed: true })
        .then((r) => { if (n === flSeq.current) { setFl(r); setE2(null); setSelRow(null); setFlPending(false); } })
        .catch((e) => { if (n === flSeq.current) { setFl(null); setE2(errText(e)); setFlPending(false); } });
    }, 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flKey]);

  // panel 3 plan refreshes when its inputs change (so the boundary table is always current)
  const p3Key = JSON.stringify([source, roots, strategy, topName, acts, reviewed]);
  const p3Seq = useRef(0);
  useEffect(() => {
    if (!roots.length) { setR3(null); return; }
    const n = ++p3Seq.current;
    const t = setTimeout(() => {
      api.exportPlan({ ...body3(), output_directory: out3 || "./out" })
        .then((r) => { if (n === p3Seq.current) { setR3(r); setE3(null); } })
        .catch((e) => { if (n === p3Seq.current) { setR3(null); setE3(errText(e)); } });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p3Key]);

  const addRoot = () => {
    const v = adding.trim();
    if (!v) return;
    if (!roots.includes(v)) setRoots([...roots, v]);
    setAdding(""); setReviewed(false);
  };
  const removeRoot = () => { if (pickRoot) { setRoots(roots.filter((r) => r !== pickRoot)); setPickRoot(null); setReviewed(false); } };

  const groups = useMemo(() => {
    const g: Record<string, { items: any[]; ports: number }> = {};
    for (const b of (r3?.plan?.boundary ?? []).filter((x: any) => x.direction !== "INTERNAL")) {
      const k = b.kind ?? "signal";
      (g[k] ??= { items: [], ports: 0 }).items.push(b);
      g[k].ports += 1;
    }
    return g;
  }, [r3]);

  const statusLine3 = (() => {
    if (e3) return { cls: "bad", text: e3 };
    if (!r3) return { cls: "idle", text: "Pick the blocks (in 2.)" };
    const p = r3.plan;
    if (p.blockers?.length) return { cls: "warn", text: `Draft • ${p.blockers[0]}` };
    if (validatedKey === key3() && r3.validation) return r3.validation.passed ? { cls: "ok", text: "Checked: it builds • ready to export" } : { cls: "bad", text: "Check FAILED: it does not build" };
    return { cls: "warn", text: "Draft • not checked yet" };
  })();

  const validated3 = validatedKey === key3() && !!r3?.validation?.passed;

  const steps = (v: Val | null) => {
    const st = (ok: boolean | null | undefined, status?: string) => status === "OK" || ok === true ? "Passed" : ok === false || status === "FAILED" ? "Failed" : "Not run";
    // [test id, what it means, result]
    return [
      ["files-hashes", "All files copied, unchanged", v ? st(v.all_files_present && v.hashes_match) : "Not run"],
      ["compile", "It compiles", v ? st(null, v.compile_status) : "Not run"],
      ["elaborate", "The top builds (elaborates)", v ? st(null, v.elaborate_status) : "Not run"],
      ["hierarchy-preserved", "Same hierarchy as the design", v ? (v.selected_hierarchy_preserved === null ? "Not run" : st(v.selected_hierarchy_preserved)) : "Not run"],
      ["unresolved-dependencies", "No missing files or modules", v ? (v.unresolved_dependencies === 0 ? "Passed" : "Failed") : "Not run"],
      ["functional-equivalence", "Same behaviour (needs simulation: not checked)", "Not run"],
    ];
  };

  const explain = () => {
    const row = selRow === null ? null : fl?.rows[selRow];
    if (!row) { setViewer({ title: "Why is this file needed?", text: "Click a file in the table first." }); return; }
    setViewer({ title: `Why is ${row.path} needed?`, text: row.chain.map((c, i) => `${"  ".repeat(i)}${i ? "└ " : ""}${c}`).join("\n") });
  };

  const saveSet = () => {
    const name = window.prompt("Save these blocks as a selection named:", "");
    if (!name) return;
    api.saveSet(name, roots).then(() => api.selectionSets().then(setSets)).catch((e) => setE2(errText(e)));
  };

  const copy = (t: string) => { navigator.clipboard?.writeText(t).catch(() => undefined); };
  const filelistExcerpt = (r: ExportOut | null) => (r?.files?.["filelists/export.f"] ?? "").split("\n").filter((l) => l && !l.startsWith("//")).slice(0, 8);

  const planWarn = (p: Plan | null) => (p?.warnings ?? []) as string[];

  return (
    <div className="xw" data-testid="export-workspace" role="dialog" aria-label="Export and filelists">
      <div className="xw-title">
        <b>Export &amp; filelists</b>
        <span className="muted" title="Which build of the design to export (Build & Check makes one)">Design version</span>
        <select data-testid="xw-source" value={source} onChange={(e) => setSource(e.target.value)}>
          {snaps.length === 0 && <option value={source}>{source}</option>}
          {snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id} title={s.snapshot_id}>{when(s.created_at)}{s.snapshot_id === defaultSnapshot ? " (current)" : ""}</option>)}
        </select>
        <button className="right" data-testid="xw-close" onClick={onClose}>Close ✕</button>
      </div>

      <div className="xw-grid">
        {/* ============================================================ 1 */}
        <section className="xp" data-testid="xp-1">
          <h3><span>1.</span> Export files <small>Copy design files into a folder: only what changed, the selected blocks, or everything.</small></h3>
          <div className="xrow"><label>What to export:</label>
            <span className="radios" data-testid="x1-mode">
              {([["CHANGED", "Only changed files"], ["SELECTION", "Selected blocks"], ["STANDALONE", "Selected blocks + new top"], ["FULL", "Whole design"]] as const).map(([v, t]) => (
                <label key={v} className="radio"><input type="radio" name="x1mode" checked={mode1 === v} onChange={() => setMode1(v)} data-testid={`x1-mode-${v}`} /> {t}</label>))}
            </span></div>
          <div className="xrow"><label>Version:</label><select value={source} onChange={(e) => setSource(e.target.value)}>
            {snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id} title={s.snapshot_id}>{when(s.created_at)}</option>)}</select></div>
          {mode1 === "CHANGED" && <>
            <div className="xrow"><label>Changed since:</label>
              <select data-testid="x1-baseline" value={baseline} onChange={(e) => setBaseline(e.target.value)}>
                {snaps.filter((s) => s.snapshot_id !== source).length === 0 && <option value="">(no earlier version)</option>}
                {snaps.filter((s) => s.snapshot_id !== source).map((s) => <option key={s.snapshot_id} value={s.snapshot_id} title={s.snapshot_id}>{when(s.created_at)}</option>)}
              </select></div>
            <div className="xrow"><label>Original files:</label>
              <input data-testid="x1-basedir" value={baselineDir} placeholder="optional: folder with the original RTL (to also write a .patch)"
                     onChange={(e) => setBaselineDir(e.target.value)} /></div>
          </>}
          <div className="xrow"><label>Save to folder:</label><input data-testid="x1-out" value={out1} onChange={(e) => setOut1(e.target.value)} /></div>
          <label className="chk"><input type="checkbox" checked={patch} onChange={(e) => setPatch(e.target.checked)} /> Add a patch file (the diff of the changes)</label>
          <label className="chk"><input type="checkbox" checked={prov} onChange={(e) => setProv(e.target.checked)} /> Add a record of how it was made (version, tool, commands)</label>
          {mode1 === "CHANGED" && <div className="xnote warn" data-testid="x1-banner"><b>Only the changed files: they need the original design ({baseline ? when(snaps.find((s) => s.snapshot_id === baseline)?.created_at ?? baseline) : "…"}) to build. Not standalone.</b><br />
            For a folder that builds on its own, choose <i>Selected blocks + new top</i> or <i>Whole design</i>.</div>}
          {(mode1 === "SELECTION" || mode1 === "STANDALONE") && !roots.length && <div className="xnote warn">Pick the blocks first (in 2. Filelist).</div>}
          {e1 && <div className="err" data-testid="x1-error">{e1}</div>}
          {r1 && planWarn(r1.plan).filter((w) => mode1 !== "CHANGED" || !w.includes("NOT standalone")).map((w, i) => <div key={i} className="xnote warn" data-testid={`x1-warning-${i}`}>{w}</div>)}
          {r1?.plan?.blockers?.map((b: string, i: number) => <div key={i} className="err" data-testid={`x1-blocker-${i}`}>BLOCKED: {b}</div>)}
          <div className="xtable-title">Files that will be written (preview){r1 && <span className="muted"> — {r1.plan.items.length} files, {r1.plan.status.toLowerCase()}</span>}</div>
          <div className="xtable" data-testid="x1-files">
            <table className="grid"><thead><tr><th style={{ width: 54 }}>Status</th><th>File</th><th>Path</th></tr></thead>
              <tbody>{(r1?.plan?.items ?? []).map((i: any, k: number) => (
                <tr key={k} data-testid={`x1-item-${k}`}>
                  <td><span className={`st ${STATUS_CLASS[i.status ?? ""] ?? "st-c"}`}>{i.status ?? (i.action === "GENERATE" ? "G" : "C")}</span></td>
                  <td>{i.output_path.split("/").pop()}</td><td><code>{i.output_path}</code></td></tr>))}
                {!r1 && <tr><td colSpan={3} className="muted">Click Preview to see the files.</td></tr>}</tbody></table>
          </div>
          <div className="xfoot">
            <span className="muted">ⓘ Your project is not changed: everything goes into the folder above. Export checks that the copy builds.</span>
            <button data-testid="x1-preview" disabled={!!busy} onClick={() => run("p1", () => api.exportPlan(body1()), (r) => { setR1(r); }, setE1)}>Preview</button>
            <button className="primary" data-testid="x1-export" disabled={!!busy || !r1 || r1.plan.status === "BLOCKED" || !out1}
                    onClick={() => run("e1", () => api.exportRun(body1()), (r) => { setR1(r); }, setE1)}>Export…</button>
          </div>
          {r1?.validation && <div className={`xnote ${r1.validation.passed ? "ok" : "bad"}`} data-testid="x1-result">
            Export {r1.plan.status.toLowerCase()}: {r1.validation.passed ? "validated (it builds)" : "validation FAILED (it does not build)"} → <code>{r1.plan.request.output_directory}</code></div>}
        </section>

        {/* ============================================================ 2 */}
        <section className="xp" data-testid="xp-2">
          <h3><span>2.</span> Filelist for selected blocks <small>A .f file (VCS / Xcelium) with only what the chosen blocks need.</small></h3>
          <div className="xsplit">
            <div>
              <div className="xlabel">Blocks (instance paths):</div>
              <div className="xlist" data-testid="x2-roots">
                {roots.map((r) => <div key={r} data-testid={`x2-root-${r}`} className={`xli ${pickRoot === r ? "sel" : ""}`} onClick={() => setPickRoot(r)}>{r}</div>)}
                {!roots.length && <div className="muted xli">No blocks yet: type an instance below and click Add.</div>}
              </div>
              <div className="xrow">
                <input data-testid="x2-add-input" list="xw-paths" value={adding} placeholder="soc_top.u_gpu" onChange={(e) => setAdding(e.target.value)}
                       onKeyDown={(e) => { if (e.key === "Enter") addRoot(); }} />
                <datalist id="xw-paths">{paths.map((p) => <option key={p} value={p} />)}</datalist>
                <button data-testid="x2-add" onClick={addRoot}>Add</button>
                <button data-testid="x2-remove" disabled={!pickRoot} onClick={removeRoot}>Remove</button>
              </div>
              <div className="xrow"><label>Saved selection:</label>
                <select data-testid="x2-sets" value="" onChange={(e) => { const s = sets.find((x) => x.name === e.target.value); if (s) { setRoots(s.entries); setReviewed(false); } }}>
                  <option value="">load…</option>{sets.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}</select>
                <button data-testid="x2-saveset" disabled={!roots.length} onClick={saveSet}>Save…</button></div>
            </div>
            <div>
              <div className="xnote info" data-testid="x2-hint">ⓘ {roots.length > 1 ? "Several blocks: there is no single top (3. can generate one)." : roots.length ? "One block: it is the top of the filelist." : "Add one or more blocks."}</div>
              <div className="xrow"><label>Format:</label>
                <select data-testid="x2-format" value={fmt} onChange={(e) => setFmt(e.target.value)}>
                  <option value="F_FILELIST">.f for VCS / Xcelium / Slang</option><option value="YAML">SoC Builder project.yaml</option></select></div>
              <div className="xrow"><label>Include:</label>
                <select data-testid="x2-closure" value={closure} onChange={(e) => setClosure(e.target.value)}
                        title="How far to follow what the blocks use">
                  <option value="DEFINITION">Only the blocks' own files</option><option value="ELABORATED">Their files + everything instantiated below</option>
                  <option value="COMPILATION">Everything needed to compile them (recommended)</option><option value="STANDALONE">Everything, strictly self-contained</option></select></div>
            </div>
          </div>
          {e2 && <div className="err" data-testid="x2-error">{e2}</div>}
          <div className="xtable-title">Files in the filelist</div>
          <div className="xtable" data-testid="x2-table">
            <table className="grid"><thead><tr><th>File</th><th>Needed by</th></tr></thead>
              <tbody>{(fl?.rows ?? []).map((r, k) => (
                <tr key={k} data-testid={`x2-row-${k}`} className={selRow === k ? "sel" : ""} onClick={() => setSelRow(k)}>
                  <td>{r.path.split("/").pop()}{r.kind === "header" && <span className="muted"> (header)</span>}</td><td>{r.chain[r.chain.length - 2] ?? r.reason}</td></tr>))}
                {!fl && !e2 && <tr><td colSpan={2} className="muted">Add a block.</td></tr>}</tbody></table>
          </div>
          <div className="xsum" data-testid="x2-summary"><b>Summary:</b> {fl ? `${fl.plan.compilation_units.length} source files, ${fl.plan.effective_top ? `top ${fl.plan.effective_top}` : "no single top (several blocks)"}, ${fl.rows.filter((r) => r.kind === "header").length} include file(s) (found through +incdir, not compiled on their own).` : "—"}
            {fl && fl.unresolved.length > 0 && <span className="err" data-testid="x2-unresolved"> {fl.unresolved.length} missing file(s) / module(s)</span>}
            {fl?.plan.blockers?.length ? <span className="err"> {fl.plan.blockers[0]}</span> : null}</div>
          <div className="xfoot"><span className="muted">ⓘ Defines, include folders and compile order are kept as in the project.</span>
            <button data-testid="x2-explain" disabled={flPending} onClick={explain} title="Click a file in the table, then this">Why is this file needed?…</button>
                    <button data-testid="x2-dossier" title="One self-contained HTML with the structure (schematic), hierarchy, parameters, interfaces, errors/findings, filelist and the change record" onClick={() => { setBusy("dossier"); api.dossier({ snapshot: common.snapshot, scope: (roots[0] ?? scope ?? undefined), scope_kind: "real", schematic: (schematic && (!scope || schematic.scope === (roots[0] ?? scope)) ? schematic : undefined), include_filelist: true, include_changes: true }).then((r) => { const blob = new Blob([r.html], { type: "text/html" }); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "design-dossier.html"; document.body.appendChild(a); a.click(); a.remove(); setBusy(null); }).catch((e) => { setE2(errText(e)); setBusy(null); }); }}>Design dossier (HTML)…</button>
        <button className="primary" data-testid="x2-preview" disabled={!fl?.text || flPending} onClick={() => setViewer({ title: "Filelist", text: fl?.text ?? "" })}>Show filelist…</button></div>
        </section>

        {/* ============================================================ 3 */}
        <section className="xp" data-testid="xp-3">
          <h3><span>3.</span> Take blocks out as a separate design <small>e.g. give one subsystem to another team, or simulate it alone</small></h3>
          <div className="muted small" data-testid="x3-help" style={{ margin: "0 0 6px" }}>
            Copies the blocks you picked in 2. (with every file they need) into a new folder and writes a <b>new top module</b> that
            instantiates them, so that folder compiles <b>without the rest of the SoC</b>. Inside the SoC these blocks get some inputs
            from outside (clocks, resets, buses, interrupts); the table below lists them and you decide each one:
            <i> Make it a port</i> of the new top (usual for clocks / resets / buses), <i>Tie to a constant</i> (e.g. a test-mode input
            tied to 0), or <i>Leave out</i>. Then <b>Review signals…</b> → <b>Check it builds</b> → <b>Export…</b>.
            Your design is not changed.</div>
          <div className="xsplit">
            <div>
              <div className="xrow"><label>Blocks:</label><input readOnly data-testid="x3-target" value={roots.map((r) => r.split(".").pop()).join(" + ")} placeholder="(choose them in 2.)" /></div>
              <div className="xrow"><label>Top module:</label>
                <select data-testid="x3-strategy" value={strategy} onChange={(e) => { setStrategy(e.target.value); setReviewed(false); }}>
                  <option value="GENERATED_WRAPPER">Generate a new top</option><option value="EXISTING_COMMON_PARENT">Use their existing parent</option></select></div>
              <div className="xrow"><label>New top name:</label>
                <input data-testid="x3-top" value={topName} placeholder={r3?.plan?.effective_top ?? "auto"} onChange={(e) => { setTopName(e.target.value); setReviewed(false); }} /></div>
              <div className="xrow"><label>Save to folder:</label><input data-testid="x3-out" value={out3} onChange={(e) => setOut3(e.target.value)} /></div>
              <div className="xtable-title">Signals at the edge (they become ports of the new top)</div>
              <div className="xtable small" data-testid="x3-boundary">
                <table className="grid"><thead><tr><th>Kind</th><th>Count</th><th>What to do</th></tr></thead>
                  <tbody>{Object.entries(groups).map(([k, g]) => {
                    const a = acts[k] ?? { action: "EXPOSE_AS_PORT", tie: "0" };
                    const tieable = g.items.every((x: any) => x.direction === "INBOUND");
                    return (<tr key={k} data-testid={`x3-group-${k}`}>
                      <td>{KIND_LABEL[k] ?? k}</td><td>{g.ports} port{g.ports > 1 ? "s" : ""}</td>
                      <td><select data-testid={`x3-action-${k}`} value={a.action} onChange={(e) => { setActs({ ...acts, [k]: { ...a, action: e.target.value } }); setReviewed(false); }}>
                        {ACTIONS.filter(([v]) => v !== "EXPLICIT_TIE" || tieable).map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
                        {a.action === "EXPLICIT_TIE" && <input className="tie" data-testid={`x3-tie-${k}`} value={a.tie} onChange={(e) => setActs({ ...acts, [k]: { ...a, tie: e.target.value } })} />}
                        {k === "interface" && !reviewed && <span className="warnicon" title="Check the bus signals in Review signals"> ⚠ Review</span>}</td></tr>);
                  })}
                    {!Object.keys(groups).length && <tr><td colSpan={3} className="muted">{r3 ? "Nothing crosses the edge (one block needs no new top)." : "Choose the blocks in 2."}</td></tr>}
                  </tbody></table>
              </div>
              <div className="xnote info small">ⓘ Nothing is tied or connected for you: choose what to do for each kind, then <b>Review signals</b>.</div>
            </div>
            <div>
              <div className="xtable-title">Folder contents (preview)</div>
              <Tree paths={(r3?.plan?.items ?? []).map((i: any) => i.output_path)} />
            </div>
          </div>
          {r3?.plan?.warnings?.length ? <div className="xnote warn small">{r3.plan.warnings[0]}</div> : null}
          <div className="xfoot">
            <span className="xstatus" data-testid="x3-status"><i className={`dot ${statusLine3.cls}`} /> Status: {statusLine3.text}</span>
            <button data-testid="x3-review" disabled={!r3?.plan?.boundary?.length} onClick={() => setViewer({ title: REVIEW, text: "" })}>Review signals…</button>
            <button data-testid="x3-validate" disabled={!!busy || !r3 || !!r3.plan.blockers?.length}
                    title="Builds the result in a temporary folder; nothing is written to the output yet"
                    onClick={() => { const k = key3(); run("v3", () => api.exportValidate(body3()), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setValidatedKey(k); }, setE3); }}>Check it builds</button>
            <button className="primary" data-testid="x3-export" disabled={!!busy || !validated3 || !out3}
                    onClick={() => run("e3", () => api.exportRun(body3()), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setE3(null); setViewer({ title: "Export done", text: `${r.plan.status}\n${r.plan.request.output_directory}\nstandalone: ${r.plan.standalone ? "yes (it builds on its own)" : "no"}` }); }, setE3)}>Export…</button>
          </div>
        </section>

        {/* ============================================================ 4 */}
        <section className="xp" data-testid="xp-4">
          <h3><span>4.</span> Whole design <small>Copy the complete design into a folder and check that the copy builds.</small></h3>
          <div className="xsplit">
            <div>
              <div className="xrow"><label>How:</label></div>
              <div className="radios col" data-testid="x4-mode">
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "COPY"} onChange={() => setMat4("COPY")} data-testid="x4-copy" /> Copy every file</label>
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "HYBRID"} onChange={() => setMat4("HYBRID")} data-testid="x4-hybrid" /> Copy some, point to the rest (smaller)</label>
              </div>
              {mat4 === "HYBRID" && <div className="xnote warn" data-testid="x4-hybrid-warning">⚠ Points to files outside the folder: not portable to another machine.</div>}
              <div className="xrow"><label>Save to folder:</label><input data-testid="x4-out" value={out4} onChange={(e) => setOut4(e.target.value)} /></div>
              <div className="xtable-title">Filelist (first lines)</div>
              <pre className="xcode" data-testid="x4-filelist">{filelistExcerpt(r4).map((l, i) => `${String(i + 1).padStart(2)}  ${l}`).join("\n") || "Click Preview."}</pre>
              <div className="muted small">Paths in the filelist are relative to the filelist itself.</div>
            </div>
            <div>
              <div className="xtable-title">Build check {r4?.validation ? "" : "(runs on Export)"}</div>
              <div className="xtable small" data-testid="x4-validation">
                <table className="grid"><thead><tr><th>Check</th><th>Result</th></tr></thead>
                  <tbody>{steps(r4?.validation ?? null).map(([id, s, st]) => (
                    <tr key={id}><td>{s}</td><td data-testid={`x4-step-${id}`}><span className={`vs ${st === "Passed" ? "ok" : st === "Failed" ? "bad" : "idle"}`}>{st === "Passed" ? "✔" : st === "Failed" ? "✖" : "○"} {st}</span></td></tr>))}</tbody></table>
              </div>
              {r4?.validation?.diagnostics?.map((d: string, i: number) => <div key={i} className="err small">{d}</div>)}
              {e4 && <div className="err" data-testid="x4-error">{e4}</div>}
              {r4?.plan?.blockers?.map((b: string, i: number) => <div key={i} className="err small">BLOCKED: {b}</div>)}
              <div className="xnote info small" data-testid="x4-result">ⓘ {r4?.validation ? `Export ${r4.plan.status.toLowerCase()}${r4.plan.standalone ? " • builds on its own" : ""}` : r4 ? `${r4.plan.items.length} files to copy (${r4.plan.status.toLowerCase()})` : "Click Preview, then Export."}</div>
            </div>
          </div>
          <div className="xfoot">
            <button data-testid="x4-preview" disabled={!!busy} onClick={() => run("p4", () => api.exportPlan(body4()), setR4, setE4)}>Preview</button>
            <button className="primary" data-testid="x4-export" disabled={!!busy || !r4 || r4.plan.status === "BLOCKED" || !out4}
                    onClick={() => run("e4", () => api.exportRun(body4()), setR4, setE4)}>Export…</button>
            <button data-testid="x4-manifest" disabled={!r4?.files?.["export.yaml"]} title="export.yaml: how to build the exported folder" onClick={() => setViewer({ title: "Build settings (export.yaml)", text: r4?.files?.["export.yaml"] ?? "" })}>Build settings…</button>
            <button data-testid="x4-provenance" disabled={!r4?.files?.["export.lock.json"]} title="export.lock.json: design version, tool version, file checksums" onClick={() => setViewer({ title: "How it was made (export.lock.json)", text: r4?.files?.["export.lock.json"] ?? "" })}>How it was made…</button>
            <button className="primary" data-testid="x4-open" disabled={!r4?.validation?.passed} onClick={() => { copy(r4!.plan.request.output_directory); setViewer({ title: "Output folder", text: `${r4!.plan.request.output_directory}\n\n(path copied to the clipboard; a browser cannot open a folder on the server)` }); }}>Copy folder path</button>
          </div>
        </section>
      </div>

      <div className="xw-status"><span title={source}>Version: {when(snaps.find((s) => s.snapshot_id === source)?.created_at ?? source)}</span><span className="muted">Export &amp; filelists</span>
        <span className="right muted">Designs with VHDL: the export lists the build steps per tool (one .f cannot hold VHDL libraries)</span></div>

      {viewer && (
        <div className="xmodal-bg" onClick={() => setViewer(null)}>
          <div className="xmodal" data-testid="xw-modal" onClick={(e) => e.stopPropagation()}>
            <h4>{viewer.title}</h4>
            {viewer.title === REVIEW ? (
              <>
                <div className="xtable" style={{ maxHeight: 320 }}><table className="grid" data-testid="xw-boundary-review"><thead><tr><th>Signal</th><th>Direction</th><th>Width</th><th>Kind</th><th>Pins</th><th>What happens</th></tr></thead>
                  <tbody>{(r3?.plan?.boundary ?? []).map((b: any, i: number) => (
                    <tr key={i}><td><code>{b.net}</code></td><td title={b.direction}>{DIRECTION[b.direction] ?? b.direction}</td><td>{b.width}</td><td>{KIND_LABEL[b.kind] ?? b.kind}</td><td>{(b.pins ?? []).join(", ")}</td>
                      <td>{(ACTIONS.find(([v]) => v === b.action)?.[1] ?? b.action)}{b.tie_value ? ` ${b.tie_value}` : ""}</td></tr>))}</tbody></table></div>
                <label className="chk"><input type="checkbox" data-testid="xw-confirm-reviewed" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} /> I checked the list: every signal is made a port, tied or left out on purpose.</label>
                <div className="xmodal-btns"><button className="primary" onClick={() => setViewer(null)}>Done</button></div>
              </>
            ) : (
              <>
                <pre className="xcode big" data-testid="xw-modal-text">{viewer.text}</pre>
                <div className="xmodal-btns"><button onClick={() => copy(viewer.text)}>Copy</button><button className="primary" onClick={() => setViewer(null)}>Close</button></div>
              </>
            )}
          </div>
        </div>
      )}
      {busy && <div className="xbusy" data-testid="xw-busy">working…</div>}
      {focus ? <span hidden data-focus={focus} /> : null}
    </div>
  );
}
