/* File > Open project / New project from filelist (desktop app only: `socbuilder app`).
   The app server runs on the user's own machine, so the folder browser shows that user's own disks, like a native
   "Open" dialog. Opening compiles the project on first use; the GUI then reloads on the new design. */
import { useEffect, useState } from "react";
import { api, type AppBrowse, type AppProgress, type AppState } from "../api";

type Mode = "open" | "new";

export function ProjectDialog({ mode: initial, state, onClose, onOpened }: {
  mode: Mode; state: AppState; onClose: () => void; onOpened: (project: string) => void;
}) {
  const [mode, setMode] = useState<Mode>(initial);
  const [dir, setDir] = useState<AppBrowse | null>(null);
  const [typed, setTyped] = useState("");
  const [picked, setPicked] = useState("");          // project.yaml (open) or filelist (new)
  const [top, setTop] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [prog, setProg] = useState<AppProgress | null>(null);
  // while compiling, poll the backend's progress (stage, recent log lines, log file); once more when it ends
  useEffect(() => {
    if (!busy) { api.appProgress().then(setProg).catch(() => undefined); return; }
    setProg(null);
    const t = window.setInterval(() => api.appProgress().then(setProg).catch(() => undefined), 700);
    return () => window.clearInterval(t);
  }, [busy]);

  const go = (path?: string) => {
    setErr(null);
    api.appBrowse(path).then((d) => { setDir(d); setTyped(d.path); }).catch((e) => setErr(e.message));
  };
  useEffect(() => { go(undefined); }, []);
  const sep = dir?.path.includes("\\") ? "\\" : "/";
  const join = (a: string, b: string) => (a.endsWith(sep) ? a + b : a + sep + b);

  const open = (project: string, rebuild = false) => {
    setBusy(true); setErr(null);
    api.appOpen(project, rebuild).then(() => onOpened(project)).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const create = () => {
    setBusy(true); setErr(null);
    api.appNew({ filelist: picked, top: top.trim(), name: name.trim() || undefined })
      .then((r) => onOpened(r.project)).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const wanted = mode === "open" ? ["project", "yaml"] : ["filelist"];

  return (
    <div className="xmodal-bg" onClick={busy ? undefined : onClose}>
      <div className="xmodal dlg pdlg" data-testid="project-dialog" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>{mode === "open" ? "Open project" : "New project from a filelist"}</h4>
          <button data-testid="pd-close" disabled={busy} onClick={onClose}>✕</button></div>
        <div className="pd-tabs">
          <button className={mode === "open" ? "on" : ""} data-testid="pd-tab-open" onClick={() => { setMode("open"); setPicked(""); }}>Open project.yaml</button>
          <button className={mode === "new" ? "on" : ""} data-testid="pd-tab-new" onClick={() => { setMode("new"); setPicked(""); }}>New from filelist (.f)</button>
        </div>
        <div className="muted dlg-sub">{mode === "open"
          ? "A project.yaml describes a design: top module, sources (files or a simulator filelist), defines, IP catalogs."
          : "Have a VCS / xrun filelist? Pick it and give the top module: a project.yaml is written next to it (the filelist is referenced, not copied)."}</div>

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
          {dir?.dirs.map((d) => <div key={"d" + d} className="pd-row" onDoubleClick={() => go(join(dir.path, d))} onClick={() => go(join(dir.path, d))}>📁 {d}</div>)}
          {dir?.files.filter((f) => wanted.includes(f.kind)).map((f) => {
            const full = join(dir.path, f.name);
            return (
              <div key={"f" + f.name} className={`pd-row file${picked === full ? " sel" : ""}`} data-testid={`pd-file-${f.name}`}
                   onClick={() => setPicked(full)} onDoubleClick={() => mode === "open" && open(full)}>📄 {f.name}</div>);
          })}
          {dir && !dir.dirs.length && !dir.files.some((f) => wanted.includes(f.kind)) && <div className="muted small pd-row">(nothing to open here)</div>}
        </div>

        {mode === "new" && (
          <div className="pd-new">
            <label>Top module <input data-testid="pd-top" value={top} onChange={(e) => setTop(e.target.value)} placeholder="e.g. soc_top" /></label>
            <label>Project name <input value={name} onChange={(e) => setName(e.target.value)} placeholder="(default: the folder name)" /></label>
          </div>)}

        {err && <div className="error small" data-testid="pd-error">{err}</div>}
        <div className="dlg-actions">
          <span className="muted small pd-picked">{picked || (mode === "open" ? "pick a project.yaml" : "pick a filelist")}</span>
          {mode === "open"
            ? <button className="primary" data-testid="pd-open" disabled={busy || !picked} onClick={() => open(picked)}>{busy ? "Compiling…" : "Open"}</button>
            : <button className="primary" data-testid="pd-create" disabled={busy || !picked || !top.trim()} onClick={create}>{busy ? "Compiling…" : "Create & open"}</button>}
        </div>
        {busy && <div className="muted small">The first open compiles the design (big designs take a while); later opens are instant.</div>}
        {prog && prog.lines.length > 0 && (busy || err) && (
          <div className="pd-progress" data-testid="pd-progress">
            <div className="small"><b>{busy ? "Compiling" : prog.error ? "Failed" : "Done"}</b> · {prog.elapsed.toFixed(0)} s
              {busy && <> · {prog.stage}</>}</div>
            <pre className="pd-log" data-testid="pd-log"
                 ref={(el) => { if (el) el.scrollTop = el.scrollHeight; }}>{prog.lines.join("\n")}</pre>
            {prog.log && <div className="muted small" data-testid="pd-logfile">Log file: {prog.log}</div>}
          </div>)}
      </div>
    </div>
  );
}
