import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Workspace, type WorkspaceEntry } from "../api";
import type { EditSpec } from "./SchematicEdit";

/** The project folder like VS Code's Explorer: every file and folder, with its role in the build.
 *  New file / folder are plain workspace actions; everything that changes the BUILD (add to / remove from the
 *  project, IP catalogs) is a reviewed change set that edits project.yaml (validated by a recompile first). */
export function ExplorerPanel({ onOpenFile, active, runEdit, onBuild, readOnly }: {
  onOpenFile: (rel: string) => void; active: string | null; runEdit: (s: EditSpec) => void; onBuild: () => void; readOnly?: boolean;
}) {
  const [ws, setWs] = useState<Workspace | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>(() => {
    try { return JSON.parse(localStorage.getItem("sb.explorer.open") ?? "{}"); } catch { return {}; }
  });
  const [onlyProject, setOnlyProject] = useState(false);
  const [creating, setCreating] = useState<{ dir: string; kind: "file" | "folder" } | null>(null);
  const [name, setName] = useState("");
  const [menu, setMenu] = useState<{ e: WorkspaceEntry | null; x: number; y: number } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(() => { api.workspace().then((w) => { setWs(w); setErr(null); }).catch((e) => setErr(e.message)); }, []);
  useEffect(() => {
    load();
    // the workspace follows the disk: files added / removed outside the GUI show up (cheap listing, only while visible)
    const t = setInterval(() => { if (document.visibilityState === "visible") load(); }, 5000);
    return () => clearInterval(t);
  }, [load]);
  useEffect(() => { localStorage.setItem("sb.explorer.open", JSON.stringify(open)); }, [open]);
  useEffect(() => { if (creating) setTimeout(() => input.current?.focus(), 0); }, [creating]);
  useEffect(() => { if (!menu) return; const c = () => setMenu(null); window.addEventListener("click", c); return () => window.removeEventListener("click", c); }, [menu]);

  const kids = useMemo(() => {
    const m: Record<string, WorkspaceEntry[]> = {};
    for (const e of ws?.entries ?? []) {
      if (onlyProject && !e.dir && !e.in_project && !e.compiled) continue;
      const d = e.path.includes("/") ? e.path.slice(0, e.path.lastIndexOf("/")) : "";
      (m[d] ??= []).push(e);
    }
    for (const k of Object.keys(m)) m[k].sort((a, b) => (a.dir === b.dir ? a.path.localeCompare(b.path) : a.dir ? -1 : 1));
    return m;
  }, [ws, onlyProject]);

  const plan = (title: string, lines: string[], ops: Record<string, unknown>[]) =>
    runEdit({ title, lines, build: () => ops as never });
  const addToProject = (files: string[]) => plan(`Add ${files.length === 1 ? files[0] : `${files.length} files`} to the project`,
    [...files.slice(0, 8), "project.yaml gets the file(s); the copy is recompiled before anything is written"], [{ operation: "add_sources", files }]);
  const removeFromProject = (files: string[]) => plan(`Remove ${files.length === 1 ? files[0] : `${files.length} files`} from the project`,
    [...files.slice(0, 8), "unlisted from project.yaml; the files stay on disk"], [{ operation: "remove_sources", files }]);
  const addCatalog = (dir: string) => plan(`Register ${dir} as an IP catalog`, [dir, "project.yaml: ip.catalogs"], [{ operation: "add_catalog", path: dir }]);

  const create = async () => {
    if (!creating || !name.trim()) { setCreating(null); return; }
    const rel = (creating.dir ? creating.dir + "/" : "") + name.trim();
    try {
      if (creating.kind === "folder") await api.wsFolder(rel);
      else await api.wsFile(rel);
      setOpen((o) => ({ ...o, [creating.dir]: true, ...(creating.kind === "folder" ? { [rel]: true } : {}) }));
      setCreating(null); setName(""); load();
      if (creating.kind === "file") {
        onOpenFile(rel);
        if (/\.(sv|v|vhd|vhdl)$/i.test(rel)) setMsg(`${rel} is not in the build yet: edit it, then “Add to project”.`);
      }
    } catch (e) { setMsg((e as Error).message); }
  };
  const startCreate = (dir: string, kind: "file" | "folder") => { setName(""); setCreating({ dir, kind }); if (dir) setOpen((o) => ({ ...o, [dir]: true })); };
  const dirOf = (e: WorkspaceEntry | null) => (!e ? "" : e.dir ? e.path : e.path.includes("/") ? e.path.slice(0, e.path.lastIndexOf("/")) : "");
  const hdlUnder = (dir: string) => (ws?.not_in_project ?? []).filter((p) => !dir || p.startsWith(dir + "/"));

  if (err) return <div className="err">{err}</div>;
  if (!ws) return <div className="empty">loading…</div>;

  const row = (e: WorkspaceEntry, depth: number): JSX.Element => {
    const leaf = e.path.split("/").pop();
    const pad = { paddingLeft: 8 + depth * 12 };
    if (e.dir) {
      const isOpen = open[e.path] !== false;   // folders start open (VS Code remembers what you closed)
      return (
        <div key={e.path}>
          <div className="ws-row dir" style={pad} data-testid={`ws-dir-${e.path}`} onClick={() => setOpen((o) => ({ ...o, [e.path]: !isOpen }))}
               onContextMenu={(ev) => { ev.preventDefault(); setMenu({ e, x: ev.clientX, y: ev.clientY }); }}>
            <span className="tw">{isOpen ? "▾" : "▸"}</span> {leaf}
            {e.catalog && <span className="tag" title="IP catalog of the project">IP catalog</span>}
            {e.include_dir && <span className="tag" title="include directory">incdir</span>}
          </div>
          {isOpen && <>{creating?.dir === e.path && newRow(depth + 1)}{(kids[e.path] ?? []).map((k) => row(k, depth + 1))}</>}
        </div>
      );
    }
    const state = e.in_project ? "in" : e.compiled ? "via" : e.kind === "hdl" ? "out" : "";
    const tag = e.kind === "hdl" ? (/\.vhdl?$/i.test(e.path) ? "VHDL" : /\.v$/i.test(e.path) ? "V" : "SV") : e.kind === "include" ? "INC" : e.kind === "filelist" ? ".f" : e.kind === "yaml" ? "YML" : "";
    return (
      <div key={e.path} className={`ws-row file ${state} ${active === e.path ? "sel" : ""}`} style={pad} data-testid={`file-${e.path}`}
           title={state === "in" ? "listed in project.yaml" : state === "via" ? "compiled (listed through a filelist)" : state === "out" ? "NOT in the build: right-click → Add to project" : e.path}
           onClick={() => onOpenFile(e.path)} onContextMenu={(ev) => { ev.preventDefault(); setMenu({ e, x: ev.clientX, y: ev.clientY }); }}>
        {tag && <span className={`lang ${tag === "VHDL" ? "vhdl" : tag === "V" ? "v" : tag === "SV" ? "sv" : "other"}`}>{tag}</span>} <span className="nm">{leaf}</span>
        {state === "out" && !readOnly && <button className="ws-add" data-testid={`ws-add-${e.path}`} title="Add to the project (reviewed change set)"
                                                   onClick={(ev) => { ev.stopPropagation(); addToProject([e.path]); }}>＋ project</button>}
        {state === "via" && <span className="tag">via .f</span>}
      </div>
    );
  };
  const newRow = (depth: number) => (
    <div className="ws-row" style={{ paddingLeft: 8 + depth * 12 }} key="__new">
      <span className="tw">{creating?.kind === "folder" ? "▸" : "·"}</span>
      <input ref={input} data-testid="ws-new-name" className="ws-input" value={name} placeholder={creating?.kind === "folder" ? "folder name" : "file name, e.g. my_block.sv"}
             onChange={(ev) => setName(ev.target.value)} onBlur={() => { if (!name.trim()) setCreating(null); }}
             onKeyDown={(ev) => { if (ev.key === "Enter") create(); if (ev.key === "Escape") setCreating(null); }} />
    </div>
  );
  const m = menu?.e ?? null;
  return (
    <div data-testid="explorer" className="ws" onContextMenu={(ev) => { if (ev.target === ev.currentTarget) { ev.preventDefault(); setMenu({ e: null, x: ev.clientX, y: ev.clientY }); } }}>
      <div className="ws-bar">
        <span className="small" title={ws.root}><b>{ws.root.split("/").pop()}</b> <span className="muted" data-testid="ws-count">
          {ws.entries.filter((x) => x.in_project || x.compiled).length} file(s) in the build</span></span>
        <span className="ws-tools">
          <button title="New file" data-testid="ws-new-file" disabled={readOnly} onClick={() => startCreate(dirOf(ws.entries.find((x) => x.path === active) ?? null), "file")}>+ File</button>
          <button title="New folder" data-testid="ws-new-folder" disabled={readOnly} onClick={() => startCreate(dirOf(ws.entries.find((x) => x.path === active) ?? null), "folder")}>+ Folder</button>
          <button title="Refresh" data-testid="ws-refresh" onClick={load}>↻</button>
        </span>
      </div>
      {ws.manifest_changed && (
        <div className="xnote warn small" data-testid="ws-manifest-changed">project.yaml changed since the last build.
          <button className="primary" onClick={onBuild}>Build &amp; Check</button></div>)}
      {ws.not_in_project.length > 0 && !readOnly && (
        <div className="xnote small" data-testid="ws-not-in-project">{ws.not_in_project.length} HDL file(s) are not in the build.
          <button onClick={() => addToProject(ws.not_in_project)}>Add all to project…</button></div>)}
      {msg && <div className="xnote small">{msg} <button onClick={() => setMsg(null)}>✕</button></div>}
      <label className="chk small" style={{ padding: "2px 10px" }}><input type="checkbox" checked={onlyProject} onChange={(e) => setOnlyProject(e.target.checked)} /> only files of the build</label>
      {creating?.dir === "" && newRow(0)}
      {(kids[""] ?? []).map((e) => row(e, 0))}
      {ws.truncated && <div className="muted small" style={{ padding: 8 }}>… listing truncated (very large folder)</div>}
      {menu && (
        <div className="ctxmenu" style={{ left: menu.x, top: menu.y }} data-testid="ws-menu" onClick={(ev) => ev.stopPropagation()}>
          {m && !m.dir && <div className="cm-item" onClick={() => { setMenu(null); onOpenFile(m.path); }}>Open</div>}
          {!readOnly && <>
            <div className="cm-item" data-testid="ws-mi-new-file" onClick={() => { setMenu(null); startCreate(dirOf(m), "file"); }}>New File…</div>
            <div className="cm-item" data-testid="ws-mi-new-folder" onClick={() => { setMenu(null); startCreate(dirOf(m), "folder"); }}>New Folder…</div>
            {m && !m.dir && m.kind === "hdl" && !m.in_project && !m.compiled &&
              <div className="cm-item" data-testid="ws-mi-add" onClick={() => { setMenu(null); addToProject([m.path]); }}>Add to project…</div>}
            {m && !m.dir && m.in_project &&
              <div className="cm-item" data-testid="ws-mi-remove" onClick={() => { setMenu(null); removeFromProject([m.path]); }}>Remove from project… (keep the file)</div>}
            {m?.dir && hdlUnder(m.path).length > 0 &&
              <div className="cm-item" onClick={() => { setMenu(null); addToProject(hdlUnder(m.path)); }}>Add {hdlUnder(m.path).length} HDL file(s) under here to project…</div>}
            {m?.dir && !m.catalog &&
              <div className="cm-item" data-testid="ws-mi-catalog" onClick={() => { setMenu(null); addCatalog(m.path); }}>Register as IP catalog…</div>}
          </>}
          {m && <div className="cm-item" onClick={() => { setMenu(null); navigator.clipboard?.writeText(m.path); }}>Copy path</div>}
        </div>)}
    </div>
  );
}
