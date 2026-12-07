import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { describe, type Op } from "./ChangeSet";

/* Recipes: saved semantic change sets (recipes/*.yaml next to project.yaml), replayed on a new delivery of the design.
   Each step is planned on the CURRENT design, validated in a temporary copy and applied only when it validates. */
/* eslint-disable @typescript-eslint/no-explicit-any */

export interface RecipeRow { name: string; description?: string; steps?: number; uses?: string[]; error?: string; file: string }
export interface Recipe { name: string; description: string; variables: Record<string, any>; steps: { title: string; operations: Op[]; note?: string }[]; uses: string[]; file: string }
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
        <button title="Reload the recipes folder" onClick={load}>↻</button>
      </div>
      {saving && <SaveFromHistory onSaved={(n) => { setSaving(false); load(); setOpen(n); }} />}
      {err && <div className="err">{err}</div>}
      {!rows.length && !saving && <div className="empty" data-testid="rc-empty">No recipe yet. Apply changes, then “New recipe from History…”, or
        “Save as recipe…” in the Change set.</div>}
      {rows.map((r) => (
        <div key={r.name} className={`card-row rc-row${open === r.name ? " sel" : ""}`} data-testid={`rc-${r.name}`}>
          <div onClick={() => setOpen(open === r.name ? null : r.name)} style={{ cursor: "pointer" }}>
            <span className="twisty">{open === r.name ? "▾" : "▸"}</span> <b>{r.name}</b>
            {r.error ? <span className="err small"> {r.error}</span> : <span className="muted small"> {r.steps} step{r.steps === 1 ? "" : "s"}{r.uses?.length ? ` · variables: ${r.uses.join(", ")}` : ""}</span>}
            {r.description && <div className="muted small">{r.description}</div>}
          </div>
          {open === r.name && !r.error && <RecipeDetail name={r.name} readOnly={readOnly} onApplied={onApplied} onLoadOps={onLoadOps}
            onDeleted={() => { setOpen(null); load(); }} />}
        </div>))}
    </div>
  );
}

function RecipeDetail({ name, readOnly, onApplied, onLoadOps, onDeleted }: { name: string; readOnly?: boolean; onApplied: () => void; onLoadOps: (ops: Op[]) => void; onDeleted: () => void }) {
  const [r, setR] = useState<Recipe | null>(null);
  const [vars, setVars] = useState<Record<string, string>>({});
  const [from, setFrom] = useState(1);
  const [cont, setCont] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [res, setRes] = useState<{ ok: boolean; applied: number; steps: StepResult[]; dry: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.recipe(name).then((x) => { setR(x); setVars(Object.fromEntries([...new Set([...x.uses, ...Object.keys(x.variables)])].map((k) => [k, x.variables[k] === undefined ? "" : String(x.variables[k])]))); })
      .catch((e) => setErr(e.message));
  }, [name]);
  const missing = useMemo(() => (r ? r.uses.filter((k) => !(vars[k] ?? "").trim()) : []), [r, vars]);
  if (err && !r) return <div className="err">{err}</div>;
  if (!r) return <div className="muted">loading…</div>;
  const run = (apply: boolean) => {
    if (apply && !window.confirm(`Run recipe “${name}” from step ${from}? Each validated step is applied to the project files and the design is rebuilt; a refused or failing step stops the run. Every applied step can be reverted from History.`)) return;
    setBusy(apply ? "run" : "dry"); setErr(null); setRes(null);
    api.runRecipe(name, { from_step: from, variables: vars, apply, continue_on_error: cont })
      .then((x) => { setRes({ ...x, dry: !apply }); if (x.applied) onApplied(); })
      .catch((e) => setErr(e.message)).finally(() => setBusy(null));
  };
  const stoppedAt = res?.steps.find((s) => ["REJECTED", "FAILED", "ERROR"].includes(s.status));
  return (
    <div className="rc-detail" data-testid="rc-detail">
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
        <button className="danger" data-testid="rc-delete" disabled={!!busy} style={{ marginLeft: "auto" }}
                onClick={() => { if (window.confirm(`Delete recipe ${name} (${r.file})?`)) api.deleteRecipe(name).then(onDeleted).catch((e) => setErr(e.message)); }}>Delete</button>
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
