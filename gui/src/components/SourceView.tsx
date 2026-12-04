import { useEffect, useRef, useState } from "react";
import Editor, { type OnMount } from "@monaco-editor/react";
import { api } from "../api";
import "../monacoSetup";
import type { FileText, SourceRef } from "../types";
import { PlanView, usePlan } from "./ConnectPanel";

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function SourceView({ source, onApplied, readOnlyView, onNavigate }: { source: SourceRef | null; onApplied: () => void; readOnlyView?: boolean; onNavigate: (s: SourceRef) => void }) {
  const [file, setFile] = useState<FileText | null>(null);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [review, setReview] = useState(false);
  const P = usePlan(() => { setReview(false); setEditing(false); onApplied(); setReloadKey((n) => n + 1); });
  const [reloadKey, setReloadKey] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [nav, setNav] = useState<any | null>(null);            // result of Find References
  const [navMsg, setNavMsg] = useState<string | null>(null);
  const back = useRef<SourceRef[]>([]);
  const [canBack, setCanBack] = useState(false);
  const [rename, setRename] = useState<{ module: string; name: string } | null>(null);
  const [newName, setNewName] = useState("");
  const PR = usePlan(() => { setRename(null); setNav(null); onApplied(); setReloadKey((n) => n + 1); });
  const handlers = useRef<{ def: () => void; refs: () => void; ren: () => void }>({ def: () => {}, refs: () => {}, ren: () => {} });
  const ed = useRef<Parameters<OnMount>[0] | null>(null);
  const decos = useRef<string[]>([]);
  useEffect(() => {
    if (!source) return;
    setErr(null);
    api.file(source.rel_path).then((f) => { setFile(f); setText(f.text); }).catch((e) => setErr(e.message));
  }, [source?.rel_path, reloadKey]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setEditing(false); setReview(false); P.reset(); }, [source?.rel_path]);  // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = !!file && text !== file.text;
  useEffect(() => { setNav(null); setNavMsg(null); }, [source?.rel_path]);
  const symbolAtCursor = async (): Promise<any | null> => {
    const pos = ed.current?.getPosition();
    if (!pos || !source) return null;
    if (dirty || file?.stale) { setNavMsg(dirty ? "Navigation uses the compiled text: validate and save, or revert, your edits first." : "The file changed on disk: Build & Check first."); return null; }
    try { setNavMsg(null); return await api.symbol(source.rel_path, pos.lineNumber, pos.column); }
    catch (e: any) { setNavMsg(e.message); return null; }
  };
  const asRef = (l: any, object = ""): SourceRef => ({ object, rel_path: l.rel_path, start_line: l.line, start_col: l.col, end_line: l.end_line, end_col: l.end_col, origin: "DIRECT_SOURCE", text: "", stale: false });
  const goto = (l: any) => { if (source) { back.current.push(source); setCanBack(true); } onNavigate(asRef(l)); };
  handlers.current = {
    def: async () => { const r = await symbolAtCursor(); if (!r) return; setNav(null); if (r.declaration) goto(r.declaration); else setNavMsg(`${r.symbol.kind} ${r.symbol.name}: no declaration is recorded`); },
    refs: async () => { const r = await symbolAtCursor(); if (r) setNav(r); },
    ren: async () => {
      const r = await symbolAtCursor(); if (!r) return;
      if (!r.rename.supported) { setNav(null); setNavMsg(`Cannot rename ${r.symbol.kind} ${r.symbol.name}: ${r.rename.reason}`); return; }
      setRename({ module: r.rename.module, name: r.rename.name }); setNewName(r.rename.name); PR.reset();
    },
  };
  const canEdit = !!file?.writable && !readOnlyView && !file?.stale;

  const reveal = () => {
    const e = ed.current;
    if (!e || !source || !file) return;
    const range = { startLineNumber: source.start_line, startColumn: source.start_col,
                    endLineNumber: source.end_line, endColumn: source.end_col };
    decos.current = e.deltaDecorations(decos.current, [
      { range: { ...range, startColumn: 1, endColumn: 1 }, options: { isWholeLine: true, className: "src-line" } },
      { range, options: { inlineClassName: "src-range" } },
    ]);
    e.revealLineInCenter(source.start_line);
  };
  useEffect(reveal, [source, file]);  // eslint-disable-line react-hooks/exhaustive-deps

  if (!source) return <div className="empty">Select an object and press “Open RTL”, or click a finding.</div>;
  if (err) return <div className="err">{err}</div>;
  return (
    <div className="source" data-testid="source-view">
      <div className="source-bar">
        <code data-testid="source-loc">{source.rel_path}:{source.start_line}:{source.start_col}</code>
        <span className="muted">{source.origin}</span>
        {source.stale && <span className="badge warning">file changed since compile</span>}
        {!editing && <button data-testid="src-edit" disabled={!canEdit} onClick={() => setEditing(true)}
          title={canEdit ? "Edit this file as text; saving is validated first" : readOnlyView ? "read-only: older snapshot" : file?.stale ? "the file changed on disk: Build & Check first" : "generated, vendor or read-only file"}>Edit</button>}
        {editing && <>
          <button className="primary" data-testid="src-save" disabled={!dirty || P.busy} onClick={() => { setReview(true); P.preview([{ operation: "edit_file", file: source.rel_path, new_text: text }]); }}>Validate &amp; Review…</button>
          <button data-testid="src-revert" onClick={() => { setText(file?.text ?? ""); setEditing(false); setReview(false); P.reset(); }}>Revert</button>
          {dirty && <span className="badge warning" data-testid="src-dirty">unsaved edits are not part of the design, schematic or trace</span>}
        </>}
        <span className="navbtns">
          <button data-testid="nav-back" disabled={!canBack} title="Back to the previous location" onClick={() => { const p = back.current.pop(); setCanBack(back.current.length > 0); if (p) onNavigate(p); }}>◀</button>
          <button data-testid="nav-def" title="Go to Definition (F12, Ctrl+click)" onClick={() => handlers.current.def()}>Definition</button>
          <button data-testid="nav-refs" title="Find References (Shift+F12)" onClick={() => handlers.current.refs()}>References</button>
          <button data-testid="nav-rename" disabled={readOnlyView || !file?.writable} title="Rename the signal at the cursor (F2): validated, all references" onClick={() => handlers.current.ren()}>Rename…</button>
        </span>
        <code className="snippet" data-testid="source-snippet">{source.text.split("\n")[0].slice(0, 120)}</code>
      </div>
      {navMsg && <div className="xnote warn small" data-testid="nav-msg">{navMsg} <button onClick={() => setNavMsg(null)}>✕</button></div>}
      {nav && (
        <div className="refs" data-testid="refs-panel">
          <div className="refs-head"><b>{nav.symbol.kind} {nav.symbol.name}</b> <span className="muted">in {nav.symbol.module} · {nav.references.length} reference(s)</span>
            <button onClick={() => setNav(null)}>✕</button></div>
          {nav.declaration && <div className="refrow" data-testid="ref-decl" onClick={() => goto(nav.declaration)}><span className="badge">declaration</span> <code>{nav.declaration.rel_path}:{nav.declaration.line}</code></div>}
          {nav.references.map((r: any, i: number) => (
            <div className="refrow" key={i} data-testid={`ref-${i}`} onClick={() => goto(r)}><span className="badge">{r.role}</span> <code>{r.rel_path}:{r.line}:{r.col}</code></div>))}
        </div>)}
      {rename && (
        <div className="xmodal-bg" onClick={() => setRename(null)}>
          <div className="xmodal dlg" data-testid="rename-dlg" onClick={(e) => e.stopPropagation()}>
            <div className="dlg-head"><h4>Rename signal <code>{rename.name}</code> in {rename.module}</h4><button onClick={() => setRename(null)}>✕</button></div>
            <div className="muted dlg-sub">The declaration and every reference are changed in one validated plan. Hierarchical references, implicit .name / .* connections and unelaborated generate branches block it.</div>
            <div className="xrow"><label>New name:</label><input data-testid="rename-name" value={newName} onChange={(e) => setNewName(e.target.value)} />
              <button className="primary" data-testid="rename-preview" disabled={PR.busy || !newName || newName === rename.name}
                onClick={() => PR.preview([{ operation: "rename_local_signal", module: rename.module, old_name: rename.name, new_name: newName }])}>Preview RTL…</button></div>
            {PR.err && <div className="err">{PR.err}</div>}
            {PR.plan && <PlanView plan={PR.plan} busy={PR.busy} onApply={PR.apply} />}
          </div>
        </div>)}
      {review && (
        <div className="xmodal-bg" onClick={() => setReview(false)}>
          <div className="xmodal dlg" data-testid="src-review" onClick={(e) => e.stopPropagation()}>
            <div className="dlg-head"><h4>Validated save — {source.rel_path}</h4><button onClick={() => setReview(false)}>✕</button></div>
            <div className="muted dlg-sub">The edit is compiled in a temporary copy first. Compile or elaboration errors block it; new findings are reported. The file is written only on Apply.</div>
            {P.busy && !P.plan && <div className="muted">validating…</div>}
            {P.err && <div className="err" data-testid="src-error">{P.err}</div>}
            {P.done && <div className="xnote ok">{P.done}</div>}
            {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />}
          </div>
        </div>
      )}
      <div className="editor">
        <Editor height="100%" language={file?.language === "vhdl" ? "vhdl" : "systemverilog"} value={text} theme={document.documentElement.dataset.theme === "dark" ? "vs-dark" : "vs"} onChange={(v) => setText(v ?? "")}
                options={{ readOnly: !editing, minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 12 }}
                onMount={(e, mon) => {
                  ed.current = e; reveal(); (window as any).__svEditor = e;
                  const act = (id: string, label: string, keys: number[], fn: () => void) =>
                    e.addAction({ id, label, keybindings: keys, contextMenuGroupId: "navigation", run: () => fn() });
                  act("sv.def", "Go to Definition", [mon.KeyCode.F12], () => handlers.current.def());
                  act("sv.refs", "Find References", [mon.KeyMod.Shift | mon.KeyCode.F12], () => handlers.current.refs());
                  act("sv.rename", "Rename Signal…", [mon.KeyCode.F2], () => handlers.current.ren());
                  e.onMouseDown((ev) => { if ((ev.event.ctrlKey || ev.event.metaKey) && ev.target.position) { e.setPosition(ev.target.position); handlers.current.def(); } });
                }} />
      </div>
    </div>
  );
}
