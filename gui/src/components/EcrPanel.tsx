/** ECR screen: the fields and impact list of spec/ecr/<ID>/ecr.yaml, its rationale.md, preview and export. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useEcrSettings } from "./Ecr";
import { PathBrowser } from "./PathBrowser";
import { drawingAt, SpecDrawingEditor, type DrawingAt } from "./SpecDrawingEditor";
import { figureAt, SpecFigureEditor, type FigureAt } from "./SpecFigureEditor";
import { SpecToolbar } from "./SpecToolbar";

type Row = { kind?: string; impacted?: boolean | null; owner?: string; summary?: string; status?: string } & Record<string, unknown>;
type Data = Record<string, unknown> & { collaterals?: Row[] };
type Opened = { id: string; data: Data; rationale: string; version: string };

const STATUS = ["draft", "review", "approved", "implementing", "verified", "closed", "rejected"];
const text = (v: unknown) => (v == null ? "" : String(v));

export function EcrPanel({ onDirty, onMessage, specs, onOpenSpec, start }: {
  onDirty: (dirty: boolean) => void; onMessage: (lines: string[]) => void;
  specs: string[]; onOpenSpec: (name: string) => void; start: string;   // start: the ECR to open first
}) {
  const [find, setFind] = useState("");
  const [hideDone, setHideDone] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const [other, setOther] = useState<{ folder: string; html: string } | null>(null);
  const [copyId, setCopyId] = useState("");
  const [shared, setShared] = useState<Awaited<ReturnType<typeof api.ecrOverlaps>>["overlaps"]>([]);
  const [original, setOriginal] = useState<{ text: string; version: string } | null>(null);
  useEffect(() => setOriginal(null), [other?.folder]);
  const [blocks, setBlocks] = useState<string[] | null>(null);   // design modules, read when the picker is first used
  const [pick, setPick] = useState("");
  const [list, setList] = useState<Awaited<ReturnType<typeof api.ecrList>>["ecrs"]>([]);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [data, setData] = useState<Data>({});
  const [ips, setIps] = useState("");
  const [draft, setDraft] = useState("");
  const [id, setId] = useState("");
  const [title, setTitle] = useState("");
  const [page, setPage] = useState("");
  const [figure, setFigure] = useState<FigureAt | null>(null);
  const [picture, setPicture] = useState<DrawingAt | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const saveButton = useRef<HTMLButtonElement>(null);   // the panel's Ctrl+S clicks the first Save it finds: this one
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && saveButton.current?.closest("[data-testid=ecr-panel]")?.contains(document.activeElement)) { e.preventDefault(); e.stopImmediatePropagation(); saveButton.current.click(); } };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, []);
  const prefixes = Object.keys(useEcrSettings()?.links ?? {});
  const ticket = prefixes.length ? `${prefixes[0]}12345 or http://...` : "http://... (no ticket prefix in project.yaml trace.links)";
  const ipList = () => ips.split(",").map((x) => x.trim()).filter(Boolean);
  const dirty = opened !== null && (draft !== opened.rationale || JSON.stringify(data) !== JSON.stringify(opened.data)
    || ipList().join() !== [opened.data.ips ?? []].flat().join());
  useEffect(() => { setShared([]); if (opened) api.ecrOverlaps(opened.id).then((r) => setShared(r.overlaps)).catch(() => {}); }, [opened?.id, opened?.version]);
  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty]);
  const say = (e: unknown) => onMessage([e instanceof Error ? e.message : String(e)]);
  const load = () => api.ecrList().then((r) => setList(r.ecrs)).catch(say);
  useEffect(() => { load(); if (start) open(start); }, [start]);

  const open = async (name: string) => {
    if (dirty && !window.confirm("Discard the unsaved changes of this ECR?")) return;
    try {
      const r = await api.ecrOpen(name);
      setOpened({ id: name, ...r }); setData(r.data); setDraft(r.rationale); setIps([r.data.ips ?? []].flat().join(", "));
      setPage(""); setFigure(null); setPicture(null);
    } catch (e) { say(e); }
  };
  const create = () => {
    if (dirty && !window.confirm("Discard the unsaved changes of this ECR?")) return;
    setOpened(null);
    api.ecrNew(id.trim(), title.trim()).then(async (r) => { setId(""); setTitle(""); await load(); await open(r.id); }).catch(say);
  };
  const save = async () => {
    if (!opened) return;
    try {
      const next = { ...data, ips: ipList() };
      const { version } = await api.ecrSave(opened.id, next, draft, opened.version);
      setData(next); setOpened({ id: opened.id, data: next, rationale: draft, version });
      onMessage([`Saved ${opened.id}`]); await load();
    } catch (e) { say(e); }
  };
  const clone = (source: string, name: string) => api.ecrClone(source, name).then(async (r) => { setCopyId(""); setOther(null); await load(); await open(r.id); }).catch(say);
  const remove = async () => {
    if (!opened) return;
    try {
      const { applied } = await api.ecrApplied(opened.id);
      const warn = applied ? `\n\n${applied} applied change set(s) carry this number. They stay in changes/, but lose this record.` : "";
      if (!window.confirm(`Delete the folder spec/ecr/${opened.id}/ with its text and pictures? This cannot be undone.${warn}`)) return;
      const r = await api.ecrDelete(opened.id);
      setOpened(null); setPage(""); onMessage([`Deleted ${r.deleted}`]); await load();
    } catch (e) { say(e); }
  };
  const shown = list.filter((e) => `${e.id} ${e.title} ${e.ips.join(" ")} ${e.owner}`.toLowerCase().includes(find.toLowerCase())
    && !(hideDone && (e.status === "closed" || e.status === "rejected")));
  const specOf = (name: string) => specs.find((s) => s.toLowerCase() === name.toLowerCase());
  const figures = [...draft.matchAll(/```(drawing|fsm|timing)[ \t]*\n[\s\S]*?```/g)];
  const field = (key: string, label: string, hint: string, width = 160) => (
    <label title={hint}>{label} <input aria-label={label} value={text(data[key])} onChange={(e) => setData({ ...data, [key]: e.target.value })} style={{ width }} /></label>
  );
  const row = (n: number, change: Partial<Row>) => setData({ ...data, collaterals: (data.collaterals ?? []).map((r, i) => (i === n ? { ...r, ...change } : r)) });

  return (
    <div data-testid="ecr-panel" style={{ fontSize: 12, marginTop: 8 }}>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        <input title="The ECR number used when a change is applied" aria-label="New ECR number" placeholder="ECR0001" value={id} onChange={(e) => setId(e.target.value)} style={{ width: 110 }} />
        <input title="Short title of the change" aria-label="New ECR title" placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} style={{ width: 280 }} />
        <button title="Create spec/ecr/<number>/ with the impact list and an empty rationale" disabled={!id.trim()} onClick={create}>New ECR</button>
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6 }}>
        <input title="Filter by number, title, IP or owner" aria-label="Find an ECR" placeholder="Find ECR..." value={find} onChange={(e) => setFind(e.target.value)} style={{ width: 220 }} />
        <label><input type="checkbox" checked={hideDone} onChange={(e) => setHideDone(e.target.checked)} /> Hide closed and rejected</label>
        <button title="Look at an ECR kept in another project: choose its ecr.yaml" onClick={() => setBrowsing(true)}>Browse...</button>
      </div>
      {browsing && <PathBrowser mode="file" exts={[".yaml"]} title="Choose an ecr.yaml" confirmLabel="Open read-only" onClose={() => setBrowsing(false)}
        onPick={(path) => { setBrowsing(false); api.ecrExternal(path).then(setOther).catch(say); }} />}
      {other && (
        <div style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6 }}>
          <b>Read-only:</b> <span style={{ wordBreak: "break-all" }}>{other.folder}</span>
          <div style={{ display: "flex", gap: 6, margin: "4px 0" }}>
            <input title="Number for the copy in this project" aria-label="Number of the copy" placeholder="ECR0002" value={copyId} onChange={(e) => setCopyId(e.target.value)} />
            <button disabled={!copyId.trim()} onClick={() => clone(`${other.folder}/ecr.yaml`, copyId.trim())}>Copy into this project</button>
            <button title="Change the rationale of the original file" aria-pressed={!!original} onClick={() => { if (original) setOriginal(null); else api.ecrExternalText(other.folder).then(setOriginal).catch(say); }}>Edit the original</button>
            <button onClick={() => setOther(null)}>Close view</button>
          </div>
          {original && (
            <div>
              <textarea aria-label="Original rationale" rows={10} value={original.text} onChange={(e) => setOriginal({ ...original, text: e.target.value })} style={{ width: "100%", fontFamily: "Consolas, monospace" }} />
              <button onClick={() => api.ecrExternalSave(other.folder, original.text, original.version).then(async (r) => { setOriginal({ ...original, version: r.version }); setOther(await api.ecrExternal(other.folder)); onMessage([`Saved ${other.folder}/rationale.md`]); }).catch(say)}>Save original</button>
            </div>
          )}
          <iframe title="ECR from another folder" sandbox="" srcDoc={other.html} style={{ width: "100%", height: "40vh", border: "1px solid #cbd5e1" }} />
        </div>
      )}
      {!list.length && <p>No ECR in this project yet.</p>}
      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", margin: "6px 0" }}>
        {shown.map((e) => <button key={e.id} title={`${e.title} (${e.status})`} aria-pressed={opened?.id === e.id} onClick={() => open(e.id)}>{e.id}{e.title ? `: ${e.title.slice(0, 30)}` : ""}</button>)}
      </div>
      {opened && (
        <>
          <b>{opened.id}</b>
          {shared.length > 0 && <div data-testid="ecr-overlaps" style={{ color: "#b45309", margin: "4px 0" }}>Also changing {[...new Set(shared.flatMap((o) => o.ips))].join(", ")}:{" "}
            {shared.map((o) => <button key={o.id} title={`${o.title} (${o.status}, ${o.owner})`} onClick={() => open(o.id)} style={{ marginRight: 4 }}>{o.id}</button>)}</div>}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", margin: "6px 0", alignItems: "center" }}>
            {field("title", "Title", "Short title of the change", 300)}
            <label title="Where the change stands">Status <select aria-label="Status" value={text(data.status)} onChange={(e) => setData({ ...data, status: e.target.value })}>
              {[...new Set([text(data.status), ...STATUS])].map((s) => <option key={s}>{s}</option>)}</select></label>
            {field("owner", "Owner", "Who drives this change")}
            {field("redmine", "Redmine", `Ticket: ${ticket}`, 220)}
            <label title="Spec names this change touches, comma separated: the ECR then shows in those specs">IPs <input aria-label="IPs" value={ips} onChange={(e) => setIps(e.target.value)} style={{ width: 220 }} /></label>
            <input list="ecr-ip-choices" title="Type to search specs and design blocks, then pick one to add it" aria-label="Add a spec or block to IPs" placeholder="Add spec or block..." value={pick}
              onFocus={() => { if (blocks === null) { setBlocks([]); api.ecrBlocks().then((r) => setBlocks(r.blocks)).catch(() => {}); } }}
              onChange={(e) => { const v = e.target.value; if ([...specs, ...(blocks ?? [])].includes(v)) { if (!ipList().some((x) => x.toLowerCase() === v.toLowerCase())) setIps([...ipList(), v].join(", ")); setPick(""); } else setPick(v); }} />
            <datalist id="ecr-ip-choices">
              {specs.map((s) => <option key={`s-${s}`} value={s}>spec</option>)}
              {(blocks ?? []).filter((b) => !specOf(b)).map((b) => <option key={`b-${b}`} value={b}>design block</option>)}
            </datalist>
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
            {ipList().map((x) => specOf(x)
              ? <button key={x} title="Open this spec" onClick={() => onOpenSpec(specOf(x)!)}>Open spec: {specOf(x)}</button>
              : <span key={x} style={{ color: "#b45309" }}>{x}: no spec yet</span>)}
          </div>
          <table data-testid="ecr-impact" style={{ width: "100%", borderCollapse: "collapse", textAlign: "left" }}>
            <thead><tr><th>Collateral</th><th>Impacted</th><th>Owner</th><th>Summary</th><th>Status</th></tr></thead>
            <tbody>
              {(data.collaterals ?? []).map((r, n) => (
                <tr key={n}>
                  <td>{text(r.kind)}</td>
                  <td><select title="Does the change touch this?" aria-label={`${text(r.kind)} impacted`} value={r.impacted === true ? "yes" : r.impacted === false ? "no" : ""}
                    onChange={(e) => row(n, { impacted: e.target.value === "" ? null : e.target.value === "yes",
                      status: e.target.value === "no" ? "n/a" : r.status === "n/a" ? "open" : r.status })}>
                    <option value="">not decided</option><option value="yes">yes</option><option value="no">no</option></select></td>
                  {(["owner", "summary"] as const).map((k) => <td key={k} style={{ width: k === "summary" ? "50%" : undefined }}>
                    <input title={`${k} of ${text(r.kind)}`} aria-label={`${text(r.kind)} ${k}`} value={text(r[k])} onChange={(e) => row(n, { [k]: e.target.value })} style={{ width: "100%" }} /></td>)}
                  <td><select title={`status of ${text(r.kind)}`} aria-label={`${text(r.kind)} status`} value={text(r.status)} onChange={(e) => row(n, { status: e.target.value })}>
                    {[...new Set([text(r.status), "open", "in_review", "done", "n/a"])].map((s) => <option key={s}>{s}</option>)}</select></td>
                </tr>
              ))}
            </tbody>
          </table>
          <b style={{ display: "block", marginTop: 10 }}>Rationale</b>
          <div style={{ display: "flex", gap: 6, marginTop: 4 }}>
            <button title="State machine editor: the figure at the cursor, else a new one" onClick={() => setFigure(figureAt(draft, area.current?.selectionStart ?? draft.length, "fsm"))}>State machine diagram</button>
            <button title="Waveform editor: the figure at the cursor, else a new one" onClick={() => setFigure(figureAt(draft, area.current?.selectionStart ?? draft.length, "timing"))}>Timing waveform</button>
            <button title="Drawing from a table of shapes and connections" onClick={() => setPicture(drawingAt(draft, area.current?.selectionStart ?? draft.length))}>Diagram from tables</button>
          </div>
          {picture && <SpecDrawingEditor key={`${opened.id}/${picture.from}`} ip={`ecr/${opened.id}`} section="rationale" figure={picture} draft={draft} setDraft={setDraft} onClose={() => setPicture(null)} />}
          {figure && <SpecFigureEditor key={`${opened.id}/${figure.kind}/${figure.from}`} ip={`ecr/${opened.id}`} figure={figure} draft={draft} setDraft={setDraft} onClose={() => setFigure(null)} />}
          {figures.length > 0 && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6, alignItems: "center" }}>
              <b>Diagrams in this text:</b>
              {figures.map((m, n) => <button key={m.index} title="Open the table of this diagram" onClick={() => {
                if (m[1] === "drawing") { setFigure(null); setPicture(drawingAt(draft, m.index!)); }
                else { setPicture(null); setFigure(figureAt(draft, m.index!, m[1] as "fsm" | "timing")); }
              }}>Edit {m[1] === "fsm" ? "state machine" : m[1]} {n + 1}</button>)}
            </div>
          )}
          <SpecToolbar key={opened.id} ip={`ecr/${opened.id}`} section="rationale" draft={draft} setDraft={setDraft} saved={opened.rationale} area={area} onMessage={onMessage} />
          <textarea title="Why the change is needed and how it is done" aria-label="Rationale text" ref={area} value={draft} onChange={(e) => setDraft(e.target.value)} rows={16} spellCheck
                    style={{ width: "100%", marginTop: 6, fontFamily: "Consolas, monospace", fontSize: 12 }} />
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button ref={saveButton} title="Write ecr.yaml and rationale.md (Ctrl+S)" disabled={!dirty} onClick={save}>Save</button>
            <button title="Show the review page of the saved files" disabled={dirty} onClick={() => api.ecrPreview(opened.id).then((r) => setPage(r.html)).catch(say)}>Preview</button>
            <button title="Write the review page into a new folder under out/" disabled={dirty} onClick={() => api.ecrExport(opened.id).then((r) => onMessage([`Wrote ${r.written}`])).catch(say)}>Export HTML</button>
            {dirty && <span>not saved (save before preview or export)</span>}
            <span style={{ marginLeft: "auto" }} />
            <input title="Number of the new copy" aria-label="Number of the clone" placeholder="New number" value={copyId} onChange={(e) => setCopyId(e.target.value)} style={{ width: 110 }} />
            <button title="New ECR with this text, impact list and pictures (saved files)" disabled={dirty || !copyId.trim()} onClick={() => clone(opened.id, copyId.trim())}>Clone ECR</button>
            <button title="Delete this ECR folder" onClick={remove}>Delete ECR</button>
          </div>
          {page && <iframe title="ECR preview" data-testid="ecr-preview" sandbox="" srcDoc={page} style={{ width: "100%", height: "70vh", marginTop: 6, border: "1px solid #cbd5e1" }} />}
        </>
      )}
    </div>
  );
}