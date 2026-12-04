import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { IpDetail, IpSummary } from "../types";
import { PlanView, usePlan } from "./ConnectPanel";

interface Props {
  scope: string;          // the module being viewed: the default place for a new instance
  onApplied: () => void;
}

/** IP catalog: browse, inspect the manifest, and add an IP to the design (a reviewed, validated plan). */
export function IpPanel({ scope, onApplied }: Props) {
  const [q, setQ] = useState("");
  const [qLive, setQLive] = useState("");
  const [rows, setRows] = useState<IpSummary[] | null>(null);
  const [problems, setProblems] = useState<{ path: string; message: string }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<IpSummary | null>(null);
  const [detail, setDetail] = useState<IpDetail | null>(null);
  const [parent, setParent] = useState(scope);
  const [inst, setInst] = useState("");
  const [params, setParams] = useState<Record<string, string>>({});
  const [conns, setConns] = useState<Record<string, string>>({});
  const P = usePlan(onApplied);

  useEffect(() => { const t = setTimeout(() => setQLive(q), 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    api.ipList(qLive || undefined).then((r) => { setRows(r.ips); setProblems(r.problems); setErr(null); })
      .catch((e) => setErr(e.message));
  }, [qLive]);
  useEffect(() => { setParent(scope); }, [scope]);

  const choose = (r: IpSummary) => {
    setSel(r); setDetail(null); P.reset(); setConns({}); setParams({});
    setInst(`u_${r.name}`);
    api.ipGet(r.name, r.version).then(setDetail).catch((e) => setErr(e.message));
  };

  const m = detail?.manifest;
  const req = useMemo(() => new Map((m?.required_connections ?? []).map((r) => [r.port, r])), [m]);

  const ops = () => {
    if (!sel || !m) return [];
    const parameters: Record<string, number | string> = {};
    for (const [k, v] of Object.entries(params)) {
      if (v.trim() === "") continue;
      parameters[k] = /^-?\d+$/.test(v.trim()) ? Number(v.trim()) : v.trim();
    }
    const connections: Record<string, string> = {};
    for (const [k, v] of Object.entries(conns)) if (v.trim()) connections[k] = v.trim();
    return [{ operation: "add_ip", ip: sel.name, version: sel.version, parent, instance_name: inst.trim(), parameters, connections }];
  };

  if (err) return <div className="err" data-testid="ip-error">{err}</div>;
  return (
    <div className="connect ip" data-testid="ip-panel">
      <div className="connect-cands">
        <div className="search-row">
          <input data-testid="ip-search" placeholder="search the IP catalog (name, module, protocol, vendor)…" value={q}
                 onChange={(e) => setQ(e.target.value)} />
          <span className="muted">{rows?.length ?? 0} IP(s)</span>
        </div>
        {problems.length > 0 && (
          <div className="warnbox" data-testid="ip-problems">
            {problems.length} manifest(s) could not be loaded: {problems.map((p) => p.path.split(/[\\/]/).slice(-2).join("/")).join(", ")}
          </div>
        )}
        {rows && rows.length === 0 && (
          <div className="empty">No IP found. Add catalogs to project.yaml (<code>ip: {"{"}catalogs: [...]{"}"}</code>), start
            <code> socbuilder serve --catalog DIR</code>, or create one with <code>socbuilder ip import</code>.</div>
        )}
        <table className="grid">
          <thead><tr><th>IP</th><th>Version</th><th>Module</th><th>Interfaces</th><th>Description</th></tr></thead>
          <tbody>
            {(rows ?? []).map((r, i) => (
              <tr key={`${r.name}@${r.version}`} className={sel?.name === r.name && sel.version === r.version ? "sel" : ""}
                  data-testid={`ip-row-${i}`} onClick={() => choose(r)}>
                <td><b>{r.name}</b></td><td>{r.version}</td><td><code>{r.module}</code></td>
                <td>{r.interfaces.join(", ") || "-"}</td><td className="muted">{r.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="connect-plan">
        {!sel && <div className="empty">Choose an IP to see its ports and add it to <b>{scope}</b>.</div>}
        {sel && !m && <div className="empty">loading…</div>}
        {sel && m && (
          <div data-testid="ip-detail">
            <div><b>{m.ip.name} {m.ip.version}</b> <span className="muted">module {m.module}
              {detail && detail.versions.length > 1 ? ` · versions ${detail.versions.join(", ")}` : ""}</span></div>
            <div className="form">
              <label>add to <input data-testid="ip-parent" value={parent} onChange={(e) => setParent(e.target.value)} /></label>
              <label>instance name <input data-testid="ip-inst" value={inst} onChange={(e) => setInst(e.target.value)} /></label>
            </div>
            {m.parameters.length > 0 && (
              <div className="form" data-testid="ip-params">
                {m.parameters.map((p) => (
                  <label key={p.name} title={p.description}>{p.name}
                    <input data-testid={`ip-param-${p.name}`} style={{ width: 70 }} value={params[p.name] ?? ""}
                           placeholder={String(p.default ?? "")} onChange={(e) => setParams({ ...params, [p.name]: e.target.value })} />
                    {p.min != null || p.max != null ? <span className="muted"> [{p.min ?? ""}..{p.max ?? ""}]</span> : null}
                  </label>
                ))}
              </div>
            )}
            <table className="grid ipports">
              <thead><tr><th>Port</th><th>Dir</th><th>Bits</th><th>Role</th><th>Connect to (signal of {parent.split(".").pop()}, bit-select or constant)</th></tr></thead>
              <tbody>
                {m.ports.map((p) => {
                  const r = req.get(p.name);
                  const need = p.direction === "input" && !(r?.optional) && !(r?.tie && r.kind !== "clock" && r.kind !== "reset");
                  return (
                    <tr key={p.name} data-testid={`ip-port-${p.name}`}>
                      <td><code>{p.name}</code></td><td>{p.direction}</td><td>{String(p.width)}</td>
                      <td className="muted">{p.role ?? ""}{r ? (r.optional ? " · optional" : " · required") : ""}{r?.tie ? ` · tie ${r.tie}` : ""}</td>
                      <td><input data-testid={`ip-conn-${p.name}`} className={need && !conns[p.name] ? "needed" : ""} value={conns[p.name] ?? ""}
                                 placeholder={need ? "required" : p.direction === "output" ? "(optional net to drive)" : r?.tie ? `default ${r.tie}` : ""}
                                 onChange={(e) => setConns({ ...conns, [p.name]: e.target.value })} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <button data-testid="btn-ip-preview" className="primary" disabled={P.busy || !inst.trim()}
                    onClick={() => P.preview(ops())}>Preview &amp; validate</button>
            {P.err && <div className="err" data-testid="ip-plan-error">{P.err}</div>}
            {P.done && <div className="okbox" data-testid="connect-done">{P.done}</div>}
            {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} />}
          </div>
        )}
      </div>
    </div>
  );
}
