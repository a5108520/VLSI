/** Spec Studio dialog: create, check, refresh and export the specs in spec/<name>/. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { DossierSchematic } from "./Schematic";
import { SpecTables } from "./SpecTables";
import { EcrPanel } from "./EcrPanel";
import { PathBrowser } from "./PathBrowser";
import { SpecAddressMap } from "./SpecAddressMap";
import { SpecOriginal } from "./SpecOriginal";
import { drawingAt, SpecDrawingEditor, type DrawingAt } from "./SpecDrawingEditor";
import { SpecToolbar } from "./SpecToolbar";
import { figureAt, SpecFigureEditor, type FigureAt } from "./SpecFigureEditor";

export function SpecPanel({ onClose, instance, schematic, onHelp }: {
  onClose: () => void; onHelp: () => void; instance: string | null; schematic: DossierSchematic | null;
}) {
  const [folder, setFolder] = useState("");
  const [specs, setSpecs] = useState<string[]>([]);
  const [details, setDetails] = useState<Awaited<ReturnType<typeof api.specList>>["details"]>([]);
  const [find, setFind] = useState("");
  const [browsing, setBrowsing] = useState(false);
  const [other, setOther] = useState<{ folder: string; html: string } | null>(null);   // a spec from elsewhere, read only
  const [copyName, setCopyName] = useState("");
  const [direct, setDirect] = useState(false);
  useEffect(() => setDirect(false), [other?.folder]);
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
  const [ecrs, setEcrs] = useState(false);
  const [ecrDirty, setEcrDirty] = useState(false);
  const [ecrStart, setEcrStart] = useState("");
  const [linked, setLinked] = useState<{ id: string; title: string }[]>([]);
  const [cloneName, setCloneName] = useState("");
  const [strict, setStrict] = useState(false);
  const saveButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {   // Ctrl+S saves the open section
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); if (!document.activeElement?.closest("[data-testid=ecr-panel]")) saveButton.current?.click(); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, []);
  const discard = () => (!dirty && !tablesDirty && !ecrDirty) || window.confirm("Discard the unsaved changes?");
  const close = () => { setOpen(null); setDraft(""); };
  const load = () => api.specList().then((r) => { setFolder(r.folder); setSpecs(r.specs); setDetails(r.details); setDrafts(r.drafts); }).catch((e) => setLines([String(e)]));
  useEffect(() => { load(); if (instance) api.specFor(instance).then((r) => { if (r.specs.length) { setPicked(r.specs[0]); setIp(r.specs[0]); } }).catch(() => {}); }, []);

  const run = async (action: () => Promise<string[]>) => {
    setBusy(true);
    try { setLines(await action()); } catch (e) { setLines([e instanceof Error ? e.message : String(e)]); }
    setBusy(false);
  };
  const exists = specs.includes(ip);
  const taken = specs.find((s) => s.toLowerCase() === ip.toLowerCase());   // one folder on Windows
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
  useEffect(() => {
    setLinked([]);
    if (exists && !ecrs) api.ecrList().then((r) => setLinked(r.ecrs.filter((e) => e.ips.some((x) => x.toLowerCase() === ip.toLowerCase())))).catch(() => {});
  }, [ip, exists, ecrs]);
  const cloneSpec = () => run(async () => { await api.specCopyIn(`${folder}/${ip}`, cloneName); await load(); const name = cloneName; setCloneName(""); openSpec(name); return [`Cloned to spec/${name}`]; });
  const deleteSpec = () => {
    if (!window.confirm(`Delete the folder spec/${ip}/ with its text and pictures? This cannot be undone.`)) return;
    run(async () => { const r = await api.specDelete(ip); close(); setSections([]); setIp(""); await load(); return [`Deleted ${r.deleted}`]; });
  };
  const cancel = () => { if (discard()) close(); };
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (browsing) return; if (e.key === "Escape") { e.stopPropagation(); if (discard()) onClose(); } };
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  });
  // links stay inside the preview
  const fetchPreview = async () => setPreview((await api.specPreview(ip)).html.replace("<head>", '<head><base href="about:srcdoc">'));
  const show = () => run(async () => { await fetchPreview(); return []; });
  useEffect(() => { setPreview(""); setTables(false); }, [ip]);
  const area = useRef<HTMLTextAreaElement>(null);
  const tablesAt = useRef<HTMLDivElement>(null);
  useEffect(() => { if (tables) tablesAt.current?.scrollIntoView({ block: "start" }); }, [tables]);
  const [figure, setFigure] = useState<FigureAt | null>(null);
  const [picture, setPicture] = useState<DrawingAt | null>(null);
  const [mapping, setMapping] = useState(false);
  useEffect(() => setMapping(false), [ip, open?.id]);
  useEffect(() => setPicture(null), [ip, open?.id]);
  useEffect(() => setFigure(null), [ip, open?.id]);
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
  const suggestRegisters = () => run(async () => {
    const { registers } = await api.specRegisters(ip);
    const have = new Set(draft.split("\n").filter((l) => l.startsWith("|")).map((l) => l.split("|")[2]?.trim()));
    const add = registers.map((r) => ({ ...r, name: r.block ? `${r.block}.${r.name}` : r.name })).filter((r) => !have.has(r.name));
    if (!registers.length) return ["No address decode found in the RTL."];
    const cell = (v: string) => v.replace(/\|/g, "\\|");
    const rows = add.map((r) => `| ${[r.offset, r.name, r.bits, r.access, r.reset, ""].map(cell).join(" | ")} |`).join("\n");
    if (rows) setDraft((d) => (/^\|.*Offset.*\|/m.test(d) ? `${d.replace(/\n*$/, "")}\n${rows}\n`
      : `${d.replace(/\n*$/, "")}\n\n| Offset | Name | Bits | Access | Reset | Description |\n|---|---|---|---|---|---|\n${rows}\n`));
    return [`Added ${add.length} of ${registers.length} register(s) found. Check them, then Save.`];
  });
  const regFile = useRef<HTMLInputElement>(null);
  const importRegisters = (file: File) => run(async () => {
    const r = await api.specImportRegisters(file.name, await file.text());
    insert(r.table);
    return [`Added ${r.count} row(s) from ${file.name}. Check them, then Save.`];
  });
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
  const written = (text: string) => text.replace(/<!--[\s\S]*?-->/g, "").replace(/^\|.*\r?\n\|[-:| \t]*\|[ \t]*$/gm, "").split("\n")
    .some((l) => l.trim() && !l.trim().startsWith("#") && l.trim() !== "TODO");
  const valid = /^[A-Za-z0-9_-]+$/.test(ip);

  return (
    <div role="dialog" aria-label="Specification" data-testid="spec-panel"
         style={{ position: "fixed", top: "2vh", left: "1vw", width: "98vw", height: "96vh", boxSizing: "border-box", overflow: "auto",
                  zIndex: 1000, background: "#fff", color: "#0b1324", border: "1px solid #cbd5e1", borderRadius: 10,
                  boxShadow: "0 12px 40px rgba(0,0,0,.35)", padding: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <b>Specification</b><button onClick={onHelp} data-testid="spec-help" style={{ marginLeft: "auto", marginRight: 8 }} title="How to use Spec Studio">? Help</button><button title="Close Spec Studio" onClick={() => { if (discard()) onClose(); }}>Close</button>
      </div>
      <p style={{ fontSize: 12, color: "#475569", margin: "6px 0" }}>Write the specification of a block: open one below, or type a new name and choose how to start it.</p>
      <button title="Engineering change records (spec/ecr/): rationale, impact list, review page" aria-pressed={ecrs} data-testid="spec-ecr-button"
              onClick={() => { if (!ecrs || !ecrDirty || window.confirm("Discard the unsaved changes of this ECR?")) { setEcrStart(""); setEcrs(!ecrs); } }}>{ecrs ? "Close ECRs" : "ECRs"}</button>
      {ecrs && <EcrPanel onDirty={setEcrDirty} onMessage={setLines} specs={specs} start={ecrStart}
        onOpenSpec={(name) => { if (!ecrDirty || window.confirm("Discard the unsaved changes of this ECR?")) { setEcrs(false); setEcrDirty(false); openSpec(name); } }} />}
      <b style={{ fontSize: 13, display: "block", marginTop: 8 }}>Open an existing spec</b>
      <div style={{ fontSize: 11, color: "#64748b", wordBreak: "break-all" }}>Saved in {folder}</div>
      {!specs.length && <p style={{ fontSize: 12 }}>No spec in this project yet.</p>}
      {specs.length > 0 && (
        <div data-testid="spec-list" style={{ margin: "4px 0 10px" }}>
          <input title="Filter the list by spec name or by the block described" aria-label="Find a spec" placeholder="Find by name or block..." value={find} onChange={(e) => setFind(e.target.value)} style={{ width: 320, fontSize: 12 }} />
          <div style={{ maxHeight: 150, overflow: "auto", border: "1px solid #cbd5e1", marginTop: 4 }}>
            <table style={{ width: "100%", fontSize: 12, borderCollapse: "collapse", textAlign: "left" }}>
              <thead><tr><th>Name (click to open)</th><th>Describes</th><th>Type</th><th>Last changed</th></tr></thead>
              <tbody>
                {details.filter((d) => `${d.name} ${d.about}`.toLowerCase().includes(find.toLowerCase())).map((d) => (
                  <tr key={d.name} style={{ background: d.name === ip ? "#dbe8ff" : "transparent" }}>
                    <td><button aria-pressed={d.name === ip} title={`Open the spec ${d.name}`} onClick={() => openSpec(d.name)}>{d.name}</button></td>
                    <td>{d.about}</td><td>{d.kind}</td><td>{new Date(d.modified * 1000).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8, fontSize: 12 }}>
        <button title="Open a spec kept in another folder, read-only" onClick={() => setBrowsing(true)} data-testid="spec-browse">Browse...</button>
        <span>Look at a spec kept somewhere else (another project, or an IP): choose its <code>spec.yaml</code>. It opens read-only.</span>
      </div>
      {browsing && <PathBrowser mode="file" exts={[".yaml"]} title="Choose a spec.yaml" confirmLabel="Open read-only" onClose={() => setBrowsing(false)}
        onPick={(path) => { setBrowsing(false); run(async () => { const r = await api.specExternal(path); setOther(r); setCopyName(r.folder.split("/").pop() ?? ""); return []; }); }} />}
      {other && (
        <div data-testid="spec-other" style={{ border: "1px solid #cbd5e1", padding: 8, marginBottom: 10, fontSize: 12 }}>
          <b>Read-only:</b> <span style={{ wordBreak: "break-all" }}>{other.folder}</span>
          <div style={{ display: "flex", gap: 6, alignItems: "center", margin: "4px 0", flexWrap: "wrap" }}>
            <span>To edit it, copy it into this project as</span>
            <input title="Folder name for the copy in this project" aria-label="Name of the copy" value={copyName} onChange={(e) => setCopyName(e.target.value)} />
            <button title="Copy the whole spec into this project so it can be edited" disabled={busy || !/^[A-Za-z0-9_-]+$/.test(copyName) || specs.some((s) => s.toLowerCase() === copyName.toLowerCase())}
              onClick={() => run(async () => { const r = await api.specCopyIn(other.folder, copyName); await load(); setOther(null); openSpec(copyName); return [`Copied to ${r.folder}`]; })}>Copy into this project</button>
            <button aria-pressed={direct} title="Change the section texts of the original files" onClick={() => setDirect(!direct)}>Edit the original</button>
            <button title="Close the read-only view" onClick={() => setOther(null)}>Close view</button>
            {specs.some((s) => s.toLowerCase() === copyName.toLowerCase()) && <span style={{ color: "#b45309" }}>That name is already used.</span>}
          </div>
          {direct && <SpecOriginal folder={other.folder} onSaved={() => api.specExternal(other.folder).then(setOther).catch((e) => setLines([String(e)]))} />}
          <iframe title="Spec from another folder" data-testid="spec-other-page" sandbox="allow-scripts" srcDoc={other.html} style={{ width: "100%", height: "50vh", border: "1px solid #cbd5e1" }} />
        </div>
      )}
      <b style={{ fontSize: 13 }}>Start a new spec</b>
      <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
        <input title="Name of the new spec (letters, digits, _ and -)" list="spec-names" placeholder="Spec name, e.g. dma" value={ip} onChange={(e) => { if (discard()) setIp(e.target.value); }} style={{ width: 320 }} />
        <datalist id="spec-names">{specs.map((s) => <option key={s} value={s} />)}</datalist>
        <span style={{ fontSize: 12, color: "#64748b" }}>Block to describe: <code>{instance ?? "the top module"}</code> (click another in the hierarchy first to change it)</span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 10px", fontSize: 12, marginTop: 6, alignItems: "center" }}>
        <button title="Document an existing block: ports and sub-blocks stay tied to the RTL" disabled={busy || !valid || !!taken}
                onClick={() => run(async () => { const r = await api.specNew(ip, instance); await load(); return [`Created ${r.folder}`]; })}>New from RTL</button>
        <span>Document an existing block. Ports and sub-blocks stay tied to the RTL; you write the text.</span>
        <button title="Editable copy of the block's ports, sub-blocks and wiring; the RTL is not changed" disabled={busy || !valid || !!taken} data-testid="spec-import"
                onClick={() => run(async () => { const r = await api.specImport(ip, instance); await load(); return [`Created a draft in ${r.folder}`, ...r.notes]; })}>New editable copy of design</button>
        <span>Plan changes to an existing block. Ports, blocks and wiring are copied and you can edit them; the RTL is not changed.</span>
        <button title="Empty spec for a block that does not exist yet" disabled={busy || !valid || !!taken}
                onClick={() => run(async () => { const r = await api.specNew(ip, null, true); await load(); return [`Created a draft in ${r.folder}. Use "Edit ports, blocks, wiring" to fill it in.`]; })}>New blank (no RTL)</button>
        <span>Design a block that does not exist yet.</span>
      </div>
      {taken && !exists && <div style={{ fontSize: 12, color: "#b45309" }}>A spec named <code>{taken}</code> exists (case does not count): open it from the list.</div>}
      {!ip && <div style={{ fontSize: 12, color: "#b45309" }}>Type a name to enable these buttons.</div>}
      {exists && (
        <div style={{ marginTop: 10, borderTop: "1px solid #cbd5e1", paddingTop: 6, fontSize: 12 }}>
          <b style={{ fontSize: 13 }}>Open: {ip}</b>
          {linked.length > 0 && <span style={{ marginLeft: 10 }}>Linked ECRs: {linked.map((e) => <button key={e.id} title="Open this ECR" style={{ marginRight: 4 }}
            onClick={() => { setEcrStart(e.id); setEcrs(true); }}>{e.id}{e.title ? `: ${e.title.slice(0, 30)}` : ""}</button>)}</span>}
          <span style={{ float: "right", display: "inline-flex", gap: 6 }}>
            <input title="Name of the new copy" aria-label="Name of the clone" placeholder="New spec name" value={cloneName} onChange={(e) => setCloneName(e.target.value)} />
            <button title="New spec with these files (saved text)" disabled={busy || !/^[A-Za-z0-9_-]+$/.test(cloneName) || specs.some((s) => s.toLowerCase() === cloneName.toLowerCase())} onClick={cloneSpec}>Clone spec</button>
            <button title="Delete this spec folder" disabled={busy} onClick={deleteSpec}>Delete spec</button>
          </span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
            {drafts.includes(ip) && (
              <button title="Edit the lists the block diagram is drawn from" disabled={busy} aria-pressed={tables} data-testid="spec-tables-button"
                      onClick={() => { if (!tables) setTables(true); else if (!tablesDirty || window.confirm("Discard the unsaved tables?")) setTables(false); }}>{tables ? "Close ports, blocks, wiring" : "Edit ports, blocks, wiring"}</button>
            )}
            <button title="Show the document without writing a file" disabled={busy} onClick={show} data-testid="spec-preview-button">Preview</button>
            <button title="List what is missing or inconsistent" disabled={busy} onClick={() => run(async () => { const r = await api.specCheck(ip, strict); return r.problems.length ? r.problems : ["No problems."]; })}>Check for problems</button>
            <label title="Also register collisions, dead references, missing pictures and ports with no description"><input type="checkbox" checked={strict} onChange={(e) => setStrict(e.target.checked)} /> Strict</label>
            {!drafts.includes(ip) && <button title="Refresh ports and sub-blocks from the design; your text is kept" disabled={busy} onClick={() => run(async () => { const r = await api.specRefresh(ip); await loadSections(); return r.changes.length ? r.changes : ["Already up to date."]; })}>Update from RTL</button>}
            <button title="Write the HTML document into a new folder under out/" disabled={busy} onClick={() => run(async () => { const r = await api.specExport(ip, schematic); return [`Wrote ${r.written}`]; })}>Export HTML</button>
            {drafts.includes(ip) && ["SystemVerilog", "VHDL"].map((lang) => (
              <button key={lang} disabled={busy} title={`Write empty ${lang} modules with ports and wiring into a new folder under out/. Save the tables first`}
                onClick={() => run(async () => { const r = await api.specShells(ip, lang === "VHDL"); return [`Wrote ${r.written}: review, then add the files to your project`]; })}>Generate {lang} shells</button>
            ))}
          </div>
          <div style={{ color: "#64748b" }}>
            {drafts.includes(ip) ? "Edit: the lists the diagram is drawn from. " : "Update from RTL: refresh ports and sub-blocks, keeping your text. "}
            Preview: see the document without writing it. Check: list missing or inconsistent items. Export: write the HTML file under out/. Save your text first.
          </div>
        </div>
      )}
      {lines.length > 0 && (
        <div role="status" data-testid="spec-messages" style={{ position: "sticky", top: -18, zIndex: 5, display: "flex", gap: 8, background: "#fef9c3", border: "2px solid #ca8a04", borderRadius: 6, padding: 8, margin: "8px 0" }}>
          <pre style={{ flex: 1, margin: 0, whiteSpace: "pre-wrap", fontSize: 12, maxHeight: 160, overflow: "auto" }}>{lines.join("\n")}</pre>
          <button onClick={() => setLines([])} title="Hide this message">{"\u00d7"}</button>
        </div>
      )}
      <div style={{ display: "flex", gap: 12 }}>
      {exists && (
        <nav data-testid="spec-sections" aria-label="Sections" style={{ width: 230, flexShrink: 0, maxHeight: "80vh", overflow: "auto", marginTop: 8 }}>
          {sections.map((x, i) => (
            <button title="Open this section" key={x.id} data-testid={`spec-sec-${x.id}`} aria-current={open?.id === x.id} onClick={() => {
              if (open?.id === x.id) { if (tables && (!tablesDirty || window.confirm("Discard the unsaved tables?"))) setTables(false); return; }
              if (!discard()) return;
              setTables(false); setOpen(x); setDraft(x.text);
            }}
                    style={{ display: "flex", gap: 6, width: "100%", textAlign: "left", border: 0, borderRadius: 4, padding: "5px 6px",
                             cursor: "pointer", color: "#0b1324", background: open?.id === x.id ? "#dbe8ff" : "transparent" }}>
              <span style={{ width: 18, color: "#64748b" }}>{i + 1}</span>
              <span style={{ flex: 1 }}>{x.title}</span>
              <span title={x.type === "generated" ? "from the design" : written(x.text) ? "written" : "not written"}
                    style={{ color: x.type === "generated" || written(x.text) ? "#15803d" : "#cbd5e1" }}>{x.type === "generated" ? "\u2699" : "\u25cf"}</span>
            </button>
          ))}
          <button title="Add a section of your own to this spec" onClick={add} disabled={busy} style={{ width: "100%", marginTop: 6 }}>+ Add section</button>
        </nav>
      )}
      <div style={{ flex: 1, minWidth: 0 }}>
      <div ref={tablesAt} />
      {tables && drafts.includes(ip) && <SpecTables key={ip} ip={ip} onDirty={setTablesDirty} onMessage={setLines}
        onSaved={() => { if (!dirty) { close(); loadSections(); } else loadSections(); if (preview) fetchPreview().catch((e) => setLines([String(e)])); }} />}
      {exists && !tables && (
        <div style={{ marginTop: 8 }}>
          {open && (
            <>
              <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                <button onClick={() => setSub({ title: "", after: -1 })} title="Choose a title and where it goes">+ Add subsection</button>
                <button onClick={() => setFigure(figureAt(draft, area.current?.selectionStart ?? draft.length, "fsm"))} title="State machine editor: the figure at the cursor, else a new one">State machine diagram</button>
                <button onClick={() => setFigure(figureAt(draft, area.current?.selectionStart ?? draft.length, "timing"))} title="Waveform editor: the figure at the cursor, else a new one">Timing waveform</button>
                <button title="Build a drawing from a table of shapes and a table of connections" onClick={() => setPicture(drawingAt(draft, area.current?.selectionStart ?? draft.length))}>Diagram from tables (shapes, gates)</button>
                {open.id === "registers" && <button disabled={busy} data-testid="spec-suggest-registers" onClick={suggestRegisters}
                  title="Add the registers found in the address decode of the RTL; check them, then Save">Find registers in RTL</button>}
                {open.id === "registers" && <><button disabled={busy} title="Add the registers of a CSV, IP-XACT (.xml) or SystemRDL (.rdl) file" onClick={() => regFile.current?.click()}>Import registers</button>
                  <input ref={regFile} type="file" accept=".csv,.xml,.rdl" aria-label="Register file" style={{ display: "none" }} onChange={(e) => { const f = e.target.files?.[0]; if (f) importRegisters(f); e.target.value = ""; }} /></>}
                {open.id === "registers" && <button data-testid="spec-map-button" title="Every register of every block, with your base addresses" onClick={() => setMapping(true)}>Full address map</button>}
                {open.id === "registers" && <button title="Add a filled-in register table that shows how to write one" onClick={() => insert("| Offset | Name | Bits | Access | Reset | Description |\n|---|---|---|---|---|---|\n| 0x00 | CTRL | 0 | RW | 0 | Example: 1 starts a transfer |\n| 0x00 | CTRL | 3:1 | RW | 0 | Example: burst size |\n| 0x04 | STATUS | 0 | RO | 0 | Example: 1 while busy |\n| 0x08 | IRQ_CLEAR | 0 | W1C | 0 | Example: write 1 to clear the interrupt |")}>Insert example table</button>}
                <button title="Remove this section from the spec; its text file is kept" disabled={busy} onClick={remove}>Remove section</button>
              </div>
              <div style={{ fontSize: 12, color: "#64748b" }}>
                State machine diagram / Timing waveform: fill in a small grid and the drawing is made for you. Diagram from tables: list shapes or logic gates and their connections, the layout is automatic; put the cursor inside a drawing to change it.
                {open.id === "registers" ? " Find registers in RTL: adds rows from the address decode; check them." : ""} Then press Save.
              </div>
              {sub && (
                <div style={{ display: "flex", gap: 6, marginTop: 6, fontSize: 12, alignItems: "center", flexWrap: "wrap" }}>
                  <input title="Heading of the new subsection" aria-label="Subsection title" placeholder="Title" value={sub.title} onChange={(e) => setSub({ ...sub, title: e.target.value })} />
                  <span>place</span>
                  <select title="Where the subsection goes" aria-label="Subsection place" value={sub.after} onChange={(e) => setSub({ ...sub, after: Number(e.target.value) })}>
                    <option value={-1}>at the end</option>
                    {headings().map((h) => <option key={h.line} value={h.line}>{"\u00a0\u00a0".repeat(h.level - 2)}after {h.text}</option>)}
                  </select>
                  <button title="Add the subsection to the text" disabled={!sub.title.trim()} onClick={subsection}>Add</button>
                  <button title="Close without adding" onClick={() => setSub(null)}>Close</button>
                </div>
              )}
              {[...draft.matchAll(/```(drawing|fsm|timing)[ \t]*\n[\s\S]*?```/g)].length > 0 && (
                <div data-testid="spec-figures" style={{ marginTop: 6, fontSize: 12, display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <b>Diagrams in this section:</b>
                  {[...draft.matchAll(/```(drawing|fsm|timing)[ \t]*\n[\s\S]*?```/g)].map((m, n) => (
                    <button key={m.index} style={{ background: "#0f766e", borderColor: "#0f766e", color: "#fff" }} title="Open the table of this diagram"
                      onClick={() => {
                        if (m[1] === "drawing") { setFigure(null); setPicture(drawingAt(draft, m.index!)); }
                        else { setPicture(null); setFigure(figureAt(draft, m.index!, m[1] as "fsm" | "timing")); }
                      }}>Edit {m[1] === "fsm" ? "state machine" : m[1]} {n + 1}</button>
                  ))}
                </div>
              )}
              {mapping && open.id === "registers" && <SpecAddressMap ip={ip} draft={draft} setDraft={setDraft} onMessage={setLines} onClose={() => setMapping(false)} />}
              {picture && <SpecDrawingEditor key={`${ip}/${open.id}/${picture.from}`} ip={ip} section={open.id} figure={picture} draft={draft} setDraft={setDraft} onClose={() => setPicture(null)} />}
              {figure && <SpecFigureEditor key={`${ip}/${open.id}/${figure.kind}/${figure.from}`} ip={ip} figure={figure} draft={draft} setDraft={setDraft} onClose={() => setFigure(null)} />}
              <SpecToolbar key={`${ip}/${open.id}`} ip={ip} section={open.id} draft={draft} setDraft={setDraft} saved={open.text} area={area} onMessage={setLines} />
              <textarea title="Text of this section" ref={area} value={draft} onChange={(e) => setDraft(e.target.value)} rows={24} spellCheck
                        style={{ width: "100%", marginTop: 6, fontFamily: "Consolas, monospace", fontSize: 12 }} />
              {open.type === "generated" && <p style={{ fontSize: 12 }}>Extra notes: the facts of this section come from the RTL.</p>}
              <button ref={saveButton} title="Save the text of this section (Ctrl+S)" disabled={busy || !dirty}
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
      </div>
      {preview && <iframe title="Spec preview" data-testid="spec-preview" sandbox="allow-scripts" srcDoc={preview}
                          style={{ flex: 1, height: "80vh", border: "1px solid #cbd5e1" }} />}
      </div>
    </div>
  );
}