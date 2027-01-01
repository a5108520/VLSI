/* ECR / RFQ traceability: the request number(s) an applied change implements (as in Jira, Redmine or SPO), or the
   reason it has none; project.yaml trace: (required, pattern, links). Recorded with each apply in the change set
   (applied.json); History shows it, corrects it (an amendment, never a rewrite) and the change record sums it up. */
import { useEffect, useState } from "react";
import { api, composeRefs, localTime, reviewPageUrl, type EcrInput, type EcrRecord, type EcrSettings } from "../api";

const LAST = "socbuilder.lastEcr", LAST_LINK = "socbuilder.lastEcrLink";
let settingsP: Promise<EcrSettings> | null = null;
/** The project's trace settings (fetched once per page; refreshed by reloadEcrSettings). */
export function useEcrSettings(): EcrSettings | null {
  const [s, setS] = useState<EcrSettings | null>(null);
  useEffect(() => {
    settingsP ??= api.ecrRecord().then((r) => ({ ...r.settings, known: r.links ?? {} })).catch(() => ({ required: false, pattern: "^(ECR|RFQ)\\d{4}$", links: {} }));
    settingsP.then(setS);
  }, []);
  return s;
}
export const reloadEcrSettings = () => { settingsP = null; };

const URL_RE = /^https?:\/\/\S+$/i;
export const isUrl = (r: string) => URL_RE.test(r);
/** the numbers typed (NUMBER=link and [NUMBER](link) count as their number; a link alone counts as itself) */
export const splitRefs = (t: string) => t.split(/[\s,;]+/).filter(Boolean)
  .map((x) => /^\[([^\]]+)\]\(https?:\/\/[^)]+\)$/i.exec(x)?.[1] ?? (/^([^=\s]+)=https?:\/\//i.exec(x)?.[1] ?? x))
  .map((x) => (isUrl(x) ? x : x.toUpperCase()));
const prefixOf = (s: EcrSettings, ref: string) => Object.keys(s.links).sort((a, b) => b.length - a.length)
  .find((p) => ref.toUpperCase().startsWith(p.toUpperCase()) && ref.length > p.length);
/** as the server: a URL; a number matching the pattern; prefix + number for a links prefix the pattern does not govern */
function validRef(s: EcrSettings, re: RegExp, ref: string): boolean {
  if (isUrl(ref) || re.test(ref)) return true;
  const p = prefixOf(s, ref);
  if (!p || !/^[A-Za-z0-9_-]+$/.test(ref.slice(p.length))) return false;
  return ![...Array(12)].some((_, k) => re.test(p.toUpperCase() + "0".repeat(k + 1)) || re.test(p.toUpperCase() + "1".repeat(k + 1)));
}
export function ecrProblem(s: EcrSettings | null, v: EcrInput): string | null {
  if (!s) return null;
  let re: RegExp | null = null;
  try { re = new RegExp(s.pattern, "i"); } catch { re = null; }
  const bad = re ? splitRefs(v.refs).filter((r) => !validRef(s, re!, r)) : [];
  if (bad.length) return `${bad.join(", ")} is not a request number like ECR0001` + (Object.keys(s.links).length ? ` or ${Object.keys(s.links).join(" / ")}…` : "") + ", nor a link (http://…)";
  if (s.required && !splitRefs(v.refs).length && !v.reason.trim()) return "give the ECR number, or a reason why there is none";
  const link = (v.link ?? "").trim();
  if (link && !isUrl(link)) return "the link starts with http:// or https://";
  if (link && splitRefs(v.refs).filter((r) => !isUrl(r)).length > 1) return "one link per ECR: write ECR0001=http://… for each";
  return null;
}
export const ecrLink = (s: EcrSettings | null, ref: string, urls?: Record<string, string>): string | null => {
  if (isUrl(ref)) return ref;
  if (urls?.[ref]) return urls[ref];
  if (!s) return null;
  if (s.known?.[ref]) return s.known[ref];
  const k = prefixOf(s, ref);
  return k ? s.links[k].replace("{id}", ref).replace("{n}", ref.slice(k.length)) : null;
};
/** a URL reference shown short: host + last part (the whole URL in the tooltip / link) */
export const refLabel = (ref: string) => {
  if (!isUrl(ref)) return ref;
  try { const u = new URL(ref); const last = (u.pathname.split("/").filter(Boolean).pop() ?? "") + (u.search.length < 24 ? u.search : "");
    return `${u.hostname.split(".")[0]}/${last}`.slice(0, 40); } catch { return ref.slice(0, 40); }
};

/** ECR number(s) + reason, as asked before an apply (the last ECR typed is proposed again). */
export function useEcrInput(): [EcrInput, (v: EcrInput) => void] {
  const [v, setV] = useState<EcrInput>(() => ({ refs: localStorage.getItem(LAST) ?? "", reason: "", link: localStorage.getItem(LAST_LINK) ?? "" }));
  // with ECRs to tick, the remembered number is not proposed: each apply chooses its own
  useEffect(() => {
    const first = v;
    api.ecrList().then((r) => { if (r.ecrs.some((e) => e.status !== "closed" && e.status !== "rejected")) setV((now) => (now === first ? { ...now, refs: "", link: "" } : now)); }).catch(() => {});
  }, []);
  return [v, (x) => { setV(x); localStorage.setItem(LAST, x.refs); localStorage.setItem(LAST_LINK, x.link ?? ""); }];
}

/** Tick the ECRs of spec/ecr/ this change implements; those naming an edited block come first, then your own. */
function EcrPick({ value, onChange, ips, testid }: { value: EcrInput; onChange: (v: EcrInput) => void; ips: string; testid: string }) {
  const [list, setList] = useState<Awaited<ReturnType<typeof api.ecrList>>["ecrs"]>([]);
  useEffect(() => { api.ecrList(ips).then((r) => setList(r.ecrs.filter((e) => e.status !== "closed" && e.status !== "rejected"))).catch(() => setList([])); }, [ips]);
  if (!list.length) return null;
  const chosen = splitRefs(value.refs);
  const toggle = (id: string) => {
    const typed = value.refs.split(/[\s,;]+/).filter(Boolean);
    const off = chosen.includes(id);
    let next = off ? typed.filter((t) => splitRefs(t)[0] !== id) : [...typed, id];
    let link = value.link ?? "";
    if (link && chosen.length === 1) {   // the link belongs to the one number typed so far
      if (off && chosen[0] === id) link = "";
      else if (next.length > 1) { next = next.map((t) => (splitRefs(t)[0] === chosen[0] && !t.includes("=") ? `${t}=${link}` : t)); link = ""; }
    }
    onChange({ ...value, refs: next.join(" "), link });
  };
  return <div className="small" data-testid={`${testid}-pick`} style={{ display: "flex", gap: 8, flexWrap: "wrap", maxHeight: 80, overflow: "auto", width: "100%" }}>
    {list.map((e) => <label key={e.id} title={`${e.title} (${e.status}, ${e.owner})${e.matches ? ": names a block you are changing" : ""}`}>
      <input type="checkbox" checked={chosen.includes(e.id)} onChange={() => toggle(e.id)} /> {e.matches ? "\u2605 " : ""}{e.id}{e.title ? `: ${e.title.slice(0, 30)}` : ""}</label>)}
  </div>;
}

export function EcrFields({ value, onChange, settings, testid = "ecr", ips = "" }: { value: EcrInput; onChange: (v: EcrInput) => void;
  settings: EcrSettings | null; testid?: string; ips?: string }) {
  const problem = ecrProblem(settings, value);
  const noRef = !splitRefs(value.refs).length;
  return <div className="ecr-fields" data-testid={`${testid}-fields`}>
    <EcrPick value={value} onChange={onChange} ips={ips} testid={testid} />
    <label title="The request this change implements, as in Jira / Redmine / SPO: its number (e.g. ECR0001) or the full link of the ticket (several: separated by spaces)">
      <span>ECR</span>
      <input data-testid={`${testid}-refs`} className={problem && !noRef ? "bad" : ""} placeholder="ECR0001 or ticket link" value={value.refs}
        onChange={(e) => { const refs = e.target.value; const one = splitRefs(refs); const k = one.length === 1 ? settings?.known?.[one[0]] : undefined;
          onChange({ ...value, refs, link: k ?? (one.length === 1 && one[0] === splitRefs(value.refs)[0] ? value.link : "") }); }} style={{ width: 150 }} /></label>
    <label title="The ticket's page (Redmine / Jira / SPO): the ECR number is shown, the link is where it points. Given once, it is used for every change of that ECR.">
      <span>Link</span>
      <input data-testid={`${testid}-link`} placeholder="optional: http://…/issues/304108" value={value.link ?? ""}
        onChange={(e) => onChange({ ...value, link: e.target.value })} style={{ width: 240 }} /></label>
    <label title={settings?.required ? "Needed when there is no ECR number (project.yaml trace.required)" : "Optional: why this change"}>
      <span>{noRef ? "Reason (no ECR)" : "Note"}</span>
      <input data-testid={`${testid}-reason`} placeholder={noRef ? (settings?.required ? "required without an ECR, e.g. lint cleanup" : "optional") : "optional"}
        value={value.reason} onChange={(e) => onChange({ ...value, reason: e.target.value })} style={{ minWidth: 220, flex: 1 }} /></label>
    {problem && <span className="small bad" data-testid={`${testid}-problem`}>{problem}</span>}
  </div>;
}

export function EcrTags({ refs, reason, settings, urls }: { refs?: string[]; reason?: string; settings: EcrSettings | null; urls?: Record<string, string> }) {
  if (!refs?.length) return <span className="ecr-tag none" title={reason || "no ECR recorded"}>no ECR{reason ? `: ${reason.slice(0, 40)}` : ""}</span>;
  return <>{refs.map((r) => { const u = ecrLink(settings, r, urls);
    return u ? <a key={r} className="ecr-tag" href={u} title={u} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>{refLabel(r)}</a>
      : <span key={r} className="ecr-tag">{r}</span>; })}</>;
}

/** History: correct the ECR of an applied change set (recorded as an amendment). */
export function EcrAmend({ planId, refs, onDone }: { planId: string; refs: string[]; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [v, setV] = useState<EcrInput>({ refs: refs.join(" "), reason: "", link: "" });
  const [err, setErr] = useState<string | null>(null);
  const s = useEcrSettings();
  if (!open) return <button className="small" data-testid={`ecr-amend-${planId}`} title="Set or correct the ECR number of this change (recorded as an amendment)"
    onClick={() => setOpen(true)}>ECR…</button>;
  return <div className="ecr-amend">
    <EcrFields value={v} onChange={setV} settings={s} testid={`ecr-amend-${planId}`} />
    <button className="small primary" data-testid={`ecr-amend-save-${planId}`} disabled={!!ecrProblem(s, v) || (!v.refs.trim() && !v.reason.trim())}
      onClick={() => api.ecrAmend(planId, composeRefs(v), v.reason || undefined).then(() => { setOpen(false); onDone(); }).catch((e) => setErr(e.message))}>Save</button>
    <button className="small" onClick={() => setOpen(false)}>Cancel</button>
    {err && <div className="err">{err}</div>}
  </div>;
}

/** The change record: per ECR the change sets and files, the changes without an ECR; written as HTML / CSV / YAML. */
export function ChangeRecord({ onClose, onReview, bare, filter = "" }: {
  onClose?: () => void; onReview?: (ref: string) => void; bare?: boolean; filter?: string }) {
  const [rec, setRec] = useState<EcrRecord | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [written, setWritten] = useState<Record<string, string> | null>(null);
  useEffect(() => { setErr(null); api.ecrRecord(filter.trim() || undefined).then(setRec).catch((e) => setErr(e.message)); }, [filter]);
  const s = rec?.settings ?? null;
  return <div className={bare ? "" : "review-box"} data-testid="ecr-record">
    {!bare && <div className="xtable-title">Change record (ECR) {onClose && <button className="small" style={{ float: "right" }} onClick={onClose}>✕</button>}</div>}
    {err && <div className="err">{err}</div>}
    {rec && <>
      <div className="small" data-testid="ecr-counts">{rec.counts.change_sets} applied change set(s) · {rec.counts.refs} ECR(s)
        {rec.counts.without_ref > 0 && <> · <span className="bad">{rec.counts.without_ref} without an ECR</span></>}
        {rec.counts.reverted > 0 && <> · {rec.counts.reverted} reverted</>}
        {!rec.settings.required && <span className="muted"> · an ECR is optional (project.yaml <code>trace: required: true</code> asks for one, or a reason)</span>}</div>
      <table className="xtable small"><thead><tr><th>ECR</th><th>changes</th><th>files</th><th>by</th><th>last</th>{onReview && <th />}</tr></thead>
        <tbody>{rec.by_ref.map((g) => <tr key={g.ref} data-testid={`ecr-row-${g.ref}`}>
          <td>{g.ref === "(no ECR)" ? <span className="ecr-tag none">no ECR</span> : <EcrTags refs={[g.ref]} settings={s} urls={g.link ? { [g.ref]: g.link } : undefined} />}</td>
          <td>{g.applied}{g.reverted ? ` (+${g.reverted} reverted)` : ""}</td>
          <td title={g.files.join("\n")}>{g.files.slice(0, 3).map((f) => <div key={f}><code>{f}</code></div>)}{g.files.length > 3 && <div className="muted">+{g.files.length - 3} more</div>}</td>
          <td>{g.by.join(", ")}</td><td>{localTime(g.last, false)}</td>
          {onReview && <td><button className="small" data-testid={`ecr-review-${g.ref}`} onClick={() => onReview(g.ref)}
                                   title={g.ref === "(no ECR)" ? "Change report of the changes without an ECR" : `Change report of only ${g.ref}: its change log and diffs in one page`}>Report…</button></td>}</tr>)}</tbody></table>
      {filter.trim() && !rec.by_ref.length && <div className="muted small" data-testid="ecr-none">No applied change carries {filter}.</div>}
      <div className="xrow"><button className="small primary" data-testid="ecr-write" onClick={() => api.ecrReport(filter.trim() || undefined).then((r) => setWritten(r.files)).catch((e) => setErr(e.message))}>
        Write the change report{filter.trim() ? ` (${filter.trim()})` : ""}</button>
        <span className="muted small"> one report.html: by ECR, the change log, the diffs, structure (+ change-log.csv)</span></div>
      {written && <div className="xnote ok small" data-testid="ecr-written">Written: <a href={reviewPageUrl(written.folder)} target="_blank" rel="noreferrer">
        open the report</a> <code>{written.html}</code>
        <button className="small" onClick={() => navigator.clipboard?.writeText(written.folder)}>copy folder</button></div>}
    </>}
  </div>;
}
