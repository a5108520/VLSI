import { useEffect, useState } from "react";
import { api } from "../api";
import type { EndpointInfo, InstanceDetail, InterfaceLink, Selection } from "../types";

/* Side panels of the workbench: left dock (Explorer, Interfaces, Selection sets, Snapshots), right dock (Outline,
   Connectivity) and the bottom Output log. Everything here reads the real backend; nothing is mocked. */
/* eslint-disable @typescript-eslint/no-explicit-any */

export function ExplorerPanel({ onOpenFile, active }: { onOpenFile: (rel: string) => void; active: string | null }) {
  const [files, setFiles] = useState<{ rel_path: string; language: string; origin: string; writable: boolean }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.files().then(setFiles).catch((e) => setErr(e.message)); }, []);
  if (err) return <div className="err">{err}</div>;
  const dirs: Record<string, typeof files> = {};
  for (const f of files) (dirs[f.rel_path.includes("/") ? f.rel_path.slice(0, f.rel_path.lastIndexOf("/")) : "."] ??= []).push(f);
  return (
    <div data-testid="explorer">
      <div className="muted small" style={{ padding: "4px 10px" }}>{files.length} compiled source file(s)</div>
      {Object.entries(dirs).sort().map(([d, fs]) => (
        <div key={d}>
          <div className="dir-row">▾ {d}</div>
          {fs.map((f) => (
            <div key={f.rel_path} className={`file-row ${active === f.rel_path ? "sel" : ""}`} data-testid={`file-${f.rel_path}`}
                 onClick={() => onOpenFile(f.rel_path)} title={`${f.origin}${f.writable ? "" : " · read-only"}`}>
              <span className={`lang ${f.language}`}>{f.language === "vhdl" ? "VHD" : "SV"}</span> {f.rel_path.split("/").pop()}
              {!f.writable && <span className="tag">RO</span>}{f.origin !== "DIRECT_SOURCE" && f.origin !== "direct" && <span className="tag">{String(f.origin).toLowerCase()}</span>}
            </div>))}
        </div>))}
    </div>
  );
}

export function InterfacesPanel({ onSelect }: { onSelect: (path: string) => void }) {
  const [links, setLinks] = useState<InterfaceLink[]>([]);
  useEffect(() => { api.interfaceLinks().then(setLinks).catch(() => setLinks([])); }, []);
  return (
    <div data-testid="interfaces-panel">
      <div className="muted small" style={{ padding: "4px 10px" }}>Logical interfaces recognised on the elaborated design (static checks only).</div>
      {!links.length && <div className="empty">No connected interface pairs.</div>}
      {links.map((l, i) => (
        <div key={i} className="card-row" onClick={() => onSelect(l.source)}>
          <div><b>{l.protocol}</b> <span className={`pill ${l.status === "PASS" ? "pass" : l.status === "ERROR" ? "fail" : "warn"}`}>{l.status}</span></div>
          <code className="small">{l.source}</code><div className="muted small">→ <code>{l.target}</code> · {l.connected_members} member(s)</div>
        </div>))}
    </div>
  );
}

export function SetsPanel({ onExport }: { onExport: () => void }) {
  const [sets, setSets] = useState<{ name: string; entries: string[] }[]>([]);
  const [bulk, setBulk] = useState<any[]>([]);
  useEffect(() => {
    api.selectionSets().then(setSets).catch(() => setSets([]));
    fetch("api/bulk_selections").then((r) => r.json()).then(setBulk).catch(() => setBulk([]));
  }, []);
  return (
    <div data-testid="sets-panel">
      <div className="xtable-title" style={{ padding: "6px 10px" }}>Export selection sets</div>
      {!sets.length && <div className="empty">None saved. Make one in the export workspace.</div>}
      {sets.map((s) => (
        <div key={s.name} className="card-row"><b>{s.name}</b> <span className="muted small">{s.entries.length} entr{s.entries.length === 1 ? "y" : "ies"}</span>
          <div><button onClick={onExport}>Export…</button></div></div>))}
      <div className="xtable-title" style={{ padding: "6px 10px" }}>Saved search selections</div>
      {!bulk.length && <div className="empty">None saved. Use Pattern Search → Save Selection.</div>}
      {bulk.map((b) => (
        <div key={b.name} className="card-row"><b>{b.name}</b> <span className="muted small">{b.paths?.length ?? "?"} objects</span>
          <div className="muted small"><code>{b.query}</code></div></div>))}
    </div>
  );
}

export function SnapshotsPanel({ snaps, current, latest, onSwitch }: { snaps: { snapshot_id: string; created_at: string; status: string }[]; current: string; latest: string | null; onSwitch: (id: string) => void }) {
  return (
    <div data-testid="snapshots-panel">
      <div className="muted small" style={{ padding: "4px 10px" }}>Immutable snapshots. An older one is browsed read-only.</div>
      {[...snaps].reverse().map((s) => (
        <div key={s.snapshot_id} className={`card-row ${s.snapshot_id === current ? "sel" : ""}`} onClick={() => onSwitch(s.snapshot_id)}>
          <code>{s.snapshot_id}</code> {s.snapshot_id === latest && <span className="tag">latest</span>}
          <div className="muted small">{s.created_at} · {s.status}</div>
        </div>))}
    </div>
  );
}

export function OutlinePanel({ selection, onSelect }: { selection: Selection; onSelect: (path: string) => void }) {
  const path = selection?.type === "instance" ? selection.path : null;
  const [d, setD] = useState<InstanceDetail | null>(null);
  useEffect(() => { setD(null); if (path) api.instance(path).then(setD).catch(() => setD(null)); }, [path]);
  if (!path) return <div className="empty">Select an instance to list its ports.</div>;
  if (!d) return <div className="empty">loading…</div>;
  return (
    <div data-testid="outline-panel">
      <div className="outline-head"><b>{d.name}</b> <span className="muted">{d.definition}</span></div>
      {d.port_groups.map((g) => (
        <div key={g.group}><div className="dir-row">▾ {g.group} ({g.ports.length})</div>
          {g.ports.map((p) => (
            <div key={p.name} className="file-row" onClick={() => onSelect(`${path}.${p.name}`)}>
              <span className={`lang ${p.direction}`}>{p.direction === "input" ? "in" : p.direction === "output" ? "out" : "io"}</span> {p.name}
              <span className="muted small"> {p.width ?? "?"}b</span></div>))}
        </div>))}
    </div>
  );
}

export function ConnectivityPanel({ selection }: { selection: Selection }) {
  const path = selection?.type === "endpoint" ? selection.path : null;
  const [e, setE] = useState<EndpointInfo | null>(null);
  useEffect(() => { setE(null); if (path) api.endpoint(path).then(setE).catch(() => setE(null)); }, [path]);
  if (!path) return <div className="empty">Select a port or net to see its connectivity.</div>;
  if (!e) return <div className="empty">loading…</div>;
  const s = e.summary;
  return (
    <div data-testid="connectivity-panel">
      <table className="grid"><tbody>
        <tr><td>Path</td><td><code>{e.endpoint.path}</code></td></tr>
        <tr><td>Kind</td><td>{e.endpoint.kind}{e.endpoint.direction ? ` · ${e.endpoint.direction}` : ""}</td></tr>
        <tr><td>Width</td><td>{e.endpoint.width ?? "?"}{e.endpoint.msb !== null ? ` [${e.endpoint.msb}:${e.endpoint.lsb}]` : ""}</td></tr>
        <tr><td>Drivers</td><td>{s ? s.in_edges : "?"}</td></tr>
        <tr><td>Loads</td><td>{s ? s.out_edges : "?"}</td></tr>
        <tr><td>Fully driven</td><td>{s?.fully_driven === null || s === null ? "n/a" : s.fully_driven ? "yes" : "no"}</td></tr>
        {s && s.driven_ranges.length > 0 && <tr><td>Driven bits</td><td>{s.driven_ranges.map(([a, b]) => `[${b}:${a}]`).join(" ")}</td></tr>}
      </tbody></table>
    </div>
  );
}

export function OutputPanel({ lines }: { lines: string[] }) {
  return <pre className="output-log" data-testid="output-log">{lines.length ? lines.join("\n") : "No output yet."}</pre>;
}
