/** Edit the section texts of a spec kept outside this project, in place. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { SpecSymbols } from "./SpecSymbols";

type Section = { id: string; text: string; version: string };

export function SpecOriginal({ folder, onSaved }: { folder: string; onSaved: () => void }) {
  const [sections, setSections] = useState<Section[]>([]);
  const [id, setId] = useState("");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const area = useRef<HTMLTextAreaElement>(null);
  const open = sections.find((s) => s.id === id);
  const say = (e: unknown) => setNote(e instanceof Error ? e.message : String(e));
  useEffect(() => { api.specExternalSections(folder).then((r) => { setSections(r.sections); setId(r.sections[0]?.id ?? ""); setText(r.sections[0]?.text ?? ""); }).catch(say); }, [folder]);
  const choose = (next: string) => {
    if (open && text !== open.text && !window.confirm("Discard the unsaved changes?")) return;
    setId(next); setText(sections.find((s) => s.id === next)?.text ?? ""); setNote("");
  };
  const save = async () => {
    if (!open) return;
    try {
      const r = await api.specExternalSave(folder, id, text, open.version);
      setSections(sections.map((s) => (s.id === id ? { id, text, version: r.version } : s)));
      setNote("Saved in the original folder.");
      onSaved();
    } catch (e) { say(e); }
  };
  return (
    <div data-testid="spec-original">
      <div style={{ color: "#b45309" }}>You are changing the original files in {folder}. Others who use this spec will see the change.</div>
      <label>Section <select title="Section file of the original spec to edit" aria-label="Section of the original" value={id} onChange={(e) => choose(e.target.value)}>{sections.map((s) => <option key={s.id}>{s.id}</option>)}</select></label>{" "}
      <SpecSymbols text={text} setText={setText} area={area} />
      <textarea title="Text of this section in the original folder" ref={area} aria-label="Original text" value={text} onChange={(e) => setText(e.target.value)} rows={14} style={{ width: "100%", fontFamily: "Consolas, monospace", fontSize: 12 }} />
      <button title="Write this text into the original spec's folder" disabled={!open || text === open.text} onClick={save}>Save to the original</button>
      <span role="status" style={{ marginLeft: 8 }}>{note}</span>
    </div>
  );
}
