/** Grid editors for the ```fsm and ```timing figures of a section. They rewrite the same short text. */
import { useEffect, useState } from "react";
import { api } from "../api";

export type FigureKind = "fsm" | "timing";
export interface FigureAt { kind: FigureKind; from: number; to: number; body: string }

/** The figure of this kind around the cursor, else an empty one at the end of the text. */
export function figureAt(text: string, cursor: number, kind: FigureKind): FigureAt {
  const block = new RegExp("```" + kind + "[ \\t]*\\n([\\s\\S]*?)```", "g");
  for (let m = block.exec(text); m; m = block.exec(text)) {
    if (cursor >= m.index && cursor <= m.index + m[0].length) return { kind, from: m.index, to: m.index + m[0].length, body: m[1] };
  }
  return { kind, from: text.length, to: text.length, body: "" };
}

interface Move { from: string; to: string; when: string }
interface Wave { name: string; inverted?: boolean; clock: boolean; cycles: string[]; freq: string; colour: string; marks: string[] }
const COLOURS = ["red", "green", "blue", "orange", "purple", "yellow", "gray"];

const lines = (body: string) => body.split("\n").map((l) => l.trim()).filter(Boolean);

export function SpecFigureEditor({ ip, figure, draft, setDraft, onClose }: {
  ip: string; figure: FigureAt; draft: string; setDraft: (text: string) => void; onClose: () => void;
}) {
  const fsm = figure.kind === "fsm";
  const comments = lines(figure.body).filter((l) => l.startsWith("#"));
  const all = lines(figure.body).filter((l) => !l.startsWith("#"));
  const isExtra = (l: string) => (fsm ? /^state\s/.test(l) : /^(arrow|gap|span|mark|note)\s+(?!(\[\w+\])?\s*:)/.test(l));
  const rows = all.filter((l) => !isExtra(l));
  const [extra, setExtra] = useState(all.filter(isExtra).join("\n"));   // lines the grid has no field for
  const [moves, setMoves] = useState<Move[]>(() => {
    const found = rows.map((l) => /^(\w+)\s*->\s*(\w+)\s*(?::\s*(.*))?$/.exec(l)).filter(Boolean)
      .map((m) => ({ from: m![1], to: m![2], when: m![3] ?? "" }));
    return found.length ? found : [{ from: "IDLE", to: "RUN", when: "start" }];
  });
  const [waves, setWaves] = useState<Wave[]>(() => {
    const found = rows.filter((l) => l.includes(":")).map((l) => {
      const cut = l.indexOf(":");
      const head = /^(.*?)\s*(?:\[(\w+)\])?$/.exec(l.slice(0, cut).trim())!;
      const rest = l.slice(cut + 1).trim();
      const clock = /^clock(_inv)?\s+(\d+)\s*(.*)$/.exec(rest);
      const marked = clock ? [...clock[3].matchAll(/(\d+)@(\w+)/g)] : [];
      const pairs = clock ? Array.from({ length: Number(clock[2]) }, (_x, i) => `@${marked.find((m) => Number(m[1]) === i)?.[2] ?? ""}`) : rest.split(/\s+/);
      return { name: head[1], colour: head[2] ?? "", clock: !!clock, inverted: !!clock?.[1], freq: clock ? clock[3].replace(/\s*\d+@\w+/g, "").trim() : "",
               cycles: pairs.map((w: string) => w.split("@")[0]), marks: pairs.map((w: string) => w.split("@")[1] ?? "") };
    });
    return found.length ? found : [{ name: "clk", clock: true, cycles: Array(6).fill(""), freq: "100 MHz", colour: "", marks: [] }];
  });
  const [signals, setSignals] = useState<{ name: string; label: string }[]>([]);
  useEffect(() => { if (!fsm) api.specSignals(ip).then((r) => setSignals(r.signals)).catch(() => setSignals([])); }, [ip, fsm]);
  const length = Math.max(1, ...waves.map((w) => w.cycles.length));
  const states = [...new Set(moves.flatMap((m) => [m.from, m.to]).filter(Boolean))];
  const badName = fsm && moves.some((m) => !/^\w+$/.test(m.from) || !/^\w+$/.test(m.to));
  const bad = fsm ? (badName ? "A state name has letters, digits and _ only." : "")
    : waves.some((w) => !w.name.trim()) ? "Every row needs a signal name." : "";
  const put = () => {
    const body = fsm ? moves.map((m) => `${m.from} -> ${m.to}${m.when.trim() ? ` : ${m.when.trim()}` : ""}`)
      : waves.map((w) => {
        const mark = (i: number) => (w.marks[i] ? `@${w.marks[i]}` : "");
        const marked = w.marks.some(Boolean);
        const kind = w.inverted ? "clock_inv" : "clock";
        const values = w.clock && !marked ? `${kind} ${length}${w.freq.trim() ? ` ${w.freq.trim()}` : ""}`
          : w.clock ? `${kind} ${length}${w.freq.trim() ? ` ${w.freq.trim()}` : ""} ${Array.from({ length }, (_x, i) => (w.marks[i] ? `${i}@${w.marks[i]}` : "")).filter(Boolean).join(" ")}`
          : Array.from({ length }, (_x, i) => `${w.cycles[i]?.trim() || "."}${mark(i)}`).join(" ");
        return `${w.name.trim()}${w.colour ? ` [${w.colour}]` : ""} : ${values}`;
      });
    const text = "```" + figure.kind + "\n" + [...comments, ...body, ...lines(extra)].join("\n") + "\n```";
    const before = draft.slice(0, figure.from), after = draft.slice(figure.to);
    setDraft(figure.from === figure.to ? `${before.replace(/\n*$/, "")}\n\n${text}\n` : `${before}${text}${after}`);
    onClose();
  };
  const move = (i: number, key: keyof Move, value: string) => setMoves(moves.map((m, j) => (j === i ? { ...m, [key]: value } : m)));
  const wave = (i: number, next: Partial<Wave>) => setWaves(waves.map((w, j) => (j === i ? { ...w, ...next } : w)));

  return (
    <div data-testid={`spec-${figure.kind}-editor`} style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6, overflow: "auto", fontSize: 12 }}>
      {fsm ? (
        <>
          <div>One row per transition. The From state of the first row is the reset state.</div>
          <datalist id="fsm-states">{states.map((s) => <option key={s} value={s} />)}</datalist>
          {moves.map((m, i) => (
            <div key={i} style={{ display: "flex", gap: 4, marginTop: 4 }}>
              <input aria-label={`From ${i + 1}`} list="fsm-states" value={m.from} onChange={(e) => move(i, "from", e.target.value)} title="State the transition leaves" />
              <span>{"\u2192"}</span>
              <input aria-label={`To ${i + 1}`} list="fsm-states" value={m.to} onChange={(e) => move(i, "to", e.target.value)} title="State it goes to" />
              <input aria-label={`Condition ${i + 1}`} value={m.when} placeholder="condition" onChange={(e) => move(i, "when", e.target.value)} style={{ flex: 1 }} title="When it is taken" />
              <button title="Delete this transition" disabled={moves.length < 2} onClick={() => setMoves(moves.filter((_x, j) => j !== i))}>{"\u00d7"}</button>
            </div>
          ))}
          <button title="Add a transition" onClick={() => setMoves([...moves, { from: moves[moves.length - 1].to, to: "", when: "" }])}>+ Transition</button>
        </>
      ) : (
        <>
          <div>One row per signal, one box per cycle: 0, 1, x, a bus value, or empty = as before. A clock can show its frequency. Colour sets the whole signal; the small list under a box shades that one cycle.</div>
          <datalist id="timing-signals">{signals.map((s) => <option key={s.name} value={s.name} label={s.label} />)}</datalist>
          <table>
            <tbody>
              {waves.map((w, i) => (
                <tr key={i}>
                  <td><input aria-label={`Signal ${i + 1}`} list="timing-signals" value={w.name} onChange={(e) => wave(i, { name: e.target.value })} title="A port of the block, a sub-block pin (block.pin), or any name" /></td>
                  <td><label title="Draw as a clock"><input title="Draw this signal as a clock" type="checkbox" checked={w.clock} onChange={(e) => wave(i, { clock: e.target.checked })} />clock</label></td>
                  <td>{w.clock && <input aria-label={`Signal ${i + 1} frequency`} placeholder="e.g. 100 MHz" value={w.freq} onChange={(e) => wave(i, { freq: e.target.value.replace(/[:\[\]@]/g, "") })} style={{ width: 90 }} title="Shown next to the clock name" />}</td>
                  <td><select aria-label={`Signal ${i + 1} colour`} value={w.colour} onChange={(e) => wave(i, { colour: e.target.value })} title="Colour of this signal"><option value="">black</option>{COLOURS.map((c) => <option key={c}>{c}</option>)}</select></td>
                  {Array.from({ length }, (_x, c) => (
                    <td key={c}><input aria-label={`Signal ${i + 1} cycle ${c + 1}`} disabled={w.clock} value={w.clock ? "" : w.cycles[c] === "." ? "" : w.cycles[c] ?? ""}
                                       onChange={(e) => wave(i, { cycles: Array.from({ length }, (_y, k) => (k === c ? e.target.value.replace(/\s/g, "") : w.cycles[k] ?? "")) })}
                                       style={{ width: 38, display: "block" }} title={`Value in cycle ${c + 1}`} />
                      <select aria-label={`Signal ${i + 1} cycle ${c + 1} colour`} value={w.marks[c] ?? ""} title={`Shade cycle ${c + 1} of this signal`} style={{ width: 44, fontSize: 10 }}
                              onChange={(e) => wave(i, { marks: Array.from({ length }, (_y, k) => (k === c ? e.target.value : w.marks[k] ?? "")) })}>
                        <option value="">-</option>{COLOURS.map((x) => <option key={x}>{x}</option>)}
                      </select></td>
                  ))}
                  <td><button title="Delete this signal" disabled={waves.length < 2} onClick={() => setWaves(waves.filter((_x, j) => j !== i))}>{"\u00d7"}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <button title="Add a signal" onClick={() => setWaves([...waves, { name: "", clock: false, cycles: Array(length).fill(""), freq: "", colour: "", marks: [] }])}>+ Signal</button>
          <button title="Add a cycle" onClick={() => setWaves(waves.map((w) => ({ ...w, cycles: [...Array.from({ length }, (_x, i) => w.cycles[i] ?? ""), ""] })))}>+ Cycle</button>
          <button title="Remove the last cycle" disabled={length < 2} onClick={() => setWaves(waves.map((w) => ({ ...w, cycles: w.cycles.slice(0, length - 1) })))}>- Cycle</button>
        </>
      )}
      <div style={{ marginTop: 6 }}>More lines: {fsm ? <code>state ERR red dashed "irq=1"</code> : <code>arrow req@2 -&gt; ack@4 "2 cycles", span 1..3 "burst", mark 2 "T0", note 2 "text", gap 4</code>}
        {fsm ? <span> ; end a condition with <code>[red dashed]</code></span> : <span> ; a value <code>z</code> is not driven, <code>clock 8 /2</code> is divided</span>}</div>
      <textarea aria-label="More figure lines" rows={3} value={extra} onChange={(e) => setExtra(e.target.value)} style={{ width: "100%", fontFamily: "Consolas, monospace" }} />
      <div style={{ marginTop: 6 }}>
        <button onClick={put} disabled={!!bad} title="Write the figure into the section text">Put into text</button>
        <button onClick={onClose} title="Close without changing the text">Close</button>
        <span role="alert" style={{ color: "#b45309", marginLeft: 8 }}>{bad}</span>
      </div>
    </div>
  );
}