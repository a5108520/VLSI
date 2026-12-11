/* Review report (History panel, after a recipe run): every change since the baseline build, each file labelled
   "by SoC Builder" (change sets, recipe steps) or "outside SoC Builder". Written to reports/review/all-changes_<what>_<date>/
   next to project.yaml: review.html (print = PDF), changes.patch, before/ + after/ (vimdiff), review.yaml, README.txt. */
import { useEffect, useState } from "react";
import { refLabel } from "./Ecr";
import { api, reviewPageUrl, type EquivModule, type EquivResult, type ReviewResult, type ReviewRow, type SnapRow } from "../api";

export function ReviewBox({ defaultTitle = "", onClose }: { defaultTitle?: string; onClose?: () => void }) {
  const [snaps, setSnaps] = useState<SnapRow[]>([]);
  const [since, setSince] = useState("");
  const [title, setTitle] = useState(defaultTitle);
  const [structure, setStructure] = useState(true);
  const [equiv, setEquiv] = useState(false);
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<ReviewResult | null>(null);
  const [earlier, setEarlier] = useState<{ folder: string; reports: ReviewRow[] } | null>(null);
  const loadEarlier = () => api.reviewReports().then(setEarlier).catch(() => setEarlier(null));
  useEffect(() => { api.snapshots().then(setSnaps).catch(() => setSnaps([])); loadEarlier(); }, []);
  const kept = snaps.filter((s, i) => i === 0 || s.kind === "checkpoint");
  const create = () => {
    setBusy(true); setErr(null); setRes(null);
    api.reviewCreate({ since: since || undefined, title: title.trim() || undefined, structure, equiv, ref: ref.trim().toUpperCase() || undefined })
      .then((r) => { setRes(r); loadEarlier(); }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div className="review-box" data-testid="review-box">
      <div className="xtable-title">Review report {onClose && <button className="small" style={{ float: "right" }} onClick={onClose}>✕</button>}</div>
      <div className="muted small">Every change since a build, for DV and reviewers: each file is marked <span className="rv-tag rv-soc">by SoC Builder</span>
        (applied change sets, recipe steps) or <span className="rv-tag rv-out">outside SoC Builder</span> (another editor, a script, a new delivery).</div>
      <label className="cs-f"><span>Compare from</span>
        <select data-testid="review-since" value={since} onChange={(e) => setSince(e.target.value)}>
          {kept.map((s, i) => <option key={s.snapshot_id} value={i === 0 ? "" : s.snapshot_id}>
            {i === 0 ? "the baseline (first build)" : `checkpoint ${s.snapshot_id.slice(0, 10)}${s.recipe ? ` (recipe ${s.recipe})` : ""}`} · {(s.at ?? s.created_at).replace("T", " ").slice(0, 16)}
          </option>)}
        </select></label>
      <label className="cs-f" title="Only the changes applied by SoC Builder for this ECR (e.g. what DV needs for one request)"><span>Only ECR</span>
        <input data-testid="review-ref" value={ref} placeholder="optional, e.g. ECR0001 (default: every change)" onChange={(e) => setRef(e.target.value)} /></label>
      <label className="cs-f"><span>Title</span>
        <input data-testid="review-title" value={title} placeholder="optional, also names the folder" onChange={(e) => setTitle(e.target.value)} /></label>
      <label className="small"><input type="checkbox" checked={structure} onChange={(e) => setStructure(e.target.checked)} /> include the design structure
        comparison (ports, instances, connections; slower on big designs)</label>
      <label className="small"><input type="checkbox" data-testid="review-equiv" checked={equiv} onChange={(e) => setEquiv(e.target.checked)} /> also
        check the equivalence of the changed modules (each before / now, sub-instances as black boxes)</label>
      <div className="xrow"><button className="primary" data-testid="review-create" disabled={busy} onClick={create}>
        {busy ? (equiv ? "Checking equivalence and writing the report…" : "Writing the report…") : "Create report"}</button></div>
      {err && <div className="err" data-testid="review-error">{err}</div>}
      {res && <div className="xnote ok" data-testid="review-result">
        <div><b>{res.summary.files}</b> file(s) changed since {res.compared.from.what} ({res.compared.from.snapshot.slice(0, 10)}):
          {" "}{res.summary.by_socbuilder} by SoC Builder, {res.summary.outside_socbuilder} outside SoC Builder;
          +{res.summary.added_lines} −{res.summary.removed_lines} lines.</div>
        <ul className="small review-files">{res.files.map((f) => (
          <li key={f.path}><code>{f.path}</code> <span className="muted">{f.status}, +{f.added} −{f.removed}</span>{" "}
            {f.source.split(" + ").map((s) => <span key={s} className={`rv-tag ${s.startsWith("by") ? "rv-soc" : "rv-out"}`}>{s}</span>)}
            {f.diff !== "full" && <span className="muted"> · {f.diff}</span>}</li>))}</ul>
        {!!res.by_ref?.length && <div className="small" data-testid="review-by-ref">By ECR: {res.by_ref.map((g) => (
          <span key={g.ref} style={{ marginRight: 8 }}><span className={`ecr-tag${g.ref.startsWith("(") || g.ref.startsWith("outside") ? " none" : ""}`} title={g.ref}>{refLabel(g.ref)}</span>
            {" "}<span className="muted">{g.files.length} file(s)</span></span>))}</div>}
        {res.equivalence && <EquivTable modules={res.equivalence.modules} summary={res.equivalence.summary} />}
        <div><a data-testid="review-open" href={reviewPageUrl(res.folder)} target="_blank" rel="noreferrer">Open the report</a>
          <span className="muted small"> · {res.folder}</span>{" "}
          <button className="small" onClick={() => navigator.clipboard?.writeText(res.folder)}>copy path</button></div>
        <div className="muted small">The folder also has changes.patch, before/ and after/ (vimdiff before/FILE after/FILE), review.yaml and
          README.txt: zip it or copy it to share. Print the page to get a PDF.</div>
      </div>}
      {earlier && earlier.reports.length > 0 && <details className="small" data-testid="review-earlier">
        <summary>Earlier reports ({earlier.reports.length}) in {earlier.folder}</summary>
        <ul>{earlier.reports.map((r) => <li key={r.folder}><a href={reviewPageUrl(r.folder)} target="_blank" rel="noreferrer">{r.name}</a>
          {r.summary?.files !== undefined && <span className="muted"> · {r.summary.files} file(s)</span>}</li>)}</ul>
      </details>}
    </div>
  );
}

const VERDICT_CLS: Record<string, string> = { EQUIVALENT: "rv-soc", "NOT PROVEN": "rv-out", "INTERFACE CHANGED": "rv-out", "NOT CHECKED": "rv-out" };
const VERDICT_HELP: Record<string, string> = {
  EQUIVALENT: "proven equal for all inputs: outputs, registers and black-box inputs with the same names",
  "NOT PROVEN": "some signals could not be proven equal: a real difference, or a change the check cannot see through (renamed / re-encoded registers)",
  "INTERFACE CHANGED": "the module's ports changed: intended for connect / add port",
  "NOT CHECKED": "see the reason",
};

function EquivTable({ modules, summary }: { modules: EquivModule[]; summary: EquivResult["summary"] }) {
  return (
    <div className="small" data-testid="equiv-table">
      <div><b>Equivalence:</b> {summary.EQUIVALENT} equivalent, {summary["NOT PROVEN"]} not proven, {summary["INTERFACE CHANGED"]} interface
        changed, {summary["NOT CHECKED"]} not checked; {summary.unchanged} unchanged module(s) not compared.</div>
      <ul className="review-files">{modules.map((m, i) => (
        <li key={m.module + i} data-testid={`equiv-${m.module}`}><span className={`rv-tag ${VERDICT_CLS[m.verdict]}`} title={VERDICT_HELP[m.verdict]}>{m.verdict}</span>{" "}
          <code>{m.module}</code> <span className="muted">{m.language}{Object.keys(m.params).length ? ` ${JSON.stringify(m.params)}` : ""}</span>
          {m.reason && <div className="muted">{m.reason}</div>}
          {m.differences.length > 0 && <div className="muted">{m.differences.slice(0, 8).join(" · ")}{m.differences.length > 8 ? ` · +${m.differences.length - 8} more` : ""}</div>}
          {m.black_boxes.length > 0 && <div className="muted">black boxes: {m.black_boxes.join(", ")}</div>}
        </li>))}</ul>
    </div>
  );
}

/** History > Check equivalence…: every module that changed since a build, in a scope (default the whole design). */
export function EquivBox({ onClose, initialScope = "" }: { onClose?: () => void; initialScope?: string }) {
  const [snaps, setSnaps] = useState<SnapRow[]>([]);
  const [since, setSince] = useState("");
  const [scope, setScope] = useState(initialScope);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<EquivResult | null>(null);
  useEffect(() => { api.snapshots().then(setSnaps).catch(() => setSnaps([])); }, []);
  const kept = snaps.filter((s, i) => i === 0 || s.kind === "checkpoint");
  const run = () => {
    setBusy(true); setErr(null); setRes(null);
    api.equivCheck({ scope: scope.trim() || undefined, since: since || undefined }).then(setRes).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div className="review-box" data-testid="equiv-box">
      <div className="xtable-title">Equivalence check {onClose && <button className="small" style={{ float: "right" }} onClick={onClose}>✕</button>}</div>
      <div className="muted small">Each module whose RTL changed is compared before / now on its own, with its sub-instances as black boxes
        (SystemVerilog and VHDL; Yosys). Unchanged modules are not compared. Build &amp; Check first.</div>
      <label className="cs-f"><span>Scope</span>
        <input data-testid="equiv-scope" value={scope} placeholder="the whole design, or an instance path (soc_top.u_cluster)" onChange={(e) => setScope(e.target.value)} /></label>
      <label className="cs-f"><span>Compare with</span>
        <select data-testid="equiv-since" value={since} onChange={(e) => setSince(e.target.value)}>
          {kept.map((s, i) => <option key={s.snapshot_id} value={i === 0 ? "" : s.snapshot_id}>
            {i === 0 ? "the baseline (first build)" : `checkpoint ${s.snapshot_id.slice(0, 10)}${s.recipe ? ` (recipe ${s.recipe})` : ""}`} · {(s.at ?? s.created_at).replace("T", " ").slice(0, 16)}
          </option>)}
        </select></label>
      <div className="xrow"><button className="primary" data-testid="equiv-run" disabled={busy} onClick={run}>{busy ? "Checking…" : "Check equivalence"}</button></div>
      {busy && <div className="muted small">each changed module: reading both versions, proving (a few seconds per module)…</div>}
      {err && <div className="err" data-testid="equiv-error">{err}</div>}
      {res && <div className={`xnote ${res.modules.every((m) => m.verdict === "EQUIVALENT") ? "ok" : "warn"}`} data-testid="equiv-result">
        <EquivTable modules={res.modules} summary={res.summary} />
        {!res.modules.length && <div>No module changed in {res.scope} since {res.compared.from.what}.</div>}
        {res.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
        <div className="muted small">Result, Yosys scripts and logs: {res.folder} <button className="small" onClick={() => navigator.clipboard?.writeText(res.folder)}>copy path</button></div>
      </div>}
    </div>
  );
}
