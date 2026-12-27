/* Change report (History panel, after a recipe run): every change since the baseline build, each file labelled
   "by SoC Builder" (change sets, recipe steps) or "outside SoC Builder", and the change log (ECR, why, who, when), in ONE
   page. Written to reports/changes/changes_<what>_<date>/ next to project.yaml: report.html (print = PDF), changes.patch,
   before/ + after/ (vimdiff), change-log.csv, report.yaml, README.txt. */
import { useEffect, useState } from "react";
import { ChangeRecord, refLabel } from "./Ecr";
import { api, outputRun, reviewPageUrl, snapTime, type EquivModule, type EquivResult, type ReviewResult, type ReviewRow, type SnapRow } from "../api";

export function ReviewBox({ defaultTitle = "", onClose, initialRef = "", onRecord, bare }: {
  defaultTitle?: string; onClose?: () => void; initialRef?: string; onRecord?: (ref: string) => void; bare?: boolean }) {
  const [snaps, setSnaps] = useState<SnapRow[]>([]);
  const [since, setSince] = useState("");
  const [title, setTitle] = useState(defaultTitle);
  const [structure, setStructure] = useState(true);
  const [equiv, setEquiv] = useState(false);
  const [ref, setRef] = useState(initialRef);
  const [useRun, setUseRun] = useState(false);
  useEffect(() => setRef(initialRef), [initialRef]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<ReviewResult | null>(null);
  const [earlier, setEarlier] = useState<{ folder: string; reports: ReviewRow[] } | null>(null);
  const [projDir, setProjDir] = useState("");
  const loadEarlier = () => api.reviewReports().then(setEarlier).catch(() => setEarlier(null));
  useEffect(() => {
    api.snapshots().then(setSnaps).catch(() => setSnaps([]));
    api.summary().then((s) => setProjDir((s as { project_dir?: string }).project_dir ?? "")).catch(() => setProjDir(""));
    loadEarlier();
  }, []);
  const kept = snaps.filter((s, i) => i === 0 || s.kind === "checkpoint" || s.kind === "auto");
  const create = () => {
    setBusy(true); setErr(null); setRes(null);
    api.reviewCreate({ since: since || undefined, title: title.trim() || undefined, structure, equiv, ref: ref.trim() || undefined, run: useRun ? outputRun.get() ?? undefined : undefined })
      .then((r) => { setRes(r); loadEarlier(); }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div className="review-box" data-testid="review-box">
      {!bare && <div className="xtable-title">Change report {onClose && <button className="small" style={{ float: "right" }} onClick={onClose}>✕</button>}</div>}
      <div className="muted small">One page with everything, for designers, DV and reviewers: a summary, the changes by ECR, the change log (why / who / when, also
        reverted ones), every changed file with its diff (<span className="rv-tag rv-soc">by SoC Builder</span> change sets and recipe steps, or <span className="rv-tag rv-out">outside SoC Builder</span>:
        another editor, a script, a new delivery), the design structure and the equivalence check. The page has its own ECR filter.</div>
      <label className="cs-f"><span>Compare from</span>
        <select data-testid="review-since" value={since} onChange={(e) => setSince(e.target.value)}>
          {kept.map((s, i) => <option key={s.snapshot_id} value={i === 0 ? "" : s.snapshot_id}>
            {snapTime(s)} · {i === 0 ? "the baseline (first build)" : s.kind === "auto" ? "auto snapshot" : `checkpoint${s.recipe ? ` (recipe ${s.recipe})` : ""}`}{i > 0 && i === kept.length - 1 ? " (latest)" : ""} · {s.snapshot_id.slice(0, 10)}
          </option>)}
        </select></label>
      <label className="cs-f" title="Only the changes applied by SoC Builder for these ECRs (e.g. what DV needs for one or a few requests); (no ECR) = the changes applied without one"><span>Only ECR(s)</span>
        <input data-testid="review-ref" value={ref} placeholder="optional, e.g. ECR0001, ECR0002 (default: every change)" onChange={(e) => setRef(e.target.value)} /></label>
      <label className="chk" data-testid="review-run">{outputRun.get() && <><input type="checkbox" checked={useRun} onChange={(e) => setUseRun(e.target.checked)} /> Put it in the current output run</>}</label>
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
          <span key={g.ref} style={{ marginRight: 8 }}><span className={`ecr-tag${g.ref.startsWith("(") || g.ref.startsWith("outside") ? " none" : ""}${onRecord ? " click" : ""}`}
                  title={onRecord ? `${g.ref}: open its change record` : g.ref} data-testid={`review-ecr-${g.ref}`}
                  onClick={onRecord ? () => onRecord(g.ref) : undefined}>{refLabel(g.ref)}</span>
            {" "}<span className="muted">{g.files.length} file(s)</span></span>))}</div>}
        {res.equivalence && <EquivTable modules={res.equivalence.modules} summary={res.equivalence.summary} projectDir={projDir} />}
        <div><a data-testid="review-open" href={reviewPageUrl(res.folder)} target="_blank" rel="noreferrer">Open the report</a>
          <span className="muted small"> · {res.folder}</span>{" "}
          <button className="small" onClick={() => navigator.clipboard?.writeText(res.folder)}>copy path</button></div>
        <div className="muted small">The folder also has changes.patch, before/ and after/ (vimdiff before/FILE after/FILE), change-log.csv, report.yaml and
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

function EquivTable({ modules, summary, projectDir }: { modules: EquivModule[]; summary: EquivResult["summary"]; projectDir?: string }) {
  const [openLog, setOpenLog] = useState<string | null>(null);
  const [logText, setLogText] = useState<Record<string, string>>({});
  const [logErr, setLogErr] = useState<Record<string, string>>({});
  const toggleLog = (m: EquivModule) => {
    if (!m.log) return;
    if (openLog === m.log) { setOpenLog(null); return; }
    setOpenLog(m.log);
    if (logText[m.log] !== undefined) return;
    const normLog = m.log.replace(/\\/g, "/");
    const normRoot = (projectDir ?? "").replace(/\\/g, "/").replace(/\/+$/, "");
    const rel = normRoot && normLog.startsWith(normRoot + "/") ? normLog.slice(normRoot.length + 1) : normLog;
    api.wsText(rel)
      .then((w) => setLogText((t) => ({ ...t, [m.log!]: w.text })))
      .catch((e) => setLogErr((er) => ({ ...er, [m.log!]: e.message })));
  };
  return (
    <div className="small" data-testid="equiv-table">
      <div><b>Equivalence:</b> {summary.EQUIVALENT} equivalent, {summary["NOT PROVEN"]} not proven, {summary["INTERFACE CHANGED"]} interface
        changed, {summary["NOT CHECKED"]} not checked; {summary.unchanged} unchanged module(s) not compared.</div>
      <ul className="review-files">{modules.map((m, i) => (
        <li key={m.module + i} data-testid={`equiv-${m.module}`}><span className={`rv-tag ${VERDICT_CLS[m.verdict]}`} title={VERDICT_HELP[m.verdict]}>{m.verdict}</span>{" "}
          <code>{m.module}</code> <span className="muted">{m.language}{Object.keys(m.params).length ? ` ${JSON.stringify(m.params)}` : ""}</span>
          {m.log && <> <button className="small" data-testid={`equiv-log-${m.module}`} onClick={() => toggleLog(m)}>{openLog === m.log ? "Hide log" : "View log"}</button></>}
          {m.reason && <div className="muted">{m.reason}</div>}
          {m.differences.length > 0 && <div className="muted">{m.differences.slice(0, 8).join(" · ")}{m.differences.length > 8 ? ` · +${m.differences.length - 8} more` : ""}</div>}
          {m.black_boxes.length > 0 && <div className="muted">black boxes: {m.black_boxes.join(", ")}</div>}
          {m.log && openLog === m.log && (
            <div data-testid={`equiv-log-box-${m.module}`} style={{ marginTop: 4 }}>
              {logErr[m.log] && <div className="err">{logErr[m.log]}</div>}
              {logText[m.log] !== undefined ? (
                <>
                  <div className="xrow small"><code>{m.log}</code>
                    <button className="small" onClick={() => navigator.clipboard?.writeText(logText[m.log!])}>copy log</button></div>
                  <pre className="xcode" style={{ maxHeight: 260, overflow: "auto" }}>{logText[m.log]}</pre>
                </>
              ) : !logErr[m.log] ? <div className="muted">loading log…</div> : null}
            </div>
          )}
        </li>))}</ul>
    </div>
  );
}

/** History > Check equivalence…: every module that changed since a build, in a scope (default the whole design). */
export function EquivBox({ onClose, initialScope = "", bare }: { onClose?: () => void; initialScope?: string; bare?: boolean }) {
  const [snaps, setSnaps] = useState<SnapRow[]>([]);
  const [since, setSince] = useState("");
  const [scope, setScope] = useState(initialScope);
  const [depth, setDepth] = useState(8);
  const [projDir, setProjDir] = useState("");
  const [useRun, setUseRun] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<EquivResult | null>(null);
  useEffect(() => { setScope(initialScope); }, [initialScope]);
  useEffect(() => {
    api.snapshots().then(setSnaps).catch(() => setSnaps([]));
    api.summary().then((s) => setProjDir((s as { project_dir?: string }).project_dir ?? "")).catch(() => setProjDir(""));
  }, []);
  const kept = snaps.filter((s, i) => i === 0 || s.kind === "checkpoint" || s.kind === "auto");
  const prev = snaps.length > 1 ? snaps[snaps.length - 2] : snaps[0];   // the default: the build before the latest
  const run = () => {
    setBusy(true); setErr(null); setRes(null);
    api.equivCheck({ scope: scope.trim() || undefined, since: since || undefined, depth: Math.max(1, Math.min(64, Number(depth) || 8)), run: useRun ? outputRun.get() ?? undefined : undefined }).then(setRes).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div className="review-box" data-testid="equiv-box">
      {!bare && <div className="xtable-title">Equivalence check {onClose && <button className="small" style={{ float: "right" }} onClick={onClose}>✕</button>}</div>}
      <div className="muted small">Each module whose RTL changed is compared before / now on its own, with its sub-instances as black boxes
        (SystemVerilog and VHDL; Yosys). Unchanged modules are not compared. Build &amp; Check first.</div>
      <label className="cs-f"><span>Scope</span>
        <input data-testid="equiv-scope" value={scope} placeholder="the whole design, or an instance path (soc_top.u_cluster)" onChange={(e) => setScope(e.target.value)} /></label>
      <label className="cs-f"><span>Compare with</span>
        <select data-testid="equiv-since" value={since} onChange={(e) => setSince(e.target.value)}>
          <option value="">{prev ? `${snapTime(prev)} · ` : ""}the previous build (what the last change did){prev ? ` · ${prev.snapshot_id.slice(0, 10)}` : ""}</option>
          {kept.map((s, i) => <option key={s.snapshot_id} value={i === 0 ? "baseline" : s.snapshot_id}>
            {snapTime(s)} · {i === 0 ? "the baseline (first build)" : s.kind === "auto" ? "auto snapshot" : `checkpoint${s.recipe ? ` (recipe ${s.recipe})` : ""}`}{i > 0 && i === kept.length - 1 ? " (latest)" : ""} · {s.snapshot_id.slice(0, 10)}
          </option>)}
        </select></label>
      <label className="cs-f" title="Sequential induction depth for Yosys equiv_simple / equiv_induct (1..64; higher proves deeper pipelines but takes longer)"><span>Induction depth</span>
        <input type="number" data-testid="equiv-depth" min={1} max={64} style={{ width: 70 }} value={depth}
               onChange={(e) => setDepth(Math.max(1, Math.min(64, Number(e.target.value) || 8)))} /></label>
      <label className="chk" data-testid="equiv-run-in">{outputRun.get() && <><input type="checkbox" checked={useRun} onChange={(e) => setUseRun(e.target.checked)} /> Put it in the current output run</>}</label>
      <div className="xrow"><button className="primary" data-testid="equiv-run" disabled={busy} onClick={run}>{busy ? "Checking…" : "Check equivalence"}</button></div>
      {busy && <div className="muted small">each changed module: reading both versions, proving (a few seconds per module)…</div>}
      {err && <div className="err" data-testid="equiv-error">{err}</div>}
      {res && <div className={`xnote ${res.modules.every((m) => m.verdict === "EQUIVALENT") ? "ok" : "warn"}`} data-testid="equiv-result">
        <EquivTable modules={res.modules} summary={res.summary} projectDir={projDir} />
        {!res.modules.length && <div>No module changed in {res.scope} since {res.compared.from.what}.</div>}
        {res.notes.map((n) => <div key={n} className="muted small">{n}</div>)}
        <div className="muted small">Result, Yosys scripts and logs: {res.folder} <button className="small" onClick={() => navigator.clipboard?.writeText(res.folder)}>copy path</button></div>
      </div>}
    </div>
  );
}

export type ReportTab = "record" | "review" | "equiv";
const TABS: [ReportTab, string, string][] = [
  ["record", "By ECR", "Why / who / when: every applied change by ECR number, for the whole project"],
  ["review", "Change report", "Write ONE report (HTML): by ECR, the change log, the diffs since a build (also edits made outside SoC Builder), structure, equivalence"],
  ["equiv", "Equivalence", "Does each changed module still behave the same? (formal, per module)"],
];

/** One place for the change reports: the ECR record (the register of applied changes), the review report (the diffs) and
 *  the equivalence check, linked: an ECR of the record opens its review report, an ECR of a review opens its record. */
export function ChangeReports({ initial = "record", onClose }: { initial?: ReportTab; onClose?: () => void }) {
  const [tab, setTab] = useState<ReportTab>(initial);
  const [filter, setFilter] = useState("");          // one or more ECRs, shared by the record and the review
  const [all, setAll] = useState<string[]>([]);      // every ECR of the project (the chips)
  useEffect(() => setTab(initial), [initial]);
  useEffect(() => { api.ecrRecord().then((r) => setAll(r.by_ref.map((g) => g.ref))).catch(() => setAll([])); }, []);
  const picked = filter.split(/[\s,;]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
  const has = (r: string) => (r === "(no ECR)" ? /\(no ecr\)/i.test(filter) : picked.includes(r.toUpperCase()));
  const toggle = (r: string) => {
    const now = all.filter((x) => (x === r ? !has(x) : has(x)));
    setFilter(now.join(", "));
  };
  return (
    <div className="review-box" data-testid="reports">
      <div className="xtable-title rep-tabs">Changes
        {TABS.map(([k, label, tip]) => <button key={k} className={`small rep-tab${tab === k ? " on" : ""}`} data-testid={`rep-tab-${k}`}
                                               title={tip} onClick={() => setTab(k)}>{label}</button>)}
        {onClose && <button className="small" style={{ marginLeft: "auto" }} data-testid="reports-close" onClick={onClose}>✕</button>}</div>
      {tab !== "equiv" && <div className="rep-filter small" data-testid="rep-filter">
        <label className="cs-f" title="Show only the changes of one or more ECRs, in the record and in the review report"><span>ECR filter</span>
          <input data-testid="rep-filter-input" value={filter} placeholder="every change; or ECR0001, ECR0002 …" onChange={(e) => setFilter(e.target.value)} /></label>
        {all.map((r) => <button key={r} className={`small ecr-chip${has(r) ? " on" : ""}`} data-testid={`rep-chip-${r}`} onClick={() => toggle(r)}>{refLabel(r)}</button>)}
        {filter && <button className="small" data-testid="rep-filter-clear" onClick={() => setFilter("")}>all</button>}</div>}
      {tab === "record" && <ChangeRecord bare filter={filter} onReview={(r) => { if (!has(r)) setFilter(r); setTab("review"); }} />}
      {tab === "review" && <ReviewBox bare initialRef={filter} onRecord={(r) => { setFilter(r); setTab("record"); }} />}
      {tab === "equiv" && <EquivBox bare />}
    </div>
  );
}
