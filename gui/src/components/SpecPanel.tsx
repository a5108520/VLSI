/** Spec Studio dialog: create, check, refresh and export the specs in spec/<name>/. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { DossierSchematic } from "./Schematic";
import { SpecTables } from "./SpecTables";
import { SpecToolbar } from "./SpecToolbar";

export function SpecPanel({ onClose, instance, schematic, onHelp }: {
  onClose: () => void; onHelp: () => void; instance: string | null; schematic: DossierSchematic | null;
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
  const [preview, setPreview] = useState("");
  const dirty = open !== null && draft !== open.text;
  const [drafts, setDrafts] = useState<string[]>([]);
  const [tables, setTables] = useState(false);
  const [tablesDirty, setTablesDirty] = useState(false);
  const discard = () => (!dirty && !tablesDirty) || window.confirm("Discard the unsaved changes?");
  const close = () => { setOpen(null); setDraft(""); };
  const edit = async (id: string) => {
    if (!discard()) return;
    close();
    if (!id) return;
    const found = sections.find((s) => s.id === id);
    if (found) { setOpen(found); setDraft(found.text); }
  };

  const load = () => api.specList().then((r) => { setFolder(r.folder); setSpecs(r.specs); setDrafts(r.drafts); }).catch((e) => setLines([String(e)]));
  useEffect(() => { load(); if (instance) api.specFor(instance).then((r) => { if (r.specs.length) { setPicked(r.specs[0]); setIp(r.specs[0]); } }).catch(() => {}); }, []);

  const run = async (action: () => Promise<string[]>) => {
    setBusy(true);
    try { setLines(await action()); } catch (e) { setLines([e instanceof Error ? e.message : String(e)]); }
    setBusy(false);
  };
  const exists = specs.includes(ip);
  const loadSections = () => api.specSections(ip).then((r) => setSections(r.sections)).catch((e) => setLines([String(e)]));
  useEffect(() => { close(); setSections([]); if (exists) loadSections(); }, [ip, exists]);
  // an existing spec chosen from the list opens its first section
  const [picked, setPicked] = useState("");
  useEffect(() => {
    if (picked && picked === ip && sections.length) { setOpen(sections[0]); setDraft(sections[0].text); setPicked(""); }
  }, [picked, ip, sections]);
  const openSpec = (name: string) => {
    if (name === ip || !discard()) return;
    close(); setSections([]); setLines([]); setPicked(name); setIp(name);
  };
  const cancel = () => { if (discard()) close(); };
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); if (discard()) onClose(); } };
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  });
  // links stay inside the preview
  const fetchPreview = async () => setPreview((await api.specPreview(ip)).html.replace("<head>", '<head><base href="about:srcdoc">'));
  const show = () => run(async () => { await fetchPreview(); return []; });
  useEffect(() => { setPreview(""); setTables(false); }, [ip]);
  const area = useRef<HTMLTextAreaElement>(null);
  // inside a block of the design description a subsection is one level deeper
  const [sub, setSub] = useState<{ title: string; after: number } | null>(null);   // after: line of a heading, -1 = the end
  const headings = () => draft.split("\n").map((l, line) => ({ line, level: /^(#{2,4}) /.exec(l)?.[1].length ?? 0, text: l.replace(/^#+ /, "") })).filter((h) => h.level);
  const subsection = () => {
    const title = sub?.title.trim();
    if (!sub || !title) return;
    const chosen = headings().find((h) => h.line === sub.after);
    const next = chosen && headings().find((h) => h.line > chosen.line && h.level <= chosen.level);
    const at = next ? draft.split("\n").slice(0, next.line).join("\n").length : draft.length;
    const before = draft.slice(0, at).replace(/\n*$/, ""), after = draft.slice(at).replace(/^\n*/, "");
    setSub(null);
    const mark = /^## .*\(.*\)\s*$/m.test(before) ? "###" : "##";
    setDraft(`${before}\n\n${mark} ${title}\n\nTODO\n${after ? `\n${after}` : ""}`);
  };
  const insert = (text: string) => setDraft((d) => `${d.replace(/\n*$/, "")}\n\n${text}\n`);
  const add = () => {
    const title = window.prompt("Section title");
    const id = (title ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    if (!title || !id || !discard()) return;
    run(async () => { await api.specAddSection(ip, id, title); close(); await loadSections(); return [`Added ${title}`]; });
  };
  const remove = () => {
    if (!open || !window.confirm(`Remove section "${open.title}" from this spec? Its text file is kept.`)) return;
    run(async () => { await api.specRemoveSection(ip, open.id); close(); await loadSections(); return [`Removed ${open.title}`]; });
  };
  // written: something besides the title, comments, table headers and TODO
  const written = (text: string) => text.replace(/<!--[\s\S]*?-->/g, "").split("\n")
    .some((l) => l.trim() && !/^(#|\|)/.test(l.trim()) && l.trim() !== "TODO");
  const valid = /^[A-Za-z0-9_-]+$/.test(ip);

  return (
    <div role="dialog" aria-label="Specification" data-testid="spec-panel"
         style={{ position: "fixed", top: "2vh", left: "1vw", width: "98vw", height: "96vh", boxSizing: "border-box", overflow: "auto",
                  zIndex: 1000, background: "#fff", color: "#0b1324", border: "1px solid #cbd5e1", borderRadius: 10,
                  boxShadow: "0 12px 40px rgba(0,0,0,.35)", padding: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <b>Specification</b><button onClick={onHelp} data-testid="spec-help" style={{ marginLeft: "auto", marginRight: 8 }} title="How to use Spec Studio">? Help</button><button onClick={() => { if (discard()) onClose(); }}>Close</button>
      </div>
      <p style={{ fontSize: 12, color: "#64748b", wordBreak: "break-all" }}>Folder: {folder}</p>
      <div style={{ display: "flex", gap: 8 }}>
        <input list="spec-names" placeholder="Spec name, e.g. dma" value={ip} onChange={(e) => { if (discard()) setIp(e.target.value); }} style={{ flex: 1 }} />
        <datalist id="spec-names">{specs.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
      {specs.length > 0 && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", marginTop: 8, fontSize: 12 }} data-testid="spec-list">
          <span>Open existing:</span>
          {specs.map((n) => <button key={n} aria-pressed={n === ip} style={{ fontWeight: n === ip ? 700 : 400 }} onClick={() => openSpec(n)}>{n}</button>)}
        </div>
      )}
      <p style={{ fontSize: 12 }}>A new spec describes: <code>{instance ?? "the top module"}</code></p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button disabled={busy || !valid || exists} title="A spec of the chosen instance: ports and sub-blocks come from the RTL"
                onClick={() => run(async () => { const r = await api.specNew(ip, instance); await load(); return [`Created ${r.folder}`]; })}>New</button>
        <button disabled={busy || !valid || exists} data-testid="spec-import" title="An editable draft copied from the chosen instance: its ports, sub-blocks and wiring. The RTL is not changed"
                onClick={() => run(async () => { const r = await api.specImport(ip, instance); await load(); return [`Created a draft in ${r.folder}`, ...r.notes]; })}>Import from design</button>
        <button disabled={busy || !valid || exists} title="A new design that has no RTL yet"
                onClick={() => run(async () => { const r = await api.specNew(ip, null, true); await load(); return [`Created a draft in ${r.folder}. Type ports, blocks and connections in spec.yaml.`]; })}>New draft (no RTL)</button>
        <button disabled={busy || !exists} title="List what is wrong or missing"
                onClick={() => run(async () => { const r = await api.specCheck(ip); return r.problems.length ? r.problems : ["No problems."]; })}>Check</button>
        <button disabled={busy || !exists} title="Update ports and blocks from the design; your text is kept"
                onClick={() => run(async () => { const r = await api.specRefresh(ip); await loadSections(); return r.changes.length ? r.changes : ["Already up to date."]; })}>Refresh from RTL</button>
        <button disabled={busy || !exists} title="Write the HTML page into a new folder under out/"
                onClick={() => run(async () => { const r = await api.specExport(ip, schematic); return [`Wrote ${r.written}`]; })}>Export</button>
        <button disabled={busy || !exists} title="Show the page without writing it" onClick={show} data-testid="spec-preview-button">Preview</button>
        {drafts.includes(ip) && (
          <button disabled={busy} aria-pressed={tables} data-testid="spec-tables-button" title="Edit ports, blocks and connections"
                  onClick={() => { if (!tables) setTables(true); else if (!tablesDirty || window.confirm("Discard the unsaved tables?")) setTables(false); }}>Tables</button>
        )}
      </div>
      <p style={{ fontSize: 12, color: "#64748b" }}>
        Export draws the block diagram from the design (a draft: from the lists in spec.yaml). Save your text before exporting.
      </p>
      <div style={{ display: "flex", gap: 12 }}>
      {exists && (
        <nav data-testid="spec-sections" aria-label="Sections" style={{ width: 230, flexShrink: 0, maxHeight: "80vh", overflow: "auto", marginTop: 8 }}>
          {sections.map((x, i) => (
            <button key={x.id} data-testid={`spec-sec-${x.id}`} aria-current={open?.id === x.id} onClick={() => { if (open?.id !== x.id) edit(x.id); }}
                    style={{ display: "flex", gap: 6, width: "100%", textAlign: "left", border: 0, borderRadius: 4, padding: "5px 6px",
                             cursor: "pointer", color: "#0b1324", background: open?.id === x.id ? "#dbe8ff" : "transparent" }}>
              <span style={{ width: 18, color: "#64748b" }}>{i + 1}</span>
              <span style={{ flex: 1 }}>{x.title}</span>
              <span title={x.type === "generated" ? "from the design" : written(x.text) ? "written" : "not written"}
                    style={{ color: x.type === "generated" || written(x.text) ? "#15803d" : "#cbd5e1" }}>{x.type === "generated" ? "\u2699" : "\u25cf"}</span>
            </button>
          ))}
          <button onClick={add} disabled={busy} style={{ width: "100%", marginTop: 6 }}>+ Add section</button>
        </nav>
      )}
      <div style={{ flex: 1, minWidth: 0 }}>
      {exists && (
        <div style={{ marginTop: 8 }}>
          {open && (
            <>
              <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                <button onClick={() => setSub({ title: "", after: -1 })} title="Choose a title and where it goes">+ Add subsection</button>
                <button onClick={() => insert("```fsm\nIDLE -> RUN : start\nRUN -> IDLE : done\n```")}>Insert FSM</button>
                <button onClick={() => insert("```timing\nclk : clock 4\nreq : 0 1 1 0\n```")}>Insert timing</button>
                <button disabled={busy} onClick={remove}>Remove section</button>
              </div>
              {sub && (
                <div style={{ display: "flex", gap: 6, marginTop: 6, fontSize: 12, alignItems: "center", flexWrap: "wrap" }}>
                  <input aria-label="Subsection title" placeholder="Title" value={sub.title} onChange={(e) => setSub({ ...sub, title: e.target.value })} />
                  <span>place</span>
                  <select aria-label="Subsection place" value={sub.after} onChange={(e) => setSub({ ...sub, after: Number(e.target.value) })}>
                    <option value={-1}>at the end</option>
                    {headings().map((h) => <option key={h.line} value={h.line}>{"\u00a0\u00a0".repeat(h.level - 2)}after {h.text}</option>)}
                  </select>
                  <button disabled={!sub.title.trim()} onClick={subsection}>Add</button>
                  <button onClick={() => setSub(null)}>Close</button>
                </div>
              )}
              <SpecToolbar key={`${ip}/${open.id}`} ip={ip} section={open.id} draft={draft} setDraft={setDraft} area={area} onMessage={setLines} />
              <textarea ref={area} value={draft} onChange={(e) => setDraft(e.target.value)} rows={24} spellCheck
                        style={{ width: "100%", marginTop: 6, fontFamily: "Consolas, monospace", fontSize: 12 }} />
              {open.type === "generated" && <p style={{ fontSize: 12 }}>Extra notes: the facts of this section come from the RTL.</p>}
              <button disabled={busy || !dirty}
                      onClick={() => run(async () => {
                        const r = await api.specSave(ip, open.id, draft, open.version);
                        setOpen({ ...open, text: draft, version: r.version });
                        await loadSections();
                        if (preview) await fetchPreview();
                        return [`Saved ${open.title}`];
                      })}>Save</button>
              <button onClick={cancel} style={{ marginLeft: 8 }} title="Drop unsaved changes and close this section">Cancel</button>
              {dirty && <span style={{ fontSize: 12, marginLeft: 8 }}>not saved</span>}
            </>
          )}
        </div>
      )}
      {tables && drafts.includes(ip) && <SpecTables key={ip} ip={ip} onDirty={setTablesDirty} onMessage={setLines}
        onSaved={() => { if (!dirty) { close(); loadSections(); } else loadSections(); if (preview) fetchPreview().catch((e) => setLines([String(e)])); }} />}
      <pre style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{lines.join("\n")}</pre>
      </div>
      {preview && <iframe title="Spec preview" data-testid="spec-preview" sandbox="allow-scripts" srcDoc={preview}
                          style={{ flex: 1, height: "80vh", border: "1px solid #cbd5e1" }} />}
      </div>
    </div>
  );
}