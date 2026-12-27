import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { InstanceDetail, InterfaceLink, IpSummary } from "../types";
import { PlanView, usePlan } from "./ConnectPanel";

/* Design-menu dialogs (mockup "More engineering workflows"): Replace IP / compare versions, Remove IP with dependency review,
   Parameter change with elaboration impact, Interface compatibility. Every edit is a plan first: preview, sandbox validation,
   reviewed apply; the RTL is untouched until "Apply". */
/* eslint-disable @typescript-eslint/no-explicit-any */

export type DialogKind = "replace" | "remove" | "param" | "iface" | "extract";

const TITLES: Record<DialogKind, [string, string]> = {
  replace: ["Replace IP / Compare Versions", "Replace an IP instance with a different version and review interface changes."],
  remove: ["Remove IP / Dependency Review", "Review signal usage and hierarchy impact before removing an instance."],
  param: ["Parameter Change / Elaboration Impact", "Evaluate hierarchy, compile and connectivity impact of a parameter change."],
  extract: ["Restructure / Extract Hierarchy", "Group selected sibling instances into a new hierarchy level (a new module)."],
  iface: ["Interface Compatibility / Member Inspection", "Check interface compatibility between connected modules and inspect individual members."],
};

function Frame({ kind, onClose, children }: { kind: DialogKind; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="xmodal-bg" onClick={onClose}>
      <div className="xmodal dlg" data-testid={`dlg-${kind}`} role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>{TITLES[kind][0]}</h4><button data-testid="dlg-close" onClick={onClose}>✕</button></div>
        <div className="muted dlg-sub">{TITLES[kind][1]}</div>
        {children}
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="xrow"><label>{label}</label>{children}</div>;
}

function useInstance(path: string) {
  const [d, setD] = useState<InstanceDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null); setErr(null);
    if (!path.trim()) return;
    const t = setTimeout(() => api.instance(path.trim()).then(setD).catch((e) => setErr(e.message)), 200);
    return () => clearTimeout(t);
  }, [path]);
  return { d, err };
}

function Chip({ cls, children }: { cls: string; children: React.ReactNode }) { return <span className={`vs ${cls}`}>{children}</span>; }

// ---------------------------------------------------------------------------------------------- replace
function Replace({ instance, onApplied }: { instance: string; onApplied: () => void }) {
  const [inst, setInst] = useState(instance);
  const { d, err } = useInstance(inst);
  const [ips, setIps] = useState<IpSummary[]>([]);
  const [ipName, setIpName] = useState("");
  const [version, setVersion] = useState("");
  const P = usePlan(onApplied);
  useEffect(() => { api.ipList().then((r) => setIps(r.ips)).catch(() => setIps([])); }, []);
  const names = useMemo(() => [...new Set(ips.map((i) => i.name))], [ips]);
  useEffect(() => {
    if (!d) return;
    const m = ips.find((i) => i.module === d.definition);
    if (m && !ipName) setIpName(m.name);
  }, [d, ips, ipName]);
  const versions = ips.filter((i) => i.name === ipName).map((i) => i.version);
  useEffect(() => { if (versions.length && !versions.includes(version)) setVersion(versions[versions.length - 1]); }, [ipName, ips]); // eslint-disable-line react-hooks/exhaustive-deps
  const mig = (P.plan?.report as any)?.migration?.[0];
  return (
    <>
      <div className="xsplit">
        <div>
          <Row label="Instance:"><input data-testid="rp-instance" value={inst} onChange={(e) => setInst(e.target.value)} /></Row>
          <Row label="IP name:"><select data-testid="rp-ip" value={ipName} onChange={(e) => setIpName(e.target.value)}>
            <option value="">choose…</option>{names.map((n) => <option key={n}>{n}</option>)}</select></Row>
          <Row label="Target version:"><select data-testid="rp-version" value={version} onChange={(e) => setVersion(e.target.value)}>
            {versions.map((v) => <option key={v}>{v}</option>)}</select></Row>
          {err && <div className="err">{err}</div>}
        </div>
        <div className="xnote info small">
          <b>Instance module:</b> {d?.definition ?? "—"}<br /><b>Versions in catalogs:</b> {versions.join(", ") || "—"}<br />
          <span className="muted">The version currently running is not recorded in the design; the plan reports old → new.</span>
        </div>
      </div>
      <div className="xnote info small">ⓘ Interface compatibility only — behavior is not verified.</div>
      <div className="dlg-actions"><button className="primary" data-testid="rp-preview" disabled={P.busy || !inst || !ipName}
        onClick={() => P.preview([{ operation: "replace_ip", instance: inst.trim(), ip: ipName, version: version || null }])}>{P.busy ? "Validating…" : "Preview Migration"}</button></div>
      {P.busy && !P.plan && <div className="muted small" data-testid="dlg-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
      {P.err && <div className="err" data-testid="dlg-error">{P.err}</div>}
      {P.done && <div className="xnote ok" data-testid="dlg-done">{P.done}</div>}
      {mig && (
        <div data-testid="rp-migration">
          <div className="xtable-title">Interface comparison — {mig.from} → {mig.to}</div>
          <div className="xtable small"><table className="grid"><thead><tr><th>Item</th><th>Change</th><th>Action</th></tr></thead><tbody>
            {Object.entries(mig.port_renames ?? {}).map(([a, b]) => <tr key={`r${a}`}><td>{a}</td><td>renamed → {String(b)}</td><td><Chip cls="ok">✔ Preserve</Chip></td></tr>)}
            {(mig.dropped_ports ?? []).map((p: string) => <tr key={`d${p}`}><td>{p}</td><td>absent in target</td><td><Chip cls="warn">⚠ Review removal</Chip></td></tr>)}
            {Object.entries(mig.new_ports_tied ?? {}).map(([p, v]) => <tr key={`t${p}`}><td>{p}</td><td>new port, tied to {String(v)} (from the IP manifest)</td><td><Chip cls="ok">✔ Tied</Chip></td></tr>)}
            {Object.entries(mig.parameters ?? {}).map(([p, v]) => <tr key={`p${p}`}><td>{p}</td><td>parameter carried: {String(v)}</td><td><Chip cls="ok">✔ Preserve</Chip></td></tr>)}
            {(mig.dropped_parameters ?? []).map((p: string) => <tr key={`dp${p}`}><td>{p}</td><td>parameter absent in target</td><td><Chip cls="warn">⚠ Review removal</Chip></td></tr>)}
          </tbody></table></div>
          <div className="xsum"><b>Summary:</b> {(mig.new_ports_tied ? Object.keys(mig.new_ports_tied).length : 0)} new port(s) tied · {(mig.dropped_ports ?? []).length} removed port(s) · {(mig.steps ?? []).length} step(s)</div>
          {(mig.steps ?? []).length > 0 && <ul className="steps">{mig.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ul>}
        </div>
      )}
      {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />}
    </>
  );
}

// ---------------------------------------------------------------------------------------------- remove
function Remove({ instance, onApplied }: { instance: string; onApplied: () => void }) {
  const [inst, setInst] = useState(instance);
  const [orphans, setOrphans] = useState(false);
  const { err } = useInstance(inst);
  const P = usePlan(onApplied);
  // a REJECTED plan has no report: its REQUIRES_REVIEW reasons ARE the review rows
  const rejected = P.plan?.status === "REJECTED"
    ? (P.plan?.preconditions ?? []).filter((p) => !p.ok).flatMap((p) => (p.detail || p.description).replace(/^REQUIRES_REVIEW:\s*/, "").split(/;\s+/))
        .filter(Boolean).map((t) => ({ object: t.split(" ")[0], classification: "REQUIRES_REVIEW", reason: t }))
    : [];
  const cls: { object: string; classification: string; reason: string }[] =
    rejected.length ? rejected : (P.plan?.report as any)?.dependencies?.[0]?.classification ?? [];
  const badge = (c: string) => c === "KEEP" ? <Chip cls="ok">✔ KEEP</Chip> : c === "SAFE_TO_REMOVE" ? <Chip cls="ok">✔ SAFE</Chip> : <Chip cls="warn">⚠ REVIEW</Chip>;
  return (
    <>
      <Row label="Instance to remove:"><input data-testid="rm-instance" value={inst} onChange={(e) => setInst(e.target.value)} /></Row>
      {err && <div className="err">{err}</div>}
      <label className="chk"><input type="checkbox" data-testid="rm-orphans" checked={orphans} onChange={(e) => setOrphans(e.target.checked)} /> Include reviewed orphan cleanup (unlist source files nothing else needs)</label>
      <div className="xnote info small">ⓘ No automatic deletion of shared signals. Files are never deleted from disk.</div>
      <div className="dlg-actions"><button className="primary" data-testid="rm-preview" disabled={P.busy || !inst}
        onClick={() => P.preview([{ operation: "remove_ip", instance: inst.trim(), remove_sources: orphans }])}>{P.busy ? "Validating…" : "Preview Removal"}</button></div>
      {P.busy && !P.plan && <div className="muted small" data-testid="dlg-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
      {P.err && <div className="err" data-testid="dlg-error">{P.err}</div>}
      {P.done && <div className="xnote ok" data-testid="dlg-done">{P.done}</div>}
      {P.plan && (
        <>
          <div className="muted" data-testid="rm-count">{cls.length} object(s) reviewed</div>
          <div className="xtable"><table className="grid" data-testid="rm-table"><thead><tr><th>Signal / object</th><th>Proposed action</th><th>Why</th></tr></thead><tbody>
            {cls.map((c, i) => <tr key={i}><td><code>{c.object}</code></td><td>{badge(c.classification)}</td><td>{c.reason}</td></tr>)}
            {!cls.length && <tr><td colSpan={3} className="muted">No dependent objects.</td></tr>}
          </tbody></table></div>
          <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------- parameter
function Param({ instance, onApplied }: { instance: string; onApplied: () => void }) {
  const [inst, setInst] = useState(instance);
  const { d, err } = useInstance(inst);
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const P = usePlan(onApplied);
  const delta = (P.plan?.validation?.delta ?? {}) as any;
  const added: string[] = delta.hierarchy?.instances_added ?? [];
  const removed: string[] = delta.hierarchy?.instances_removed ?? [];
  const stages = P.plan?.validation?.stages ?? [];
  const st = (n: string) => stages.find((s) => s.name === n);
  const res = (n: string) => { const s = st(n); return !s ? <Chip cls="idle">○ Pending</Chip> : s.status === "PASS" ? <Chip cls="ok">✔ Passed</Chip> : <Chip cls="bad">✖ Failed</Chip>; };
  return (
    <>
      <div className="xsplit">
        <div>
          <Row label="Instance:"><input data-testid="pm-instance" value={inst} onChange={(e) => setInst(e.target.value)} /></Row>
          <Row label="Parameter:"><input data-testid="pm-name" list="pm-names" value={name} onChange={(e) => setName(e.target.value)} placeholder="GPC_NUM" />
            <datalist id="pm-names">{Object.keys(d?.parameters ?? {}).map((p) => <option key={p} value={p} />)}</datalist></Row>
          <Row label="New value:"><input data-testid="pm-value" value={value} onChange={(e) => setValue(e.target.value)} placeholder="2" /></Row>
          {err && <div className="err">{err}</div>}
        </div>
        <div className="xnote info small"><b>Current parameters:</b><br />{Object.entries(d?.parameters ?? {}).map(([k, v]) => <div key={k}><code>{k} = {v}</code></div>)}</div>
      </div>
      <div className="dlg-actions"><button className="primary" data-testid="pm-preview" disabled={P.busy || !inst || !name || !value}
        onClick={() => P.preview([{ operation: "set_parameter", instance: inst.trim(), name: name.trim(), value: /^-?\d+$/.test(value.trim()) ? Number(value) : value.trim() }])}>{P.busy ? "Validating…" : "Preview Change"}</button></div>
      {P.busy && !P.plan && <div className="muted small" data-testid="dlg-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
      {P.err && <div className="err" data-testid="dlg-error">{P.err}</div>}
      {P.done && <div className="xnote ok" data-testid="dlg-done">{P.done}</div>}
      {P.plan && (
        <>
          <div className="xsplit">
            <div><div className="xtable-title">Instances removed by this change ({removed.length})</div>
              <div className="xtree" data-testid="pm-removed">{removed.map((p) => <div className="xtree-row" key={p}><span className="err">− </span>{p}</div>)}{!removed.length && <div className="muted xtree-row">none</div>}</div></div>
            <div><div className="xtable-title">Instances added ({added.length})</div>
              <div className="xtree" data-testid="pm-added">{added.map((p) => <div className="xtree-row" key={p}><span className="okline">+ </span>{p}</div>)}{!added.length && <div className="muted xtree-row">none</div>}</div></div>
          </div>
          <div className="xtable-title">Validation results (sandbox)</div>
          <div className="xtable small"><table className="grid"><tbody>
            <tr><td>Compile</td><td>{res("compile")}</td></tr><tr><td>Elaboration</td><td>{res("elaborate")}</td></tr>
            <tr><td>Unexpected changes</td><td>{res("unexpected_changes")}</td></tr>
            <tr><td>Findings</td><td>{delta.findings_before ?? "?"} → {delta.findings_after ?? "?"}{(delta.findings_added ?? []).map((f: string) => <div key={f} className="err">{f}</div>)}</td></tr>
          </tbody></table></div>
          <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------- interfaces
function Iface({ instance }: { instance: string }) {
  const [links, setLinks] = useState<InterfaceLink[] | null>(null);
  const [showAll, setShowAll] = useState(!instance);
  const [sel, setSel] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.interfaceLinks().then(setLinks).catch((e) => setErr(e.message)); }, []);
  const matched = useMemo(() => (links ?? []).filter((l) => !instance || l.source.includes(instance) || l.target.includes(instance)), [links, instance]);
  const list = useMemo(() => (showAll || !instance || !matched.length ? (links ?? []) : matched), [links, instance, showAll, matched]);
  useEffect(() => {
    if (!list.length) { setSel(0); return; }
    if (instance) {
      const idx = list.findIndex((l) => l.source.includes(instance) || l.target.includes(instance));
      if (idx >= 0) { setSel(idx); return; }
    }
    if (sel >= list.length) setSel(0);
  }, [list, instance]); // eslint-disable-line react-hooks/exhaustive-deps
  const cur = list[sel] ?? list[0];
  const chip = (s: string) => s === "PASS" || s === "Match" ? <Chip cls="ok">✔ Match</Chip> : s === "ERROR" ? <Chip cls="bad">✖ Mismatch</Chip> : <Chip cls="warn">⚠ Review</Chip>;
  return (
    <>
      {err && <div className="err">{err}</div>}
      <div className="xrow"><label>Interface link:</label>
        <select data-testid="if-link" value={sel} onChange={(e) => setSel(Number(e.target.value))}>
          {list.map((l, i) => <option key={i} value={i}>{l.source} ↔ {l.target} ({l.protocol}) — {l.status}</option>)}</select>
        {instance && links && matched.length > 0 && matched.length < links.length && (
          <label className="chk small" style={{ marginLeft: 8 }}>
            <input type="checkbox" data-testid="if-show-all" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
            {" "}Show all ({links.length})
          </label>
        )}
      </div>
      {instance && links && links.length > 0 && matched.length === 0 && (
        <div className="muted small">No interface link directly mentions <code>{instance}</code>; showing all {links.length} link(s).</div>
      )}
      {!list.length && links && <div className="muted">No interface links in this design.</div>}
      {cur && (
        <>
          <div className="xtable"><table className="grid" data-testid="if-table"><thead><tr><th>Check</th><th>{cur.source}</th><th>{cur.target}</th><th>Result</th></tr></thead><tbody>
            {cur.rows.map((r, i) => <tr key={i} title={r.detail}><td>{r.check}</td><td>{r.left}</td><td>{r.right}</td><td>{chip(r.status)}</td></tr>)}
          </tbody></table></div>
          <div className="xnote info small">ⓘ Width and metadata checks only; protocol behavior and clock-domain crossings are not proven.</div>
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------------------------- extract hierarchy
function Extract({ instance, onApplied }: { instance: string; onApplied: () => void }) {
  const [roots, setRoots] = useState<string[]>(instance ? [instance] : []);
  const [adding, setAdding] = useState("");
  const [paths, setPaths] = useState<string[]>([]);
  const [module, setModule] = useState("subsys");
  const [name, setName] = useState("u_subsys");
  const P = usePlan(onApplied);
  useEffect(() => { api.hierarchy(undefined, 6).then((r) => setPaths(r.map((x) => x.path))).catch(() => setPaths([])); }, []);
  const parent = roots.length ? roots[0].split(".").slice(0, -1).join(".") : "";
  const siblings = paths.filter((p) => p.startsWith(parent + ".") && !p.slice(parent.length + 1).includes(".") && p !== parent);
  const add = () => { const v = adding.trim(); if (v && !roots.includes(v)) setRoots([...roots, v]); setAdding(""); };
  const h = (P.plan?.report as any)?.hierarchy_extracted?.[0];
  const refs = P.plan?.status === "REJECTED" ? (P.plan?.preconditions ?? []).filter((p) => !p.ok && /REQUIRES_REVIEW/.test(p.detail)) : [];
  return (
    <>
      <div className="xsplit">
        <div>
          <div className="xtable-title">Before — children of <code>{parent || "…"}</code> (selected are checked)</div>
          <div className="xlist" style={{ maxHeight: 130 }} data-testid="ex-before">
            {(siblings.length ? siblings : roots).map((s) => (
              <label className="xli chk" key={s}><input type="checkbox" checked={roots.includes(s)} data-testid={`ex-sib-${s.split(".").pop()}`}
                onChange={(e) => setRoots(e.target.checked ? [...roots, s] : roots.filter((r) => r !== s))} /> {s.split(".").pop()}</label>))}
          </div>
          <div className="xrow"><input data-testid="ex-add" list="ex-paths" value={adding} placeholder="another instance path" onChange={(e) => setAdding(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter") add(); }} /><datalist id="ex-paths">{paths.map((p) => <option key={p} value={p} />)}</datalist>
            <button onClick={add}>Add</button></div>
        </div>
        <div>
          <div className="xtable-title">Group selected sibling instances</div>
          <Row label="Module name:"><input data-testid="ex-module" value={module} onChange={(e) => setModule(e.target.value)} /></Row>
          <Row label="Instance name:"><input data-testid="ex-inst" value={name} onChange={(e) => setName(e.target.value)} /></Row>
          <div className="xnote info small">ⓘ Internal-only nets move with the selected instances; shared nets stay in the parent and become ports.</div>
        </div>
      </div>
      <div className="dlg-actions"><button className="primary" data-testid="ex-preview" disabled={P.busy || !roots.length || !module || !name}
        onClick={() => P.preview([{ operation: "extract_hierarchy", instances: roots, module, instance_name: name }])}>{P.busy ? "Validating…" : "Preview RTL…"}</button></div>
      {P.busy && !P.plan && <div className="muted small" data-testid="dlg-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
      {P.err && <div className="err" data-testid="dlg-error">{P.err}</div>}
      {P.done && <div className="xnote ok" data-testid="dlg-done">{P.done}</div>}
      {refs.length > 0 && <div className="xnote warn" data-testid="ex-review">⚠ References require review: {refs.map((r) => r.detail).join("; ")}</div>}
      {h && (
        <div className="xsplit" data-testid="ex-result">
          <div><div className="xtable-title">Proposed hierarchy</div>
            <div className="xtree">{[`${h.parent}.${h.instance}  [${h.module}]`, ...h.new_paths].map((p: string, i: number) => <div key={p} className="xtree-row" style={{ paddingLeft: 6 + (i ? 16 : 0) }}>{i ? "└ " : "▾ "}{p}</div>)}</div></div>
          <div><div className="xtable-title">Interface summary (auto-detected)</div>
            <div className="xtable small"><table className="grid" data-testid="ex-summary"><thead><tr><th>Type</th><th>Count</th></tr></thead><tbody>
              {Object.entries(h.interface_summary ?? {}).map(([k, v]) => <tr key={k}><td>{k}</td><td>{String(v)} port(s)</td></tr>)}</tbody></table></div>
            <div className="muted small">{(h.internal_nets_left_in_parent ?? []).length} internal net(s) stay declared (now unused) in the parent: remove them with remove_signal if wanted.</div></div>
        </div>
      )}
      {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />}
      <div className="xnote info small">ⓘ Compile does not prove functional equivalence. Review the hierarchy change and rebuild.</div>
    </>
  );
}

export function DesignDialog({ kind, instance, onClose, onApplied }: { kind: DialogKind; instance: string | null; onClose: () => void; onApplied: () => void }) {
  const inst = instance ?? "";
  return (
    <Frame kind={kind} onClose={onClose}>
      {kind === "replace" && <Replace instance={inst} onApplied={onApplied} />}
      {kind === "remove" && <Remove instance={inst} onApplied={onApplied} />}
      {kind === "param" && <Param instance={inst} onApplied={onApplied} />}
      {kind === "iface" && <Iface instance={inst} />}
      {kind === "extract" && <Extract instance={inst} onApplied={onApplied} />}
    </Frame>
  );
}
