/** ECR screen: the fields and impact list of spec/ecr/<ID>/ecr.yaml, its rationale.md, preview and export. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useEcrSettings } from "./Ecr";
import { drawingAt, SpecDrawingEditor, type DrawingAt } from "./SpecDrawingEditor";
import { figureAt, SpecFigureEditor, type FigureAt } from "./SpecFigureEditor";
import { SpecToolbar } from "./SpecToolbar";

type Row = { kind?: string; impacted?: boolean | null; owner?: string; summary?: string; status?: string } & Record<string, unknown>;
type Data = Record<string, unknown> & { collaterals?: Row[] };
type Opened = { id: string; data: Data; rationale: string; version: string };

const STATUS = ["draft", "review", "approved", "implementing", "verified", "closed", "rejected"];
const text = (v: unknown) => (v == null ? "" : String(v));

export function EcrPanel({ onDirty, onMessage }: { onDirty: (dirty: boolean) => void; onMessage: (lines: string[]) => void }) {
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
  const prefixes = Object.keys(useEcrSettings()?.links ?? {});
  const ticket = prefixes.length ? `${prefixes[0]}12345 or http://...` : "http://... (no ticket prefix in project.yaml trace.links)";
  const ipList = () => ips.split(",").map((x) => x.trim()).filter(Boolean);
  const dirty = opened !== null && (draft !== opened.rationale || JSON.stringify(data) !== JSON.stringify(opened.data)
    || ipList().join() !== [opened.data.ips ?? []].flat().join());
  useEffect(() => { onDirty(dirty); return () => onDirty(false); }, [dirty]);
  const say = (e: unknown) => onMessage([e instanceof Error ? e.message : String(e)]);
  const load = () => api.ecrList().then((r) => setList(r.ecrs)).catch(say);
  useEffect(() => { load(); }, []);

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
      {!list.length && <p>No ECR in this project yet.</p>}
      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", margin: "6px 0" }}>
        {list.map((e) => <button key={e.id} title={`${e.title} (${e.status})`} aria-pressed={opened?.id === e.id} onClick={() => open(e.id)}>{e.id}{e.title ? `: ${e.title.slice(0, 30)}` : ""}</button>)}
      </div>
      {opened && (
        <>
          <b>{opened.id}</b>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", margin: "6px 0", alignItems: "center" }}>
            {field("title", "Title", "Short title of the change", 300)}
            <label title="Where the change stands">Status <select aria-label="Status" value={text(data.status)} onChange={(e) => setData({ ...data, status: e.target.value })}>
              {[...new Set([text(data.status), ...STATUS])].map((s) => <option key={s}>{s}</option>)}</select></label>
            {field("owner", "Owner", "Who drives this change")}
            {field("redmine", "Redmine", `Ticket: ${ticket}`, 220)}
            <label title="Spec names this change touches, comma separated: the ECR then shows in those specs">IPs <input aria-label="IPs" value={ips} onChange={(e) => setIps(e.target.value)} style={{ width: 220 }} /></label>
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
          <SpecToolbar key={opened.id} ip={`ecr/${opened.id}`} section="rationale" draft={draft} setDraft={setDraft} area={area} onMessage={onMessage} />
          <textarea title="Why the change is needed and how it is done" aria-label="Rationale text" ref={area} value={draft} onChange={(e) => setDraft(e.target.value)} rows={16} spellCheck
                    style={{ width: "100%", marginTop: 6, fontFamily: "Consolas, monospace", fontSize: 12 }} />
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button title="Write ecr.yaml and rationale.md" disabled={!dirty} onClick={save}>Save</button>
            <button title="Show the review page of the saved files" disabled={dirty} onClick={() => api.ecrPreview(opened.id).then((r) => setPage(r.html)).catch(say)}>Preview</button>
            <button title="Write the review page into a new folder under out/" disabled={dirty} onClick={() => api.ecrExport(opened.id).then((r) => onMessage([`Wrote ${r.written}`])).catch(say)}>Export HTML</button>
            {dirty && <span>not saved (save before preview or export)</span>}
          </div>
          {page && <iframe title="ECR preview" data-testid="ecr-preview" sandbox="" srcDoc={page} style={{ width: "100%", height: "70vh", marginTop: 6, border: "1px solid #cbd5e1" }} />}
        </>
      )}
    </div>
  );
}