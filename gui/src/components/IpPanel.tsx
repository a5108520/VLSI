import { useEffect, useMemo, useState } from "react";
import { api, type IpNewInfo } from "../api";
import type { IpDetail, IpSummary } from "../types";
import { PlanView, queueBridge, usePlan } from "./ConnectPanel";
import { PathBrowser, relOrFullPath } from "./PathBrowser";

/** drag type of an IP catalog row (dropped onto the schematic) */
export const IP_DRAG = "application/x-socbuilder-ip";

export interface IpDrop { name: string; version: string; parent: string; seq: number }

interface Props {
  scope: string;          // the module being viewed: the default place for a new instance
  onApplied: () => void;
  drop?: IpDrop | null;   // an IP dropped onto the schematic: open it, placed in `parent`
  readOnly?: boolean;
}

/** IP catalog (left dock): browse and search; an IP opens in a large dialog (manifest, parameters, connections, plan);
 *  "New IP…" makes an IP that is not in any catalog yet. */
export function IpPanel({ scope, onApplied, drop, readOnly }: Props) {
  const [q, setQ] = useState("");
  const [qLive, setQLive] = useState("");
  const [rows, setRows] = useState<IpSummary[] | null>(null);
  const [problems, setProblems] = useState<{ path: string; message: string }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<{ ip: IpSummary; parent: string; seq: number } | null>(null);
  const [wizard, setWizard] = useState(false);
  const [addCatBrowse, setAddCatBrowse] = useState(false);
  const [addCatTarget, setAddCatTarget] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const addCatPlan = usePlan(() => { onApplied(); setReload((n) => n + 1); });

  useEffect(() => { const t = setTimeout(() => setQLive(q), 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    api.ipList(qLive || undefined).then((r) => { setRows(r.ips); setProblems(r.problems); setErr(null); })
      .catch((e) => setErr(e.message));
  }, [qLive, reload]);
  useEffect(() => {
    if (!drop) return;
    const r = rows?.find((x) => x.name === drop.name && x.version === drop.version);
    setOpen({ ip: r ?? ({ name: drop.name, version: drop.version } as IpSummary), parent: drop.parent, seq: drop.seq });
  }, [drop?.seq]); // eslint-disable-line react-hooks/exhaustive-deps

  const onPickCatalog = (picked: string, info?: { relPath: string | null; projectRoot: string | null }) => {
    const chosen = relOrFullPath(picked, info?.projectRoot);
    setAddCatBrowse(false);
    setAddCatTarget(chosen);
    addCatPlan.reset();
    addCatPlan.preview([{ operation: "add_catalog", path: chosen }]);
  };

  if (err) return <div className="err" data-testid="ip-error">{err}</div>;
  return (
    <div className="ip-list" data-testid="ip-panel">
      <div className="search-row">
        <input data-testid="ip-search" placeholder="search the IP catalog (name, module, protocol, vendor)…" value={q}
               onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="xrow small ip-list-bar">
        <span className="muted">{rows?.length ?? 0} IP(s)</span><span className="grow" />
        <button data-testid="ip-refresh" title="Reload IP catalogs from disk" onClick={() => setReload((n) => n + 1)}>↻</button>
        <button data-testid="ip-add-catalog" disabled={readOnly}
                title={readOnly ? "read-only: viewing an older snapshot" : "Browse disk for an IP catalog folder and register it in project.yaml"}
                onClick={() => setAddCatBrowse(true)}>＋ Catalog…</button>
        <button data-testid="ip-new" disabled={readOnly} title={readOnly ? "read-only: viewing an older snapshot" : "Make an IP that is not in the catalog yet: from a module of this design, from RTL files, or an empty template"}
                onClick={() => setWizard(true)}>＋ New IP…</button>
      </div>
      <div className="muted small">Click an IP to open it, or drag it onto the schematic.</div>
      {problems.length > 0 && (
        <div className="warnbox" data-testid="ip-problems">
          {problems.length} manifest(s) could not be loaded: {problems.map((p) => p.path.split(/[\\/]/).slice(-2).join("/")).join(", ")}
        </div>
      )}
      {rows && rows.length === 0 && (
        <div className="empty">No IP found. Make one with <b>＋ New IP…</b>, register a folder with{" "}
          <button className="small" data-testid="ip-empty-add-catalog" disabled={readOnly}
                  title={readOnly ? "read-only: viewing an older snapshot" : "Browse disk for an IP catalog folder"}
                  onClick={() => setAddCatBrowse(true)}>＋ Catalog…</button>
          , or start <code>socbuilder serve --catalog DIR</code>.</div>
      )}
      <table className="grid ip-rows">
        <thead><tr><th>IP</th><th>Version</th><th>Description</th></tr></thead>
        <tbody>
          {(rows ?? []).map((r, i) => (
            <tr key={`${r.name}@${r.version}`} className={open?.ip.name === r.name && open.ip.version === r.version ? "sel" : ""}
                data-testid={`ip-row-${i}`} onClick={() => setOpen({ ip: r, parent: scope, seq: Date.now() })} draggable={!readOnly}
                title={`${r.name} ${r.version} · module ${r.module}${r.interfaces?.length ? ` · ${r.interfaces.join(", ")}` : ""}\n${r.description}\nClick: open · drag onto the schematic: place it there`}
                onDragStart={(e) => { if (readOnly) { e.preventDefault(); return; } e.dataTransfer.setData(IP_DRAG, JSON.stringify({ name: r.name, version: r.version })); e.dataTransfer.effectAllowed = "copy"; }}>
              <td><b>{r.name}</b></td><td>{r.version}</td><td className="muted ellip">{r.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {open && <IpAddDialog key={open.seq} ip={open.ip} parent0={open.parent} onApplied={onApplied} onClose={() => setOpen(null)} readOnly={readOnly} />}
      {wizard && <NewIpWizard onClose={() => setWizard(false)} onApplied={onApplied} readOnly={readOnly}
                              onCreated={() => setReload((n) => n + 1)}
                              onOpen={(name, version) => { setWizard(false); setOpen({ ip: { name, version } as IpSummary, parent: scope, seq: Date.now() }); }} />}
      {addCatBrowse && (
        <PathBrowser
          mode="dir"
          title="Add IP catalog folder"
          subtitle="Pick a folder on disk containing IP manifests (ip.yaml) to register under project.yaml ip.catalogs."
          confirmLabel="Add catalog"
          onPick={onPickCatalog}
          onClose={() => setAddCatBrowse(false)}
        />
      )}
      {addCatTarget && (
        <div className="xmodal-bg" onClick={() => { if (!addCatPlan.busy) { setAddCatTarget(null); addCatPlan.reset(); } }}>
          <div className="xmodal dlg wide" role="dialog" data-testid="ip-add-catalog-dlg" onClick={(e) => e.stopPropagation()}>
            <div className="dlg-head">
              <h4>Register IP catalog</h4>
              <button data-testid="ip-add-catalog-close" disabled={addCatPlan.busy}
                      onClick={() => { setAddCatTarget(null); addCatPlan.reset(); }}>✕</button>
            </div>
            <div className="muted dlg-sub">Catalog path: <code>{addCatTarget}</code></div>
            {addCatPlan.busy && !addCatPlan.plan && (
              <div className="muted small" data-testid="ip-cat-progress">{addCatPlan.progressText ?? "Validating plan…"}</div>
            )}
            {addCatPlan.err && <div className="err" data-testid="ip-cat-error">{addCatPlan.err}</div>}
            {addCatPlan.done && <div className="okbox" data-testid="ip-cat-done">{addCatPlan.done}</div>}
            {addCatPlan.plan && (
              <PlanView plan={addCatPlan.plan} busy={addCatPlan.busy} onApply={addCatPlan.apply}
                        progressText={addCatPlan.progressText} readOnly={readOnly} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// =====================================================================================================
/** One IP, large: manifest, where to add it, parameters, connections (all optional: empty inputs are left open), plan. */
function IpAddDialog({ ip, parent0, onApplied, onClose, readOnly }: { ip: IpSummary; parent0: string; onApplied: () => void; onClose: () => void; readOnly?: boolean }) {
  const [detail, setDetail] = useState<IpDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [version, setVersion] = useState(ip.version);
  const [parent, setParent] = useState(parent0);
  const [inst, setInst] = useState(`u_${ip.name}`);
  const [params, setParams] = useState<Record<string, string>>({});
  const [conns, setConns] = useState<Record<string, string>>({});
  const [parentSignals, setParentSignals] = useState<string[]>([]);
  const P = usePlan(onApplied);

  useEffect(() => {
    const p = parent.trim();
    if (!p) { setParentSignals([]); return; }
    let live = true;
    const t = setTimeout(() => {
      const prefix = `${p}.`;
      Promise.all([
        api.instance(p).then((d) => d.port_groups.flatMap((g) => g.ports).map((x) => x.name)).catch(() => [] as string[]),
        api.search(`kind:signal scope:${p}`).then((r) => (r?.hits ?? [])
          .filter((h: { path?: string }) => typeof h.path === "string" && h.path.startsWith(prefix) && !h.path.slice(prefix.length).includes("."))
          .map((h: { name?: string; path: string }) => h.name || h.path.slice(prefix.length)))
          .catch(() => [] as string[]),
      ]).then(([ports, sigs]) => {
        if (!live) return;
        const uniq = Array.from(new Set([...ports, ...sigs].filter(Boolean))).sort((a, b) => a.localeCompare(b));
        setParentSignals(uniq);
      });
    }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [parent]);

  useEffect(() => {
    setDetail(null); P.reset();
    api.ipGet(ip.name, version).then((d) => { setDetail(d); setErr(null); }).catch((e) => setErr(e.message));
  }, [ip.name, version]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const m = detail?.manifest;
  const req = useMemo(() => new Map((m?.required_connections ?? []).map((r) => [r.port, r])), [m]);
  const needs = (p: { name: string; direction: string }) => {
    const r = req.get(p.name);
    return p.direction === "input" && !(r?.optional) && !(r?.tie && r.kind !== "clock" && r.kind !== "reset");
  };
  const openIns = (m?.ports ?? []).filter((p) => needs(p) && !(conns[p.name] ?? "").trim()).map((p) => p.name);

  const ops = () => {
    if (!m) return [];
    const parameters: Record<string, number | string> = {};
    for (const [k, v] of Object.entries(params)) {
      if (v.trim() === "") continue;
      parameters[k] = /^-?\d+$/.test(v.trim()) ? Number(v.trim()) : v.trim();
    }
    const connections: Record<string, string> = {};
    for (const [k, v] of Object.entries(conns)) if (v.trim()) connections[k] = v.trim();
    // inputs left empty are placed open (connect them next, e.g. pin to pin on the schematic) instead of refused
    return [{ operation: "add_ip", ip: m.ip.name, version: m.ip.version, parent, instance_name: inst.trim(), parameters, connections, leave_open: true }];
  };

  return (
    <div className="xmodal-bg" onClick={onClose}>
      <div className="xmodal dlg wide ip-dlg" role="dialog" data-testid="ip-detail" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>{ip.name} <span className="muted">{version}</span></h4>
          <button data-testid="ip-dlg-close" title="Close (Esc)" onClick={onClose}>✕</button></div>
        {err && <div className="err" data-testid="ip-error">{err}</div>}
        {!m && !err && <div className="empty">loading…</div>}
        {m && (<>
          <div className="muted dlg-sub">module <code>{m.module}</code>{m.ip.description ? ` · ${m.ip.description}` : ""}
            {detail && detail.versions.length > 1 && <> · version <select data-testid="ip-version" value={version} onChange={(e) => setVersion(e.target.value)}>
              {detail.versions.map((v) => <option key={v}>{v}</option>)}</select></>}</div>
          <h5>Place</h5>
          <div className="form ip-form">
            <label>add to <input data-testid="ip-parent" value={parent} onChange={(e) => setParent(e.target.value)} /></label>
            <label>instance name <input data-testid="ip-inst" value={inst} onChange={(e) => setInst(e.target.value)} /></label>
          </div>
          {m.parameters.length > 0 && (<>
            <h5>Parameters <small className="muted">(empty = the default)</small></h5>
            <table className="grid ipparams" data-testid="ip-params">
              <thead><tr><th>Parameter</th><th>Value</th><th>Default</th><th>Range</th><th>Description</th></tr></thead>
              <tbody>{m.parameters.map((p) => (
                <tr key={p.name}><td><code>{p.name}</code></td>
                  <td><input data-testid={`ip-param-${p.name}`} value={params[p.name] ?? ""} placeholder={String(p.default ?? "")}
                             onChange={(e) => setParams({ ...params, [p.name]: e.target.value })} /></td>
                  <td className="muted">{String(p.default ?? "")}</td>
                  <td className="muted">{p.min != null || p.max != null ? `${p.min ?? ""}..${p.max ?? ""}` : ""}</td>
                  <td className="muted">{p.description}</td></tr>))}</tbody>
            </table>
          </>)}
          <h5>Ports <small className="muted">connect to a signal of {parent.split(".").pop()}, a bit-select or a constant - or leave empty and connect later</small></h5>
          <datalist id="ip-parent-signals">{parentSignals.map((s) => <option key={s} value={s} />)}</datalist>
          <table className="grid ipports">
            <thead><tr><th>Port</th><th>Dir</th><th>Bits</th><th>Role</th><th>Connect to</th></tr></thead>
            <tbody>
              {m.ports.map((p) => {
                const r = req.get(p.name);
                const need = needs(p);
                return (
                  <tr key={p.name} data-testid={`ip-port-${p.name}`}>
                    <td><code>{p.name}</code></td><td>{p.direction}</td><td>{String(p.width)}</td>
                    <td className="muted">{p.role ?? ""}{r ? (r.optional ? " · optional" : " · required") : ""}{r?.tie ? ` · tie ${r.tie}` : ""}</td>
                    <td><input data-testid={`ip-conn-${p.name}`} list="ip-parent-signals" className={need && !(conns[p.name] ?? "").trim() ? "left-open" : ""} value={conns[p.name] ?? ""}
                               placeholder={need ? "open: connect later" : p.direction === "output" ? "(optional net to drive)" : r?.tie ? `default ${r.tie}` : ""}
                               onChange={(e) => setConns({ ...conns, [p.name]: e.target.value })} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {openIns.length > 0 && (
            <div className="muted small" data-testid="ip-open-note">Left open (connect them afterwards, e.g. pin to pin in the
              schematic's Pins view): <code>{openIns.join(", ")}</code></div>
          )}
          <div className="dlg-actions">
            <button data-testid="btn-ip-preview" className="primary" disabled={P.busy || !inst.trim() || readOnly}
                    title={readOnly ? "read-only: viewing an older snapshot" : undefined}
                    onClick={() => P.preview(ops())}>{P.busy ? "Validating…" : "Preview & validate"}</button>
            {queueBridge.add && !readOnly && <button className="cs-btn has-items" data-testid="btn-ip-queue" disabled={P.busy || !inst.trim()}
                    onClick={() => queueBridge.add?.(ops())}>Add to Change set</button>}
          </div>
          {P.busy && !P.plan && <div className="muted small" data-testid="ip-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
          {P.err && <div className="err" data-testid="ip-plan-error">{P.err}</div>}
          {P.done && <div className="okbox" data-testid="connect-done">{P.done}</div>}
          {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} progressText={P.progressText} readOnly={readOnly} />}
        </>)}
      </div>
    </div>
  );
}

// =====================================================================================================
type Src = "module" | "files" | "empty";
type Made = IpNewInfo & { dest: string; catalog: string; registered: boolean };

/** New IP: from a module of this design (its file + the files of the modules below it), from RTL files, or an empty
 *  template -> the inferred ip.yaml, verified against the RTL, editable -> created in a catalog (registered if needed). */
function NewIpWizard({ onClose, onApplied, onCreated, onOpen, readOnly }: { onClose: () => void; onApplied: () => void; onCreated: () => void;
  onOpen: (name: string, version: string) => void; readOnly?: boolean }) {
  const [ctx, setCtx] = useState<{ root?: string; catalogs: string[]; default_catalog: string; modules: string[] } | null>(null);
  const [src, setSrc] = useState<Src>("module");
  const [module, setModule] = useState("");
  const [files, setFiles] = useState("");
  const [name, setName] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [vendor, setVendor] = useState("");
  const [desc, setDesc] = useState("");
  const [rtlText, setRtlText] = useState("");
  const [catalog, setCatalog] = useState("");
  const [pv, setPv] = useState<IpNewInfo | null>(null);
  const [text, setText] = useState("");
  const [edited, setEdited] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [made, setMade] = useState<Made | null>(null);
  const [browse, setBrowse] = useState<null | "catalog" | "files">(null);
  const P = usePlan(() => { onApplied(); onCreated(); });

  useEffect(() => {
    api.ipNewContext().then((c) => { setCtx(c); setCatalog(c.default_catalog); }).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => {
    if (browse) return;
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose, browse]);
  const stale = () => { setPv(null); setMade(null); };
  const pickModule = (mod: string) => {
    if (!name || name === module) setName(mod);
    setModule(mod); stale();
  };
  // a module of the design (once the module list is loaded): its file + the files of the modules below it
  useEffect(() => {
    if (src !== "module" || !ctx?.modules.includes(module)) return;
    let live = true;
    const t = setTimeout(() => api.ipNewModuleFiles(module).then((r) => { if (live) setFiles(r.files.join("\n")); })
      .catch((e) => { if (live) setErr(e.message); }), 200);
    return () => { live = false; clearTimeout(t); };
  }, [module, src, ctx]);
  const body = (manifest?: string) => ({
    files: src === "empty" ? [] : files.split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
    module: module.trim(), name: name.trim(), version: version.trim(), vendor: vendor.trim() || null, description: desc.trim(),
    manifest_text: manifest ?? null, catalog: catalog.trim() || null,
    rtl_text: src === "empty" && rtlText.trim() ? rtlText : null,
  });
  const run = <T,>(p: Promise<T>, then: (r: T) => void) => {
    setBusy(true); setErr(null);
    p.then(then).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const preview = (manifest?: string) => run(api.ipNewPreview(body(manifest)), (r) => { setPv(r); setText(r.text); setEdited(false); setMade(null); });
  const create = () => run(api.ipNew(body(text)), (r) => { setMade(r); onCreated(); });
  const ready = !!(module.trim() && name.trim() && version.trim() && (src === "empty" || files.trim()));

  return (
    <div className="xmodal-bg" onClick={onClose}>
      <div className="xmodal dlg wide ip-dlg" role="dialog" data-testid="ip-wizard" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>New IP</h4><button data-testid="ipw-close" title="Close (Esc)" onClick={onClose}>✕</button></div>
        <div className="muted dlg-sub">Make an IP that is not in the catalog yet. Its <code>ip.yaml</code> (ports with roles, parameters,
          interfaces, required connections) is inferred from the RTL and verified against it; review and edit it, then create it in a catalog.</div>

        <h5>1 · Source</h5>
        <div className="seg ipw-src">
          {([["module", "A module of this design"], ["files", "RTL files"], ["empty", "Empty template"]] as [Src, string][]).map(([k, l]) => (
            <button key={k} className={src === k ? "on" : ""} data-testid={`ipw-src-${k}`} onClick={() => { setSrc(k); stale(); }}>{l}</button>))}
        </div>
        <div className="form ip-form">
          <label>top module <input data-testid="ipw-module" list={src === "module" ? "ipw-mods" : undefined} value={module}
                                   placeholder={src === "empty" ? "name of the new module" : "module name"}
                                   onChange={(e) => pickModule(e.target.value)} /></label>
          <datalist id="ipw-mods">{(ctx?.modules ?? []).map((m) => <option key={m} value={m} />)}</datalist>
        </div>
        {src !== "empty" && (
          <label className="ipw-files">
            <span className="ipw-files-head">
              <span>RTL files <small className="muted">(one per line, relative to the project folder; {src === "module"
                ? "the module's file and those of the modules below it - add packages / includes it needs" : "the IP's top module must be in them"})</small></span>
              <button type="button" className="small" data-testid="ipw-browse-files"
                      title="Browse disk for an RTL file (.sv, .v, .vh, .vhd, .vhdl)"
                      onClick={(e) => { e.preventDefault(); setBrowse("files"); }}>Browse…</button>
            </span>
            <textarea data-testid="ipw-files" rows={4} value={files} onChange={(e) => { setFiles(e.target.value); stale(); }} spellCheck={false} />
          </label>
        )}
        {src === "empty" && <label className="ipw-files">RTL of the IP <small className="muted">(optional: write it now and the ports, clocks, resets and interfaces of ip.yaml are inferred from it; leave empty to get the template below and write it later)</small>
            <textarea data-testid="ipw-rtl" rows={10} spellCheck={false} value={rtlText} placeholder={"module my_ip (input logic clk, input logic rst_n, output logic done);\n  ...\nendmodule"}
                      style={{ fontFamily: "var(--mono, monospace)" }} onChange={(e) => { setRtlText(e.target.value); stale(); }} />
          </label>}
        {src === "empty" && <div className="muted small">A compilable starting point: <code>rtl/&lt;module&gt;.sv</code> with clk / rst_n / done and its manifest - edit both afterwards.</div>}

        <h5>2 · Identity and catalog</h5>
        <div className="form ip-form">
          <label>IP name <input data-testid="ipw-name" value={name} onChange={(e) => { setName(e.target.value); stale(); }} /></label>
          <label>version <input data-testid="ipw-version" style={{ width: 80 }} value={version} onChange={(e) => { setVersion(e.target.value); stale(); }} /></label>
          <label>vendor <input data-testid="ipw-vendor" value={vendor} onChange={(e) => { setVendor(e.target.value); stale(); }} /></label>
          <label>description <input data-testid="ipw-desc" style={{ width: 260 }} value={desc} onChange={(e) => { setDesc(e.target.value); stale(); }} /></label>
          <label>catalog
            <span className="ipw-cat-row">
              <input data-testid="ipw-catalog" list="ipw-cats" value={catalog} onChange={(e) => { setCatalog(e.target.value); setMade(null); }}
                     title="A catalog folder (relative to the project folder); not one of project.yaml's yet = register it after creating" />
              <button type="button" className="small" data-testid="ipw-browse-catalog"
                      title="Browse disk for a catalog folder"
                      onClick={(e) => { e.preventDefault(); setBrowse("catalog"); }}>Browse…</button>
            </span>
          </label>
          <datalist id="ipw-cats">{(ctx?.catalogs ?? []).map((c) => <option key={c} value={c} />)}</datalist>
        </div>
        {ctx && catalog.trim() && !ctx.catalogs.includes(catalog.trim()) &&
          <div className="muted small" data-testid="ipw-unregistered">{catalog} is not a catalog of project.yaml yet: you can register it after creating the IP.</div>}
        <div className="dlg-actions">
          <button className="primary" data-testid="ipw-preview" disabled={busy || !ready} onClick={() => preview()}>Infer &amp; preview</button>
        </div>
        {err && <div className="err" data-testid="ipw-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}

        {pv && (<>
          <h5>3 · Review ip.yaml <small className="muted">{pv.key}: {pv.ports} port(s), {pv.parameters} parameter(s), {pv.required} required
            connection(s){pv.interfaces.length ? `, interfaces ${pv.interfaces.join(", ")}` : ""}</small></h5>
          <div className={pv.ok ? "okbox" : "warnbox"} data-testid="ipw-verify">
            {pv.ok ? "Verified against the RTL." : "Does not verify against the RTL: fix the manifest (or the files) - it cannot be created like this."}
            {pv.issues.map((i, k) => <div key={k}><b>{i.severity.toUpperCase()}</b> {i.code} {i.message}</div>)}
          </div>
          <textarea className="ipw-yaml" data-testid="ipw-yaml" rows={16} spellCheck={false} value={text}
                    onChange={(e) => { setText(e.target.value); setEdited(true); setMade(null); }} />
          <div className="dlg-actions">
            {edited && <button data-testid="ipw-reverify" disabled={busy || readOnly} onClick={() => preview(text)}>Verify the edited ip.yaml</button>}
            <button className="primary" data-testid="ipw-create" disabled={busy || readOnly || (!pv.ok && !edited) || !!made}
                    title={readOnly ? "read-only: viewing an older snapshot" : edited ? "The edited ip.yaml is verified again before it is written" : ""}
                    onClick={create}>Create IP in {catalog || "the catalog"}</button>
          </div>
        </>)}

        {made && (
          <div className="okbox" data-testid="ipw-done">
            Created <b>{made.key}</b> in <code>{made.dest}</code>.{" "}
            {made.registered
              ? <button data-testid="ipw-open" onClick={() => onOpen(made.name, made.version)}>Add it to the design…</button>
              : <>The catalog <code>{made.catalog}</code> is not in project.yaml yet:{" "}
                  <button data-testid="ipw-register" disabled={P.busy || readOnly} title={readOnly ? "read-only: viewing an older snapshot" : undefined} onClick={() => P.preview([{ operation: "add_catalog", path: made.catalog }])}>
                    Register {made.catalog} as an IP catalog…</button></>}
          </div>
        )}
        {P.err && <div className="err">{P.err}</div>}
        {P.done && made && <div className="okbox" data-testid="ipw-registered">{P.done}{" "}
          <button data-testid="ipw-open-reg" onClick={() => onOpen(made.name, made.version)}>Add it to the design…</button></div>}
        {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} readOnly={readOnly} />}
      </div>
      {browse === "catalog" && (
        <PathBrowser
          mode="dir"
          title="Select IP catalog folder"
          subtitle="Choose the catalog folder where this IP will be created."
          initialPath={catalog.trim() || ctx?.root}
          confirmLabel="Use folder"
          onPick={(p, info) => {
            setCatalog(relOrFullPath(p, ctx?.root ?? info?.projectRoot));
            setMade(null);
            setBrowse(null);
          }}
          onClose={() => setBrowse(null)}
        />
      )}
      {browse === "files" && (
        <PathBrowser
          mode="file"
          exts={[".sv", ".svh", ".v", ".vh", ".vhd", ".vhdl"]}
          title="Add RTL file"
          subtitle="Pick an RTL source file (.sv, .svh, .v, .vh, .vhd, .vhdl) to add to the IP."
          initialPath={ctx?.root}
          confirmLabel="Add file"
          onPick={(p, info) => {
            const rel = relOrFullPath(p, ctx?.root ?? info?.projectRoot);
            const cur = files.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
            if (!cur.includes(rel)) cur.push(rel);
            setFiles(cur.join("\n"));
            stale();
            setBrowse(null);
          }}
          onClose={() => setBrowse(null)}
        />
      )}
    </div>
  );
}
