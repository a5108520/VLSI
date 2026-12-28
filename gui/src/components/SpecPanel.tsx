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
  type Section = Awaited<ReturnType<typeof api.specSections>>["sections"][number];
  const [sections, setSections] = useState<Section[]>([]);
  const [open, setOpen] = useState<Section | null>(null);   // the section being edited
  const [draft, setDraft] = useState("");
  const dirty = open !== null && draft !== open.text;
  const discard = () => !dirty || window.confirm("Discard the unsaved text?");
  const close = () => { setOpen(null); setDraft(""); };
  const edit = async (id: string) => {
    if (!discard()) return;
    close();
    if (!id) return;
    const found = sections.find((s) => s.id === id);
    if (found) { setOpen(found); setDraft(found.text); }
  };

  const load = () => api.specList().then((r) => { setFolder(r.folder); setSpecs(r.specs); }).catch((e) => setLines([String(e)]));
  useEffect(() => { load(); }, []);

  const run = async (action: () => Promise<string[]>) => {
    setBusy(true);
    try { setLines(await action()); } catch (e) { setLines([e instanceof Error ? e.message : String(e)]); }
    setBusy(false);
  };
  const exists = specs.includes(ip);
  const loadSections = () => api.specSections(ip).then((r) => setSections(r.sections)).catch((e) => setLines([String(e)]));
  useEffect(() => { close(); setSections([]); if (exists) loadSections(); }, [ip, exists]);
  const valid = /^[A-Za-z0-9_-]+$/.test(ip);

  return (
    <div role="dialog" aria-label="Specification" data-testid="spec-panel"
         style={{ position: "fixed", top: 80, left: "50%", transform: "translateX(-50%)", width: 620, maxHeight: "75vh", overflow: "auto",
                  zIndex: 1000, background: "#fff", color: "#0b1324", border: "1px solid #cbd5e1", borderRadius: 10,
                  boxShadow: "0 12px 40px rgba(0,0,0,.35)", padding: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <b>Specification</b><button onClick={() => { if (discard()) onClose(); }}>Close</button>
      </div>
      <p style={{ fontSize: 12, color: "#64748b", wordBreak: "break-all" }}>Folder: {folder}</p>
      <div style={{ display: "flex", gap: 8 }}>
        <input list="spec-names" placeholder="Spec name, e.g. dma" value={ip} onChange={(e) => { if (discard()) setIp(e.target.value); }} style={{ flex: 1 }} />
        <datalist id="spec-names">{specs.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
      <p style={{ fontSize: 12 }}>A new spec describes: <code>{instance ?? "the top module"}</code></p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button disabled={busy || !valid || exists}
                onClick={() => run(async () => { const r = await api.specNew(ip, instance); await load(); return [`Created ${r.folder}`]; })}>New</button>
        <button disabled={busy || !valid || exists} title="A new design that has no RTL yet"
                onClick={() => run(async () => { const r = await api.specNew(ip, null, true); await load(); return [`Created a draft in ${r.folder}. Type ports, blocks and connections in spec.yaml.`]; })}>New draft (no RTL)</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specCheck(ip); return r.problems.length ? r.problems : ["No problems."]; })}>Check</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specRefresh(ip); await loadSections(); return r.changes.length ? r.changes : ["Already up to date."]; })}>Refresh from RTL</button>
        <button disabled={busy || !exists}
                onClick={() => run(async () => { const r = await api.specExport(ip, schematic); return [`Wrote ${r.written}`]; })}>Export</button>
      </div>
      <p style={{ fontSize: 12, color: "#64748b" }}>
        Export draws the block diagram from the design (a draft: from the lists in spec.yaml). Save your text before exporting.
      </p>
      {exists && (
        <div style={{ marginTop: 8 }}>
          <select value={open?.id ?? ""} onChange={(e) => edit(e.target.value)} data-testid="spec-section">
            <option value="">Edit a section...</option>
            {sections.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
          {open && (
            <>
              <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={16} spellCheck
                        style={{ width: "100%", marginTop: 6, fontFamily: "Consolas, monospace", fontSize: 12 }} />
              {open.type === "generated" && <p style={{ fontSize: 12 }}>Extra notes: the facts of this section come from the RTL.</p>}
              <button disabled={busy || !dirty}
                      onClick={() => run(async () => {
                        const r = await api.specSave(ip, open.id, draft, open.version);
                        setOpen({ ...open, text: draft, version: r.version });
                        await loadSections();
                        return [`Saved ${open.title}`];
                      })}>Save</button>
              {dirty && <span style={{ fontSize: 12, marginLeft: 8 }}>not saved</span>}
            </>
          )}
        </div>
      )}
      <pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{lines.join("\n")}</pre>
    </div>
  );
}