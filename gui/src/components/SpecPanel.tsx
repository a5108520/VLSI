/** Spec Studio dialog: create, check, refresh and export the specs in spec/<name>/. */
import { useEffect, useState } from "react";
import { api } from "../api";
import type { DossierSchematic } from "./Schematic";

export function SpecPanel({ onClose, instance, schematic }: {
  onClose: () => void; instance: string | null; schematic: DossierSchematic | null;
}) {
  const [folder, setFolder] = useState("");
  const [specs, setSpecs] = useState<string[]>([]);
  const [ip, setIp] = useState("");
  const [lines, setLines] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const load = () => api.specList().then((r) => { setFolder(r.folder); setSpecs(r.specs); }).catch((e) => setLines([String(e)]));
  useEffect(() => { load(); }, []);

  const run = async (action: () => Promise<string[]>) => {
    setBusy(true);
    try { setLines(await action()); } catch (e) { setLines([e instanceof Error ? e.message : String(e)]); }
    setBusy(false);
  };
  const exists = specs.includes(ip);
  const valid = /^[A-Za-z0-9_-]+$/.test(ip);

  return (
    <div role="dialog" aria-label="Specification" data-testid="spec-panel"
         style={{ position: "fixed", top: 80, left: "50%", transform: "translateX(-50%)", width: 620, maxHeight: "75vh", overflow: "auto",
                  zIndex: 1000, background: "#fff", color: "#0b1324", border: "1px solid #cbd5e1", borderRadius: 10,
                  boxShadow: "0 12px 40px rgba(0,0,0,.35)", padding: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <b>Specification</b><button onClick={onClose}>Close</button>
      </div>
      <p style={{ fontSize: 12, color: "#64748b", wordBreak: "break-all" }}>Folder: {folder}</p>
      <div style={{ display: "flex", gap: 8 }}>
        <input list="spec-names" placeholder="Spec name, e.g. dma" value={ip} onChange={(e) => setIp(e.target.value)} style={{ flex: 1 }} />
        <datalist id="spec-names">{specs.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
      <p style={{ fontSize: 12 }}>A new spec describes: <code>{instance ?? "the top module"}</code></p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button disabled={busy || !valid || exists}
                onClick={() => run(async () => { const r = await api.specNew(ip, instance); await load(); return [`Created ${r.folder}`]; })}>New</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specCheck(ip); return r.problems.length ? r.problems : ["No problems."]; })}>Check</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specRefresh(ip); return r.changes.length ? r.changes : ["Already up to date."]; })}>Refresh from RTL</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specExport(ip, schematic); return [`Wrote ${r.written}`]; })}>Export</button>
      </div>
      <p style={{ fontSize: 12, color: "#64748b" }}>
        Export draws the schematic as it is shown now: open the spec's block in the schematic first. Text is edited in the files under sections/.
      </p>
      <pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{lines.join("\n")}</pre>
    </div>
  );
}