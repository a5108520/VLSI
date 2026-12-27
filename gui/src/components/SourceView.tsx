import { useEffect, useRef, useState } from "react";
import Editor, { type OnMount } from "@monaco-editor/react";
import { api } from "../api";
import "../monacoSetup";
import type { FileText, SourceRef } from "../types";
import { PlanView, usePlan } from "./ConnectPanel";
import { bindModelPath, clearLint, expandSnippet, installAutoClose, installLintFix, ipInstanceSnippet, libraryFor, scopeAt, showLint, type LintItem } from "../editorIntel";
import type { IpSummary } from "../types";

/** What the RTL editor's right-click can do with the elaborated objects under the cursor (one per instance of the module). */
export interface RtlActions {
  onTrace?: (endpoint: string, direction: "drivers" | "loads" | "both") => void;
  onShowInSchematic?: (path: string, kind: string) => void;
  onShowInLogic?: (instance: string) => void;
  onInspect?: (path: string, kind: string) => void;
  onConnect?: (port: string) => void;
}

/* eslint-disable @typescript-eslint/no-explicit-any */
export default function SourceView({ source, onApplied, readOnlyView, onNavigate, actions, theme, onDirtyChange, onShowInLogic }: {
  source: SourceRef | null;
  onApplied: () => void;
  readOnlyView?: boolean;
  onNavigate: (s: SourceRef) => void;
  actions?: RtlActions;
  theme?: "dark" | "light";
  onDirtyChange?: (dirty: boolean) => void;
  onShowInLogic?: (inst: string) => void;
}) {
  const [pick, setPick] = useState<{ title: string; objects: string[]; total: number; run: (p: string) => void } | null>(null);
  const act = useRef(actions); act.current = actions;
  const showLogicRef = useRef(onShowInLogic); showLogicRef.current = onShowInLogic;
  const dirtyCbRef = useRef(onDirtyChange); dirtyCbRef.current = onDirtyChange;
  const [file, setFile] = useState<FileText | null>(null);
  const [wsFile, setWsFile] = useState<{ sha256: string; in_build: boolean } | null>(null);   // a workspace file (not compiled)
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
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
  const handlers = useRef<{ def: () => void; refs: () => void; ren: () => void; obj: (what: string) => void; save: () => void }>({ def: () => {}, refs: () => {}, ren: () => {}, obj: () => {}, save: () => {} });
  const ed = useRef<Parameters<OnMount>[0] | null>(null);
  const monRef = useRef<any>(null);
  const editingRef = useRef(false); editingRef.current = editing;
  const lastCompile = useRef<LintItem[]>([]);
  const lintSeq = useRef(0);
  const [lint, setLint] = useState<{ busy: boolean; errors: number; warnings: number; hints: number; other: number; compiled: boolean | null; reason?: string } | null>(null);
  const [ips, setIps] = useState<IpSummary[]>([]);
  const [ipNote, setIpNote] = useState<string | null>(null);
  const decos = useRef<string[]>([]);
  useEffect(() => {
    if (!source) return;
    setErr(null);
    setWsFile(null); setSaveMsg(null);
    api.file(source.rel_path).then((f) => { setFile(f); setText(f.text); }).catch((e) => {
      // not a compiled source: show it from the project tree (a new file, one outside the build, project.yaml ...)
      api.wsText(source.rel_path).then((w) => {
        setWsFile({ sha256: w.sha256, in_build: w.in_build });
        const editable = !w.in_build && w.rel_path !== "project.yaml";
        setFile({ rel_path: w.rel_path, text: w.text, language: w.language, stale: w.in_build, origin: "WORKSPACE", writable: editable });
        setText(w.text);
      }).catch(() => setErr(e.message));
    });
  }, [source?.rel_path, reloadKey]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setEditing(false); setReview(false); P.reset(); }, [source?.rel_path]);  // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = !!file && text !== file.text;
  useEffect(() => { dirtyCbRef.current?.(dirty); }, [dirty]);
  useEffect(() => () => { dirtyCbRef.current?.(false); }, []);
  const hdl = !!source && /\.(sv|svh|v|vh)$/i.test(source.rel_path);
  useEffect(() => { if (editing && hdl && ips.length === 0) api.ipList().then((r) => setIps(r.ips)).catch(() => {}); }, [editing, hdl]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!editing) setIpNote(null); }, [editing]);
  // live checking while editing: lint hints after a short pause, the compile of the buffer after a longer one
  useEffect(() => {
    const model = ed.current?.getModel(), m = monRef.current;
    if (!model || !m) return;
    if (!editing || !hdl || !source) { clearLint(m, model); lastCompile.current = []; setLint(null); return; }
    const seq = ++lintSeq.current, rel = source.rel_path, body = text;
    const summary = (compile: LintItem[], hints: LintItem[], extra: Partial<NonNullable<typeof lint>>) => setLint((prev) => ({
      busy: false, other: 0, compiled: null, ...(prev ?? {}), ...extra,
      errors: compile.filter((x) => x.severity === "error").length, warnings: compile.filter((x) => x.severity !== "error").length, hints: hints.length }));
    const t1 = setTimeout(() => api.editorLint(rel, body, false).then((r) => {
      if (seq !== lintSeq.current) return;
      showLint(m, model, [...lastCompile.current, ...r.hints]);
      summary(lastCompile.current, r.hints, { busy: !wsFile });
    }).catch(() => {}), 350);
    const t2 = wsFile ? undefined : setTimeout(() => api.editorLint(rel, body, true).then((r) => {
      if (seq !== lintSeq.current) return;
      lastCompile.current = r.diagnostics;
      showLint(m, model, [...r.diagnostics, ...r.hints]);
      summary(r.diagnostics, r.hints, { busy: false, compiled: r.compiled, other: r.other_files ?? 0, reason: r.reason });
    }).catch((err) => { if (seq === lintSeq.current) setLint((l) => ({ ...(l ?? { errors: 0, warnings: 0, hints: 0, other: 0, compiled: null }), busy: false, reason: err.message })); }), 1400);
    return () => { clearTimeout(t1); if (t2) clearTimeout(t2); };
  }, [text, editing, source?.rel_path]);  // eslint-disable-line react-hooks/exhaustive-deps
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
    // right-click -> the elaborated object(s) of the symbol: trace, show in the schematic, properties, connect
    obj: async (what: string) => {
      const r = await symbolAtCursor(); if (!r) return;
      const kind: string = r.symbol.kind, objs: string[] = r.objects ?? [];
      const a = act.current ?? {};
      const isNet = kind === "port" || kind === "signal";
      if ((what.startsWith("trace") || what === "connect") && !isNet) { setNavMsg(`${kind} ${r.symbol.name}: trace / connect work on ports and signals`); return; }
      if (!objs.length) { setNavMsg(`${kind} ${r.symbol.name}: module ${r.symbol.module} is not elaborated (no instance)`); return; }
      const run = (p: string) => {
        if (what === "trace-drivers") a.onTrace?.(p, "drivers");
        else if (what === "trace-loads") a.onTrace?.(p, "loads");
        else if (what === "trace-both") a.onTrace?.(p, "both");
        else if (what === "show") a.onShowInSchematic?.(p, kind);
        else if (what === "logic") {
          const inst = kind === "instance" || kind === "module" ? p : (p.includes(".") ? p.slice(0, p.lastIndexOf(".")) : p);
          (a.onShowInLogic ?? showLogicRef.current)?.(inst);
        }
        else if (what === "inspect") a.onInspect?.(p, kind);
        else if (what === "connect") a.onConnect?.(p);
      };
      if (objs.length === 1) run(objs[0]);
      else setPick({ title: `${r.symbol.name} (${kind} of ${r.symbol.module}) exists in ${r.objects_total} instance(s): which one?`, objects: objs, total: r.objects_total, run });
    },
    save: () => {
      if (!editing || !dirty || !source) return;
      if (wsFile) {
        api.wsSave(source.rel_path, text, wsFile.sha256).then(() => {
          setSaveMsg("Saved (not in the build)."); setEditing(false); setReloadKey((n) => n + 1);
        }).catch((e) => setSaveMsg(e.message));
      } else if (!P.busy) {
        setReview(true);
        P.preview([{ operation: "edit_file", file: source.rel_path, new_text: text }]);
      }
    },
  };
  const canEdit = !!file?.writable && !readOnlyView && !file?.stale;
  const monTheme = (theme ?? (document.documentElement.dataset.theme === "light" ? "light" : "dark")) === "light" ? "socb-light" : "socb-midnight";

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
    <div className="source" data-testid="source-view"
         onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s") { e.preventDefault(); handlers.current.save(); } }}>
      <div className="source-bar">
        <code data-testid="source-loc">{source.rel_path}:{source.start_line}:{source.start_col}</code>
        <span className="muted">{wsFile ? (wsFile.in_build ? "in the build, not compiled yet: Build & Check" : "workspace file · not in the build") : source.origin}</span>
        {saveMsg && <span className="badge" data-testid="src-ws-msg">{saveMsg}</span>}
        {source.stale && <span className="badge warning">file changed since compile</span>}
        {!editing && <button data-testid="src-edit" disabled={!canEdit} onClick={() => setEditing(true)}
          title={canEdit ? "Edit this file as text; saving is validated first" : readOnlyView ? "read-only: older snapshot" : file?.stale ? "the file changed on disk: Build & Check first" : "generated, vendor or read-only file"}>Edit</button>}
        {editing && <>
          {wsFile ? <button className="primary" data-testid="src-save-ws" disabled={!dirty}
              title="This file is not part of the build: it is saved as is (add it to the project from the Explorer)"
              onClick={() => api.wsSave(source.rel_path, text, wsFile.sha256).then(() => { setSaveMsg("Saved (not in the build)."); setEditing(false); setReloadKey((n) => n + 1); })
                .catch((e) => setSaveMsg(e.message))}>Save</button>
            : <button className="primary" data-testid="src-save" disabled={!dirty || P.busy} onClick={() => { setReview(true); P.preview([{ operation: "edit_file", file: source.rel_path, new_text: text }]); }}>Validate &amp; Review…</button>}
          {(file?.language ?? "systemverilog") !== "yaml" && (file?.language ?? "systemverilog") !== "plaintext" &&
            <select data-testid="src-insert" value="" title="Insert a common block at the cursor (uses this module's clock / reset), or an IP of the catalog; blocks are also offered while typing (Ctrl+Space)"
                    onChange={async (e) => {
                      const v = e.target.value; const editor = ed.current;
                      if (!v || !editor) return;
                      const pos = editor.getPosition(); const uri = editor.getModel()?.uri.toString() ?? ""; const line = pos?.lineNumber ?? 1;
                      let body: string;
                      if (v.startsWith("ip:")) {
                        const [name, version] = v.slice(3).split("@");
                        const d = await api.ipGet(name, version);
                        const r = await ipInstanceSnippet(uri, line, d.manifest as any);
                        body = r.body;
                        setIpNote(r.inBuild ? null : `${d.manifest.module} (IP ${name} ${version}) is not in the build: its files are not compiled yet, so the check reports an unknown module. To place an IP with its files, drag it from the IP catalog onto the schematic instead (or add its files to project.yaml).`);
                      } else {
                        const sn = libraryFor(source.rel_path).find((x) => x.label === v);
                        if (!sn) return;
                        body = expandSnippet(sn, await scopeAt(uri, line));
                      }
                      editor.focus(); (editor.getContribution("snippetController2") as any)?.insert(body);
                    }}>
              <option value="">Insert block…</option>
              {[...new Set(libraryFor(source.rel_path).map((x) => x.group))].map((g) => (
                <optgroup key={g} label={g}>{libraryFor(source.rel_path).filter((x) => x.group === g).map((x) =>
                  <option key={x.label} value={x.label} title={x.doc}>{x.label} — {x.doc}</option>)}</optgroup>))}
              {ips.length > 0 && file?.language !== "vhdl" && <optgroup label="IP from the catalog">{ips.map((r) =>
                <option key={`${r.name}@${r.version}`} value={`ip:${r.name}@${r.version}`}>{r.name} {r.version} — {r.description || r.module}</option>)}</optgroup>}
            </select>}
          {editing && hdl && lint && (
            <button className={`lint-chip ${lint.errors ? "bad" : lint.warnings || lint.hints ? "warn" : "ok"}`} data-testid="src-lint"
                    title="Live checking of this buffer: compile errors / warnings and lint hints. Hover a squiggle; Ctrl+. applies a quick fix. Click: next problem (F8)"
                    onClick={() => { ed.current?.focus(); ed.current?.trigger("lint", "editor.action.marker.next", null); }}>
              {lint.busy ? "checking… " : ""}{lint.errors ? `${lint.errors} error(s)` : lint.compiled ? "✓ compiles" : lint.busy ? "" : "not compiled"}
              {lint.warnings ? ` · ${lint.warnings} warning(s)` : ""}{lint.hints ? ` · ${lint.hints} hint(s)` : ""}
              {lint.other ? ` · ${lint.other} error(s) in other files` : ""}{lint.reason ? ` · ${lint.reason}` : ""}
            </button>)}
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
      {pick && (
        <div className="xmodal-bg" onClick={() => setPick(null)}>
          <div className="xmodal dlg" data-testid="rtl-pick" onClick={(e) => e.stopPropagation()}>
            <div className="dlg-head"><h4>{pick.title}</h4><button onClick={() => setPick(null)}>✕</button></div>
            <div className="pick-list">{pick.objects.map((o) => (
              <div key={o} className="refrow" data-testid={`rtl-pick-${o}`} onClick={() => { setPick(null); pick.run(o); }}><code>{o}</code></div>))}
              {pick.total > pick.objects.length && <div className="muted small">… {pick.total - pick.objects.length} more</div>}</div>
          </div>
        </div>)}
      {ipNote && editing && <div className="xnote warn" data-testid="src-ip-note">{ipNote} <button onClick={() => setIpNote(null)}>✕</button></div>}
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
        <Editor height="100%" language={file?.language === "vhdl" ? "vhdl" : file?.language === "yaml" ? "yaml" : file?.language === "plaintext" ? "plaintext" : "systemverilog"} value={text} theme={monTheme} onChange={(v) => setText(v ?? "")}
                options={{ readOnly: !editing, minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 12,
                           quickSuggestions: { other: true, comments: false, strings: false }, suggestOnTriggerCharacters: true,
                           tabCompletion: "on", acceptSuggestionOnEnter: "smart", snippetSuggestions: "inline", wordBasedSuggestions: "off",
                           folding: true, bracketPairColorization: { enabled: true }, guides: { bracketPairs: true, indentation: true },
                           autoClosingBrackets: "languageDefined", formatOnPaste: false, multiCursorModifier: "alt", renderWhitespace: "selection" }}
                onMount={(e, mon) => {
                  ed.current = e; monRef.current = mon; reveal(); (window as any).__svEditor = e; (window as any).__monaco = mon;
                  installAutoClose(e, mon, () => editingRef.current);
                  installLintFix(e, mon);
                  e.addCommand(mon.KeyMod.CtrlCmd | mon.KeyCode.KeyS, () => { handlers.current.save(); });
                  const act = (id: string, label: string, keys: number[], fn: () => void) =>
                    e.addAction({ id, label, keybindings: keys, contextMenuGroupId: "navigation", run: () => fn() });
                  act("sv.def", "Go to Definition", [mon.KeyCode.F12], () => handlers.current.def());
                  act("sv.refs", "Find References", [mon.KeyMod.Shift | mon.KeyCode.F12], () => handlers.current.refs());
                  act("sv.rename", "Rename Signal…", [mon.KeyCode.F2], () => handlers.current.ren());
                  if (source) bindModelPath(e.getModel()?.uri.toString() ?? "", source.rel_path);
                  // design actions on the elaborated object under the cursor (their own context-menu group)
                  const dact = (id: string, label: string, what: string, order: number, keys: number[] = []) =>
                    e.addAction({ id, label, keybindings: keys, contextMenuGroupId: "1_design", contextMenuOrder: order, run: () => handlers.current.obj(what) });
                  dact("sb.show", "Show in Schematic", "show", 1, [mon.KeyMod.Alt | mon.KeyCode.KeyS]);
                  dact("sb.logic", "Show in Logic Detail", "logic", 2);
                  dact("sb.inspect", "Properties", "inspect", 3);
                  dact("sb.trace.drivers", "Trace Drivers", "trace-drivers", 4, [mon.KeyMod.Alt | mon.KeyCode.KeyD]);
                  dact("sb.trace.loads", "Trace Loads", "trace-loads", 5, [mon.KeyMod.Alt | mon.KeyCode.KeyL]);
                  dact("sb.trace.both", "Trace Drivers and Loads", "trace-both", 6);
                  dact("sb.connect", "Connect…", "connect", 7);
                  e.onMouseDown((ev) => { if ((ev.event.ctrlKey || ev.event.metaKey) && ev.target.position) { e.setPosition(ev.target.position); handlers.current.def(); } });
                }} />
      </div>
    </div>
  );
}
