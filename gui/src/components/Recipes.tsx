import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { describe, type Op } from "./ChangeSet";

/* Recipes: saved semantic change sets (recipes/*.yaml next to project.yaml), replayed on a new delivery of the design.
   Each step is planned on the CURRENT design, validated in a temporary copy and applied only when it validates. */
/* eslint-disable @typescript-eslint/no-explicit-any */

export interface RecipeRow { name: string; description?: string; steps?: number; uses?: string[]; error?: string; file: string; auto_apply?: boolean }
export interface Recipe { name: string; description: string; variables: Record<string, any>; steps: { title: string; operations: Op[]; note?: string }[]; uses: string[]; file: string; auto_apply: boolean; external?: boolean }
export interface Browse { path: string; parent: string | null; dirs: { name: string; path: string }[]; files: { name: string; path: string; recipe?: string; steps?: number; description?: string; error?: string }[] }

const RECENT = "socbuilder.recentRecipeFiles";
const recentFiles = (): string[] => { try { return JSON.parse(localStorage.getItem(RECENT) ?? "[]"); } catch { return []; } };
const rememberFile = (p: string) => localStorage.setItem(RECENT, JSON.stringify([p, ...recentFiles().filter((x) => x !== p)].slice(0, 8)));
export interface StepResult { index: number; title: string; status: string; plan_id: string | null; reason: string; files: string[]; snapshot: string | null }

const STATUS_HELP: Record<string, string> = {
  APPLIED: "validated and written; the design was rebuilt before the next step",
  VALIDATED: "validated in a temporary copy, nothing written (dry run)",
  ALREADY_DONE: "the design already has this change: skipped",
  REJECTED: "the plan was refused on the current design (the reason says what changed)",
  FAILED: "validation failed in the temporary copy",
  SKIPPED: "not run",
  ERROR: "could not be planned",
};

export function RecipesPanel({ onApplied, onLoadOps, readOnly }: { onApplied: () => void; onLoadOps: (ops: Op[]) => void; readOnly?: boolean }) {
  const [rows, setRows] = useState<RecipeRow[]>([]);
  const [dir, setDir] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [ext, setExt] = useState<string | null>(null);      // a recipe file opened from another folder
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.recipes().then((r) => { setRows(r.recipes); setDir(r.dir); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);
  return (
    <div className="recipes" data-testid="recipes">
      <div className="muted small" style={{ padding: "4px 10px" }}>
        Saved change sets you can replay when a new version of the original design arrives. Each step is re-planned on the
        current design, validated, and applied only if it validates. Files: <code>{dir || "recipes/"}</code></div>
      <div className="xrow" style={{ padding: "0 10px" }}>
        <button data-testid="rc-new" disabled={readOnly} onClick={() => setSaving((v) => !v)}>{saving ? "Cancel" : "+ New recipe from History…"}</button>
        <button data-testid="rc-open-file" title="Open a recipe .yaml from another folder (a team folder, another project)"
                onClick={() => setPicking((v) => !v)}>{picking ? "Close" : "Open recipe file…"}</button>
        <button title="Reload the recipes folder" onClick={load}>↻</button>
      </div>
      {saving && <SaveFromHistory onSaved={(n) => { setSaving(false); load(); setOpen(n); }} />}
      {picking && <OpenRecipeFile start={dir ? dir.replace(/\/recipes$/, "") : ""} onOpen={(p) => { rememberFile(p); setExt(p); setPicking(false); setOpen(null); }} />}
      {ext && <div className="card-row rc-row sel" data-testid="rc-ext">
        <div><b>Opened file</b> <code className="small">{ext}</code>
          <button className="small" title="Close this file" style={{ marginLeft: 6 }} onClick={() => setExt(null)}>✕</button></div>
        <RecipeDetail key={ext} path={ext} readOnly={readOnly} onApplied={onApplied} onLoadOps={onLoadOps}
          onDeleted={() => setExt(null)} onImported={(n) => { setExt(null); load(); setOpen(n); }} />
      </div>}
      {err && <div className="err">{err}</div>}
      {!rows.length && !saving && <div className="empty" data-testid="rc-empty">No recipe yet. Apply changes, then “New recipe from History…”, or
        “Save as recipe…” in the Change set.</div>}
      {rows.map((r) => (
        <div key={r.name} className={`card-row rc-row${open === r.name ? " sel" : ""}`} data-testid={`rc-${r.name}`}>
          <div onClick={() => setOpen(open === r.name ? null : r.name)} style={{ cursor: "pointer" }}>
            <span className="twisty">{open === r.name ? "▾" : "▸"}</span> <b>{r.name}</b>
            {r.auto_apply && <span className="rc-auto-badge" title="socbuilder recipe run applies it without --yes">auto-apply</span>}
            {r.error ? <span className="err small"> {r.error}</span> : <span className="muted small"> {r.steps} step{r.steps === 1 ? "" : "s"}{r.uses?.length ? ` · variables: ${r.uses.join(", ")}` : ""}</span>}
            {r.description && <div className="muted small">{r.description}</div>}
          </div>
          {open === r.name && !r.error && <RecipeDetail name={r.name} readOnly={readOnly} onApplied={onApplied} onLoadOps={onLoadOps}
            onDeleted={() => { setOpen(null); load(); }} onChanged={load} />}
        </div>))}
    </div>
  );
}

/** One recipe: of this project (``name``) or a file anywhere (``path``). */
function RecipeDetail({ name: pname, path, readOnly, onApplied, onLoadOps, onDeleted, onChanged, onImported }:
  { name?: string; path?: string; readOnly?: boolean; onApplied: () => void; onLoadOps: (ops: Op[]) => void; onDeleted: () => void;
    onChanged?: () => void; onImported?: (name: string) => void }) {
  const [r, setR] = useState<Recipe | null>(null);
  const [vars, setVars] = useState<Record<string, string>>({});
  const [from, setFrom] = useState(1);
  const [cont, setCont] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [res, setRes] = useState<{ ok: boolean; applied: number; steps: StepResult[]; dry: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const name = pname ?? path ?? "";
  useEffect(() => {
    (path ? api.recipeFile(path) : api.recipe(name)).then((x) => { setR(x); setVars(Object.fromEntries([...new Set([...x.uses, ...Object.keys(x.variables)])].map((k) => [k, x.variables[k] === undefined ? "" : String(x.variables[k])]))); })
      .catch((e) => setErr(e.message));
  }, [name, path]);
  const missing = useMemo(() => (r ? r.uses.filter((k) => !(vars[k] ?? "").trim()) : []), [r, vars]);
  if (err && !r) return <div className="err">{err}</div>;
  if (!r) return <div className="muted">loading…</div>;
  const run = (apply: boolean) => {
    if (apply && !window.confirm(`Run recipe “${r.name}” from step ${from}? Each validated step is applied to the project files and the design is rebuilt; a refused or failing step stops the run. Every applied step can be reverted from History.`)) return;
    setBusy(apply ? "run" : "dry"); setErr(null); setRes(null);
    const body = { from_step: from, variables: vars, apply, continue_on_error: cont };
    (path ? api.runRecipeFile(path, body) : api.runRecipe(name, body))
      .then((x) => { setRes({ ...x, dry: !apply }); if (x.applied) onApplied(); })
      .catch((e) => setErr(e.message)).finally(() => setBusy(null));
  };
  const stoppedAt = res?.steps.find((s) => ["REJECTED", "FAILED", "ERROR"].includes(s.status));
  const setAuto = (v: boolean) => {
    setErr(null); setR({ ...r, auto_apply: v });
    api.setRecipeAutoApply(name, v).then(() => onChanged?.()).catch((e) => { setErr(e.message); setR({ ...r, auto_apply: !v }); });
  };
  const copyIn = (overwrite = false) => {
    setErr(null);
    api.importRecipe(path!, overwrite).then((x) => onImported?.(x.name)).catch((e) => {
      if (!overwrite && /exists/.test(e.message) && window.confirm(`This project already has a recipe “${r.name}”. Replace it with this file?`)) copyIn(true);
      else setErr(e.message);
    });
  };
  return (
    <div className="rc-detail" data-testid="rc-detail">
      {path && <div className="muted small" data-testid="rc-ext-info">“{r.name}”{r.description ? `: ${r.description}` : ""}
        {r.external ? " - run here from its folder, or copy it into this project's recipes/." : " - this file is in this project's recipes/."}</div>}
      <label className="small rc-auto" title={path ? "Stored in the recipe file; copy it into the project to change it here" :
        "Stored in the recipe file. On: 'socbuilder recipe run NAME' applies each validated step without --yes (--dry-run to only check). The GUI always offers Dry run and Run."}>
        <input type="checkbox" data-testid="rc-auto" checked={!!r.auto_apply} disabled={!!path || readOnly} onChange={(e) => setAuto(e.target.checked)} />
        {" "}auto-apply on later runs (CLI <code>socbuilder recipe run {path ? "FILE" : r.name}</code> applies without <code>--yes</code>)</label>
      <ol className="rc-steps">{r.steps.map((s, i) => {
        const got = res?.steps.find((x) => x.index === i + 1);
        return (
          <li key={i} data-testid={`rc-step-${i + 1}`} className={got ? `st-${got.status.toLowerCase()}` : ""}>
            <div><b>{s.title}</b>{got && <span className={`rc-status ${got.status.toLowerCase()}`} data-testid={`rc-status-${i + 1}`} title={STATUS_HELP[got.status]}>{got.status}</span>}
              <button className="small" title="Put this step's operations into the Change set (to edit or apply them by hand)" data-testid={`rc-load-${i + 1}`}
                      onClick={() => onLoadOps(s.operations)}>→ Change set</button></div>
            <ul className="muted small">{s.operations.map((o, j) => <li key={j}>{describe(o)}</li>)}</ul>
            {got?.reason && <div className="small rc-reason">{got.reason}</div>}
            {got?.files?.length ? <div className="muted small">wrote {got.files.join(", ")}</div> : null}
          </li>);
      })}</ol>
      {Object.keys(vars).length > 0 && <div className="rc-vars">
        <div className="xtable-title">Variables</div>
        {Object.keys(vars).map((k) => <label key={k} className="cs-f"><span>${"{"}{k}{"}"}</span>
          <input data-testid={`rc-var-${k}`} className={missing.includes(k) ? "bad" : ""} value={vars[k]} placeholder="required"
                 onChange={(e) => setVars({ ...vars, [k]: e.target.value })} /></label>)}
      </div>}
      <div className="xrow small">
        <label>From step <input type="number" data-testid="rc-from" min={1} max={r.steps.length} style={{ width: 50 }} value={from}
          onChange={(e) => setFrom(Math.max(1, Math.min(r.steps.length, Number(e.target.value) || 1)))} /></label>
        <label title="Run the following steps even when one is refused or fails"><input type="checkbox" checked={cont} onChange={(e) => setCont(e.target.checked)} /> continue on error</label>
      </div>
      <div className="xrow">
        <button data-testid="rc-dry" disabled={!!busy || missing.length > 0} title="Plan and validate the first step to run on the current design; nothing is written"
                onClick={() => run(false)}>{busy === "dry" ? "Validating…" : "Dry run"}</button>
        <button className="primary" data-testid="rc-run" disabled={!!busy || readOnly || missing.length > 0}
                title={readOnly ? "read-only: viewing an older snapshot" : "Apply each validated step, rebuilding after each"}
                onClick={() => run(true)}>{busy === "run" ? "Running…" : "Run (apply)"}</button>
        {path ? (r.external && <button data-testid="rc-import" disabled={!!busy || readOnly} style={{ marginLeft: "auto" }}
                title="Copy this file into this project's recipes/ folder (as it is)" onClick={() => copyIn()}>Copy into project</button>)
          : <button className="danger" data-testid="rc-delete" disabled={!!busy} style={{ marginLeft: "auto" }}
                onClick={() => { if (window.confirm(`Delete recipe ${name} (${r.file})?`)) api.deleteRecipe(name).then(onDeleted).catch((e) => setErr(e.message)); }}>Delete</button>}
      </div>
      {missing.length > 0 && <div className="muted small">Give a value for {missing.map((m) => "${" + m + "}").join(", ")}.</div>}
      {busy && <div className="muted small">{busy === "run" ? "planning, validating, applying and rebuilding each step…" : "planning and validating…"}</div>}
      {err && <div className="err" data-testid="rc-error">{err}</div>}
      {res && <div className={`xnote ${res.ok ? "ok" : "warn"}`} data-testid="rc-result">
        {res.dry ? (res.ok ? "Dry run: the first step validates on the current design. Run to apply the steps in order." : "Dry run: the first step does not validate (see the step).")
          : `${res.applied} step${res.applied === 1 ? "" : "s"} applied${res.ok ? " - the recipe completed (Build & Check checkpoint made)." : "."}`}
        {stoppedAt && <> Stopped at step {stoppedAt.index}: fix it (→ Change set, or edit {r.file}) and
          <button className="small" data-testid="rc-continue" onClick={() => setFrom(stoppedAt.index)}>continue from step {stoppedAt.index}</button>
          or <button className="small" onClick={() => setFrom(Math.min(r.steps.length, stoppedAt.index + 1))}>skip it</button>.</>}
      </div>}
    </div>
  );
}

/** Pick a recipe .yaml anywhere: type / paste its path, or browse folders (on the machine running SoC Builder). */
function OpenRecipeFile({ start, onOpen }: { start: string; onOpen: (path: string) => void }) {
  const [typed, setTyped] = useState("");
  const [b, setB] = useState<Browse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const go = (p: string) => { setErr(null); api.browseRecipes(p).then(setB).catch((e) => setErr(e.message)); };
  useEffect(() => { go(start); }, [start]);
  const open = (p: string) => {
    const v = p.trim().replace(/^"|"$/g, "");
    if (!v) return;
    if (/\.ya?ml$/i.test(v)) { setErr(null); api.recipeFile(v).then(() => onOpen(v)).catch((e) => setErr(e.message)); }
    else go(v);                                    // a folder: browse it
  };
  const recent = recentFiles();
  return (
    <div className="rc-open" data-testid="rc-open">
      <div className="xrow">
        <input data-testid="rc-path" style={{ flex: 1 }} value={typed} placeholder="path of a recipe .yaml, or a folder (e.g. /proj/team/recipes)"
               onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") open(typed); }} />
        <button className="primary" data-testid="rc-path-open" disabled={!typed.trim()} onClick={() => open(typed)}>Open</button>
      </div>
      {recent.length > 0 && <div className="small rc-recent">Recent: {recent.map((p) =>
        <button key={p} className="small linkish" title={p} onClick={() => open(p)}>{p.split(/[\\/]/).pop()}</button>)}</div>}
      {err && <div className="err" data-testid="rc-open-error">{err}</div>}
      {b && <div className="rc-browse" data-testid="rc-browse">
        <div className="small"><b>{b.path}</b></div>
        {b.parent && <div className="rc-entry" data-testid="rc-up" onClick={() => go(b.parent!)}>↑ ..</div>}
        {b.dirs.map((d) => <div key={d.path} className="rc-entry" data-testid={`rc-dir-${d.name}`} onClick={() => go(d.path)}>📁 {d.name}</div>)}
        {b.files.map((f) => f.recipe
          ? <div key={f.path} className="rc-entry rc-file" data-testid={`rc-file-${f.name}`} title={f.description || f.path} onClick={() => onOpen(f.path)}>
              📄 {f.name} <span className="muted small">recipe “{f.recipe}”, {f.steps} step{f.steps === 1 ? "" : "s"}</span></div>
          : <div key={f.path} className="rc-entry muted" title={f.error}>📄 {f.name} <span className="small">not a recipe</span></div>)}
        {!b.dirs.length && !b.files.length && <div className="muted small">empty folder</div>}
      </div>}
      <div className="muted small">Files on the machine running SoC Builder (the server when connected to one).</div>
    </div>
  );
}

function SaveFromHistory({ onSaved }: { onSaved: (name: string) => void }) {
  const [h, setH] = useState<any[]>([]);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.history().then((x) => setH(x.filter((y: any) => y.state === "applied").reverse())).catch(() => setH([])); }, []);   // oldest first
  const save = () => {
    const ids = h.filter((x) => sel.has(x.plan_id)).map((x) => x.plan_id);
    setErr(null);
    api.saveRecipe({ name: name.trim(), description: desc.trim(), plan_ids: ids }).then(() => onSaved(name.trim())).catch((e) => setErr(e.message));
  };
  return (
    <div className="rc-save" data-testid="rc-save">
      <div className="xtable-title">Pick the applied changes (oldest first: one step each)</div>
      {!h.length && <div className="empty">No applied change yet.</div>}
      {h.map((x) => (
        <label key={x.plan_id} className="rc-hist" data-testid={`rc-pick-${x.plan_id}`}>
          <input type="checkbox" checked={sel.has(x.plan_id)} onChange={(e) => { const s = new Set(sel); if (e.target.checked) s.add(x.plan_id); else s.delete(x.plan_id); setSel(s); }} />
          <span>{(x.summary?.[0] as string) ?? x.operations?.join(", ")}{x.summary?.length > 1 ? ` +${x.summary.length - 1}` : ""}</span>
          <span className="muted small"> {x.applied_at}</span></label>))}
      <label className="cs-f"><span>Name</span><input data-testid="rc-name" value={name} placeholder="e.g. hook_dft" onChange={(e) => setName(e.target.value)} /></label>
      <label className="cs-f"><span>Description</span><input data-testid="rc-desc" value={desc} onChange={(e) => setDesc(e.target.value)} /></label>
      <div className="xrow"><button className="primary" data-testid="rc-save-ok" disabled={!sel.size || !/^[A-Za-z0-9_.-]{1,64}$/.test(name.trim())} onClick={save}>Save recipe ({sel.size} step{sel.size === 1 ? "" : "s"})</button></div>
      <div className="muted small">Edit the YAML afterwards to replace fixed names by <code>${"{VARIABLES}"}</code>.</div>
      {err && <div className="err" data-testid="rc-save-error">{err}</div>}
    </div>
  );
}

/** "Save as recipe…" for the operations queued in the Change set (one step). */
export function saveQueueAsRecipe(queue: Op[], onDone: (msg: string) => void, onErr: (msg: string) => void) {
  const name = window.prompt("Save the change set as recipe (letters, digits, _ . -):", "");
  if (!name) return;
  api.saveRecipe({ name: name.trim(), steps: [{ title: describe(queue[0]) + (queue.length > 1 ? ` (+${queue.length - 1})` : ""), operations: queue }] })
    .then((r) => onDone(`Saved recipe ${r.name} (${r.file})`)).catch((e) => onErr(e.message));
}
