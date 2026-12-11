import { useEffect, useMemo, useState } from "react";
import { EquivBox, ReviewBox } from "./ReviewReport";
import { ChangeRecord, EcrAmend, EcrTags, useEcrSettings } from "./Ecr";
import { api } from "../api";
import { PlanView, usePlan } from "./ConnectPanel";
import { saveQueueAsRecipe } from "./Recipes";

/* Change set composer: queue any semantic edit (ports, signals, rename, connections, parameters, filelist extraction),
   then ONE preview: a single atomic plan, validated in a temporary copy, reviewed and applied together. */
/* eslint-disable @typescript-eslint/no-explicit-any */

export type Op = Record<string, any> & { operation: string };

const KINDS: [string, string][] = [
  ["add_port", "Add port"], ["remove_port", "Remove port"], ["add_signal", "Add signal"], ["remove_signal", "Remove signal"],
  ["rename_local_signal", "Rename signal"], ["connect", "Connect port"], ["reconnect", "Reconnect port"], ["disconnect", "Disconnect port"],
  ["set_parameter", "Set parameter"], ["convert_named", "Convert to named connections"],
  ["flatten_instance", "Flatten instance (dissolve a level)"], ["move_instance", "Move instance into a sibling"], ["move_instance_out", "Move instance out (one level up)"], ["extract_filelist", "Extract filelist"],
];

export function describe(op: Op): string {
  switch (op.operation) {
    case "add_port": return `add ${op.direction} ${op.type ?? "logic"}${op.width > 1 ? ` [${op.width - 1}:0]` : ""} ${op.name} to ${op.module}`;
    case "remove_port": return `remove port ${op.name} from ${op.module}`;
    case "add_signal": return `add ${op.type ?? "logic"}${op.width > 1 ? ` [${op.width - 1}:0]` : ""} ${op.name} to ${op.module}`;
    case "remove_signal": return `remove signal ${op.name} from ${op.module}`;
    case "rename_local_signal": return `rename ${op.old_name} → ${op.new_name} in ${op.module}`;
    case "connect": return `connect ${op.destination} ← ${op.source}${op.bits ? `[${op.bits}]` : ""}${op.strategy === "PROMOTE_THROUGH_PORTS" ? " (through new ports)" : ""}`;
    case "reconnect": return `reconnect ${op.destination} ← ${op.source}${op.bits ? `[${op.bits}]` : ""}`;
    case "disconnect": return `disconnect ${op.port}`;
    case "set_parameter": return `set ${op.name} = ${op.value} on ${op.instance}`;
    case "convert_named": return `convert the positional connections of ${op.instance} to named`;
    case "extract_filelist": return `move ${op.sources.join(", ")} into ${op.filelist}`;
    case "flatten_instance": return `flatten ${op.instance} into its parent`;
    case "move_instance": return `move ${op.instance} into ${op.into}`;
    case "move_instance_out": return `move ${op.instance} out, one level up`;
    case "bulk_connect": return `connect ${op.destinations.length} port(s) ← ${op.source}${op.mode === "reconnect" ? " (replace)" : ""}${op.strategy === "PROMOTE_THROUGH_PORTS" ? " (routed through new ports where needed)" : ""}`;
    case "bulk_disconnect": return `disconnect ${op.ports.length} port(s)${op.ports.length <= 3 ? ": " + op.ports.join(", ") : ""}`;
    case "bulk_set_parameter": return `set ${op.name} = ${op.value} on ${op.instances.length} instance(s)`;
    case "extract_hierarchy": return `group ${op.instances.length} instance(s) into new module ${op.module} (${op.instance_name})`;
    case "remove_ip": return `remove instance ${op.instance}`;
    case "create_file": return `create ${op.file}`;
    case "add_sources": return `add ${op.files.join(", ")} to the project`;
    case "remove_sources": return `remove ${op.files.join(", ")} from the project (files kept)`;
    case "add_catalog": return `register IP catalog ${op.path}`;
    default: return JSON.stringify(op);
  }
}

export function ChangeSetView({ queue, setQueue, prefill, onApplied, readOnly }: {
  queue: Op[]; setQueue: (q: Op[]) => void; prefill: { module?: string; instance?: string };
  onApplied: () => void; readOnly?: boolean;
}) {
  const [kind, setKind] = useState("add_port");
  const [f, setF] = useState<Record<string, string>>({});
  const [mods, setMods] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const P = usePlan(() => { setQueue([]); onApplied(); });
  useEffect(() => {
    api.definitions().then((ds) => setMods(ds.filter((d: any) => (d.kind === "SV_MODULE" || d.kind === "VHDL_ENTITY") && d.elaborated).map((d: any) => d.name).sort())).catch(() => setMods([]));
  }, []);
  useEffect(() => { setF((cur) => ({ ...cur, module: prefill.module ?? cur.module ?? "", instance: prefill.instance ?? cur.instance ?? "" })); }, [prefill.module, prefill.instance]);
  const v = (k: string) => f[k] ?? "";
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const field = (k: string, label: string, ph = "", list?: string) => (
    <label className="cs-f"><span>{label}</span><input data-testid={`cs-${k}`} value={v(k)} placeholder={ph} list={list} onChange={set(k)} /></label>);

  const build = (): Op | string => {
    const need = (...ks: string[]) => ks.find((k) => !v(k).trim());
    const w = Math.max(1, parseInt(v("width") || "1", 10) || 1);
    switch (kind) {
      case "add_port": return need("module", "name") ? "module and name are required" : { operation: kind, module: v("module"), name: v("name").trim(), direction: v("direction") || "input", type: v("type") || "logic", width: w };
      case "remove_port": case "remove_signal": return need("module", "name") ? "module and name are required" : { operation: kind, module: v("module"), name: v("name").trim() };
      case "add_signal": return need("module", "name") ? "module and name are required" : { operation: kind, module: v("module"), name: v("name").trim(), type: v("type") || "logic", width: w };
      case "rename_local_signal": return need("module", "old_name", "new_name") ? "module, old and new name are required" : { operation: kind, module: v("module"), old_name: v("old_name").trim(), new_name: v("new_name").trim() };
      case "connect": return need("destination", "source") ? "destination and source are required" : { operation: kind, destination: v("destination").trim(), source: v("source").trim(), bits: v("bits").trim() || null, strategy: v("promote") === "yes" ? "PROMOTE_THROUGH_PORTS" : "SAME_SCOPE" };
      case "reconnect": return need("destination", "source") ? "destination and source are required" : { operation: kind, destination: v("destination").trim(), source: v("source").trim(), bits: v("bits").trim() || null };
      case "disconnect": return need("port") ? "the port is required" : { operation: kind, port: v("port").trim() };
      case "set_parameter": return need("instance", "name", "value") ? "instance, name and value are required" : { operation: kind, instance: v("instance").trim(), name: v("name").trim(), value: /^-?\d+$/.test(v("value").trim()) ? Number(v("value").trim()) : v("value").trim() };
      case "convert_named": return need("instance") ? "the instance is required" : { operation: kind, instance: v("instance").trim() };
      case "move_instance_out": return need("instance") ? "the instance is required" : { operation: kind, instance: v("instance").trim() };
      case "flatten_instance": return need("instance") ? "the instance is required" : { operation: kind, instance: v("instance").trim() };
      case "move_instance": return need("instance", "into") ? "instance and target are required" : { operation: kind, instance: v("instance").trim(), into: v("into").trim() };
      case "extract_filelist": return need("sources", "filelist") ? "sources and the new filelist are required" : { operation: kind, sources: v("sources").split(/[\s,]+/).filter(Boolean), filelist: v("filelist").trim() };
      default: return "unknown operation";
    }
  };
  const add = () => { const op = build(); if (typeof op === "string") { setErr(op); return; } setErr(null); setQueue([...queue, op]); P.reset(); };
  const modList = useMemo(() => <datalist id="cs-mods">{mods.map((m) => <option key={m} value={m} />)}</datalist>, [mods]);

  return (
    <div className="cs" data-testid="changeset">
      {modList}
      <div className="cs-cols">
        <section className="cs-form">
          <div className="xtable-title">Add an operation</div>
          <label className="cs-f"><span>Operation</span>
            <select data-testid="cs-kind" value={kind} onChange={(e) => { setKind(e.target.value); setErr(null); }}>
              {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          {["add_port", "remove_port", "add_signal", "remove_signal", "rename_local_signal"].includes(kind) && field("module", "Module", "module name", "cs-mods")}
          {["add_port", "remove_port", "add_signal", "remove_signal"].includes(kind) && field("name", kind.includes("port") ? "Port name" : "Signal name")}
          {kind === "add_port" && <label className="cs-f"><span>Direction</span><select data-testid="cs-direction" value={v("direction") || "input"} onChange={set("direction")}>
            <option>input</option><option>output</option><option>inout</option></select></label>}
          {["add_port", "add_signal"].includes(kind) && <>{field("type", "Type", "logic (VHDL: std_logic, unsigned, ...)")}{field("width", "Width", "1")}</>}
          {kind === "rename_local_signal" && <>{field("old_name", "Current name")}{field("new_name", "New name")}</>}
          {["connect", "reconnect"].includes(kind) && <>{field("destination", "Instance port", "soc_top.u_x.port")}{field("source", "Source", "net, port path or constant (1'b0, VHDL '0' / \"0101\")")}{field("bits", "Source bits", "7:0 (optional)")}</>}
          {kind === "connect" && <label className="cs-f"><span>Route</span><select data-testid="cs-promote" value={v("promote") || "no"} onChange={set("promote")}>
            <option value="no">source visible in the parent</option><option value="yes">through new ports (other hierarchy)</option></select></label>}
          {kind === "disconnect" && field("port", "Instance port", "soc_top.u_x.port")}
          {["set_parameter", "convert_named", "flatten_instance", "move_instance", "move_instance_out"].includes(kind) && field("instance", "Instance", "soc_top.u_x")}
          {kind === "move_instance" && field("into", "Into (sibling)", "soc_top.u_q")}
          {kind === "set_parameter" && <>{field("name", "Parameter")}{field("value", "Value", "constant expression")}</>}
          {kind === "extract_filelist" && <>{field("sources", "Sources", "rtl/a.sv rtl/b.sv")}{field("filelist", "New filelist", "filelists/sub.f")}</>}
          <div className="dlg-actions"><button className="primary" data-testid="cs-add" disabled={readOnly} onClick={add}>Add to change set</button></div>
          {err && <div className="err" data-testid="cs-error">{err}</div>}
          <div className="muted small">Operations are planned together: later ones may use what earlier ones add (a new signal, then a connection to it). Nothing is written before Apply.</div>
        </section>
        <section className="cs-queue">
          <div className="xtable-title">Change set ({queue.length} operation{queue.length === 1 ? "" : "s"})</div>
          {!queue.length && <div className="empty">Empty. Add operations on the left, or use “Change set…” in Properties.</div>}
          <ol className="cs-list" data-testid="cs-list">{queue.map((op, i) => (
            <li key={i} data-testid={`cs-op-${i}`}><span>{describe(op)}</span>
              <button title="move up" disabled={i === 0} onClick={() => { const q = [...queue]; [q[i - 1], q[i]] = [q[i], q[i - 1]]; setQueue(q); P.reset(); }}>↑</button>
              <button title="remove" data-testid={`cs-del-${i}`} onClick={() => { setQueue(queue.filter((_, j) => j !== i)); P.reset(); }}>×</button></li>))}</ol>
          <div className="dlg-actions" style={{ gap: 8 }}>
            <button data-testid="cs-clear" disabled={!queue.length} onClick={() => { setQueue([]); P.reset(); }}>Clear</button>
            <button data-testid="cs-save-recipe" disabled={!queue.length} title="Save these operations as a recipe (one step) to replay on a new design delivery"
                    onClick={() => saveQueueAsRecipe(queue, (m) => { setErr(null); setSaved(m); }, (m) => setErr(m))}>Save as recipe…</button>
            <button className="primary" data-testid="cs-preview" disabled={!queue.length || P.busy || readOnly} onClick={() => P.preview(queue)}>Preview &amp; validate…</button>
          </div>
          {P.busy && !P.plan && <div className="muted">planning and validating in a temporary copy…</div>}
          {P.err && <div className="err">{P.err}</div>}
          {P.done && <div className="xnote ok" data-testid="cs-done">{P.done}</div>}
          {saved && <div className="xnote ok" data-testid="cs-recipe-saved">{saved}</div>}
          {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />}
        </section>
      </div>
    </div>
  );
}

/* the History panel is re-mounted after every recompile (App epoch): the boxes the user opened stay open */
const histOpen: Record<string, boolean> = {};
function useSticky(key: string): [boolean, (f: (v: boolean) => boolean) => void] {
  const [v, setV] = useState(!!histOpen[key]);
  return [v, (f) => setV((cur) => { const n = f(cur); histOpen[key] = n; return n; })];
}

export function HistoryList({ onReverted }: { onReverted: () => void }) {
  const [h, setH] = useState<any[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [review, setReview] = useSticky("review");
  const [equiv, setEquiv] = useSticky("equiv");
  const [record, setRecord] = useSticky("record");
  const ecrSet = useEcrSettings();
  const load = () => api.history().then(setH).catch(() => setH([]));
  useEffect(() => { load(); }, []);
  const revert = (id: string) => {
    if (!window.confirm(`Revert change set ${id}? The files it wrote are restored and the design is recompiled.`)) return;
    setBusy(id); setErr(null);
    api.revert(id).then(() => api.recompile()).then(() => { load(); onReverted(); }).catch((e) => setErr(e.message)).finally(() => setBusy(null));
  };
  return (
    <div data-testid="history">
      <div className="xtable-title" style={{ padding: "6px 10px", display: "flex", alignItems: "center" }}>Applied changes
        <button className="small" style={{ marginLeft: "auto" }} data-testid="review-start"
                title="Every change since the baseline build (by SoC Builder or outside it) as a report for DV / reviewers: HTML, patch, before/after files"
                onClick={() => setReview((v) => !v)}>Review report…</button>
        <button className="small" style={{ marginLeft: 6 }} data-testid="equiv-start"
                title="Prove that each module whose RTL changed behaves the same as before (sub-instances as black boxes)"
                onClick={() => setEquiv((v) => !v)}>Check equivalence…</button>
        <button className="small" style={{ marginLeft: 6 }} data-testid="ecr-record-start"
                title="Every applied change with its ECR number: a summary per ECR, the changes without one; written as HTML / CSV / YAML"
                onClick={() => setRecord((v) => !v)}>Change record…</button></div>
      {record && <ChangeRecord onClose={() => setRecord(() => false)} />}
      {review && <ReviewBox onClose={() => setReview(() => false)} />}
      {equiv && <EquivBox onClose={() => setEquiv(() => false)} />}
      {err && <div className="err">{err}</div>}
      {!h.length && <div className="empty">No change applied through the GUI yet.</div>}
      {h.map((x) => (
        <div key={x.plan_id + x.state} className="card-row" data-testid={`hist-${x.plan_id}`}>
          <div><b>{(x.summary?.[0] as string) ?? x.operations?.join(", ")}</b>{x.summary?.length > 1 && <span className="muted"> +{x.summary.length - 1} more</span>}</div>
          <div className="muted small">{x.state === "reverted" ? `reverted ${x.reverted_at}` : `applied ${x.applied_at}`} · {x.files.length} file(s)
            {x.trace?.by && <> · by {x.trace.by}</>}</div>
          <div className="small" data-testid={`ecr-of-${x.plan_id}`}><EcrTags refs={x.trace?.refs} reason={x.trace?.reason} settings={ecrSet} urls={x.trace?.urls} />
            {x.trace?.refs?.length > 0 && x.trace?.reason && <span className="muted"> {x.trace.reason}</span>}
            {x.trace?.amended && <span className="muted" title={`amended by ${x.trace.amended.by} ${x.trace.amended.at}`}> (corrected)</span>}
            {" "}<EcrAmend planId={x.plan_id} refs={x.trace?.refs ?? []} onDone={load} /></div>
          {x.state === "applied" && <button data-testid={`revert-${x.plan_id}`} disabled={busy !== null} onClick={() => revert(x.plan_id)}>{busy === x.plan_id ? "Reverting…" : "Revert"}</button>}
        </div>))}
    </div>
  );
}
