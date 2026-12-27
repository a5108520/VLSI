/* Desktop app (`socbuilder app`) with no project open: the app starts here. File > Open project (the built-in demo and the
   recent projects are suggested there), New project from a filelist, Connect to Server. When the launcher was given a
   project that must be compiled first (?open=...), the Open project dialog opens it at once and shows the progress. */
import { useState } from "react";
import type { AppState } from "../api";
import { ProjectDialog, reloadOnProject } from "./ProjectDialog";
import { RemoteDialog } from "./RemoteDialog";

export function Welcome({ state, onOpenRecent }: { state: AppState; onOpenRecent?: (project: string) => void }) {
  const q = new URLSearchParams(window.location.search);
  const launch = q.get("open");
  const [dlg, setDlg] = useState<"open" | "new" | "empty" | null>(launch ? "open" : null);
  // the launched project is opened once: closing the dialog forgets it, so File > Open later starts empty
  const [auto, setAuto] = useState(launch ? { project: launch, rebuild: q.get("rebuild") === "1" } : undefined);
  const [remote, setRemote] = useState(false);

  const openRecent = (project: string) => {
    if (onOpenRecent) { onOpenRecent(project); return; }
    setAuto({ project, rebuild: false });
    setDlg("open");
  };

  return (
    <div className="welcome" data-testid="welcome">
      <div className="welcome-box">
        <h2>SoC Builder</h2>
        <div className="muted">No project is open.</div>
        <div className="welcome-actions">
          <button className="primary" data-testid="wl-open" onClick={() => setDlg("open")}>Open Project…</button>
          <button data-testid="wl-empty" onClick={() => setDlg("empty")}>New Empty Project…</button>
          <button data-testid="wl-new" onClick={() => setDlg("new")}>New Project from Filelist…</button>
          <button data-testid="wl-connect" onClick={() => setRemote(true)}>Connect to Server…</button>
        </div>
        {state.demo && <div className="small">New here? <a href="#" data-testid="wl-demo"
          onClick={(e) => { e.preventDefault(); setDlg("open"); }}>Open project</a> lists the <b>built-in demo</b> (showcase_soc) to try it.</div>}
        {state.recent.length > 0 && (
          <div className="welcome-recent small">
            <div className="muted" style={{ marginBottom: 4 }}>Recent</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
              {state.recent.slice(0, 8).map((r, i) => (
                <button key={r.project} type="button" className="welcome-recent-btn" data-testid={`wl-recent-${i}`}
                        title={`Open ${r.project}`}
                        style={{ display: "flex", alignItems: "baseline", gap: 8, textAlign: "left", width: "100%", background: "transparent", border: "1px solid transparent", padding: "3px 6px", cursor: "pointer" }}
                        onClick={() => openRecent(r.project)}>
                  <b>{r.name}</b>
                  <span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{r.project}</span>
                </button>
              ))}
            </div>
          </div>)}
      </div>
      {dlg && <ProjectDialog mode={dlg} state={state} autoOpen={dlg === "open" ? auto : undefined}
        onClose={() => { setDlg(null); if (auto) { setAuto(undefined); window.history.replaceState(null, "", window.location.pathname); } }}
        onOpened={reloadOnProject} />}
      {remote && <RemoteDialog onClose={() => setRemote(false)} />}
    </div>
  );
}
