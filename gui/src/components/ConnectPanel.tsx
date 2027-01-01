/* eslint-disable @typescript-eslint/no-explicit-any */
import { useEffect, useState } from "react";
import { api, type EcrInput } from "../api";
import { EcrFields, ecrProblem, useEcrInput, useEcrSettings } from "./Ecr";
import { NEW_PIN, type Candidate, type CandidateList, type DrawProposal, type DrawnWire, type PlanResult } from "../types";

interface Props {
  port: string | null;       // an input port picked in the properties panel ("Connect…")
  drawn: DrawnWire | null;   // or a wire drawn between two pins in the schematic
  onApplied: () => void;
  readOnly?: boolean;
}

const IDENT = /^[A-Za-z_][A-Za-z0-9_$]*$/;

/** Every previewed plan remembers the operations it came from, so any panel can offer "Add to Change set" (queue now, apply
 *  many changes once). `queueBridge.add` is wired by App to the Change set queue. */
const planOps = new Map<string, Record<string, unknown>[]>();
const planRevalidate = new Map<string, (accept: boolean, validationScope?: "auto" | "full") => void>();
export const queueBridge: { add?: (ops: Record<string, unknown>[]) => void } = {};

/** The reviewed-apply part shared by both ways in: patch, validation, explicit confirmation. */
export function PlanView({ plan, busy, onApply, noQueue, progressText, acceptNewFindings, onAcceptNewFindings, onRevalidate, readOnly }: {
  plan: PlanResult; busy: boolean; onApply: (overrideReason?: string, trace?: EcrInput) => void; noQueue?: boolean;
  progressText?: string | null; acceptNewFindings?: boolean; onAcceptNewFindings?: (v: boolean) => void;
  onRevalidate?: (accept: boolean, validationScope?: "auto" | "full") => void; readOnly?: boolean;
}) {
  const [reviewed, setReviewed] = useState(false);
  const [why, setWhy] = useState("");
  const [ecr, setEcr] = useEcrInput();
  const ecrSet = useEcrSettings();
  const ecrBad = ecrProblem(ecrSet, { refs: ecr.refs, reason: ecr.reason || why });
  const [ovr, setOvr] = useState<{ allowed: boolean; blockers: string[] } | null>(null);
  const [acceptLocal, setAcceptLocal] = useState(!!acceptNewFindings);
  useEffect(() => { setReviewed(false); setWhy(""); setOvr(null); }, [plan.plan_id]);
  useEffect(() => { if (acceptNewFindings !== undefined) setAcceptLocal(acceptNewFindings); }, [acceptNewFindings]);
  useEffect(() => {
    if (plan.status === "FAILED") api.overrideCheck(plan.plan_id).then(setOvr).catch(() => setOvr(null));
  }, [plan.plan_id, plan.status]);
  const v = plan.validation;
  const vScope = v?.validation_scope;
  const vSecs = v?.validation_seconds;
  const fmtSecs = (s: number) => (s < 10 ? `${s.toFixed(2)}s` : `${s.toFixed(1)}s`);
  const isScoped = !!vScope?.startsWith("scoped:");
  const reval = onRevalidate ?? planRevalidate.get(plan.plan_id);
  const acceptVal = acceptNewFindings !== undefined ? acceptNewFindings : acceptLocal;
  const setAcceptVal = (next: boolean) => { setAcceptLocal(next); onAcceptNewFindings?.(next); };
  return (
    <div data-testid="plan-result">
      {busy && progressText && <div className="muted small" data-testid="plan-progress">{progressText}</div>}
      <div className="plan-status-row">
        <span className={`pill ${plan.status === "VALIDATED" ? "pass" : "fail"}`} data-testid="plan-status">{plan.status}</span>{" "}
        <span className="muted">{plan.plan_id} · {plan.files_affected.join(", ") || "no files"}</span>
        {vScope === "full" && vSecs != null && (
          <span className="muted small" data-testid="plan-validation-scope"> (full chip · {fmtSecs(vSecs)})</span>
        )}
      </div>
      {isScoped && (
        <div className="plan-scope-row" data-testid="plan-validation-scope">
          <span className="pill pass plan-scope-badge" title="Sound fast local-scope validation (untouched sibling/outer hierarchy stubbed)">
            Fast local scope: <code>{vScope!.slice("scoped:".length)}</code>
            {vSecs != null ? ` (${fmtSecs(vSecs)})` : ""}
          </span>
          {reval && !readOnly && (
            <button className="small" data-testid="btn-validate-full" disabled={busy}
                    title="Re-run validation against the full chip"
                    onClick={() => reval(acceptVal, "full")}>Run full-chip validation</button>
          )}
        </div>
      )}
      {plan.status === "REJECTED" && (
        <div className="warnbox" data-testid="plan-rejected">
          {plan.preconditions.filter((p) => !p.ok).map((p) => <div key={p.id}>{p.detail || p.description}</div>)}
        </div>
      )}
      {plan.report.promotions?.filter((pr) => pr.ports_added.length > 0).map((pr, i) => (
        <div key={`${pr.name}-${i}`} className="promo" data-testid="plan-promotion">
          crosses {pr.boundaries_crossed.join(", ")} · ports added: {pr.ports_added.map((x) => `${x.module}.${x.name} (${x.direction})`).join(", ")}
          {pr.signal_added && <> · wire {pr.signal_added.module}.{pr.signal_added.name}</>}
        </div>
      ))}
      {v && (
        <div className="stages" data-testid="plan-stages">
          {v.stages.map((s) => <span key={s.name} className={`stage ${s.status}`} title={s.detail}>{s.status === "PASS" ? "✓" : "✗"} {s.name}</span>)}
          {[...v.semantic_failures, ...v.unexpected_changes, ...v.new_errors].map((x) => <div key={x} className="err">{x}</div>)}
          {v.new_errors.length > 0 && !v.semantic_failures.length && !v.unexpected_changes.length && (
            <div className="muted small" data-testid="plan-accept-hint">The edit itself is correct but leaves {v.new_errors.length} new error finding(s)
              (e.g. a net without a driver). If that is intended, tick “accept new findings” and preview again.
              {reval && !readOnly && (
                <div className="apply-row" style={{ marginTop: 4 }}>
                  <label className="chk"><input type="checkbox" data-testid="plan-accept-chk" checked={acceptVal}
                    onChange={(e) => setAcceptVal(e.target.checked)} /> accept new findings</label>
                  <button className="small" data-testid="plan-revalidate-accept" disabled={busy || !acceptVal}
                    onClick={() => reval(true)}>Re-preview accepting findings</button>
                </div>
              )}
            </div>)}
          {(v as any).accepted_findings?.map((x: string) => <div key={x} className="warnline" data-testid="plan-accepted">accepted: {x}</div>)}
          {v.delta.findings_resolved?.map((x) => <div key={x} className="okline" data-testid="plan-resolved">resolved: {x}</div>)}
          {v.delta.findings_added?.map((x) => <div key={x} className="err" data-testid="plan-new-finding">new: {x}</div>)}
        </div>
      )}
      {plan.patch && <pre className="patch" data-testid="plan-patch">{plan.patch.split("\n").map((l, i) => (
        <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : ""}>{l}</div>
      ))}</pre>}
      {!noQueue && !readOnly && plan.status !== "REJECTED" && planOps.get(plan.plan_id) && queueBridge.add && (
        <div className="apply-row"><button className="cs-btn has-items" data-testid="btn-add-to-changeset" title="Keep this change in the Change set and apply it together with others, in one go"
          onClick={() => { queueBridge.add?.(planOps.get(plan.plan_id)!); }}>Add to Change set (apply later with others)</button></div>
      )}
      {!readOnly && (plan.status === "VALIDATED" || (plan.status === "FAILED" && ovr?.allowed)) && <EcrFields value={ecr} onChange={setEcr} settings={ecrSet}
          ips={plan.files_affected.map((f) => f.split(/[\\/]/).pop()!.replace(/\.\w+$/, "")).join(",")} />}
      {plan.status === "VALIDATED" && (
        <div className="apply-row">
          <label className="chk"><input type="checkbox" data-testid="chk-reviewed" disabled={readOnly} checked={reviewed}
            onChange={(e) => setReviewed(e.target.checked)} /> I reviewed this patch</label>
          <button data-testid="btn-apply" className="primary" disabled={!reviewed || busy || !!ecrBad || readOnly} title={readOnly ? "read-only snapshot" : ecrBad ?? undefined}
            onClick={() => onApply(undefined, ecr)}>Apply to RTL files</button>
        </div>
      )}
      {plan.status === "FAILED" && ovr && (
        <div className="override-box" data-testid="override-box">
          {ovr.allowed ? (<>
            <div className="small"><b>Apply anyway?</b> The patched design still parses, compiles and elaborates; only the checks above failed.
              You can apply it after review: the reason and the failed checks are recorded with the change, and History can revert it.</div>
            <label className="chk"><input type="checkbox" data-testid="chk-override-reviewed" disabled={readOnly} checked={reviewed}
              onChange={(e) => setReviewed(e.target.checked)} /> I reviewed the patch and the failed checks</label>
            <input data-testid="override-reason" disabled={readOnly} placeholder="Reason (required), e.g. clock gated later / intentional for bring-up" value={why} onChange={(e) => setWhy(e.target.value)} />
            <button data-testid="btn-apply-anyway" className="danger" disabled={!reviewed || !why.trim() || busy || !!ecrBad || readOnly} title={readOnly ? "read-only snapshot" : ecrBad ?? undefined}
              onClick={() => onApply(why.trim(), ecr)}>Apply anyway</button>
          </>) : (
            <div className="small muted" data-testid="override-blocked">Cannot be applied, even after review: the patched design does not build
              ({ovr.blockers.join("; ")}).</div>)}
        </div>)}
    </div>
  );
}

/** Hook: run a plan, apply it, recompile, tell the app. */
export function usePlan(onApplied: () => void) {
  const [plan, setPlan] = useState<PlanResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [accept, setAccept] = useState(false);
  const [lastOps, setLastOps] = useState<Record<string, unknown>[] | null>(null);
  // while a preview runs: the validation stage and elapsed time (the compile of a big design takes many minutes)
  const [validating, setValidating] = useState(false);
  const [progressText, setProgressText] = useState<string | null>(null);
  useEffect(() => {
    if (!validating) { setProgressText(null); return; }
    let stop = false;
    const tick = () => api.editProgress().then((p) => {
      if (stop || !p.running) return;
      const e = p.elapsed ?? 0;
      const t = e >= 60 ? `${Math.floor(e / 60)} min ${Math.round(e % 60)} s` : `${Math.round(e)} s`;
      setProgressText(`${p.stage || "validating"}  ·  ${t}`);
    }).catch(() => { /* older server: keep the plain text */ });
    tick();
    const id = setInterval(tick, 2000);
    return () => { stop = true; clearInterval(id); };
  }, [validating]);
  const preview = (ops: Record<string, unknown>[], acc = accept, validationScope?: "auto" | "full") => {
    setBusy(true); setValidating(true); setPlan(null); setErr(null); setDone(null); setLastOps(ops); setAccept(acc);
    api.planOps(ops, acc, validationScope).then((p) => {
      if (planOps.size > 200) { const first = planOps.keys().next().value; if (first) { planOps.delete(first); planRevalidate.delete(first); } }
      planOps.set(p.plan_id, ops);
      planRevalidate.set(p.plan_id, (nextAcc: boolean, nextScope?: "auto" | "full") => preview(ops, nextAcc, nextScope));
      setPlan(p);
    }).catch((e) => setErr(e.message)).finally(() => { setBusy(false); setValidating(false); });
  };
  const adopt = (p: PlanResult, ops?: Record<string, unknown>[]) => {
    setErr(null); setDone(null);
    if (ops) {
      setLastOps(ops);
      planOps.set(p.plan_id, ops);
      planRevalidate.set(p.plan_id, (nextAcc: boolean, nextScope?: "auto" | "full") => preview(ops, nextAcc, nextScope));
    }
    setPlan(p);
  };
  const apply = (overrideReason?: string, trace?: EcrInput) => {
    if (!plan) return;
    setBusy(true);
    let rec = "";
    api.apply(plan.plan_id, overrideReason, trace).then((a) => { rec = a.trace ? (a.trace.refs.length ? ` for ${a.trace.refs.join(" ")}` : " (no ECR)") : ""; return api.recompile(); })
      .then((r) => { setDone(`Applied${rec}${overrideReason ? " with override" : ""}. Recompiled: ${r.snapshot_id} (${r.findings} finding(s))`); setPlan(null); onApplied(); })
      .catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const reset = () => { setPlan(null); setErr(null); setDone(null); setLastOps(null); };
  return { plan, busy, err, done, preview, apply, reset, progressText, accept, setAccept, lastOps, adopt };
}

// =====================================================================================================
/** Pick a source for an input port: type to search every signal/port, or create a new wire / port. */
function PortConnect({ port, onApplied, readOnly }: { port: string; onApplied: () => void; readOnly?: boolean }) {
  const [q, setQ] = useState("");
  const [qLive, setQLive] = useState("");
  const [list, setList] = useState<CandidateList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<Candidate | null>(null);
  const [bits, setBits] = useState("");
  const [name, setName] = useState("");
  const [newName, setNewName] = useState("");
  const [parentDef, setParentDef] = useState<string | null>(null);
  const [replace, setReplace] = useState(false);
  const P = usePlan(onApplied);
  const parent = port.split(".").slice(0, -2).join(".");
  const pinName = port.split(".").pop() ?? "";

  useEffect(() => { const t = setTimeout(() => setQLive(q), 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => { setSel(null); setBits(""); setName(""); setQ(""); setQLive(""); setNewName(""); P.reset(); },  // eslint-disable-line react-hooks/exhaustive-deps
    [port]);
  useEffect(() => {
    setErr(null);
    api.candidates(port, qLive || undefined).then(setList).catch((e) => setErr(e.message));
  }, [port, qLive]);
  useEffect(() => { setReplace(!!list?.currently_connected); }, [list?.currently_connected, port]);
  useEffect(() => { api.instance(parent).then((d) => setParentDef(d.definition)).catch(() => setParentDef(null)); }, [parent]);

  if (err) return <div className="err" data-testid="connect-error">{err}</div>;
  if (!list) return <div className="empty">ranking candidates…</div>;
  const w = list.destination_width ?? 1;
  const nm = newName.trim() || (IDENT.test(qLive) ? qLive : "");
  const nameOk = IDENT.test(nm);
  const doReplace = !!list.currently_connected && replace;

  const choose = (c: Candidate) => { if (!c.usable) return; setSel(c); setBits(c.suggested_bits ?? ""); P.reset(); };
  const selOps = (): Record<string, unknown>[] => {
    if (!sel) return [];
    if (doReplace && sel.strategy === "SAME_SCOPE") {
      return [{ operation: "reconnect", source: sel.request.source, destination: port, bits: bits.trim() || null }];
    }
    return [{
      operation: "connect", source: sel.request.source, destination: port, bits: bits.trim() || null,
      strategy: sel.strategy, promoted_name: name.trim() || null,
      ...(doReplace ? { replace_existing: true } : {}),
    }];
  };
  const newWireOps = (): Record<string, unknown>[] => parentDef ? [
    { operation: "add_signal", module: parentDef, name: nm, width: w },
    doReplace ? { operation: "reconnect", source: nm, destination: port }
      : { operation: "connect", source: nm, destination: port, strategy: "SAME_SCOPE" }] : [];
  const newPortOps = (): Record<string, unknown>[] => parentDef ? [
    { operation: "add_port", module: parentDef, name: nm, direction: "input", width: w },
    doReplace ? { operation: "reconnect", source: nm, destination: port }
      : { operation: "connect", source: nm, destination: port, strategy: "SAME_SCOPE" }] : [];
  const previewSel = () => { const ops = selOps(); if (ops.length) P.preview(ops); };
  const previewNewWire = () => { const ops = newWireOps(); if (ops.length) P.preview(ops); };
  const previewNewPort = () => { const ops = newPortOps(); if (ops.length) P.preview(ops); };

  return (
    <div className="connect" data-testid="connect-panel">
      <div className="connect-cands">
        <div className="trace-head">
          Sources for <b data-testid="connect-port">{port}</b>{w > 1 ? ` [${w - 1}:0]` : ""}
          {list.currently_connected && <span className="badge warning">currently bound to {list.currently_connected}</span>}
        </div>
        <div className="search-row">
          <input data-testid="connect-search" placeholder="type to search every signal and port (name or path)…" value={q}
                 onChange={(e) => setQ(e.target.value)} />
          <span className="muted">{list.candidates.length} shown · {list.considered} signals {qLive ? "match" : "considered"}</span>
        </div>
        <div className="muted" style={{ padding: "0 12px 4px" }} data-testid="connect-note">{list.note}</div>
        {P.done && <div className="okbox" data-testid="connect-done">{P.done}</div>}
        <table className="grid">
          <thead><tr><th>Score</th><th>Candidate</th><th>Scope</th><th>Why</th></tr></thead>
          <tbody>
            {list.candidates.map((c, i) => (
              <tr key={c.path} className={`${sel?.path === c.path ? "sel" : ""} ${c.usable ? "" : "unusable"}`}
                  data-testid={`cand-${i}`} onClick={() => choose(c)} title={c.problem ?? ""}>
                <td data-testid={`cand-score-${i}`}>{c.usable ? c.score : "—"}</td>
                <td><code>{c.path}</code> <span className="muted">[{c.width}]</span></td>
                <td>{c.strategy === "SAME_SCOPE" ? "same module" : `promote · ${c.boundaries} boundar${c.boundaries === 1 ? "y" : "ies"}`}</td>
                <td className="muted">{c.usable ? c.reasons.join("; ") : `not usable: ${c.problem}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.candidates.length === 0 && <div className="empty">Nothing matches. You can create it on the right.</div>}
      </div>

      <div className="connect-plan">
        {readOnly && <div className="xnote warn small" data-testid="connect-readonly" style={{ marginBottom: 6 }}>Read-only snapshot: switch to the latest snapshot to preview or apply connections.</div>}
        <div className="create" data-testid="connect-create">
          <b>Create something new</b>
          <div className="form">
            <label>name <input data-testid="new-name" value={newName} placeholder={nm || "identifier"}
                               onChange={(e) => setNewName(e.target.value)} /></label>
            <button data-testid="btn-new-wire" disabled={!nameOk || !parentDef || P.busy || readOnly} onClick={previewNewWire}
                    title={`declare a ${w}-bit wire in ${parentDef ?? parent} and connect ${pinName} to it`}>New wire in {parent.split(".").pop()}</button>
            <button data-testid="btn-new-port" disabled={!nameOk || !parentDef || P.busy || readOnly} onClick={previewNewPort}
                    title={`add an input port to module ${parentDef ?? parent} and connect ${pinName} to it`}>New input port on {parentDef ?? "parent"}</button>
          </div>
        </div>
        {list.currently_connected && (
          <label className="chk small" style={{ marginBottom: 6 }}>
            <input type="checkbox" data-testid="connect-replace" checked={replace} onChange={(e) => { setReplace(e.target.checked); P.reset(); }} />
            {" "}Replace existing connection (<code>{list.currently_connected}</code>)
          </label>
        )}
        {!sel && <div className="empty">Choose a candidate, or create a new wire / port. Nothing is connected automatically.</div>}
        {sel && (
          <div className="form">
            <div><b>{sel.path}</b> → <b>{port.split(".").slice(-2).join(".")}</b></div>
            <label>bits <input data-testid="connect-bits" value={bits} placeholder="msb:lsb (optional)" onChange={(e) => setBits(e.target.value)} /></label>
            {sel.strategy === "PROMOTE_THROUGH_PORTS" && (
              <label>new port name <input data-testid="connect-name" value={name} placeholder="default" onChange={(e) => setName(e.target.value)} /></label>
            )}
            <div className="xrow">
              <button data-testid="btn-preview" className="primary" disabled={P.busy || readOnly} onClick={previewSel}>{P.busy ? "Validating…" : "Preview & validate"}</button>
              {queueBridge.add && !readOnly && <button className="cs-btn has-items" data-testid="btn-connect-queue" disabled={P.busy}
                onClick={() => queueBridge.add?.(selOps())}>Add to Change set</button>}
            </div>
          </div>
        )}
        {P.busy && !P.plan && <div className="muted small" data-testid="plan-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
        {P.err && <div className="err" data-testid="connect-error">{P.err}</div>}
        {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} progressText={P.progressText} readOnly={readOnly} />}
      </div>
    </div>
  );
}

// =====================================================================================================
/** A wire drawn between two pins: show what it means (nets, ports created), then the usual review. */
function DrawConnect({ wire, onApplied, readOnly }: { wire: DrawnWire; onApplied: () => void; readOnly?: boolean }) {
  const [prop, setProp] = useState<DrawProposal | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [netName, setNetName] = useState("");
  const [bits, setBits] = useState("");
  const [pinName, setPinName] = useState("");
  const [pinWidth, setPinWidth] = useState("");
  const P = usePlan(onApplied);
  const hasNew = wire.from.endsWith(`.${NEW_PIN}`) || wire.to.endsWith(`.${NEW_PIN}`);

  const propose = (n = netName, b = bits, pn = pinName, pw = pinWidth) => {
    setErr(null); setProp(null); P.reset();
    api.propose({
      from_pin: wire.from, to_pin: wire.to, scope: wire.scope, net_name: n.trim() || null, bits: b.trim() || null,
      new_pin: hasNew ? { name: pn.trim() || undefined, width: pw.trim() ? Number(pw) : undefined } : null,
    }).then(setProp).catch((e) => setErr(e.message));
  };
  useEffect(() => { setNetName(""); setBits(""); setPinName(""); setPinWidth(""); propose("", "", "", ""); },  // eslint-disable-line react-hooks/exhaustive-deps
    [wire]);

  const makesNet = prop?.operations.some((o) => o.operation === "add_signal");
  return (
    <div className="connect draw" data-testid="draw-panel">
      <div className="connect-cands drawinfo">
        <div className="trace-head">Wire drawn in <b>{wire.scope}</b></div>
        <div className="wire-line" data-testid="draw-wire"><code>{wire.from}</code> ⟶ <code>{wire.to}</code></div>
        {err && <div className="err" data-testid="draw-error">{err}</div>}
        {prop && (
          <>
            <div className="trace-head">This means</div>
            <ul className="summary" data-testid="draw-summary">{prop.summary.map((s) => <li key={s}>{s}</li>)}</ul>
            {prop.warnings.map((w) => <div key={w} className="warnbox" data-testid="draw-warning">{w}</div>)}
          </>
        )}
        <div className="form">
          {(makesNet || (err ?? "").includes("net name")) && (
            <label>net name <input data-testid="draw-net" value={netName} placeholder="default" onChange={(e) => setNetName(e.target.value)} /></label>
          )}
          {(prop?.needs_bits || bits) && (
            <label>{prop?.bits_side === "destination" ? "destination bits" : "source bits"} <input data-testid="draw-bits" value={bits} placeholder={prop?.bits_side === "destination" ? `msb:lsb of ${prop?.load_width ?? "?"} bits` : `msb:lsb of ${prop?.driver_width ?? "?"} bits`}
                                      onChange={(e) => setBits(e.target.value)} /></label>
          )}
          {hasNew && (
            <>
              <label>new pin name <input data-testid="draw-pin-name" value={pinName} onChange={(e) => setPinName(e.target.value)} /></label>
              <label>width <input data-testid="draw-pin-width" style={{ width: 50 }} value={pinWidth} placeholder="auto"
                                  onChange={(e) => setPinWidth(e.target.value)} /></label>
            </>
          )}
          <button data-testid="btn-update-proposal" onClick={() => propose()}>Update</button>
        </div>
      </div>
      <div className="connect-plan">
        {readOnly && <div className="xnote warn small" data-testid="draw-readonly" style={{ marginBottom: 6 }}>Read-only snapshot: switch to the latest snapshot to preview or apply connections.</div>}
        {P.done && <div className="okbox" data-testid="connect-done">{P.done}</div>}
        {prop && (
          <div className="xrow">
            <button data-testid="btn-preview" className="primary" disabled={P.busy || readOnly || (prop.needs_bits && !bits.trim())}
                    onClick={() => P.preview(prop.operations)}>{P.busy ? "Validating…" : "Preview & validate"}</button>
            {queueBridge.add && !readOnly && <button className="cs-btn has-items" data-testid="btn-draw-queue" disabled={P.busy || (prop.needs_bits && !bits.trim())}
                    onClick={() => queueBridge.add?.(prop.operations as Record<string, unknown>[])}>Add to Change set</button>}
          </div>
        )}
        {prop?.needs_bits && !bits.trim() && <span className="muted"> choose the {prop.bits_side === "destination" ? "destination" : "source"} bits first</span>}
        {P.busy && !P.plan && <div className="muted small" data-testid="plan-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
        {P.err && <div className="err" data-testid="connect-error">{P.err}</div>}
        {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} progressText={P.progressText} readOnly={readOnly} />}
      </div>
    </div>
  );
}

export function ConnectPanel({ port, drawn, onApplied, readOnly }: Props) {
  if (drawn) return <DrawConnect wire={drawn} onApplied={onApplied} readOnly={readOnly} />;
  if (!port) return (
    <div className="empty">
      Select an input port and press “Connect…”, or switch the schematic to <b>Pins</b> and drag a wire from one pin to another.
    </div>
  );
  return <PortConnect port={port} onApplied={onApplied} readOnly={readOnly} />;
}
