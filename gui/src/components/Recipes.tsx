import { useEffect, useMemo, useRef, useState } from "react";
import { ReviewBox } from "./ReviewReport";
import { EcrFields, ecrProblem, useEcrSettings } from "./Ecr";
import { api, composeRefs, type EcrInput } from "../api";
import { describe, type Op } from "./ChangeSet";

/* Recipes: every recipe of the project's recipes/ folder. Design (RTL) recipes: saved semantic change sets
   (recipes/rtl/*.yaml), replayed on a new delivery of the design - each step is planned on the CURRENT design, validated
   in a temporary copy and applied only when it validates. IO recipes (recipes/io/*.yaml): IO Studio decisions, previewed
   and applied in IO Studio. Each recipe shows its steps in words AND the file as it is. */
/* eslint-disable @typescript-eslint/no-explicit-any */

export interface RecipeRow { name: string; description?: string; steps?: number; uses?: string[]; error?: string; file: string; auto_apply?: boolean; legacy?: boolean }
export interface Recipe { name: string; description: string; variables: Record<string, any>; steps: { title: string; operations: Op[]; note?: string }[]; uses: string[]; file: string; auto_apply: boolean; external?: boolean; text?: string; legacy?: boolean }
export interface IoRecipeRow { name: string; module?: string; description?: string; edits?: number; operations?: number; file: string; path: string; error?: string }
export interface IoRecipeDetail { name: string; kind: "io"; module: string; description: string; file: string; text: string; rulesets: any[]; columns: string[];
  levels: string[]; operations: { op: string; text: string; match?: string; direction?: string }[]; edits: number; handoff: number; instances: string[] }

/** The recipe file as it is (what is replayed), next to the description in words; ``onSave``: it can be edited here
    (validated by the server before it is written; an invalid recipe is refused and nothing changes). */
export function RecipeText({ text, file, open = true, onSave, readOnly }: { text?: string; file?: string; open?: boolean;
  onSave?: (text: string) => Promise<unknown>; readOnly?: boolean }) {
  const [draft, setDraft] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (text === undefined) return null;
  const save = () => {
    if (draft === null || !onSave) return;
    setBusy(true); setErr(null);
    onSave(draft).then(() => setDraft(null)).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return <details className="rc-text" open={open || draft !== null} data-testid="rc-text-box">
    <summary className="small">Recipe file{file ? <> <code>{file.split(/[\\/]/).slice(-3).join("/")}</code></> : null}
      <button className="small" style={{ marginLeft: 6 }} title="Copy the YAML" onClick={(e) => { e.preventDefault(); navigator.clipboard?.writeText(draft ?? text).catch(() => undefined); }}>copy</button>
      {onSave && draft === null && <button className="small" data-testid="rc-edit" disabled={readOnly} style={{ marginLeft: 4 }}
        title="Edit the recipe file here (checked before it is saved)" onClick={(e) => { e.preventDefault(); setDraft(text); setErr(null); }}>Edit</button>}</summary>
    {draft === null ? <pre data-testid="rc-text">{text}</pre> : <>
      <textarea className="rc-edit" data-testid="rc-edit-text" spellCheck={false} value={draft} rows={Math.min(30, Math.max(8, draft.split("\n").length + 1))}
        onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "s" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } }} />
      <div className="xrow small">
        <button className="primary" data-testid="rc-edit-save" disabled={busy || draft === text} onClick={save}>{busy ? "Saving…" : "Save"}</button>
        <button data-testid="rc-edit-cancel" disabled={busy} onClick={() => { setDraft(null); setErr(null); }}>Cancel</button>
        <span className="muted">Checked before it is written (Ctrl+S); a different <code>name:</code> renames the recipe.</span></div>
      {err && <div className="err" data-testid="rc-edit-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}</>}
  </details>;
}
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

export function RecipesPanel({ onApplied, onLoadOps, readOnly, onIoStudio }: { onApplied: () => void; onLoadOps: (ops: Op[]) => void; readOnly?: boolean;
  onIoStudio?: (instance: string, recipe: string) => void }) {
  const [rows, setRows] = useState<RecipeRow[]>([]);
  const [ioRows, setIoRows] = useState<IoRecipeRow[]>([]);
  const [ioOpen, setIoOpen] = useState<string | null>(null);
  const [root, setRoot] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [dir, setDir] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [ext, setExt] = useState<string | null>(null);      // a recipe file opened from another folder
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.recipes().then((r) => { setRows(r.recipes); setDir(r.dir); setRoot(r.root); setIoRows(r.io ?? []); }).catch((e) => setErr(e.message));
  const legacy = rows.filter((r) => r.legacy).length;
  const migrate = () => { setErr(null); api.migrateRecipes().then((x) => { setMsg(`${x.moved.filter((m) => m.status === "moved").length} recipe(s) moved to recipes/rtl/`
    + x.moved.filter((m) => m.status !== "moved").map((m) => `; ${m.name}: ${m.reason}`).join("")); load(); }).catch((e) => setErr(e.message)); };
  useEffect(() => { load(); }, []);
  return (
    <div className="recipes" data-testid="recipes">
      <div className="muted small" style={{ padding: "4px 10px" }}>
        Saved change sets you can replay when a new version of the original design arrives. Each step is re-planned on the
        current design, validated, and applied only if it validates. Folder: <code>{root || "recipes/"}</code> (design: <code>rtl/</code>, IO Studio: <code>io/</code>)</div>
      <div className="xrow" style={{ padding: "0 10px" }}>
        <button data-testid="rc-new" disabled={readOnly} onClick={() => setSaving((v) => !v)}>{saving ? "Cancel" : "+ New recipe from History…"}</button>
        <button data-testid="rc-open-file" title="Open a recipe .yaml from another folder (a team folder, another project)"
                onClick={() => setPicking((v) => !v)}>{picking ? "Close" : "Open recipe file…"}</button>
        <button title="Reload the recipes folder" onClick={load}>↻</button>
      </div>
      {saving && <SaveFromHistory onSaved={(n) => { setSaving(false); load(); setOpen(n); }} />}
      {picking && <OpenRecipeFile start={dir ? dir.replace(/\/recipes(\/rtl)?$/, "") : ""} onOpen={(p) => { rememberFile(p); setExt(p); setPicking(false); setOpen(null); }} />}
      {ext && <div className="card-row rc-row sel" data-testid="rc-ext">
        <div><b>Opened file</b> <code className="small">{ext}</code>
          <button className="small" title="Close this file" style={{ marginLeft: 6 }} onClick={() => setExt(null)}>✕</button></div>
        <RecipeDetail key={ext} path={ext} readOnly={readOnly} onApplied={onApplied} onLoadOps={onLoadOps}
          onDeleted={() => setExt(null)} onImported={(n) => { setExt(null); load(); setOpen(n); }} />
      </div>}
      {err && <div className="err">{err}</div>}
      <ProjectRecipes readOnly={readOnly} onApplied={onApplied} />
      {msg && <div className="xnote ok small" data-testid="rc-msg">{msg}</div>}
      <div className="xtable-title rc-group" data-testid="rc-group-rtl">Design recipes <span className="muted small">recipes/rtl/ · {rows.length}</span></div>
      {legacy > 0 && <div className="xnote warn small" data-testid="rc-legacy">{legacy} recipe(s) are still in <code>recipes/</code> (older versions).
        <button className="small" data-testid="rc-migrate" disabled={readOnly} onClick={migrate}>Move to recipes/rtl/</button></div>}
      {!rows.length && !saving && <div className="empty" data-testid="rc-empty">No design recipe yet. Apply changes, then “New recipe from History…”, or
        “Save as recipe…” in the Change set.</div>}
      {rows.map((r) => (
        <div key={r.name} className={`card-row rc-row${open === r.name ? " sel" : ""}`} data-testid={`rc-${r.name}`}>
          <div onClick={() => setOpen(open === r.name ? null : r.name)} style={{ cursor: "pointer" }}>
            <span className="twisty">{open === r.name ? "▾" : "▸"}</span> <b>{r.name}</b>
            {r.auto_apply && <span className="rc-auto-badge" title="socbuilder recipe run applies it without --yes">auto-apply</span>}
            {r.legacy && <span className="rc-auto-badge" title="in recipes/ (older versions): Move to recipes/rtl/">recipes/</span>}
            {r.error ? <span className="err small"> {r.error}</span> : <span className="muted small"> {r.steps} step{r.steps === 1 ? "" : "s"}{r.uses?.length ? ` · variables: ${r.uses.join(", ")}` : ""}</span>}
            {r.description && <div className="muted small">{r.description}</div>}
          </div>
          {open === r.name && !r.error && <RecipeDetail name={r.name} readOnly={readOnly} onApplied={onApplied} onLoadOps={onLoadOps}
            onDeleted={() => { setOpen(null); load(); }} onChanged={load} onRenamed={(n) => { load(); setOpen(n); }} />}
        </div>))}
      <div className="xtable-title rc-group" data-testid="rc-group-io">IO recipes <span className="muted small">recipes/io/ · {ioRows.length}</span></div>
      {!ioRows.length && <div className="empty small" data-testid="rc-io-empty">No IO recipe yet: IO Studio → Recipe → Save.</div>}
      {ioRows.map((r) => (
        <div key={r.name} className={`card-row rc-row${ioOpen === r.name ? " sel" : ""}`} data-testid={`rc-io-${r.name}`}>
          <div onClick={() => setIoOpen(ioOpen === r.name ? null : r.name)} style={{ cursor: "pointer" }}>
            <span className="twisty">{ioOpen === r.name ? "▾" : "▸"}</span> <b>{r.name}</b> <span className="rc-auto-badge rc-io-badge">IO</span>
            {r.error ? <span className="err small"> {r.error}</span> : <span className="muted small"> {r.module} · {r.edits} cell decision(s){r.operations ? ` · ${r.operations} by regex` : ""}</span>}
            {r.description && <div className="muted small">{r.description}</div>}
          </div>
          {ioOpen === r.name && !r.error && <IoRecipeView name={r.name} readOnly={readOnly} onIoStudio={onIoStudio} onDeleted={() => { setIoOpen(null); load(); }}
            onSaved={(n) => { load(); setIoOpen(n); }} />}
        </div>))}
    </div>
  );
}

/** One recipe: of this project (``name``) or a file anywhere (``path``). */
function RecipeDetail({ name: pname, path, readOnly, onApplied, onLoadOps, onDeleted, onChanged, onImported, onRenamed }:
  { name?: string; path?: string; readOnly?: boolean; onApplied: () => void; onLoadOps: (ops: Op[]) => void; onDeleted: () => void;
    onChanged?: () => void; onImported?: (name: string) => void; onRenamed?: (name: string) => void }) {
  const [r, setR] = useState<Recipe | null>(null);
  const [vars, setVars] = useState<Record<string, string>>({});
  const [from, setFrom] = useState(1);
  const [cont, setCont] = useState(false);
  const [ecr, setEcr] = useState<EcrInput>({ refs: "", reason: "", link: "" });   // for every step of this run (else the recipe's refs:)
  const ecrSet = useEcrSettings();
  const [busy, setBusy] = useState<string | null>(null);
  const [res, setRes] = useState<{ ok: boolean; applied: number; steps: StepResult[]; dry: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [review, setReview] = useState(false);
  const name = pname ?? path ?? "";
  useEffect(() => {
    (path ? api.recipeFile(path) : api.recipe(name)).then((x) => { setR(x); setVars(Object.fromEntries([...new Set([...x.uses, ...Object.keys(x.variables)])].map((k) => [k, x.variables[k] === undefined ? "" : String(x.variables[k])]))); })
      .catch((e) => setErr(e.message));
  }, [name, path]);
  const missing = useMemo(() => (r ? r.uses.filter((k) => !(vars[k] ?? "").trim()) : []), [r, vars]);
  const rr = r as any;
  // the recipe gives the ECR itself (refs: / reason: for the recipe, or for every step): nothing to type
  const covered = !!(rr && (rr.refs?.length || rr.reason || rr.steps?.every((s: any) => s.refs?.length || s.reason)));
  const ecrBad = ecrProblem(ecrSet, { refs: ecr.refs, reason: ecr.reason || (covered ? "given in the recipe" : "") });
  if (err && !r) return <div className="err">{err}</div>;
  if (!r) return <div className="muted">loading…</div>;
  const run = (apply: boolean) => {
    if (apply && !window.confirm(`Run recipe “${r.name}” from step ${from}? Each validated step is applied to the project files and the design is rebuilt; a refused or failing step stops the run. Every applied step can be reverted from History.`)) return;
    setBusy(apply ? "run" : "dry"); setErr(null); setRes(null);
    const body = { from_step: from, variables: vars, apply, continue_on_error: cont, refs: composeRefs(ecr) || undefined, reason: ecr.reason.trim() || undefined };
    (path ? api.runRecipeFile(path, body) : api.runRecipe(name, body))
      .then((x) => {
        setRes({ ...x, dry: !apply }); setReview(false);
        if (x.applied) onApplied();
        // the run wrote its last-run block (comments) into the recipe file: show the file as it is now
        if (apply && !path) api.recipe(name).then(setR).catch(() => undefined);
      })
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
      <RecipeText text={r.text} file={r.file} readOnly={readOnly} onSave={path ? undefined : (t) => api.saveRecipeText(name, t).then((x) => {
        setR(x); setRes(null); if (x.name !== name) onRenamed?.(x.name); else onChanged?.(); })} />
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
      <div className="small muted">ECR of the applied steps{rr?.refs?.length ? <> (the recipe says <b>{rr.refs.join(" ")}</b>; typed here it replaces it for this run)</> : ""}:</div>
      <EcrFields value={ecr} onChange={setEcr} settings={ecrSet} testid="rc-ecr" />
      <div className="xrow">
        <button data-testid="rc-dry" disabled={!!busy || missing.length > 0} title="Plan and validate the first step to run on the current design; nothing is written"
                onClick={() => run(false)}>{busy === "dry" ? "Validating…" : "Dry run"}</button>
        <button className="primary" data-testid="rc-run" disabled={!!busy || readOnly || missing.length > 0 || !!ecrBad}
                title={readOnly ? "read-only: viewing an older snapshot" : ecrBad ?? "Apply each validated step, rebuilding after each"}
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
        {!res.dry && res.applied > 0 && <> <button className="small" data-testid="rc-review" onClick={() => setReview((v) => !v)}
          title="One HTML with every change since the baseline build (by SoC Builder / outside SoC Builder), the change log by ECR, the diffs, patch and before/after files">Change report…</button>
          {!path && <span className="muted small"> The run is recorded at the end of {r.file} (comments).</span>}</>}
      </div>}
      {review && <ReviewBox defaultTitle={`recipe ${r.name}`} onClose={() => setReview(false)} />}
    </div>
  );
}

/** An IO recipe in the sidebar: what it holds in words, the file as it is; preview / apply it in IO Studio. */
function IoRecipeView({ name, readOnly, onIoStudio, onDeleted, onSaved }: { name: string; readOnly?: boolean; onIoStudio?: (instance: string, recipe: string) => void;
  onDeleted: () => void; onSaved?: (name: string) => void }) {
  const [d, setD] = useState<IoRecipeDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.ioRecipe(name).then(setD).catch((e) => setErr(e.message)); }, [name]);
  if (err && !d) return <div className="err">{err}</div>;
  if (!d) return <div className="muted">loading…</div>;
  return <div className="rc-detail" data-testid="rc-io-detail">
    <ul className="muted small rc-io-facts">
      <li>module <code>{d.module}</code>{d.instances.length ? <> · instance(s) {d.instances.map((i) => <code key={i}>{i.split(".").pop()} </code>)}</> : null}</li>
      {d.levels.length > 0 && <li>structure: {d.levels.join(" / ")}</li>}
      <li>rulesets: {d.rulesets.map((r) => typeof r === "string" ? r : r.builtin ?? r.path ?? JSON.stringify(r)).join(", ") || "-"}</li>
      <li>{d.columns.length} column(s), {d.edits} cell decision(s), {d.handoff} TOP record(s)</li>
    </ul>
    {d.operations.length > 0 && <><div className="xtable-title">Replayed by regex on the next delivery</div>
      <ol className="rc-steps small" data-testid="rc-io-ops">{d.operations.map((o, i) => <li key={i}>{o.text}</li>)}</ol></>}
    <RecipeText text={d.text} file={d.file} readOnly={readOnly} onSave={(t) => api.ioSaveRecipeText(name, t).then((x) => { setD(x); onSaved?.(x.name); })} />
    <div className="xrow">
      <button className="primary" data-testid="rc-io-open" disabled={!onIoStudio || !d.instances.length}
        title={d.instances.length ? "Open IO Studio on this module, Recipe tab: preview, then apply" : "the recipe names no instance"}
        onClick={() => onIoStudio?.(d.instances[0], d.name)}>Preview in IO Studio…</button>
      <button className="danger" data-testid="rc-io-delete" disabled={readOnly} style={{ marginLeft: "auto" }}
        onClick={() => { if (window.confirm(`Delete IO recipe ${name} (${d.file})?`)) api.ioDeleteRecipe(name).then(onDeleted).catch((e) => setErr(e.message)); }}>Delete</button>
    </div>
    {err && <div className="err">{err}</div>}
  </div>;
}

/** Pick a recipe .yaml anywhere: type / paste its path, or browse folders (on the machine running SoC Builder). */
function OpenRecipeFile({ start, onOpen }: { start: string; onOpen: (path: string) => void }) {
  const [typed, setTyped] = useState("");
  const [b, setB] = useState<Browse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const seq = useRef(0);       // only the latest browse is shown (a slow first listing must not replace the folder you typed)
  const go = (p: string) => { setErr(null); const n = ++seq.current;
    api.browseRecipes(p).then((x) => { if (n === seq.current) setB(x); }).catch((e) => { if (n === seq.current) setErr(e.message); }); };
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

/** Inline form to save the Change set queue as a recipe (name + description, replaces window.prompt). */
export function SaveQueueRecipeForm({ queue, onSaved, onCancel, onErr }: {
  queue: Op[]; onSaved: (msg: string) => void; onCancel: () => void; onErr?: (msg: string) => void;
}) {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const valid = /^[A-Za-z0-9_.-]{1,64}$/.test(name.trim());
  const submit = () => {
    if (!valid || !queue.length) return;
    setBusy(true); setErr(null);
    api.saveRecipe({
      name: name.trim(),
      description: desc.trim(),
      steps: [{ title: describe(queue[0]) + (queue.length > 1 ? ` (+${queue.length - 1})` : ""), operations: queue }],
    }).then((r) => onSaved(`Saved recipe ${r.name} (${r.file})`))
      .catch((e) => { setErr(e.message); onErr?.(e.message); })
      .finally(() => setBusy(false));
  };
  return (
    <div className="rc-save" data-testid="rc-queue-form">
      <div className="xtable-title">Save Change set as recipe</div>
      <label className="cs-f"><span>Name</span>
        <input autoFocus data-testid="rc-queue-name" value={name} placeholder="letters, digits, _ . -"
               onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") submit(); if (e.key === "Escape") onCancel(); }} /></label>
      <label className="cs-f"><span>Description</span>
        <input data-testid="rc-queue-desc" value={desc} placeholder="optional description"
               onChange={(e) => setDesc(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") submit(); if (e.key === "Escape") onCancel(); }} /></label>
      <div className="xrow">
        <button className="primary" data-testid="rc-queue-save" disabled={busy || !valid || !queue.length} onClick={submit}>{busy ? "Saving…" : "Save recipe"}</button>
        <button data-testid="rc-queue-cancel" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
      {err && <div className="err" data-testid="rc-queue-error">{err}</div>}
    </div>
  );
}

/** "Save as recipe…" for the operations queued in the Change set (one step) — opens an inline modal form (name + description). */
export function saveQueueAsRecipe(queue: Op[], onDone: (msg: string) => void, onErr: (msg: string) => void) {
  if (!queue.length) return;
  const host = document.createElement("div");
  host.className = "xmodal-bg";
  host.dataset.testid = "rc-queue-modal";
  const close = () => { host.remove(); };
  host.addEventListener("click", (e) => { if (e.target === host) close(); });
  const box = document.createElement("div");
  box.className = "xmodal dlg";
  box.setAttribute("role", "dialog");
  box.innerHTML = `<div class="dlg-head"><h4>Save Change set as recipe</h4><button type="button" data-testid="rc-queue-close">✕</button></div>
    <div class="rc-save" data-testid="rc-queue-form">
      <label class="cs-f"><span>Name</span><input data-testid="rc-queue-name" placeholder="letters, digits, _ . -" /></label>
      <label class="cs-f"><span>Description</span><input data-testid="rc-queue-desc" placeholder="optional description" /></label>
      <div class="xrow"><button type="button" class="primary" data-testid="rc-queue-save">Save recipe</button>
        <button type="button" data-testid="rc-queue-cancel">Cancel</button></div>
      <div class="err" data-testid="rc-queue-error" style="display:none"></div>
    </div>`;
  host.appendChild(box);
  document.body.appendChild(host);
  const nameIn = box.querySelector<HTMLInputElement>('[data-testid="rc-queue-name"]')!;
  const descIn = box.querySelector<HTMLInputElement>('[data-testid="rc-queue-desc"]')!;
  const saveBtn = box.querySelector<HTMLButtonElement>('[data-testid="rc-queue-save"]')!;
  const cancelBtn = box.querySelector<HTMLButtonElement>('[data-testid="rc-queue-cancel"]')!;
  const closeBtn = box.querySelector<HTMLButtonElement>('[data-testid="rc-queue-close"]')!;
  const errEl = box.querySelector<HTMLDivElement>('[data-testid="rc-queue-error"]')!;
  const valid = () => /^[A-Za-z0-9_.-]{1,64}$/.test(nameIn.value.trim());
  const sync = () => { saveBtn.disabled = !valid(); };
  sync();
  nameIn.addEventListener("input", sync);
  const submit = () => {
    if (!valid()) return;
    saveBtn.disabled = true;
    errEl.style.display = "none";
    api.saveRecipe({
      name: nameIn.value.trim(),
      description: descIn.value.trim(),
      steps: [{ title: describe(queue[0]) + (queue.length > 1 ? ` (+${queue.length - 1})` : ""), operations: queue }],
    }).then((r) => { close(); onDone(`Saved recipe ${r.name} (${r.file})`); })
      .catch((e) => { saveBtn.disabled = false; errEl.textContent = e.message; errEl.style.display = "block"; onErr(e.message); });
  };
  saveBtn.addEventListener("click", submit);
  cancelBtn.addEventListener("click", close);
  closeBtn.addEventListener("click", close);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
    if (e.key === "Enter" && valid()) submit();
  });
  nameIn.focus();
}


/** The recipes listed under `recipes:` in project.yaml: replayed in this order on every delivery (auto applies, ask only checks, never skips). */
function ProjectRecipes({ readOnly, onApplied }: { readOnly?: boolean; onApplied: () => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  const [res, setRes] = useState<{ ok: boolean; results: any[]; dry: boolean } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.projectRecipes().then((r) => setRows(r.recipes)).catch(() => setRows([])); }, []);
  if (!rows || !rows.length) return null;
  const go = (dry: boolean) => {
    const auto = rows.filter((r) => r.apply === "auto").length;
    if (!dry && auto && !window.confirm(`Run the ${rows.length} listed recipe(s)? ${auto} with apply: auto write to the project files and rebuild; a refused or failing step stops the run. Every applied step can be reverted from History.`)) return;
    setBusy(dry ? "dry" : "run"); setErr(null);
    api.runProjectRecipes(dry).then((r) => { setRes({ ...r, dry }); if (r.results.some((x: any) => x.applied)) onApplied(); })
      .catch((e) => setErr(e.message)).finally(() => setBusy(null));
  };
  const out = (name: string) => res?.results.find((x) => x.file === name);
  return (
    <div className="sc rc-listed" data-testid="rc-listed">
      <div className="sc-group">Replayed on every delivery <span className="muted small">project.yaml recipes: {"\u00b7"} {rows.length}</span></div>
      {rows.map((r) => {
        const o = out(r.file);
        return (
          <div key={r.file} className="sc-row" data-testid="rc-listed-row">
            <div className="sc-head">
              <span className={`sc-badge ${r.apply === "auto" ? "ok" : r.apply === "never" ? "rev" : "ask"}`} title={r.apply === "auto" ? "applied when every step validates" : r.apply === "never" ? "skipped" : "planned and validated only"}>{r.apply}</span>
              <span className="sc-title">{r.name ?? r.file.split("/").pop()}</span>
              {r.error ? <span className="err small">{r.error}</span> : <span className="sc-meta muted small">{r.steps} step{r.steps === 1 ? "" : "s"}</span>}
              {o && <span className={`rc-status ${String(o.status).toLowerCase()}`}>{o.status}</span>}
            </div>
            {o?.steps?.map((s: any) => <div key={s.index} className="sc-sub small"><span className={`rc-status ${s.status.toLowerCase()}`}>{s.status}</span> {s.title}{s.reason ? <span className="muted"> - {s.reason}</span> : null}</div>)}
            {o?.error && <div className="err small">{o.error}</div>}
          </div>);
      })}
      <div className="xrow">
        <button data-testid="rc-listed-check" disabled={!!busy} onClick={() => go(true)}>{busy === "dry" ? "Checking..." : "Check all (dry run)"}</button>
        <button className="primary" data-testid="rc-listed-run" disabled={!!busy || readOnly} onClick={() => go(false)}>{busy === "run" ? "Running..." : "Run listed"}</button>
      </div>
      {res && <div className={`xnote ${res.ok ? "ok" : "warn"} small`} data-testid="rc-listed-result">{res.ok ? (res.dry ? "Every listed recipe validates." : "The listed recipes completed.") : "A listed recipe stopped the run (see its steps)."}</div>}
      {err && <div className="err small">{err}</div>}
    </div>
  );
}
