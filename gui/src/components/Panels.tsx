import { useEffect, useState } from "react";
import { type SnapRow, api } from "../api";
import type { EndpointInfo, InstanceConnectivity, InstanceDetail, InterfaceLink, Selection } from "../types";

/* Side panels of the workbench: left dock (Explorer, Interfaces, Selection sets, Snapshots), right dock (Outline,
   Connectivity) and the bottom Output log. Everything here reads the real backend; nothing is mocked. */
/* eslint-disable @typescript-eslint/no-explicit-any */

/* Interfaces: each connected pair with its status; a click opens its compatibility table (protocol, roles, widths,
   members: both sides and why a row fails), with buttons to the IF findings in Problems and to the source port. */
export function InterfacesPanel({ onSelect, onProblems }: { onSelect: (path: string) => void; onProblems?: (text: string) => void }) {
  const [links, setLinks] = useState<InterfaceLink[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => { api.interfaceLinks().then(setLinks).catch(() => setLinks([])); }, []);
  const pill = (s: string) => `pill ${s === "PASS" ? "pass" : s === "ERROR" ? "fail" : s === "WARNING" ? "warn" : ""}`;
  const name = (id: string) => id.replace(/^if:/, "");
  return (
    <div data-testid="interfaces-panel">
      <div className="muted small" style={{ padding: "4px 10px" }}>Logical interfaces recognised on the elaborated design (static checks only). Click one for its check table.</div>
      {!links.length && <div className="empty">No connected interface pairs.</div>}
      {links.map((l, i) => {
        const bad = l.rows.filter((r) => r.status !== "PASS");
        return (
          <div key={i} className={`card-row if-row${open === i ? " sel" : ""}`} data-testid={`if-link-${i}`}>
            <div onClick={() => setOpen(open === i ? null : i)} style={{ cursor: "pointer" }} title={open === i ? "Hide the check table" : "Show the check table: what is compared and why it fails"}>
              <div><span className="muted">{open === i ? "▾" : "▸"}</span> <b>{l.protocol}</b> <span className={pill(l.status)}>{l.status}</span>
                {bad.length > 0 && <span className="muted small"> {bad.length} row(s): {bad.map((r) => r.check).join(", ")}</span>}</div>
              <code className="small">{l.source}</code><div className="muted small">→ <code>{l.target}</code> · {l.connected_members} member(s)</div>
            </div>
            {open === i && <div className="if-detail" data-testid={`if-detail-${i}`}>
              <table className="xtable small"><thead><tr><th>check</th><th>source</th><th>target</th><th>status</th></tr></thead>
                <tbody>{l.rows.map((r, k) => <tr key={k} className={r.status !== "PASS" ? "if-bad" : ""} title={r.detail || undefined}>
                  <td>{r.check}</td><td><code>{r.left}</code></td><td><code>{r.right}</code></td>
                  <td><span className={pill(r.status)}>{r.status}</span>{r.detail && <div className="muted">{r.detail}</div>}</td></tr>)}</tbody></table>
              <div className="xrow small" style={{ gap: 6, marginTop: 4 }}>
                {l.status !== "PASS" && onProblems && <button className="small primary" data-testid={`if-problems-${i}`}
                  title="The IF findings of this pair in Problems: explanation, fix / waive, jump to the RTL" onClick={() => onProblems(name(l.source))}>Show in Problems</button>}
                <button className="small" data-testid={`if-select-${i}`} title="Select the source port: its connections in the Connectivity tab (right)"
                  onClick={() => onSelect(l.source)}>Connectivity</button>
              </div>
            </div>}
          </div>);
      })}
    </div>
  );
}

export function SetsPanel({ onExport, onOpenBulk, onDeleteBulk }: {
  onExport: () => void;
  onOpenBulk?: (item: { name: string; query: string; paths?: string[] }) => void;
  onDeleteBulk?: (name: string) => void;
}) {
  const [sets, setSets] = useState<{ name: string; entries: string[] }[]>([]);
  const [bulk, setBulk] = useState<any[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.selectionSets().then(setSets).catch(() => setSets([]));
    fetch("api/bulk_selections").then((r) => r.json()).then(setBulk).catch(() => setBulk([]));
  }, []);
  const exportBulkCsv = (b: { name: string; query?: string; paths?: string[] }) => {
    const safeName = b.name.replace(/[^A-Za-z0-9_.-]/g, "_") || "selection";
    setBusy(`exp:${b.name}`); setErr(null);
    if (b.query) {
      api.exportSearch(b.query, "csv", b.paths?.length ? b.paths : null, safeName)
        .catch((e) => setErr(e.message))
        .finally(() => setBusy(null));
    } else {
      const lines = ["path", ...(b.paths ?? [])].map((p) => (/[",\n]/.test(p) ? `"${p.replace(/"/g, '""')}"` : p)).join("\n") + "\n";
      const blob = new Blob([lines], { type: "text/csv" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = `${safeName}.csv`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      setBusy(null);
    }
  };
  const deleteBulk = (name: string) => {
    if (!window.confirm(`Delete saved search selection “${name}”?`)) return;
    setBusy(`del:${name}`); setErr(null);
    api.deleteBulkSelection(name)
      .then(() => { setBulk((cur) => cur.filter((x) => x.name !== name)); onDeleteBulk?.(name); })
      .catch((e) => setErr(e.message))
      .finally(() => setBusy(null));
  };
  return (
    <div data-testid="sets-panel">
      <div className="xtable-title" style={{ padding: "6px 10px" }}>Export selection sets</div>
      {!sets.length && <div className="empty">None saved. Make one in the export workspace.</div>}
      {sets.map((s) => (
        <div key={s.name} className="card-row"><b>{s.name}</b> <span className="muted small">{s.entries.length} entr{s.entries.length === 1 ? "y" : "ies"}</span>
          <div><button onClick={onExport}>Export…</button></div></div>))}
      <div className="xtable-title" style={{ padding: "6px 10px" }}>Saved search selections</div>
      {err && <div className="err small" style={{ padding: "4px 10px" }}>{err}</div>}
      {!bulk.length && <div className="empty">None saved. Use Pattern Search → Save Selection.</div>}
      {bulk.map((b) => (
        <div key={b.name} className="card-row" data-testid={`bulk-set-${b.name}`}>
          <b>{b.name}</b> <span className="muted small">{b.paths?.length ?? "?"} objects</span>
          <div className="muted small"><code>{b.query}</code></div>
          <div className="xrow small" style={{ gap: 6, marginTop: 4, flexWrap: "wrap" }}>
            {onOpenBulk && <button className="small" data-testid={`bulk-open-${b.name}`} disabled={busy !== null} onClick={() => onOpenBulk(b)}>Open in Search…</button>}
            <button className="small" data-testid={`bulk-export-${b.name}`} disabled={busy !== null} onClick={() => exportBulkCsv(b)}>
              {busy === `exp:${b.name}` ? "Exporting…" : "Export CSV"}
            </button>
            <button className="small" data-testid={`bulk-del-${b.name}`} disabled={busy !== null} onClick={() => deleteBulk(b.name)}>
              {busy === `del:${b.name}` ? "Deleting…" : "Delete"}
            </button>
          </div>
        </div>))}
    </div>
  );
}

const fmtWhen = (iso: string) => { const d = new Date(iso); const p = (n: number) => String(n).padStart(2, "0");
  return isNaN(d.getTime()) ? iso : `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };
const fmtMB = (n?: number | null) => (n == null ? "?" : n >= 1073741824 ? `${(n / 1073741824).toFixed(2)} GB` : `${(n / 1048576).toFixed(1)} MB`);

/** Snapshots: kind, estimated size, auto snapshot switch, and a cleanup (preview first, then remove + compact). */
export function SnapshotsPanel({ snaps, current, latest, onSwitch, autoSnap, onAutoSnap, onCleaned }: {
  snaps: SnapRow[]; current: string; latest: string | null; onSwitch: (id: string) => void;
  autoSnap: boolean; onAutoSnap: (on: boolean) => void; onCleaned: (removed: number, message: string) => void }) {
  const [usage, setUsage] = useState<Awaited<ReturnType<typeof api.snapshotUsage>> | null>(null);
  const [clean, setClean] = useState(false);
  const [keepLast, setKeepLast] = useState("0");
  const [olderThan, setOlderThan] = useState("");
  const [inclCk, setInclCk] = useState(false);
  const [keepAuto, setKeepAuto] = useState(false);
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof api.cleanSnapshots>> | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());   // what Remove removes: pre-ticked by the rules, then by hand
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const ids = snaps.map((s) => s.snapshot_id).join(",");
  useEffect(() => { api.snapshotUsage().then(setUsage).catch(() => setUsage(null)); }, [ids]);
  const size = Object.fromEntries((usage?.snapshots ?? []).map((s) => [s.snapshot_id, s]));
  const opts = () => ({ keep_last: Number(keepLast) || 0, older_than_days: olderThan.trim() ? Number(olderThan) : null, include_checkpoints: inclCk, keep_auto: keepAuto });
  useEffect(() => {   // the rules pre-select; the boxes on each row then decide
    if (!clean) return;
    setErr(null);
    api.cleanSnapshots({ ...opts(), dry_run: true }).then((p) => { setPreview(p); setPicked(new Set(p.remove.map((r) => r.snapshot_id))); })
      .catch((e) => { setPreview(null); setErr(e.message); });
  }, [clean, keepLast, olderThan, inclCk, keepAuto, ids]);  // eslint-disable-line react-hooks/exhaustive-deps
  const removable = (usage?.snapshots ?? []).filter((s) => !s.protected);
  const pickedBytes = removable.filter((s) => picked.has(s.snapshot_id)).reduce((n, s) => n + (s.bytes ?? 0), 0);
  const toggle = (id: string, on: boolean) => setPicked((cur) => { const n = new Set(cur); if (on) n.add(id); else n.delete(id); return n; });
  const run = () => {
    const sel = [...picked];
    const free = usage?.free_bytes ?? 0;
    if (!sel.length && free < 1048576) return;
    if (!window.confirm(sel.length ? `Remove ${sel.length} snapshot(s) (about ${fmtMB(pickedBytes)}) and compact the database? This cannot be undone.`
      : "Compact the database (give its free space back to the disk)?")) return;
    setBusy(true); setErr(null);
    api.cleanSnapshots({ snapshot_ids: sel, dry_run: false }).then((r) => {
      onCleaned(r.remove.length, `Removed ${r.remove.length} snapshot(s): database ${fmtMB(r.file_bytes)} → ${fmtMB(r.file_bytes_after)}.`);
      setClean(false); setPreview(null); setPicked(new Set());
      api.snapshotUsage().then(setUsage).catch(() => undefined);
    }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div data-testid="snapshots-panel">
      <div className="muted small" style={{ padding: "4px 10px" }}>
        Immutable snapshots of the compiled design; an older one is browsed read-only.
        <b> Checkpoint</b>: Build &amp; Check (kept). <b>Auto</b>: an applied change, auto snapshot on. <b>Working</b>: an applied change, replaced by the next compile.
      </div>
      <div className="snap-head">
        <span data-testid="snap-total">{snaps.length} snapshot{snaps.length === 1 ? "" : "s"} · {fmtMB(usage?.bytes)}{usage && usage.free_bytes > 1048576 ? ` (${fmtMB(usage.free_bytes)} free inside)` : ""}</span>
        <label title="Keep a snapshot of every applied change (off: only Build & Check keeps one)"><input type="checkbox" data-testid="snap-auto" checked={autoSnap} onChange={(e) => onAutoSnap(e.target.checked)} /> Auto snapshot</label>
        <button className="small" data-testid="snap-clean" onClick={() => setClean((v) => !v)}>{clean ? "Close cleanup" : "Clean up…"}</button>
      </div>
      {clean && <div className="snap-clean" data-testid="snap-clean-box">
        <div className="xrow"><label>Keep newest</label><input data-testid="snap-keep-last" style={{ width: 44 }} value={keepLast} onChange={(e) => setKeepLast(e.target.value)} />
          <label>Older than (days)</label><input data-testid="snap-older" style={{ width: 50 }} value={olderThan} placeholder="any" onChange={(e) => setOlderThan(e.target.value)} /></div>
        <div className="xrow"><label><input type="checkbox" checked={keepAuto} onChange={(e) => setKeepAuto(e.target.checked)} /> keep auto</label>
          <label><input type="checkbox" data-testid="snap-incl-ck" checked={inclCk} onChange={(e) => setInclCk(e.target.checked)} /> include checkpoints</label></div>
        <div className="muted small">The options tick snapshots below; tick / untick any row yourself (checkpoints too). Never removable
          (no box): the latest, the first build, a snapshot a selection set / export plan uses.</div>
        {err && <div className="xnote bad">{err}</div>}
        {preview && <div data-testid="snap-preview">{preview.remove.length ? `The options pick ${preview.remove.length} snapshot(s), about ${fmtMB(preview.bytes)}.` : "Nothing to remove with these options."}</div>}
        <div className="xrow">
          <button className="small" data-testid="snap-pick-all" onClick={() => setPicked(new Set(removable.map((s) => s.snapshot_id)))}>Select all removable ({removable.length})</button>
          <button className="small" data-testid="snap-pick-none" onClick={() => setPicked(new Set())}>Select none</button>
        </div>
        <div className="dlg-actions">
          <span data-testid="snap-picked" className="small" style={{ flex: 1 }}>{picked.size ? `${picked.size} selected, about ${fmtMB(pickedBytes)}` : "none selected"}</span>
          <button className="primary" data-testid="snap-clean-run" disabled={busy || (!picked.size && (usage?.free_bytes ?? 0) < 1048576)} onClick={run}>
            {busy ? "Removing…" : picked.size ? `Remove ${picked.size} selected and compact` : "Compact only"}</button></div>
      </div>}
      {[...snaps].reverse().map((s) => (
        <div key={s.snapshot_id} className={`card-row ${s.snapshot_id === current ? "sel" : ""} ${clean && picked.has(s.snapshot_id) ? "snap-picked" : ""}`}
             data-testid={`snap-row-${s.snapshot_id}`} onClick={() => onSwitch(s.snapshot_id)}>
          {clean && (size[s.snapshot_id] && !size[s.snapshot_id].protected
            ? <input type="checkbox" className="snap-pick" data-testid={`snap-pick-${s.snapshot_id}`} checked={picked.has(s.snapshot_id)}
                     onClick={(e) => e.stopPropagation()} onChange={(e) => toggle(s.snapshot_id, e.target.checked)} title="Remove this snapshot" />
            : <input type="checkbox" className="snap-pick" disabled onClick={(e) => e.stopPropagation()}
                     title={size[s.snapshot_id]?.protected ? `Cannot be removed: ${size[s.snapshot_id]?.protected}` : "loading…"} />)}
          <b>{fmtWhen(s.checkpoint_at ?? s.at ?? s.created_at)}</b> {s.kind === "working" ? <span className="muted small">working</span> : <span className="tag">{s.kind}</span>} {s.snapshot_id === latest && <span className="tag">latest</span>}
          <span className="muted small" style={{ float: "right" }}>{fmtMB(size[s.snapshot_id]?.bytes)}</span>
          <div className="muted small"><code>{s.snapshot_id}</code> · {s.status}{s.recipe ? ` · recipe ${s.recipe}` : ""}{size[s.snapshot_id]?.protected ? ` · kept: ${size[s.snapshot_id]?.protected}` : ""}</div>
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

function formatDrivenRange(a: number, b: number): string {
  const hi = b - 1;
  return hi <= a ? `[${a}]` : `[${hi}:${a}]`;
}

export function ConnectivityPanel({ selection, onOpenInstanceConnectivity, onSelectEndpoint }: {
  selection: Selection;
  onOpenInstanceConnectivity?: (path: string) => void;
  onSelectEndpoint?: (path: string) => void;
}) {
  const path = selection?.type === "endpoint" ? selection.path : null;
  const instPath = selection?.type === "instance" ? selection.path : null;
  const [e, setE] = useState<EndpointInfo | null>(null);
  const [ic, setIc] = useState<InstanceConnectivity | null>(null);
  const [neighbors, setNeighbors] = useState<{ drivers: string[]; loads: string[] } | null>(null);
  useEffect(() => {
    setE(null); setNeighbors(null);
    if (!path) return;
    let cancel = false;
    api.endpoint(path).then((info) => { if (!cancel) setE(info); }).catch(() => { if (!cancel) setE(null); });
    Promise.all([
      api.trace(path, "drivers", false, false, 1, 50).catch(() => null),
      api.trace(path, "loads", false, false, 1, 50).catch(() => null),
    ]).then(([drv, ld]) => {
      if (cancel) return;
      const drivers = [...new Set((drv?.edges ?? []).filter((ed) => ed.target === path && ed.source !== path).map((ed) => ed.source))];
      const loads = [...new Set((ld?.edges ?? []).filter((ed) => ed.source === path && ed.target !== path).map((ed) => ed.target))];
      setNeighbors({ drivers, loads });
    });
    return () => { cancel = true; };
  }, [path]);
  useEffect(() => { setIc(null); if (instPath) api.instanceConnectivity(instPath).then(setIc).catch(() => setIc(null)); }, [instPath]);
  if (instPath) {
    if (!ic) return <div className="empty">loading…</div>;
    return (
      <div data-testid="connectivity-panel">
        <div className="outline-head"><b>{ic.name}</b> <span className="muted">{ic.peer_count} connected peer{ic.peer_count === 1 ? "" : "s"}</span></div>
        <div style={{ padding: "4px 10px" }}>
          {onOpenInstanceConnectivity && (
            <button className="primary small" data-testid="cp-open-iconn" onClick={() => onOpenInstanceConnectivity(ic.instance)}>
              Open connectivity table
            </button>
          )}
        </div>
        {ic.peers.length === 0 ? <div className="empty">No connected instances.</div> : (
          <table className="grid"><thead><tr><th>Peer</th><th className="num">In</th><th className="num">Out</th></tr></thead><tbody>
            {ic.peers.slice(0, 30).map((p) => (
              <tr key={`${p.kind}:${p.instance}`} title={p.definition ? `${p.instance} (${p.definition})` : p.instance}>
                <td><code>{p.instance.split(".").pop() || p.instance}</code></td>
                <td className="num">{p.in_count}</td>
                <td className="num">{p.out_count}</td>
              </tr>
            ))}
          </tbody></table>
        )}
      </div>
    );
  }
  if (!path) return <div className="empty">Select an instance, port or net to see its connectivity.</div>;
  if (!e) return <div className="empty">loading…</div>;
  const s = e.summary;
  const renderList = (title: string, items: string[], tid: string) => (
    <div data-testid={tid} style={{ padding: "6px 10px 2px" }}>
      <div className="muted small" style={{ marginBottom: 3 }}><b>{title}</b> ({items.length})</div>
      {items.length === 0 ? <div className="muted small">None</div> : (
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {items.slice(0, 25).map((ep) => (
            <div key={ep} className={`file-row${onSelectEndpoint ? "" : " muted"}`} style={{ paddingLeft: 4 }}
                 title={ep} onClick={() => onSelectEndpoint?.(ep)}>
              <code style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{ep}</code>
            </div>
          ))}
          {items.length > 25 && <div className="muted small">… {items.length - 25} more</div>}
        </div>
      )}
    </div>
  );
  return (
    <div data-testid="connectivity-panel">
      <table className="grid"><tbody>
        <tr><td>Path</td><td><code>{e.endpoint.path}</code></td></tr>
        <tr><td>Kind</td><td>{e.endpoint.kind}{e.endpoint.direction ? ` · ${e.endpoint.direction}` : ""}</td></tr>
        <tr><td>Width</td><td>{e.endpoint.width ?? "?"}{e.endpoint.msb !== null ? ` [${e.endpoint.msb}:${e.endpoint.lsb}]` : ""}</td></tr>
        <tr><td>Drivers</td><td>{s ? s.in_edges : "?"}</td></tr>
        <tr><td>Loads</td><td>{s ? s.out_edges : "?"}</td></tr>
        <tr><td>Fully driven</td><td>{s?.fully_driven === null || s === null ? "n/a" : s.fully_driven ? "yes" : "no"}</td></tr>
        {s && s.driven_ranges.length > 0 && <tr><td>Driven bits</td><td data-testid="cp-driven-bits">{s.driven_ranges.map(([a, b]) => formatDrivenRange(a, b)).join(" ")}</td></tr>}
      </tbody></table>
      {neighbors && renderList("Immediate drivers", neighbors.drivers, "cp-drivers-list")}
      {neighbors && renderList("Immediate loads", neighbors.loads, "cp-loads-list")}
    </div>
  );
}

export function OutputPanel({ lines }: { lines: string[] }) {
  return <pre className="output-log" data-testid="output-log">{lines.length ? lines.join("\n") : "No output yet."}</pre>;
}
