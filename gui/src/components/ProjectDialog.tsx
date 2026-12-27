/* File > Open project / New project from filelist (desktop app only: `socbuilder app`).
   The app server runs on the user's own machine, so the folder browser shows that user's own disks, like a native
   "Open" dialog. Opening compiles the project on first use; the GUI then reloads on the new design. */
import { useEffect, useRef, useState } from "react";
import { api, type AppBrowse, type AppOpened, type AppProgress, type AppState, type InputStale, type NeedsBlackbox, type NeedsCompat } from "../api";

type Mode = "open" | "new" | "empty";

/** After a project is opened: load it, dropping a launcher's ?open=... from the URL (a reload would open it again). */
export const reloadOnProject = () => window.location.replace(window.location.pathname);

export function ProjectDialog({ mode: initial, state, onClose, onOpened, autoOpen }: {
  mode: Mode; state: AppState; onClose: () => void; onOpened: (project: string) => void;
  /** open this project as soon as the dialog shows (the launcher was given a project that must be compiled first) */
  autoOpen?: { project: string; rebuild: boolean };
}) {
  const [mode, setMode] = useState<Mode>(initial);
  const [dir, setDir] = useState<AppBrowse | null>(null);
  const [typed, setTyped] = useState("");
  const [picked, setPicked] = useState("");          // project.yaml (open) or filelist (new)
  const [top, setTop] = useState("");
  const [name, setName] = useState("");
  const [folderName, setFolderName] = useState("");   // "empty": the new project folder, created inside the browsed folder
  const [targetFolder, setTargetFolder] = useState(""); // "new": optional destination folder for project.yaml
  const [busy, setBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [prog, setProg] = useState<AppProgress | null>(null);
  const [stale, setStale] = useState<(InputStale & { project: string }) | null>(null);   // opened as is; changed since its build
  // missing RTL: ask whether to black-box it and continue (compiled = a failed design is open, "Open as is" possible)
  const [bbox, setBbox] = useState<(NeedsBlackbox & { project: string; compiled: boolean }) | null>(null);
  // VHDL-93 case statements GHDL rejects: option 1 = the designer fixes the RTL; option 2 = the designer agrees that
  // SoC Builder rewrites them for its own compile (files unchanged)
  const [compat, setCompat] = useState<(NeedsCompat & { project: string; compiled: boolean }) | null>(null);
  const [compatChoice, setCompatChoice] = useState<"rtl" | "rewrite" | null>(null);
  // asked during the compile (the VHDL step found them): "keep compiling" hides it for that project; option 2 restarts
  const compatDismissed = useRef<string | null>(null);
  const restartWith = useRef<string | null>(null);
  const opened = (r: AppOpened, project: string) => {
    if (r.needs_blackbox || r.needs_compat) {
      const p = r.project || project;
      setBbox(r.needs_blackbox ? { ...r.needs_blackbox, project: p, compiled: r.compiled } : null);
      setCompat(r.needs_compat ? { ...r.needs_compat, project: p, compiled: r.compiled } : null);
      setCompatChoice(null);
    } else if (r.stale) setStale({ ...r.stale, project });
    else onOpened(project);
  };
  /** Both questions answered: black boxes (if any) and, if the designer agreed, the compat rewrite; then ONE rebuild. */
  const fixAndContinue = () => {
    const p = (bbox ?? compat)!.project;
    if (busy && compat) {   // asked while compiling
      if (compatChoice === "rewrite") {   // record the agreement, stop this compile, start it again with the rewrite
        api.appCompat(p).then(() => { restartWith.current = p; setCompat(null); setCancelling(true); return api.appCancel(); })
          .catch((e) => setErr(e.message));
      } else { compatDismissed.current = p; setCompat(null); }   // option 1: the compile goes on
      return;
    }
    if (compat && !compat.compiled && !bbox && compatChoice !== "rewrite") { setCompat(null); return; }   // fix the RTL first
    setBusy(true); setErr(null);
    let chain: Promise<unknown> = Promise.resolve();
    if (bbox) chain = chain.then(() => api.appBlackbox({ project: p, modules: bbox.modules.map((m) => m.name), missing_files: bbox.missing_files }));
    if (compat && compatChoice === "rewrite") chain = chain.then(() => api.appCompat(p));
    chain.then(() => {
      setBbox(null); setCompat(null); setBusy(false);
      if (bbox || compatChoice === "rewrite") open(p, true); else onOpened(p);
    }).catch((e) => { setErr(e.message); setBusy(false); });
  };
  const blackboxAndContinue = () => {
    if (!bbox) return;
    setBusy(true); setErr(null);
    api.appBlackbox({ project: bbox.project, modules: bbox.modules.map((m) => m.name), missing_files: bbox.missing_files })
      .then(() => { const p = bbox.project; setBbox(null); setBusy(false); open(p, true); })
      .catch((e) => { setErr(e.message); setBusy(false); });
  };
  // while compiling, poll the backend's progress (stage, recent log lines, log file); once more when it ends
  useEffect(() => {
    if (!busy) { api.appProgress().then(setProg).catch(() => undefined); return; }
    setProg(null);
    const t = window.setInterval(() => api.appProgress().then(setProg).catch(() => undefined), 700);
    return () => window.clearInterval(t);
  }, [busy]);
  // the VHDL step found case statements GHDL rejects: ask now (while compiling, or after a failed compile)
  useEffect(() => {
    const nc = prog?.needs_compat, p = prog?.project;
    if (!nc || !p || compat || compatDismissed.current === p || restartWith.current) return;
    if (busy || (err && prog?.error && !prog?.cancelled)) {
      setCompat({ ...nc, project: p, compiled: false }); setCompatChoice(null);
    }
  }, [prog, busy, err]);   // eslint-disable-line react-hooks/exhaustive-deps

  const go = (path?: string) => {
    setErr(null);
    api.appBrowse(path).then((d) => { setDir(d); setTyped(d.path); }).catch((e) => setErr(e.message));
  };
  useEffect(() => { go(undefined); }, []);
  useEffect(() => { if (autoOpen) open(autoOpen.project, autoOpen.rebuild); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const sep = dir?.path.includes("\\") ? "\\" : "/";
  const join = (a: string, b: string) => (a.endsWith(sep) ? a + b : a + sep + b);

  useEffect(() => { if (!busy) setCancelling(false); }, [busy]);
  const open = (project: string, rebuild = false) => {
    setBusy(true); setErr(null); setStale(null); setBbox(null);
    if (!rebuild) compatDismissed.current = null;
    api.appOpen(project, rebuild)
      .then((r) => opened(r, project))
      .catch((e) => setErr(e.message)).finally(() => {
        setBusy(false);
        const again = restartWith.current;   // option 2 chosen during the compile: compile again, now with the rewrite
        if (again) { restartWith.current = null; setCancelling(false); open(again, true); }
      });
  };
  const create = () => {
    setBusy(true); setErr(null);
    const call = mode === "empty"
      ? api.appNewEmpty({ folder: join(dir?.path ?? "", folderName.trim()), name: name.trim() || undefined, top: top.trim() || undefined })
      : api.appNew({ filelist: picked, top: top.trim(), name: name.trim() || undefined, folder: targetFolder.trim() || undefined });
    call.then((r) => opened(r, r.project)).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const wanted = mode === "open" ? ["project", "yaml"] : mode === "empty" ? [] : ["filelist"];

  return (
    <div className="xmodal-bg" onClick={busy ? undefined : onClose}>
      <div className="xmodal dlg pdlg" data-testid="project-dialog" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>{mode === "open" ? "Open project" : mode === "empty" ? "New empty project" : "New project from a filelist"}</h4>
          <button data-testid="pd-close" disabled={busy} onClick={onClose}>✕</button></div>
        <div className="pd-tabs">
          <button className={mode === "open" ? "on" : ""} data-testid="pd-tab-open" onClick={() => { setMode("open"); setPicked(""); }}>Open project.yaml</button>
          <button className={mode === "new" ? "on" : ""} data-testid="pd-tab-new" onClick={() => { setMode("new"); setPicked(""); }}>New from filelist (.f)</button>
          <button className={mode === "empty" ? "on" : ""} data-testid="pd-tab-empty" onClick={() => { setMode("empty"); setPicked(""); }}>New empty project</button>
        </div>
        <div className="muted dlg-sub">{mode === "open"
          ? "A project.yaml describes a design: top module, sources (files or a simulator filelist), defines, IP catalogs."
          : mode === "empty"
          ? "Start from nothing: browse to the parent folder, name the new project folder. SoC Builder creates project.yaml, rtl/ with a starter top, filelists/, catalog/ (your IPs) and ip/, then opens it: create modules, add IPs, build wrappers and export from there."
          : "Have a VCS / xrun filelist? Pick it and give the top module: a project.yaml is written next to it (the filelist is referenced, not copied)."}</div>

        {mode === "open" && state.demo && (
          <div className="pd-recent">
            <div className="small muted">Built-in demo</div>
            <div className="pd-row" data-testid="pd-demo" title={state.demo} onClick={() => !busy && open(state.demo!)}>
              <b>showcase_soc</b> <span className="muted small">a small example SoC (SystemVerilog + VHDL, IP catalog) to try SoC Builder</span>
            </div>
          </div>)}
        {mode === "open" && state.recent.length > 0 && (
          <div className="pd-recent">
            <div className="small muted">Recent</div>
            {state.recent.map((r) => (
              <div key={r.project} className={`pd-row${r.project === state.current ? " cur" : ""}`} data-testid="pd-recent" title={r.project}
                   onClick={() => !busy && open(r.project)}>
                <b>{r.name}</b> <span className="muted small">{r.project}</span>{r.project === state.current && <span className="small"> (open)</span>}
              </div>))}
          </div>)}

        <div className="pd-path">
          <select value="" onChange={(e) => e.target.value && go(e.target.value)} title="Drives / home">
            <option value="">⌂</option>{dir?.roots.map((r) => <option key={r} value={r}>{r}</option>)}</select>
          <button disabled={!dir?.parent} onClick={() => dir?.parent && go(dir.parent)} title="Up one folder">↑</button>
          <input data-testid="pd-path" value={typed} onChange={(e) => setTyped(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter") go(typed); }} placeholder="Folder (type a path and press Enter; network paths work)" />
        </div>
        <div className="pd-list" data-testid="pd-list">
          {dir?.dirs.map((d) => <div key={"d" + d} className="pd-row" onClick={() => go(join(dir.path, d))}>📁 {d}</div>)}
          {dir?.files.filter((f) => wanted.includes(f.kind)).map((f) => {
            const full = join(dir.path, f.name);
            return (
              <div key={"f" + f.name} className={`pd-row file${picked === full ? " sel" : ""}`} data-testid={`pd-file-${f.name}`}
                   onClick={() => setPicked(full)} onDoubleClick={() => mode === "open" && open(full)}>📄 {f.name}</div>);
          })}
          {dir && !dir.dirs.length && !dir.files.some((f) => wanted.includes(f.kind)) && <div className="muted small pd-row">(nothing to open here)</div>}
        </div>

        {mode === "empty" && (
          <div className="pd-new">
            <label>New folder <input data-testid="pd-folder" value={folderName} onChange={(e) => setFolderName(e.target.value)} placeholder="e.g. my_chip (created inside the folder above)" /></label>
            <label>Top module <input data-testid="pd-top" value={top} onChange={(e) => setTop(e.target.value)} placeholder="(default: top)" /></label>
            <label>Project name <input value={name} onChange={(e) => setName(e.target.value)} placeholder="(default: the folder name)" /></label>
          </div>)}
        {mode === "new" && (
          <div className="pd-new">
            <label>Top module <input data-testid="pd-top" value={top} onChange={(e) => setTop(e.target.value)} placeholder="e.g. soc_top" /></label>
            <label>Project name <input value={name} onChange={(e) => setName(e.target.value)} placeholder="(default: the folder name)" /></label>
            <label>Project folder <input data-testid="pd-new-folder" value={targetFolder} onChange={(e) => setTargetFolder(e.target.value)} placeholder="(default: next to the filelist)" /></label>
          </div>)}

        {err && <div className="error small" data-testid="pd-error">{err}</div>}
        {bbox && !busy && (
          <div className="pd-stale" data-testid="pd-bbox">
            <div><b>Some RTL is missing.</b> Make it black boxes and continue?</div>
            {bbox.missing_files.length > 0 && <>
              <div className="small">Files listed but not found ({bbox.missing_files.length}): they are skipped</div>
              <pre className="pd-log" data-testid="pd-bbox-files">{bbox.missing_files.join("\n")}</pre></>}
            {bbox.modules.length > 0 && <>
              <div className="small">Modules instantiated but not defined ({bbox.modules.length}): kept as black boxes (ports from their instantiations)</div>
              <pre className="pd-log" data-testid="pd-bbox-modules">{bbox.modules.map((m) => `${m.name}    used at ${m.used_at.slice(0, 3).join(", ")}${m.used_at.length > 3 ? ", ..." : ""}`).join("\n")}</pre></>}
            {!!bbox.other_errors?.count && <>
              <div className="small bad" data-testid="pd-bbox-other">{bbox.other_errors.count} other error(s) remain: black boxes do not fix them (see the log)
                {bbox.other_errors.first.some((e) => e.includes("ghdl-internal") || e.includes("not analysed")) &&
                  <> - the VHDL was not read completely, so some modules above may be defined in it: fix that first</>}</div>
              <pre className="pd-log" data-testid="pd-bbox-other-list">{bbox.other_errors.first.join("\n")}</pre></>}
            <div className="muted small">They are added to project.yaml (a marked <code>blackbox:</code> block at its end), so later opens and
              <code> socbuilder compile</code> do the same; the compile log and the Problems list (CONN010) name every black box. Their insides are not checked.
              {bbox.missing_files.length > 0 && " Modules that were defined in the skipped files are asked about next."}</div>
            {!compat && <div className="row">
              <button className="primary" data-testid="pd-bbox-yes" onClick={blackboxAndContinue}>Black-box and continue</button>
              {(bbox.compiled || bbox.modules.length > 0) && <button data-testid="pd-bbox-asis" onClick={() => onOpened(bbox.project)}>Open as is (with the errors)</button>}
              <button data-testid="pd-bbox-no" onClick={() => setBbox(null)}>Cancel</button>
            </div>}
          </div>)}
        {compat && (
          <div className="pd-stale" data-testid="pd-compat">
            {busy && <div className="small" data-testid="pd-compat-live"><b>Found while compiling</b> - answer now; the compile goes on meanwhile.</div>}
            <div><b>GHDL rejects {compat.case_statements.length} VHDL-93 case statement(s)</b> ("choice subtype is not locally static";
              VCS / Xcelium accept them). Commercial simulators relax this rule; GHDL does not, so these units are not compiled.</div>
            <pre className="pd-log" data-testid="pd-compat-list">{compat.case_statements.join("\n")}</pre>
            <label className="small"><input type="radio" name="pd-compat" data-testid="pd-compat-rtl" checked={compatChoice === "rtl"}
              onChange={() => setCompatChoice("rtl")} /> <b>Option 1 - the designer fixes the RTL</b>: copy each selector into a constrained
              variable (VHDL-93 safe, same behaviour). The compile log shows the exact change for each one (<code>fix:</code> lines).</label>
            {compatChoice === "rtl" && <details className="small" open data-testid="pd-compat-suggestions"><summary>The suggested changes</summary>
              <pre className="pd-log">{compat.suggestions.join("\n\n")}</pre></details>}
            <label className="small"><input type="radio" name="pd-compat" data-testid="pd-compat-rewrite" checked={compatChoice === "rewrite"}
              onChange={() => setCompatChoice("rewrite")} /> <b>Option 2 - the designer agrees</b> that SoC Builder makes that same change in
              a copy, for its own compile only: the files on disk are not changed, SoC Builder does not edit those files, and every rewrite
              is listed in the log and Problems. Recorded in project.yaml (<code>compat:</code>, who and when).</label>
            <div className="row">
              <button className="primary" data-testid="pd-fix-continue" disabled={!compatChoice} onClick={fixAndContinue}>
                {busy ? (compatChoice === "rewrite" ? "Agree: stop this compile and restart it with the rewrite" : "Keep compiling (fix the RTL later)")
                  : compatChoice === "rewrite" ? (bbox ? "Black-box, rewrite (designer agreed) and rebuild" : "Rewrite (designer agreed) and rebuild")
                  : bbox ? "Black-box and rebuild (fix the RTL later)" : compat.compiled ? "Open as is (fix the RTL)" : "OK (fix the RTL, then open again)"}</button>
              {!busy && (compat.compiled || bbox?.compiled) && <button data-testid="pd-compat-asis" onClick={() => onOpened(compat.project)}>Open as is (with the errors)</button>}
              <button data-testid="pd-compat-no" onClick={() => { if (busy) compatDismissed.current = compat.project; setCompat(null); setBbox(null); }}>
                {busy ? "Ask me later" : "Cancel"}</button>
            </div>
          </div>)}
        {stale && !busy && (
          <div className="pd-stale" data-testid="pd-stale">
            <div><b>The design changed since its last build</b>: {stale.reason}.</div>
            {stale.changed.length > 0 && <pre className="pd-log" data-testid="pd-stale-list">{stale.changed.join("\n")}
              {stale.changed_count > stale.changed.length ? `\n… and ${stale.changed_count - stale.changed.length} more` : ""}</pre>}
            <div className="row">
              <button className="primary" data-testid="pd-rebuild" onClick={() => open(stale.project, true)}>Rebuild now</button>
              <button data-testid="pd-asis" onClick={() => onOpened(stale.project)}>Open as is (last build)</button>
            </div>
          </div>)}
        <div className="dlg-actions">
          <span className="muted small pd-picked">{mode === "empty" ? (folderName.trim() ? join(dir?.path ?? "", folderName.trim()) : "type the new folder name") : picked || (mode === "open" ? "pick a project.yaml" : "pick a filelist")}</span>
          {mode === "open"
            ? <button className="primary" data-testid="pd-open" disabled={busy || !picked} onClick={() => open(picked)}>{busy ? "Opening…" : "Open"}</button>
            : <button className="primary" data-testid="pd-create" disabled={busy || (mode === "empty" ? !folderName.trim() || !dir : !picked || !top.trim())} onClick={create}>{busy ? "Compiling…" : "Create & open"}</button>}
        </div>
        {busy && <div className="muted small pd-busy">The first open compiles the design (big designs take a while); later opens are instant.
          <button className="small" data-testid="pd-cancel" disabled={cancelling} style={{ marginLeft: 8 }}
                  title="Stop the compile now: nothing of it is kept, the project's database stays as it was"
                  onClick={() => { setCancelling(true); api.appCancel().catch(() => undefined); }}>{cancelling ? "Cancelling…" : "Cancel"}</button></div>}
        {prog && prog.lines.length > 0 && (busy || err) && (
          <div className="pd-progress" data-testid="pd-progress">
            <div className="small"><b>{busy ? "Compiling" : prog.cancelled ? "Cancelled" : prog.error ? "Failed" : "Done"}</b> · {prog.elapsed.toFixed(0)} s
              {busy && <> · {prog.stage}</>}</div>
            <pre className="pd-log" data-testid="pd-log"
                 ref={(el) => { if (el) el.scrollTop = el.scrollHeight; }}>{prog.lines.join("\n")}</pre>
            {prog.log && <div className="muted small" data-testid="pd-logfile">Log file: {prog.log}</div>}
          </div>)}
      </div>
    </div>
  );
}
