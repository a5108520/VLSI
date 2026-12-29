import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, outputRun, type ExportOut, type FilelistOut } from "../api";
import { ExportMissing } from "./ExportMissing";

/* "Export & filelists" as a short wizard: the first choice decides which steps are shown below it.
   1 What to make:   files in a folder | a filelist | an HTML design dossier
   2 How much:       (files only) only changed | selected blocks | selected blocks + new top | whole design
   3 Which blocks:   only when the choice needs them (one shared list)
   4 Options:        preview / check / export for exactly that choice

   Every action is a plan first (nothing is written); Export writes atomically and validates by compiling the result. */

/* eslint-disable @typescript-eslint/no-explicit-any */
type Plan = any;
type Val = any;
type Snap = { snapshot_id: string; status: string; created_at: string };
type Act = { action: string; tie: string };
type Viewer = { title: string; text: string } | null;
type Target = "FILES" | "FILELIST" | "DOSSIER";
type Mode = "CHANGED" | "SELECTION" | "STANDALONE" | "FULL";

const TARGETS: [Target, string, string][] = [
  ["FILES", "Files in a folder", "Copy RTL into a new folder. The copy is checked to build."],
  ["FILELIST", "A filelist", ".f (VCS / Xcelium / Slang) or project.yaml for chosen blocks. Nothing is copied."],
  ["DOSSIER", "Design dossier (HTML)", "One self-contained page: schematic, hierarchy, parameters, findings, filelist, changes."],
];
const MODES: [Mode, string, string][] = [
  ["CHANGED", "Only changed files", "Since an earlier version. Needs the original design to build."],
  ["SELECTION", "Selected blocks", "The chosen blocks and every file they need."],
  ["STANDALONE", "Selected blocks + new top", "A separate design that builds without the rest of the SoC."],
  ["FULL", "Whole design", "Every file of the design."],
];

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

function Step({ n, id, title, hint, children }: { n: number; id: string; title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="xp xstep" data-testid={id}>
      <h3><span>{n}.</span> {title}{hint && <small>{hint}</small>}</h3>
      {children}
    </section>
  );
}

function Choices<T extends string>({ name, items, value, onPick, testid, idPrefix }: {
  name: string; items: [T, string, string][]; value: T; onPick: (v: T) => void; testid: string; idPrefix: string;
}) {
  return (
    <div className="xchoices" data-testid={testid}>
      {items.map(([v, t, h]) => (
        <label key={v} className={`xchoice${value === v ? " sel" : ""}`}>
          <input type="radio" name={name} checked={value === v} onChange={() => onPick(v)} data-testid={`${idPrefix}${v}`} />
          <span><b>{t}</b><small>{h}</small></span>
        </label>))}
    </div>
  );
}

export function ExportWorkspace({ onClose, initialRoot, defaultSnapshot, focus, scope, schematic, onIoStudio, onSpecStudio, refresh = 0 }: {
  onIoStudio: (instance: string) => void; onSpecStudio: (instance: string) => void; refresh?: number;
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
  const [eB, setEB] = useState<string | null>(null);
  const [projDir, setProjDir] = useState("");


  useEffect(() => {
    api.snapshots().then(setSnaps).catch(() => setSnaps([]));
    api.hierarchy(undefined, 6).then((r) => setPaths(r.map((x) => x.path))).catch(() => setPaths([]));
    api.selectionSets().then(setSets).catch(() => setSets([]));
    api.summary().then((s) => setProjDir((s as { project_dir?: string }).project_dir ?? "")).catch(() => setProjDir(""));
  }, []);

  const baselineDefault = useMemo(() => {
    const ids = snaps.map((s) => s.snapshot_id);
    const i = ids.indexOf(source);
    return i > 0 ? ids[i - 1] : ids.find((x) => x !== source) ?? "";
  }, [snaps, source]);

  // ---------------------------------------------------------------- what to make, how much; files: changed / selected blocks
  const [want, setWant] = useState<Record<Target, boolean>>({ FILES: true, FILELIST: true, DOSSIER: true });   // what to make: all by default
  const [mode1, setMode1] = useState<Mode>("CHANGED");
  const [baseline, setBaseline] = useState("");
  const [baselineDir, setBaselineDir] = useState("");
  
  const [patch, setPatch] = useState(true);
  const [prov, setProv] = useState(true);
  const [r1, setR1] = useState<ExportOut | null>(null);
  const [e1, setE1] = useState<string | null>(null);
  useEffect(() => { if (!baseline) setBaseline(baselineDefault); }, [baselineDefault, baseline]);

  // ---------------------------------------------------------------- filelist
  const [fmt, setFmt] = useState("F_FILELIST");
  const [closure, setClosure] = useState("COMPILATION");
  const [fl, setFl] = useState<FilelistOut | null>(null);
  const [e2, setE2] = useState<string | null>(null);
  const [selRow, setSelRow] = useState<number | null>(null);
  const [flPending, setFlPending] = useState(false);
  const [pathStyle, setPathStyle] = useState("RELATIVE");                       // how each file is written: RELATIVE | ABSOLUTE | VARIABLE
  const [newVar, setNewVar] = useState<{ name: string; folder: string } | null>(null);   // a new project.yaml env: variable for the files no variable contains
  const [varSave, setVarSave] = useState(false);                               // write it to project.yaml (only when the filelist is made, never by the preview)
  const [flWritten, setFlWritten] = useState<string | null>(null);

  // ---------------------------------------------------------------- files: selected blocks + new top
  const [strategy, setStrategy] = useState("GENERATED_WRAPPER");
  const [topName, setTopName] = useState("");
  const [acts, setActs] = useState<Record<string, Act>>({});
  const [reviewed, setReviewed] = useState(false);
  
  const [r3, setR3] = useState<ExportOut | null>(null);
  const [e3, setE3] = useState<string | null>(null);
  const [validatedKey, setValidatedKey] = useState<string | null>(null);

  // ---------------------------------------------------------------- files: whole design
  const [mat4, setMat4] = useState<"COPY" | "HYBRID" | "LINK">("COPY");
  
  const [r4, setR4] = useState<ExportOut | null>(null);
  const [e4, setE4] = useState<string | null>(null);

  // export folders: relative ones live in the project folder (next to project.yaml); the full path is always shown
  const projBase = projDir.replace(/[\\/]+$/, "");
  // one output run per window: <project>/out/out_<what>_<date_time>/, created on the first export / dossier
  const [runPath, setRunPathState] = useState<string | null>(null);
  const setRunPath = (p: string | null) => { outputRun.set(p); setRunPathState(p); };   // shared with the Change report / Equivalence panels
  const withDossier = want.DOSSIER;
  const outBase = runPath ?? `${projBase || "."}/out/(next run)`;
  const dirFor = (sub: string) => `${outBase}/export/${sub}`;
  const ensureRun = async () => {
    if (runPath) return runPath;
    const what = roots.map((x) => x.split(".").pop()).join("+") || "design";
    const r = await api.outputsRun(what, roots[0]);
    setRunPath(r.path);
    return r.path;
  };
  const withRun = async (b: Record<string, unknown>, sub: string, doss: boolean = withDossier) => {
    const p = await ensureRun();
    const r = await api.exportRun({ ...b, output_directory: `${p}/export/${sub}`, run: p });
    if (doss) {   // the same run: dossier/ next to export/ (a failed dossier does not fail the export)
      try { await api.dossier({ snapshot: source || undefined, scope: roots[0] || undefined, scope_kind: "real", include_filelist: true, include_changes: true, run: p }); } catch { /* the export itself succeeded */ }
    }
    return r;
  };
  const sub1 = mode1 === "CHANGED" ? "changed" : "selected";
  const outLine = (tid: string, sub: string) => (
    <div className="muted small" data-testid={tid} title="One folder for everything you make in this window">
      Outputs go to → <code>{dirFor(sub)}</code>
      {runPath && <button className="link" data-testid="xw-newrun" onClick={() => setRunPath(null)}> New run</button>}
      
    </div>);
  

  // ---------------------------------------------------------------- design dossier
  const [dScope, setDScope] = useState(scope ?? initialRoot ?? "");
  const [dFilelist, setDFilelist] = useState(true);
  const [dChanges, setDChanges] = useState(true);
  const [rD, setRD] = useState<string | null>(null);
  const [eD, setED] = useState<string | null>(null);

  // which steps are shown, and their numbers
  const needsBlocks = want.FILELIST || (want.FILES && (mode1 === "SELECTION" || mode1 === "STANDALONE"));
  const nStart = 1 + (want.FILES ? 1 : 0) + (needsBlocks ? 1 : 0);
  const nFiles = nStart + 1;
  const nFl = nStart + (want.FILES ? 1 : 0) + 1;
  const nDos = nStart + (want.FILES ? 1 : 0) + (want.FILELIST ? 1 : 0) + 1;
  const nBlocks = want.FILES ? 3 : 2;
  

  const pickMode = (m: Mode) => { setMode1(m); setR1(null); setE1(null); };

  const common = { snapshot: source || undefined };
  const pathBody = (apply: boolean): Record<string, unknown> => ({
    path_style: pathStyle,
    ...(pathStyle === "VARIABLE" && newVar && newVar.name.trim() && newVar.folder.trim()
      ? { new_variables: { [newVar.name.trim()]: newVar.folder }, apply_variables: apply && varSave } : {}),
  });
  const fp = fl?.paths ?? null;
  const declaredVars = fp ? Object.keys(fp.variables).filter((k) => k !== newVar?.name.trim()) : [];   // the ones project.yaml already has
  const netActions = useCallback((plan: Plan | null) => {
    const out: Record<string, Record<string, string>> = {};
    for (const b of plan?.boundary ?? []) {
      const a = acts[b.kind ?? "signal"];
      if (a && a.action !== "EXPOSE_AS_PORT") out[b.net] = a.action === "EXPLICIT_TIE" ? { action: a.action, tie: a.tie || "0" } : { action: a.action };
    }
    return out;
  }, [acts]);

  const body1 = (apply = false): Record<string, unknown> => ({
    ...common, mode: mode1, selection: mode1 === "SELECTION" ? roots : [], output_directory: dirFor(sub1),
    baseline_snapshot_id: mode1 === "CHANGED" ? baseline : undefined,
    baseline_directory: mode1 === "CHANGED" ? baselineDir || undefined : undefined,
    include_patch: patch, include_provenance: prov,
    ...pathBody(apply),
  });
  const body3 = (apply = false): Record<string, unknown> => ({
    ...common, mode: "STANDALONE", selection: roots, output_directory: dirFor("standalone"), wrapper_name: topName || undefined,
    top_strategy: strategy, boundary_reviewed: reviewed, boundary_actions: netActions(r3?.plan ?? null),
    ...pathBody(apply),
  });
  const body4 = (apply = false): Record<string, unknown> => ({ ...common, mode: "FULL", selection: [], output_directory: dirFor("full"), materialization: mat4,
    baseline_snapshot_id: mat4 !== "COPY" && baseline ? baseline : undefined,
    ...pathBody(apply),
  });
  const key3 = () => JSON.stringify(body3(false));

  const run = async <T,>(tag: string, fn: () => Promise<T>, ok: (x: T) => void, bad: (m: string | null) => void) => {
    setBusy(tag); bad(null);
    try { ok(await fn()); } catch (e) { bad(errText(e)); } finally { setBusy(null); }
  };

    // a preview of the selected blocks is stale once the blocks or the version change
  const rootsKey = JSON.stringify([source, roots]);
  useEffect(() => { setR1(null); }, [rootsKey]);

  // the filelist refreshes on every change of its inputs (only while it is the chosen target)
  const flKey = JSON.stringify([want.FILELIST, source, roots, fmt, closure, pathStyle, newVar]);
  const flSeq = useRef(0);
  useEffect(() => {
    if (!want.FILELIST || !roots.length) { setFl(null); setFlPending(false); return; }
    const n = ++flSeq.current;
    setFlPending(true);
    const t = setTimeout(() => {
      api.filelist({ ...common, selection: roots, output_format: fmt, closure_mode: closure, top_strategy: roots.length > 1 ? "NO_TOP" : undefined,
                     boundary_reviewed: true, ...pathBody(false) })
        .then((r) => { if (n === flSeq.current) { setFl(r); setE2(null); setSelRow(null); setFlPending(false); } })
        .catch((e) => { if (n === flSeq.current) { setFl(null); setE2(errText(e)); setFlPending(false); } });
    }, 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flKey]);

    // the new-top plan refreshes when its inputs change (so the boundary table is always current)
  const p3Key = JSON.stringify([want.FILES, mode1, source, roots, strategy, topName, acts, reviewed, pathStyle, newVar]);
  const p3Seq = useRef(0);
  useEffect(() => {
    if (!want.FILES || mode1 !== "STANDALONE" || !roots.length) { setR3(null); return; }
    const n = ++p3Seq.current;
    const t = setTimeout(() => {
      api.exportPlan({ ...body3(), output_directory: dirFor("standalone") })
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
    if (!r3) return { cls: "idle", text: "Pick the blocks above" };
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
    setEB(null);
    api.saveSet(name, roots).then(() => api.selectionSets().then(setSets)).catch((e) => setEB(errText(e)));
  };

  const downloadDossier = () => {
    const sc = dScope.trim() || undefined;
    // the schematic picture is the one on screen: include it only when it shows the chosen scope
    const sch = schematic && (sc ? schematic.scope === sc : !scope) ? schematic : undefined;
    run("dossier", () => api.dossier({ snapshot: common.snapshot, scope: sc, scope_kind: "real", schematic: sch, run: runPath ?? undefined,
                                       include_filelist: dFilelist, include_changes: dChanges }),
        (r) => {
          const blob = new Blob([r.html], { type: "text/html" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob); a.download = "design-dossier.html";
          document.body.appendChild(a); a.click(); a.remove();
          if (r.run_path) setRunPath(r.run_path);
          setRD(`Saved ${r.written ?? ""} · downloaded design-dossier.html (${Math.max(1, Math.round(r.bytes / 1024))} kB) • ${r.scope || "whole design"}${sch ? "" : " • no schematic picture"}`);
        }, setED);
  };

  const blockHint = !roots.length ? "Add one or more blocks: type an instance path and click Add."
    : (want.FILELIST && !want.FILES)
      ? (roots.length > 1 ? "Several blocks: the filelist has no single top. To get one, choose Files in a folder → Selected blocks + new top."
                          : "One block: it is the top of the filelist.")
      : mode1 === "STANDALONE"
        ? (roots.length > 1 ? "Several blocks: a new top module that instantiates them is generated."
                            : "One block: it is copied with everything it needs; a new top around it is optional.")
        : `${roots.length} block${roots.length > 1 ? "s" : ""}: copied with every file they need.`;

  const copy = (t: string) => { navigator.clipboard?.writeText(t).catch(() => undefined); };
  const filelistExcerpt = (r: ExportOut | null) => (r?.files?.["filelists/export.f"] ?? "").split("\n").filter((l) => l && !l.startsWith("//")).slice(0, 8);

  const planWarn = (p: Plan | null) => (p?.warnings ?? []) as string[];

  // ---- make everything that is ticked, into ONE run folder: export/ + filelist/ + dossier/
  const [mkMsg, setMkMsg] = useState<string | null>(null);
  const [mkErr, setMkErr] = useState<string | null>(null);
  const makeBlocked = (): string | null => {
    if (!want.FILES && !want.FILELIST && !want.DOSSIER) return "Tick at least one output.";
    if (needsBlocks && !roots.length) return "Add at least one block.";
    if (want.FILES && mode1 === "CHANGED" && !baseline) return "Only changed files needs an earlier version.";
    if (want.FILES && mode1 === "STANDALONE" && !validated3) return "New top: review the signals and press Check it builds first.";
    return null;
  };
  const makeAll = async () => {
    setBusy("mk"); setMkErr(null); setMkMsg(null);
    const done: string[] = [];
    try {
      const p = await ensureRun();
      if (want.FILES) {
        const [b, sub] = mode1 === "STANDALONE" ? [body3(true), "standalone"] : mode1 === "FULL" ? [body4(true), "full"] : [body1(true), sub1];
        const r = await withRun(b, sub as string, false);
        if (!r.validation?.passed) throw new Error(`The exported files did not validate (${r.plan.status.toLowerCase()}); nothing else was made`);
        done.push(`files in export/${sub}`);
      }
      if (want.FILELIST) {
        await api.filelist({ ...common, selection: roots, output_format: fmt, closure_mode: closure, top_strategy: roots.length > 1 ? "NO_TOP" : undefined, boundary_reviewed: true, run: p, ...pathBody(true) });
        done.push("filelist");
      }
      if (want.DOSSIER) {
        const sc = dScope.trim() || undefined;
        const sch = schematic && (sc ? schematic.scope === sc : !scope) ? schematic : undefined;
        await api.dossier({ snapshot: common.snapshot, scope: sc, scope_kind: "real", schematic: sch, run: p, include_filelist: dFilelist, include_changes: dChanges });
        done.push("dossier");
      }
      setMkMsg(`Made ${done.join(", ")} in ${p}`);
    } catch (e) {
      setMkErr(`${errText(e)}${done.length ? ` (already made: ${done.join(", ")})` : ""}`);
    } finally { setBusy(null); }
  };

  const writeFilelist = () => {
    setFlWritten(null);
    run("w2", async () => {
      const p = await ensureRun();
      const r = await api.filelist({ ...common, selection: roots, output_format: fmt, closure_mode: closure, top_strategy: roots.length > 1 ? "NO_TOP" : undefined, boundary_reviewed: true, run: p, ...pathBody(true) });
      setFl(r);
      return p;
    }, (p) => setFlWritten(`Filelist written to ${p}/filelist/`), setE2);
  };

  const renderPathVars = (prefix: string) => (
    <>
      <div className="xrow"><label>Paths:</label>
        <select data-testid={`${prefix}-paths`} value={pathStyle} title="How each file is written in the generated filelist"
                onChange={(e) => { setPathStyle(e.target.value); setNewVar(null); setVarSave(false); }}>
          <option value="RELATIVE">Relative to the filelist (portable)</option>
          <option value="ABSOLUTE">Absolute</option>
          <option value="VARIABLE">{"With a variable: ${NAME}/... (from project.yaml env:)"}</option></select></div>
      {pathStyle === "VARIABLE" && (
        <div className="xnote info small" data-testid={`${prefix}-vars`}>
          {fp ? (
            <>
              {declaredVars.length ? `Variables in project.yaml env: ${declaredVars.join(", ")}. ` : "project.yaml defines no variables (env:). "}
              {fp.unmapped.length > 0 && <>{fp.unmapped.length} file(s) are in no variable's folder and are written relative. {fp.suggestion && !newVar &&
                <button data-testid={`${prefix}-var-new`} onClick={() => setNewVar(fp.suggestion)}>Define variable {fp.suggestion.name}…</button>}</>}
            </>
          ) : "Files inside a project.yaml env: folder are written as ${NAME}/... "}
          {!newVar && !fp?.suggestion && <button data-testid={`${prefix}-var-add`} onClick={() => setNewVar({ name: "", folder: "" })}>Define a variable…</button>}
          {newVar && <span> New variable <input data-testid={`${prefix}-var-name`} value={newVar.name} style={{ width: 140 }}
            onChange={(e) => setNewVar({ ...newVar, name: e.target.value })} /> = <input data-testid={`${prefix}-var-folder`} value={newVar.folder} style={{ width: 300 }} placeholder="folder the variable stands for, e.g. /proj/ip or ip/gpu"
            title="The folder the variable stands for (absolute, or relative to the project folder). Files inside it are written as ${NAME}/..."
            onChange={(e) => setNewVar({ ...newVar, folder: e.target.value })} />
            <label className="chk"><input type="checkbox" data-testid={`${prefix}-var-save`} checked={varSave} onChange={(e) => setVarSave(e.target.checked)} /> Keep it in project.yaml (env:)</label>
            {!varSave && <span className="muted"> (used for this export only)</span>}<button data-testid={`${prefix}-var-remove`} onClick={() => { setNewVar(null); setVarSave(false); }}>Remove</button></span>}
        </div>)}
    </>
  );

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
      <datalist id="xw-paths">{paths.map((p) => <option key={p} value={p} />)}</datalist>

      <div className="xw-wiz">
        {/* ============================================================ what to make */}
        <Step n={1} id="xp-target" title="What do you want to make?" hint="Tick what you need (all by default): everything ticked is made into ONE run folder">
          <div className="xchoices" data-testid="xw-target">
            {TARGETS.map(([v, t, h]) => (
              <label key={v} className={`xchoice${want[v] ? " sel" : ""}`}>
                <input type="checkbox" checked={want[v]} onChange={(e) => setWant({ ...want, [v]: e.target.checked })} data-testid={`xw-target-${v}`} />
                <span><b>{t}</b><small>{h}</small></span>
              </label>))}
          </div>
        </Step>

        {/* ============================================================ how much (files only) */}
        {want.FILES && (
          <Step n={2} id="xp-how" title="How much?">
            <Choices name="x1mode" items={MODES} value={mode1} onPick={pickMode} testid="x1-mode" idPrefix="x1-mode-" />
            {renderPathVars("x1")}
          </Step>
        )}

        {/* ============================================================ which blocks */}
        {needsBlocks && (
          <Step n={nBlocks} id="xp-blocks" title="Which blocks?" hint="Instance paths. The list is kept when you change the choice above.">
            <div className="xsplit">
              <div>
                <div className="xlist" data-testid="x2-roots">
                  {roots.map((r) => <div key={r} data-testid={`x2-root-${r}`} className={`xli ${pickRoot === r ? "sel" : ""}`} onClick={() => setPickRoot(r)}>{r}</div>)}
                  {!roots.length && <div className="muted xli">No blocks yet: type an instance below and click Add.</div>}
                </div>
                <div className="xrow">
                  <input data-testid="x2-add-input" list="xw-paths" value={adding} placeholder="soc_top.u_gpu" onChange={(e) => setAdding(e.target.value)}
                         onKeyDown={(e) => { if (e.key === "Enter") addRoot(); }} />
                  <button data-testid="x2-add" onClick={addRoot}>Add</button>
                  <button data-testid="x2-remove" disabled={!pickRoot} onClick={removeRoot}>Remove</button>
                </div>
              </div>
              <div>
                <div className="xrow"><label>Saved selection:</label>
                  <select data-testid="x2-sets" value="" onChange={(e) => { const s = sets.find((x) => x.name === e.target.value); if (s) { setRoots(s.entries); setReviewed(false); } }}>
                    <option value="">load…</option>{sets.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}</select>
                  <button data-testid="x2-saveset" disabled={!roots.length} onClick={saveSet}>Save…</button></div>
                <div className="xnote info" data-testid="x2-hint">ⓘ {blockHint}</div>
                {eB && <div className="err" data-testid="x2-set-error">{eB}</div>}

              </div>
            </div>
          </Step>
        )}

        {/* ============================================================ files: only changed / selected blocks */}
        {want.FILES && (mode1 === "CHANGED" || mode1 === "SELECTION") && (
          <Step n={nFiles} id="xp-1" title={mode1 === "CHANGED" ? "Export the changed files" : "Export the selected blocks"}
                hint="Preview first: nothing is written until Export.">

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
          
          {outLine("x1-fullpath", sub1)}
          <label className="chk"><input type="checkbox" checked={patch} onChange={(e) => setPatch(e.target.checked)} /> Add a patch file (the diff of the changes)</label>
          <label className="chk"><input type="checkbox" checked={prov} onChange={(e) => setProv(e.target.checked)} /> Add a record of how it was made (version, tool, commands)</label>
          {mode1 === "CHANGED" && <div className="xnote warn" data-testid="x1-banner"><b>Only the changed files: they need the original design ({baseline ? when(snaps.find((s) => s.snapshot_id === baseline)?.created_at ?? baseline) : "…"}) to build. Not standalone.</b><br />The folder also has a project.yaml and a filelist for the whole design: changed files are listed in the folder, unchanged files by their original path.<br />
            For a folder that builds on its own, choose <i>Selected blocks + new top</i> or <i>Whole design</i> above.</div>}
          {mode1 === "SELECTION" && !roots.length && <div className="xnote warn">Add at least one block above.</div>}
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
            <button data-testid="x1-preview" disabled={!!busy || (mode1 === "SELECTION" && !roots.length)} onClick={() => run("p1", () => api.exportPlan(body1(false)), (r) => { setR1(r); }, setE1)}>Preview</button>
            <button className="primary" data-testid="x1-export" disabled={!!busy || !r1 || r1.plan.status === "BLOCKED"}
                    onClick={() => run("e1", () => withRun(body1(true), sub1), setR1, setE1)}>Export…</button>
          </div>
          {r1?.validation && <div className={`xnote ${r1.validation.passed ? "ok" : "bad"}`} data-testid="x1-result">
            Export {r1.plan.status.toLowerCase()}: {r1.validation.passed ? "validated (it builds)" : "validation FAILED (it does not build)"} → <code>{r1.plan.request.output_directory}</code></div>}
                      </Step>
                    )}

                    {/* ============================================================ filelist */}
                    {want.FILELIST && (
                      <Step n={nFl} id="xp-2" title="Filelist options" hint="Nothing is copied: the filelist points at the project's own files.">

              <div className="xrow"><label>Format:</label>
                <select data-testid="x2-format" value={fmt} onChange={(e) => setFmt(e.target.value)}>
                  <option value="F_FILELIST">.f for VCS / Xcelium / Slang</option><option value="YAML">SoC Builder project.yaml</option></select></div>
              <div className="xrow"><label>Include:</label>
                <select data-testid="x2-closure" value={closure} onChange={(e) => setClosure(e.target.value)}
                        title="How far to follow what the blocks use">
                  <option value="DEFINITION">Only the blocks' own files</option><option value="ELABORATED">Their files + everything instantiated below</option>
                  <option value="COMPILATION">Everything needed to compile them (recommended)</option><option value="STANDALONE">Everything, strictly self-contained</option></select></div>
                  {renderPathVars("x2")}

          {e2 && <div className="err" data-testid="x2-error">{e2}</div>}
          <div className="xtable-title">Files in the filelist</div>
          <div className="xtable" data-testid="x2-table">
            <table className="grid"><thead><tr><th>File</th><th>Needed by</th></tr></thead>
              <tbody>{(fl?.rows ?? []).map((r, k) => (
                <tr key={k} data-testid={`x2-row-${k}`} className={selRow === k ? "sel" : ""} onClick={() => setSelRow(k)}>
                  <td>{r.path.split("/").pop()}{r.kind === "header" && <span className="muted"> (header)</span>}</td><td>{r.chain[r.chain.length - 2] ?? r.reason}</td></tr>))}
                {!fl && !e2 && <tr><td colSpan={2} className="muted">Add a block above.</td></tr>}</tbody></table>
          </div>
          <div className="xsum" data-testid="x2-summary"><b>Summary:</b> {fl ? `${fl.plan.compilation_units.length} source files, ${fl.plan.effective_top ? `top ${fl.plan.effective_top}` : "no single top (several blocks)"}, ${fl.rows.filter((r) => r.kind === "header").length} include file(s) (found through +incdir, not compiled on their own).` : "—"}
            {fl && fl.unresolved.length > 0 && <span className="err" data-testid="x2-unresolved"> {fl.unresolved.length} missing file(s) / module(s)</span>}
            {fl?.plan.blockers?.length ? <span className="err"> {fl.plan.blockers[0]}</span> : null}</div>
          <div className="xfoot"><span className="muted">ⓘ Defines, include folders and compile order are kept as in the project.</span>
            <button data-testid="x2-explain" disabled={flPending} onClick={explain} title="Click a file in the table, then this">Why is this file needed?…</button>
            <button data-testid="x2-preview" disabled={!fl?.text || flPending} onClick={() => setViewer({ title: "Filelist", text: fl?.text ?? "" })}>Show filelist…</button>
            <button className="primary" data-testid="x2-write" disabled={!!busy || !fl?.text || flPending || !!fl?.plan?.blockers?.length} onClick={writeFilelist}>Write filelist</button></div>
          {flWritten && <div className="xnote ok" data-testid="x2-written">{flWritten}</div>}
                  </Step>
                )}

                {/* ============================================================ files: selected blocks + new top */}
                {want.FILES && mode1 === "STANDALONE" && (
                  <Step n={nFiles} id="xp-3" title="New top and the signals at its edge" hint="e.g. give one subsystem to another team, or simulate it alone">
          <div className="muted small" data-testid="x3-help" style={{ margin: "0 0 6px" }}>
            Copies the blocks above (with every file they need) into a new folder and writes a <b>new top module</b> that
            instantiates them, so that folder compiles <b>without the rest of the SoC</b>. Inside the SoC these blocks get some inputs
            from outside (clocks, resets, buses, interrupts); the table below lists them and you decide each one:
            <i> Make it a port</i> of the new top (usual for clocks / resets / buses), <i>Tie to a constant</i> (e.g. a test-mode input
            tied to 0), or <i>Leave out</i>. Then <b>Review signals…</b> → <b>Check it builds</b> → <b>Export…</b>.
            Your design is not changed.</div>
          <div className="xsplit">
            <div>
              
              <div className="xrow"><label>Top module:</label>
                <select data-testid="x3-strategy" value={strategy} onChange={(e) => { setStrategy(e.target.value); setReviewed(false); }}>
                  <option value="GENERATED_WRAPPER">Generate a new top</option><option value="EXISTING_COMMON_PARENT">Use their existing parent</option></select></div>
              <div className="xrow"><label>New top name:</label>
                <input data-testid="x3-top" value={topName} placeholder={r3?.plan?.effective_top ?? "auto"} onChange={(e) => { setTopName(e.target.value); setReviewed(false); }} /></div>
              
              {outLine("x3-fullpath", "standalone")}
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
                    {!Object.keys(groups).length && <tr><td colSpan={3} className="muted">{r3 ? "Nothing crosses the edge (one block needs no new top)." : "Add the blocks above."}</td></tr>}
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
                    onClick={() => { const k = key3(); run("v3", () => api.exportValidate(body3(false)), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setValidatedKey(k); }, setE3); }}>Check it builds</button>
            <button className="primary" data-testid="x3-export" disabled={!!busy || !validated3}
                    onClick={() => run("e3", () => withRun(body3(true), "standalone"), (r) => { setR3({ ...r3!, validation: r.validation, files: r.files }); setE3(null); setViewer({ title: "Export done", text: `${r.plan.status}\n${r.plan.request.output_directory}\nstandalone: ${r.plan.standalone ? "yes (it builds on its own)" : "no"}` }); }, setE3)}>Export…</button>
          </div>
        
          </Step>
        )}

        {/* ============================================================ files: whole design */}
        {want.FILES && mode1 === "FULL" && (
          <Step n={nFiles} id="xp-4" title="Copy the whole design" hint="Preview, then Export: the copy is checked to build.">
          <div className="xsplit">
            <div>
              <div className="xrow"><label>How:</label></div>
              <div className="radios col" data-testid="x4-mode">
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "COPY"} onChange={() => setMat4("COPY")} data-testid="x4-copy" /> Copy every file</label>
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "HYBRID"} onChange={() => setMat4("HYBRID")} data-testid="x4-hybrid" /> Copy some, point to the rest (smaller)</label>
                <label className="radio"><input type="radio" name="x4mat" checked={mat4 === "LINK"} onChange={() => setMat4("LINK")} data-testid="x4-link" /> Copy only what changed; the filelist uses the original path of the rest</label>
              </div>
              {mat4 !== "COPY" && <div className="xrow"><label>Changed since:</label>
                <select data-testid="x4-baseline" value={baseline} onChange={(e) => setBaseline(e.target.value)}>
                  {snaps.filter((s) => s.snapshot_id !== source).length === 0 && <option value="">(no earlier version)</option>}
                  {snaps.filter((s) => s.snapshot_id !== source).map((s) => <option key={s.snapshot_id} value={s.snapshot_id} title={s.snapshot_id}>{when(s.created_at)}</option>)}
                </select></div>}
              {mat4 === "LINK" && <div className="xnote warn" data-testid="x4-link-warning">Unchanged files are not copied: the filelist points to their original path, so the original tree must stay where it is. A file you edit and overwrite in the original keeps its original path.</div>}
              {mat4 === "HYBRID" && <div className="xnote warn" data-testid="x4-hybrid-warning">⚠ Points to files outside the folder: not portable to another machine.</div>}
              
              {outLine("x4-fullpath", "full")}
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
            <button data-testid="x4-preview" disabled={!!busy} onClick={() => run("p4", () => api.exportPlan(body4(false)), setR4, setE4)}>Preview</button>
            <button className="primary" data-testid="x4-export" disabled={!!busy || !r4 || r4.plan.status === "BLOCKED"}
                    onClick={() => run("e4", () => withRun(body4(true), "full"), setR4, setE4)}>Export…</button>
            <button data-testid="x4-manifest" disabled={!r4?.files?.["export.yaml"]} title="export.yaml: how to build the exported folder" onClick={() => setViewer({ title: "Build settings (export.yaml)", text: r4?.files?.["export.yaml"] ?? "" })}>Build settings…</button>
            <button data-testid="x4-provenance" disabled={!r4?.files?.["export.lock.json"]} title="export.lock.json: design version, tool version, file checksums" onClick={() => setViewer({ title: "How it was made (export.lock.json)", text: r4?.files?.["export.lock.json"] ?? "" })}>How it was made…</button>
            <button className="primary" data-testid="x4-open" disabled={!r4?.validation?.passed} onClick={() => { copy(r4!.plan.request.output_directory); setViewer({ title: "Output folder", text: `${r4!.plan.request.output_directory}\n\n(path copied to the clipboard; a browser cannot open a folder on the server)` }); }}>Copy folder path</button>
                      </div>
                      </Step>
                    )}

                    {/* ============================================================ design dossier */}
                    {want.DOSSIER && (
                      <Step n={nDos} id="xp-dossier" title="Design dossier" hint="One self-contained HTML page to mail or archive; it works offline.">
                        <div className="xrow"><label>Scope:</label>
                          <input data-testid="xd-scope" list="xw-paths" value={dScope} placeholder="empty = the whole design" onChange={(e) => { setDScope(e.target.value); setRD(null); }} /></div>
                        <div className="muted small">Always in it: structure (the schematic picture, when that scope is open in the schematic view), hierarchy, parameters, interfaces, errors / findings.</div>
                        <label className="chk"><input type="checkbox" data-testid="xd-filelist" checked={dFilelist} onChange={(e) => setDFilelist(e.target.checked)} /> Add the filelist</label>
                        <label className="chk"><input type="checkbox" data-testid="xd-changes" checked={dChanges} onChange={(e) => setDChanges(e.target.checked)} /> Add the change / review record</label>
                        {eD && <div className="err" data-testid="xd-error">{eD}</div>}
                        {rD && <div className="xnote ok" data-testid="xd-result">{rD}</div>}
                        <div className="xfoot"><span className="muted">ⓘ Your project is not changed.</span>
                          <button className="primary" data-testid="xd-download" disabled={!!busy} onClick={downloadDossier}>Download dossier…</button></div>
                      </Step>
                    )}
                  </div>


      <section className="xp xstep" data-testid="xp-make">
                      {want.DOSSIER && <ExportMissing scope={dScope} refresh={refresh} onIo={onIoStudio} onSpec={onSpecStudio} />}
        <div className="xfoot">
          <span className="muted">Everything ticked goes into one run folder: <code>{outBase}</code></span>
          {makeBlocked() && <span className="muted small" data-testid="xw-make-why">{makeBlocked()}</span>}
          <button className="primary" data-testid="xw-make-all" disabled={!!busy || !!makeBlocked()} onClick={makeAll}>Make everything ticked</button>
        </div>
        {mkErr && <div className="err" data-testid="xw-make-error">{mkErr}</div>}
        {mkMsg && <div className="xnote ok" data-testid="xw-make-result">{mkMsg}</div>}
      </section>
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
