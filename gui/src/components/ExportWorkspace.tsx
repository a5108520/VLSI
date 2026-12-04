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

const ACTIONS: [string, string][] = [["EXPOSE_AS_PORT", "Expose"], ["EXPLICIT_TIE", "Tie"], ["EXCLUDE", "Exclude"]];
const KIND_LABEL: Record<string, string> = { clock: "Clock", reset: "Reset", interrupt: "IRQ", dft: "DFT", interface: "Bus (interface)", signal: "Signal" };
const STATUS_CLASS: Record<string, string> = { M: "st-m", A: "st-a", D: "st-d" };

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

export function ExportWorkspace({ onClose, initialRoot, defaultSnapshot, focus }: {
  onClose: () => void; initialRoot: string | null; defaultSnapshot: string; focus?: number;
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
    if (!r3) return { cls: "idle", text: "Select roots" };
    const p = r3.plan;
    if (p.blockers?.length) return { cls: "warn", text: `Wrapper draft • ${p.blockers[0]}` };
    if (validatedKey === key3() && r3.validation) return r3.validation.passed ? { cls: "ok", text: "Validated • ready to export" } : { cls: "bad", text: "Validation FAILED" };
    return { cls: "warn", text: "Wrapper draft • validation pending" };
  })();

  const validated3 = validatedKey === key3() && !!r3?.validation?.passed;

  const steps = (v: Val | null) => {
    const st = (ok: boolean | null | undefined, status?: string) => status === "OK" || ok === true ? "Passed" : ok === false || status === "FAILED" ? "Failed" : "Not run";
    return [
      ["Files & hashes", v ? st(v.all_files_present && v.hashes_match) : "Not run"],
      ["Compile", v ? st(null, v.compile_status) : "Not run"],
      ["Elaborate", v ? st(null, v.elaborate_status) : "Not run"],
      ["Hierarchy preserved", v ? (v.selected_hierarchy_preserved === null ? "Not run" : st(v.selected_hierarchy_preserved)) : "Not run"],
      ["Unresolved dependencies", v ? (v.unresolved_dependencies === 0 ? "Passed" : "Failed") : "Not run"],
      ["Functional equivalence", "Not run"],
    ];
  };

  const explain = () => {
    const row = selRow === null ? null : fl?.rows[selRow];
    if (!row) { setViewer({ title: "Explain dependency", text: "Select a file in the table first." }); return; }
    setViewer({ title: `Why is ${row.path} included?`, text: row.chain.map((c, i) => `${"  ".repeat(i)}${i ? "└ " : ""}${c}`).join("\n") });
  };

  const saveSet = () => {
    const name = window.prompt("Save the selection roots as set:", "");
    if (!name) return;
    api.saveSet(name, roots).then(() => api.selectionSets().then(setSets)).catch((e) => setE2(errText(e)));
  };

  const copy = (t: string) => { navigator.clipboard?.writeText(t).catch(() => undefined); };
  const filelistExcerpt = (r: ExportOut | null) => (r?.files?.["filelists/export.f"] ?? "").split("\n").filter((l) => l && !l.startsWith("//")).slice(0, 8);

  const planWarn = (p: Plan | null) => (p?.warnings ?? []) as string[];

  return (
    <div className="xw" data-testid="export-workspace" role="dialog" aria-label="RTL Export and Filelist Generation">
      <div className="xw-title">
        <b>SoC Builder — RTL Export &amp; Filelist Generation</b>
        <span className="muted">Project snapshot</span>
        <select data-testid="xw-source" value={source} onChange={(e) => setSource(e.target.value)}>
          {snaps.length === 0 && <option value={source}>{source}</option>}
          {snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>{s.snapshot_id}{s.snapshot_id === defaultSnapshot ? " (current)" : ""}</option>)}
        </select>
        <button className="right" data-testid="xw-close" onClick={onClose}>Close ✕</button>
      </div>

      <div className="xw-grid">
        {/* ============================================================ 1 */}
        <section className="xp" data-testid="xp-1">
          <h3><span>1.</span> Export modified RTL <small>Create a package with changed files from this snapshot.</small></h3>
          <div className="xrow"><label>Source:</label><select value={source} onChange={(e) => setSource(e.target.value)}>
            {snaps.map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>Candidate {s.snapshot_id}</option>)}</select></div>
          <div className="xrow"><label>Compared with:</label>
            <select data-testid="x1-baseline" value={baseline} disabled={mode1 !== "CHANGED"} onChange={(e) => setBaseline(e.target.value)}>
              {snaps.filter((s) => s.snapshot_id !== source).length === 0 && <option value="">(no earlier snapshot)</option>}
              {snaps.filter((s) => s.snapshot_id !== source).map((s) => <option key={s.snapshot_id} value={s.snapshot_id}>Baseline {s.snapshot_id}</option>)}
            </select></div>
          <div className="xrow"><label>Baseline tree:</label>
            <input data-testid="x1-basedir" value={baselineDir} disabled={mode1 !== "CHANGED"} placeholder="optional: folder with the baseline RTL (needed for changes.patch)"
                   onChange={(e) => setBaselineDir(e.target.value)} /></div>
          <div className="xrow"><label>Output:</label><input data-testid="x1-out" value={out1} onChange={(e) => setOut1(e.target.value)} /></div>
          <div className="xrow"><label>Export mode:</label>
            <span className="radios" data-testid="x1-mode">
              {([["CHANGED", "Changed"], ["SELECTION", "Selected"], ["STANDALONE", "Standalone"], ["FULL", "Full"]] as const).map(([v, t]) => (
                <label key={v} className="radio"><input type="radio" name="x1mode" checked={mode1 === v} onChange={() => setMode1(v)} data-testid={`x1-mode-${v}`} /> {t}</label>))}
            </span></div>
          <label className="chk"><input type="checkbox" checked={patch} onChange={(e) => setPatch(e.target.checked)} /> Include patch (RTL diff and metadata)</label>
          <label className="chk"><input type="checkbox" checked={prov} onChange={(e) => setProv(e.target.checked)} /> Include provenance (snapshot info, tool version, command log)</label>
          {mode1 === "CHANGED" && <div className="xnote warn" data-testid="x1-banner"><b>Changed-only package requires baseline {baseline || "…"}. Not standalone.</b><br />
            Use standalone or full export to create a self-contained package.</div>}
          {(mode1 === "SELECTION" || mode1 === "STANDALONE") && !roots.length && <div className="xnote warn">Add selection roots in panel 2.</div>}
          {e1 && <div className="err" data-testid="x1-error">{e1}</div>}
          {r1 && planWarn(r1.plan).filter((w) => mode1 !== "CHANGED" || !w.includes("NOT standalone")).map((w, i) => <div key={i} className="xnote warn" data-testid={`x1-warning-${i}`}>{w}</div>)}
          {r1?.plan?.blockers?.map((b: string, i: number) => <div key={i} className="err" data-testid={`x1-blocker-${i}`}>BLOCKED: {b}</div>)}
          <div className="xtable-title">Files to be included (preview){r1 && <span className="muted"> — {r1.plan.items.length} items, status {r1.plan.status}</span>}</div>
          <div className="xtable" data-testid="x1-files">
            <table className="grid"><thead><tr><th style={{ width: 54 }}>Status</th><th>File</th><th>Path</th></tr></thead>
              <tbody>{(r1?.plan?.items ?? []).map((i: any, k: number) => (
                <tr key={k} data-testid={`x1-item-${k}`}>
                  <td><span className={`st ${STATUS_CLASS[i.status ?? ""] ?? "st-c"}`}>{i.status ?? (i.action === "GENERATE" ? "G" : "C")}</span></td>
                  <td>{i.output_path.split("/").pop()}</td><td><code>{i.output_path}</code></td></tr>))}
                {!r1 && <tr><td colSpan={3} className="muted">Press Preview.</td></tr>}</tbody></table>
          </div>
          <div className="xfoot">
            <span className="muted">ⓘ Original project unchanged. Files are exported to the specified output directory.</span>
            <button data-testid="x1-preview" disabled={!!busy} onClick={() => run("p1", () => api.exportPlan(body1()), (r) => { setR1(r); }, setE1)}>Preview</button>
            <button className="primary" data-testid="x1-export" disabled={!!busy || !r1 || r1.plan.status === "BLOCKED" || !out1}
                    onClick={() => run("e1", () => api.exportRun(body1()), (r) => { setR1(r); }, setE1)}>Export…</button>
          </div>
          {r1?.validation && <div className={`xnote ${r1.validation.passed ? "ok" : "bad"}`} data-testid="x1-result">
            Export {r1.plan.status}: {r1.validation.passed ? "validated" : "validation FAILED"} → <code>{r1.plan.request.output_directory}</code></div>}
        </section>

        {/* ============================================================ 2 */}
        <section className="xp" data-testid="xp-2">
          <h3><span>2.</span> Generate filelist from selection <small>Create a compilation filelist from selected hierarchy blocks.</small></h3>
          <div className="xsplit">
            <div>
              <div className="xlabel">Selection roots:</div>
              <div className="xlist" data-testid="x2-roots">
                {roots.map((r) => <div key={r} data-testid={`x2-root-${r}`} className={`xli ${pickRoot === r ? "sel" : ""}`} onClick={() => setPickRoot(r)}>{r}</div>)}
                {!roots.length && <div className="muted xli">No roots yet.</div>}
              </div>
              <div className="xrow">
                <input data-testid="x2-add-input" list="xw-paths" value={adding} placeholder="soc_top.u_gpu" onChange={(e) => setAdding(e.target.value)}
                       onKeyDown={(e) => { if (e.key === "Enter") addRoot(); }} />
                <datalist id="xw-paths">{paths.map((p) => <option key={p} value={p} />)}</datalist>
                <button data-testid="x2-add" onClick={addRoot}>Add…</button>
                <button data-testid="x2-remove" disabled={!pickRoot} onClick={removeRoot}>Remove</button>
              </div>
              <div className="xrow"><label>Saved set:</label>
                <select data-testid="x2-sets" value="" onChange={(e) => { const s = sets.find((x) => x.name === e.target.value); if (s) { setRoots(s.entries); setReviewed(false); } }}>
                  <option value="">load…</option>{sets.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}</select>
                <button data-testid="x2-saveset" disabled={!roots.length} onClick={saveSet}>Save…</button></div>
            </div>
            <div>
              <div className="xnote info" data-testid="x2-hint">ⓘ {roots.length > 1 ? "Several roots: a generated wrapper is needed for a standalone top." : "No standalone top selected"}</div>
              <div className="xrow"><label>Target build format:</label>
                <select data-testid="x2-format" value={fmt} onChange={(e) => setFmt(e.target.value)}>
                  <option value="F_FILELIST">VCS / xrun / Slang (.f)</option><option value="YAML">SoC Builder project.yaml</option></select></div>
              <div className="xrow"><label>Dependency closure:</label>
                <select data-testid="x2-closure" value={closure} onChange={(e) => setClosure(e.target.value)}>
                  <option value="DEFINITION">Definitions only</option><option value="ELABORATED">Elaborated hierarchy</option>
                  <option value="COMPILATION">Compilation dependencies</option><option value="STANDALONE">Standalone (strict)</option></select></div>
            </div>
          </div>
          {e2 && <div className="err" data-testid="x2-error">{e2}</div>}
          <div className="xtable-title">Resolved filelist (preview)</div>
          <div className="xtable" data-testid="x2-table">
            <table className="grid"><thead><tr><th>File</th><th>Why included</th></tr></thead>
              <tbody>{(fl?.rows ?? []).map((r, k) => (
                <tr key={k} data-testid={`x2-row-${k}`} className={selRow === k ? "sel" : ""} onClick={() => setSelRow(k)}>
                  <td>{r.path.split("/").pop()}{r.kind === "header" && <span className="muted"> (header)</span>}</td><td>{r.chain[r.chain.length - 2] ?? r.reason}</td></tr>))}
                {!fl && !e2 && <tr><td colSpan={2} className="muted">Add a selection root.</td></tr>}</tbody></table>
          </div>
          <div className="xsum" data-testid="x2-summary"><b>Summary:</b> {fl ? `${fl.plan.compilation_units.length} sources, ${fl.plan.effective_top ? `top ${fl.plan.effective_top}` : "no single top (a filelist of several roots)"}, ${fl.rows.filter((r) => r.kind === "header").length} header(s) copied, not compiled as source units.` : "—"}
            {fl && fl.unresolved.length > 0 && <span className="err" data-testid="x2-unresolved"> {fl.unresolved.length} unresolved dependenc(y/ies)</span>}
            {fl?.plan.blockers?.length ? <span className="err"> {fl.plan.blockers[0]}</span> : null}</div>
          <div className="xfoot"><span className="muted">ⓘ Preserve compilation-unit boundaries and configuration.</span>
            <button data-testid="x2-explain" disabled={flPending} onClick={explain}>Explain dependency…</button>
            <button className="primary" data-testid="x2-preview" disabled={!fl?.text || flPending} onClick={() => setViewer({ title: "Filelist preview", text: fl?.text ?? "" })}>Preview filelist…</button></div>
        </section>

        {/* ============================================================ 3 */}
        <section className="xp" data-testid="xp-3">
          <h3><span>3.</span> Standalone subsystem export <small>Create a self-contained export with generated top and explicit interfaces.</small></h3>
          <div className="xsplit">
            <div>
              <div className="xrow"><label>Export target:</label><input readOnly data-testid="x3-target" value={roots.map((r) => r.split(".").pop()).join(" + ")} /></div>
              <div className="xrow"><label>Top-level strategy:</label>
                <select data-testid="x3-strategy" value={strategy} onChange={(e) => { setStrategy(e.target.value); setReviewed(false); }}>
                  <option value="GENERATED_WRAPPER">Generated wrapper</option><option value="EXISTING_COMMON_PARENT">Existing common parent</option></select></div>
              <div className="xrow"><label>Top module name:</label>
                <input data-testid="x3-top" value={topName} placeholder={r3?.plan?.effective_top ?? "auto"} onChange={(e) => { setTopName(e.target.value); setReviewed(false); }} /></div>
              <div className="xrow"><label>Output:</label><input data-testid="x3-out" value={out3} onChange={(e) => setOut3(e.target.value)} /></div>
              <div className="xtable-title">External interface boundary (detected)</div>
              <div className="xtable small" data-testid="x3-boundary">
                <table className="grid"><thead><tr><th>Interface</th><th>Count</th><th>Action</th></tr></thead>
                  <tbody>{Object.entries(groups).map(([k, g]) => {
                    const a = acts[k] ?? { action: "EXPOSE_AS_PORT", tie: "0" };
                    const tieable = g.items.every((x: any) => x.direction === "INBOUND");
                    return (<tr key={k} data-testid={`x3-group-${k}`}>
                      <td>{KIND_LABEL[k] ?? k}</td><td>{g.ports} port{g.ports > 1 ? "s" : ""}</td>
                      <td><select data-testid={`x3-action-${k}`} value={a.action} onChange={(e) => { setActs({ ...acts, [k]: { ...a, action: e.target.value } }); setReviewed(false); }}>
                        {ACTIONS.filter(([v]) => v !== "EXPLICIT_TIE" || tieable).map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>
                        {a.action === "EXPLICIT_TIE" && <input className="tie" data-testid={`x3-tie-${k}`} value={a.tie} onChange={(e) => setActs({ ...acts, [k]: { ...a, tie: e.target.value } })} />}
                        {k === "interface" && !reviewed && <span className="warnicon" title="Review the interface nets"> ⚠ Review</span>}</td></tr>);
                  })}
                    {!Object.keys(groups).length && <tr><td colSpan={3} className="muted">{r3 ? "No external boundary (a single selected root needs no wrapper)." : "Select roots in panel 2."}</td></tr>}
                  </tbody></table>
              </div>
              <div className="xnote info small">ⓘ <a>No automatic ties or invented connections.</a> Review and define external interfaces explicitly.</div>
            </div>
            <div>
              <div className="xtable-title">Output structure (preview)</div>
              <Tree paths={(r3?.plan?.items ?? []).map((i: any) => i.output_path)} />
            </div>
          </div>
          {r3?.plan?.warnings?.length ? <div className="xnote warn small">{r3.plan.warnings[0]}</div> : null}
          <div className="xfoot">
            <span className="xstatus" data-testid="x3-status"><i className={`dot ${statusLine3.cls}`} /> Status: {statusLine3.text}</span>
            <button data-testid="x3-review" disabled={!r3?.plan?.boundary?.length} onClick={() => setViewer({ title: "Review boundary", text: "" })}>Review boundary…</button>
            <button data-testid="x3-validate" disabled={!!busy || !r3 || !!r3.plan.blockers?.length}
                    onClick={() => { const k = key3(); run("v3", () => api.exportValidate(body3()), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setValidatedKey(k); }, setE3); }}>Validate export</button>
            <button className="primary" data-testid="x3-export" disabled={!!busy || !validated3 || !out3}
                    onClick={() => run("e3", () => api.exportRun(body3()), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setE3(null); setViewer({ title: "Export complete", text: `${r.plan.status}\n${r.plan.request.output_directory}\nstandalone: ${r.plan.standalone ? "yes (validated)" : "no"}` }); }, setE3)}>Export…</button>
          </div>
        </section>

        {/* ============================================================ 4 */}
        <section className="xp" data-testid="xp-4">
          <h3><span>4.</span> Full candidate export <small>Export a complete candidate for build and validation.</small></h3>
          <div className="xsplit">
            <div>
              <div className="xrow"><label>Export mode:</label></div>
              <div className="radios col" data-testid="x4-mode">
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "COPY"} onChange={() => setMat4("COPY")} data-testid="x4-copy" /> Copy all sources from selection</label>
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "HYBRID"} onChange={() => setMat4("HYBRID")} data-testid="x4-hybrid" /> Hybrid (copy selected, link unselected)</label>
              </div>
              {mat4 === "HYBRID" && <div className="xnote warn" data-testid="x4-hybrid-warning">⚠ Hybrid references external files and is not portable.</div>}
              <div className="xrow"><label>Output directory:</label><input data-testid="x4-out" value={out4} onChange={(e) => setOut4(e.target.value)} /></div>
              <div className="xtable-title">Filelist preview (excerpt)</div>
              <pre className="xcode" data-testid="x4-filelist">{filelistExcerpt(r4).map((l, i) => `${String(i + 1).padStart(2)}  ${l}`).join("\n") || "Press Preview."}</pre>
              <div className="muted small">Paths interpreted relative to filelist by selected adapter.</div>
            </div>
            <div>
              <div className="xtable-title">Validation {r4?.validation ? "" : "(not run yet)"}</div>
              <div className="xtable small" data-testid="x4-validation">
                <table className="grid"><thead><tr><th>Step</th><th>Status</th></tr></thead>
                  <tbody>{steps(r4?.validation ?? null).map(([s, st]) => (
                    <tr key={s}><td>{s}</td><td data-testid={`x4-step-${s.replace(/\W+/g, "-").toLowerCase()}`}><span className={`vs ${st === "Passed" ? "ok" : st === "Failed" ? "bad" : "idle"}`}>{st === "Passed" ? "✔" : st === "Failed" ? "✖" : "○"} {st}</span></td></tr>))}</tbody></table>
              </div>
              {r4?.validation?.diagnostics?.map((d: string, i: number) => <div key={i} className="err small">{d}</div>)}
              {e4 && <div className="err" data-testid="x4-error">{e4}</div>}
              {r4?.plan?.blockers?.map((b: string, i: number) => <div key={i} className="err small">BLOCKED: {b}</div>)}
              <div className="xnote info small" data-testid="x4-result">ⓘ {r4?.validation ? `Export ${r4.plan.status}${r4.plan.standalone ? " • standalone (validated)" : ""}` : r4 ? `Plan ${r4.plan.status}: ${r4.plan.items.length} files` : "Press Preview, then Export."}</div>
            </div>
          </div>
          <div className="xfoot">
            <button data-testid="x4-preview" disabled={!!busy} onClick={() => run("p4", () => api.exportPlan(body4()), setR4, setE4)}>Preview</button>
            <button className="primary" data-testid="x4-export" disabled={!!busy || !r4 || r4.plan.status === "BLOCKED" || !out4}
                    onClick={() => run("e4", () => api.exportRun(body4()), setR4, setE4)}>Export…</button>
            <button data-testid="x4-manifest" disabled={!r4?.files?.["export.yaml"]} onClick={() => setViewer({ title: "Build manifest (export.yaml)", text: r4?.files?.["export.yaml"] ?? "" })}>View build manifest…</button>
            <button data-testid="x4-provenance" disabled={!r4?.files?.["export.lock.json"]} onClick={() => setViewer({ title: "Provenance (export.lock.json)", text: r4?.files?.["export.lock.json"] ?? "" })}>View provenance…</button>
            <button className="primary" data-testid="x4-open" disabled={!r4?.validation?.passed} onClick={() => { copy(r4!.plan.request.output_directory); setViewer({ title: "Output folder", text: `${r4!.plan.request.output_directory}\n\n(path copied to the clipboard; a browser cannot open a folder on the server)` }); }}>Open output folder</button>
          </div>
        </section>
      </div>

      <div className="xw-status"><span>Project: {source}</span><span className="muted">Export &amp; Filelist Generation</span>
        <span className="right muted">Mixed-language exports use tool-specific library build steps, not a universal .f</span></div>

      {viewer && (
        <div className="xmodal-bg" onClick={() => setViewer(null)}>
          <div className="xmodal" data-testid="xw-modal" onClick={(e) => e.stopPropagation()}>
            <h4>{viewer.title}</h4>
            {viewer.title === "Review boundary" ? (
              <>
                <div className="xtable" style={{ maxHeight: 320 }}><table className="grid" data-testid="xw-boundary-review"><thead><tr><th>Net</th><th>Direction</th><th>Width</th><th>Kind</th><th>Pins</th><th>Action</th></tr></thead>
                  <tbody>{(r3?.plan?.boundary ?? []).map((b: any, i: number) => (
                    <tr key={i}><td><code>{b.net}</code></td><td>{b.direction}</td><td>{b.width}</td><td>{b.kind}</td><td>{(b.pins ?? []).join(", ")}</td><td>{b.action}{b.tie_value ? ` ${b.tie_value}` : ""}</td></tr>))}</tbody></table></div>
                <label className="chk"><input type="checkbox" data-testid="xw-confirm-reviewed" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} /> I reviewed the boundary: every external input is exposed, tied or excluded on purpose.</label>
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
