import { PortTable, parsePorts } from "./PortTable";
import { useEffect, useMemo, useState } from "react";
import { ChangeReports, type ReportTab } from "./ReviewReport";
import { EcrAmend, EcrTags, useEcrSettings } from "./Ecr";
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
  ["clone_instance", "Clone instance"], ["create_module", "New module (file + optional instance)"],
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
    case "bulk_connect": return `connect ${op.select ? `the ports matching “${op.select}”` : `${(op.destinations ?? []).length} port(s)`} ← ${op.source}${op.mode === "reconnect" ? " (replace)" : ""}${op.strategy === "PROMOTE_THROUGH_PORTS" ? " (routed through new ports where needed)" : ""}`;
    case "set_top": return `make ${op.top} the project's top`;
    case "wrap_top": return `wrap the whole design in a new top module ${op.module} (instance ${op.instance_name ?? "u_core"})`;
    case "bulk_disconnect": return op.select ? `disconnect the ports matching “${op.select}”` : `disconnect ${(op.ports ?? []).length} port(s)${(op.ports ?? []).length <= 3 ? ": " + (op.ports ?? []).join(", ") : ""}`;
    case "bulk_set_parameter": return `set ${op.name} = ${op.value} on ${op.select ? `the instances matching “${op.select}”` : `${(op.instances ?? []).length} instance(s)`}`;
    case "extract_hierarchy": return `group ${op.instances.length} instance(s) into new module ${op.module} (${op.instance_name})`;
    case "remove_ip": return `remove instance ${op.instance}`;
    case "create_file": return `create ${op.file}`;
    case "clone_instance": return `clone ${op.instance} as ${op.instance_name}${op.parent ? ` in ${op.parent}` : ""}${op.inherit_inputs ? " (inputs as the original)" : ""}`;
    case "create_module": return `new module ${op.module} (${op.ports?.length ?? 0} port(s))${op.instance_name ? `, instance ${op.instance_name} in ${op.parent}` : ""}`;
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
  const [insts, setInsts] = useState<string[]>([]);
  const [pins, setPins] = useState<{ value: string; label: string }[]>([]);
  useEffect(() => { api.hierarchy(undefined, 6).then((r) => setInsts(r.map((x) => x.path))).catch(() => setInsts([])); }, []);
  // the instance named in a source / destination / port field: offer its pins
  const [typed, setTyped] = useState("");
  const owner = insts.filter((x) => typed === x || typed.startsWith(`${x}.`)).sort((a, b) => b.length - a.length)[0] ?? "";
  useEffect(() => {
    if (!owner) { setPins([]); return; }
    let current = true;
    api.instance(owner).then((d) => { if (current) setPins(d.port_groups.flatMap((g) => g.ports).map((p) => ({ value: `${owner}.${p.name}`, label: `${p.direction} ${p.width ?? "?"} bit` }))); }).catch(() => {});
    return () => { current = false; };
  }, [owner]);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const field = (k: string, label: string, ph = "", list?: string) => (
    <label className="cs-f"><span>{label}</span><input data-testid={`cs-${k}`} value={v(k)} placeholder={ph} list={list ?? (k === "instance" || k === "parent" ? "cs-insts" : ["source", "destination", "port"].includes(k) ? "cs-pins" : undefined)}
      onChange={(e) => { if (["source", "destination", "port"].includes(k)) setTyped(e.target.value); set(k)(e); }} /></label>);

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
      case "clone_instance": return need("instance", "iname") ? "the instance and the new name are required"
        : { operation: kind, instance: v("instance").trim(), instance_name: v("iname").trim(), parent: v("cparent").trim() || null, inherit_inputs: v("inh") === "yes" };
      case "create_module": {
        if (need("mname")) return "the module name is required";
        const ports = parsePorts(v("mports"));
        if (typeof ports === "string") return ports;
        const inst = v("minst").trim(), par = v("mparent").trim();
        if (!!inst !== !!par) return "give BOTH the parent and the instance name, or neither";
        return { operation: kind, module: v("mname").trim(), ports, ...(v("mbody").trim() ? { body: v("mbody") } : {}), ...(inst ? { parent: par, instance_name: inst } : {}) };
      }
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
      <datalist id="cs-insts">{insts.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="cs-pins">{[...pins, ...insts.map((x) => ({ value: `${x}.`, label: "instance: type on to see its pins" }))].map((o) => <option key={o.value} value={o.value} label={o.label} />)}</datalist>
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
          {["set_parameter", "convert_named", "flatten_instance", "move_instance", "move_instance_out", "clone_instance"].includes(kind) && field("instance", "Instance", "soc_top.u_x")}
          {kind === "move_instance" && field("into", "Into (sibling)", "soc_top.u_q")}
          {kind === "clone_instance" && <>{field("iname", "New instance name", "u_x2")}{field("cparent", "Place in (optional)", "instance path; default: the original's parent")}
            <label className="cs-f"><span>Inputs</span><select data-testid="cs-inh" value={v("inh") || "no"} onChange={set("inh")}><option value="no">left open</option><option value="yes">as the original's</option></select></label></>}
          {kind === "create_module" && <>{field("mname", "Module name")}<label className="cs-f"><span>RTL (optional)</span><textarea data-testid="cs-mbody" rows={6} spellCheck={false} placeholder="assign dout = din;  (goes below the port list; leave empty to write it later)" value={v("mbody")} onChange={(e) => setF({ ...f, mbody: e.target.value })} style={{ width: "100%", fontFamily: "var(--mono, monospace)" }} /></label><div className="cs-f"><span>Ports</span><PortTable value={v("mports") || "[]"} onChange={(s) => setF({ ...f, mports: s })} /></div>{field("mparent", "Instantiate in (optional)", "instance path")}{field("minst", "Instance name", "u_new")}</>}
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
              <button title="move up" data-testid={`cs-up-${i}`} disabled={i === 0 || readOnly} onClick={() => { const q = [...queue]; [q[i - 1], q[i]] = [q[i], q[i - 1]]; setQueue(q); P.reset(); }}>↑</button>
              <button title="move down" data-testid={`cs-down-${i}`} disabled={i === queue.length - 1 || readOnly} onClick={() => { const q = [...queue]; [q[i], q[i + 1]] = [q[i + 1], q[i]]; setQueue(q); P.reset(); }}>↓</button>
              <button title="remove" data-testid={`cs-del-${i}`} disabled={readOnly} onClick={() => { setQueue(queue.filter((_, j) => j !== i)); P.reset(); }}>×</button></li>))}</ol>
          <div className="dlg-actions" style={{ gap: 8 }}>
            <button data-testid="cs-clear" disabled={!queue.length || readOnly} onClick={() => { setQueue([]); P.reset(); }}>Clear</button>
            <button data-testid="cs-save-recipe" disabled={!queue.length || readOnly} title={readOnly ? "read-only: viewing an older snapshot" : "Save these operations as a recipe (one step) to replay on a new design delivery"}
                    onClick={() => saveQueueAsRecipe(queue, (m) => { setErr(null); setSaved(m); }, (m) => setErr(m))}>Save as recipe…</button>
            <button className="primary" data-testid="cs-preview" disabled={!queue.length || P.busy || readOnly} title={readOnly ? "read-only: viewing an older snapshot" : undefined} onClick={() => P.preview(queue)}>Preview &amp; validate…</button>
          </div>
          {P.busy && !P.plan && <div className="muted" data-testid="cs-progress">{P.progressText ?? "planning and validating in a temporary copy…"}</div>}
          {P.err && <div className="err">{P.err}</div>}
          {P.done && <div className="xnote ok" data-testid="cs-done">{P.done}</div>}
          {saved && <div className="xnote ok" data-testid="cs-recipe-saved">{saved}</div>}
          {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} noQueue readOnly={readOnly} />}
        </section>
      </div>
    </div>
  );
}

/* the History panel is re-mounted after every recompile (App epoch): the reports box the user opened stays open */
let histReports: ReportTab | null = null;

export function HistoryList({ onReverted, readOnly }: { onReverted: () => void; readOnly?: boolean }) {
  const [h, setH] = useState<any[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reports, setReportsState] = useState<ReportTab | null>(histReports);
  const setReports = (t: ReportTab | null) => { histReports = t; setReportsState(t); };
  const toggle = (t: ReportTab) => setReports(reports === t ? null : t);
  const load = () => api.history().then(setH).catch(() => setH([]));
  useEffect(() => { load(); }, []);
  const revert = (id: string) => {
    if (readOnly) return;
    if (!window.confirm(`Revert change set ${id}? The files it wrote are restored and the design is recompiled.`)) return;
    setBusy(id); setErr(null);
    api.revert(id).then(() => api.recompile()).then(() => { load(); onReverted(); }).catch((e) => setErr(e.message)).finally(() => setBusy(null));
  };
  return (
    <div data-testid="history">
      <div className="xtable-title" style={{ padding: "6px 10px", display: "flex", alignItems: "center" }}>Applied changes
        <button className="small" style={{ marginLeft: "auto" }} data-testid="ecr-record-start"
                title="Changes: by ECR (why / who / when), the change report (ONE HTML with the change log, the diffs, structure and equivalence) and the equivalence check"
                onClick={() => toggle("record")}>Change reports…</button>
        <button className="small" style={{ marginLeft: 6 }} data-testid="equiv-start"
                title="Prove that each module whose RTL changed behaves the same as before (sub-instances as black boxes)"
                onClick={() => toggle("equiv")}>Check equivalence…</button></div>
      {reports && <ChangeReports initial={reports} onClose={() => setReports(null)} />}
      {err && <div className="err">{err}</div>}
      {!h.length && <div className="empty">No change applied through the GUI yet.</div>}
      <HistoryBody h={h} busy={busy} onRevert={revert} load={load} readOnly={readOnly} />
    </div>
  );
}


/* ---- History as a source-control list: filter, grouped by day, a state badge, files with M / A and their diff ---- */
function splitPatch(patch: string): { file: string; added: boolean; lines: string[] }[] {
  const out: { file: string; added: boolean; lines: string[] }[] = [];
  const git = patch.includes("diff --git ");
  const lines = patch.split("\n");
  const clean = (s: string) => s.replace(/^[-+]{3} /, "").replace(/\t.*$/, "").replace(/^[ab]\//, "");
  for (let k = 0; k < lines.length; k++) {
    const l = lines[k];
    const m = git ? /^diff --git a\/(.+?) b\/(.+)$/.exec(l) : null;
    if (m) { out.push({ file: m[2], added: false, lines: [l] }); continue; }
    if (!git && l.startsWith("--- ") && (lines[k + 1] ?? "").startsWith("+++ ")) { out.push({ file: clean(lines[k + 1]), added: l.includes("/dev/null"), lines: [l] }); continue; }
    const cur = out[out.length - 1];
    if (!cur) continue;
    if (l.startsWith("--- ") && l.includes("/dev/null")) cur.added = true;
    cur.lines.push(l);
  }
  return out;
}

function HistoryBody({ h, busy, onRevert, load, readOnly }: { h: any[]; busy: string | null; onRevert: (id: string) => void; load: () => void; readOnly?: boolean }) {
  const ecrSet = useEcrSettings();
  const [flt, setFlt] = useState("");
  const [show, setShow] = useState<"all" | "applied" | "reverted">("all");
  if (!h.length) return null;
  const words = flt.toLowerCase().split(/\s+/).filter(Boolean);
  const text = (x: any) => [...(x.summary ?? []), ...(x.files ?? []), ...(x.trace?.refs ?? []), x.trace?.by ?? "", x.trace?.reason ?? ""].join(" ").toLowerCase();
  const rows = h.filter((x) => (show === "all" || x.state === show) && words.every((w) => text(x).includes(w)));
  const days = new Map<string, any[]>();
  for (const x of rows) {
    const d = String((x.state === "reverted" ? x.reverted_at : x.applied_at) ?? "").slice(0, 10) || "(no date)";
    days.set(d, [...(days.get(d) ?? []), x]);
  }
  const nA = h.filter((x) => x.state === "applied").length;
  return (
    <div className="sc" data-testid="hist-list">
      <div className="sc-bar">
        <input data-testid="hist-filter" placeholder="Filter: text, file, ECR, author..." value={flt} onChange={(e) => setFlt(e.target.value)} />
        {(["all", "applied", "reverted"] as const).map((k) => (
          <button key={k} className={`small${show === k ? " primary" : ""}`} data-testid={`hist-show-${k}`} onClick={() => setShow(k)}>
            {k === "all" ? `All ${h.length}` : k === "applied" ? `Applied ${nA}` : `Reverted ${h.length - nA}`}</button>))}
      </div>
      {!rows.length && <div className="empty small">No change matches the filter.</div>}
      {[...days.entries()].map(([day, xs]) => (
        <div key={day}>
          <div className="sc-group">{day} <span className="sc-count">{xs.length}</span></div>
          {xs.map((x) => <HistoryRow key={x.plan_id + x.state} x={x} busy={busy} onRevert={onRevert} load={load} ecrSet={ecrSet} readOnly={readOnly} />)}
        </div>))}
    </div>
  );
}

function HistoryRow({ x, busy, onRevert, load, ecrSet, readOnly }: { x: any; busy: string | null; onRevert: (id: string) => void; load: () => void; ecrSet: any; readOnly?: boolean }) {
  const [open, setOpen] = useState(false);
  const [parts, setParts] = useState<{ file: string; added: boolean; lines: string[] }[] | null>(null);
  const [perr, setPerr] = useState<string | null>(null);
  const [file, setFile] = useState<string | null>(null);
  useEffect(() => {
    if (open && parts === null) api.editPlan(x.plan_id).then((p) => setParts(splitPatch(p.patch ?? ""))).catch((e) => setPerr(e.message));
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  const applied = x.state === "applied";
  const letter = (f: string) => (parts?.find((q) => q.file === f)?.added ? "A" : "M");
  const shown = parts?.find((q) => q.file === file);
  return (
    <div className={`sc-row${open ? " open" : ""}${applied ? "" : " reverted"}`} data-testid={`hist-${x.plan_id}`}>
      <div className="sc-head" onClick={() => setOpen(!open)}>
        <span className="twisty">{open ? "\u25be" : "\u25b8"}</span>
        <span className={`sc-badge ${applied ? "ok" : "rev"}`} title={applied ? "applied" : `reverted ${x.reverted_at}`}>{applied ? "A" : "R"}</span>
        <span className="sc-title">{(x.summary?.[0] as string) ?? x.operations?.join(", ")}{x.summary?.length > 1 && <span className="muted"> +{x.summary.length - 1}</span>}</span>
        <span className="sc-meta muted small">{x.files.length} file{x.files.length === 1 ? "" : "s"}</span>
        {applied && <button className="small sc-act" data-testid={`revert-${x.plan_id}`} disabled={busy !== null || !!readOnly} title={readOnly ? "read-only: viewing an older snapshot" : "Restore the files this change wrote and recompile"}
                            onClick={(e) => { e.stopPropagation(); onRevert(x.plan_id); }}>{busy === x.plan_id ? "Reverting..." : "Revert"}</button>}
      </div>
      <div className="sc-sub muted small">{applied ? `applied ${x.applied_at}` : `reverted ${x.reverted_at}`}{x.trace?.by && <> {"\u00b7"} {x.trace.by}</>}
        {" "}<span data-testid={`ecr-of-${x.plan_id}`}><EcrTags refs={x.trace?.refs} reason={x.trace?.reason} settings={ecrSet} urls={x.trace?.urls} />
          {x.trace?.refs?.length > 0 && x.trace?.reason && <span className="muted"> {x.trace.reason}</span>}
          {x.trace?.amended && <span className="muted" title={`amended by ${x.trace.amended.by} ${x.trace.amended.at}`}> (corrected)</span>}
          {!readOnly && <>{" "}<EcrAmend planId={x.plan_id} refs={x.trace?.refs ?? []} onDone={load} /></>}</span></div>
      {open && <div className="sc-files" data-testid={`hist-files-${x.plan_id}`}>
        {x.summary?.length > 1 && <ul className="muted small sc-ops">{x.summary.map((s: string, i: number) => <li key={i}>{s}</li>)}</ul>}
        {x.files.map((f: string) => (
          <div key={f} className={`sc-file${file === f ? " sel" : ""}`} data-testid="hist-file" title={f} onClick={() => setFile(file === f ? null : f)}>
            <span className={`sc-letter ${letter(f)}`}>{letter(f)}</span> <span>{f.split("/").pop()}</span> <span className="muted small">{f.split("/").slice(0, -1).join("/")}</span></div>))}
        {perr && <div className="err small">{perr}</div>}
        {file && parts !== null && !shown && <div className="muted small">The diff of this file is not stored with the change.</div>}
        {shown && <pre className="patch" data-testid="hist-diff">{shown.lines.map((l, i) => (
          <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "add" : l.startsWith("-") && !l.startsWith("---") ? "del" : ""}>{l}</div>))}</pre>}
      </div>}
    </div>
  );
}
