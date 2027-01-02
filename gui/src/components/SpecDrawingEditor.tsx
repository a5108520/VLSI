/** Diagram from two tables (shapes, connections). The tool places and sizes everything; the server draws the SVG. */
import { useEffect, useState } from "react";
import { api } from "../api";
export interface DrawingAt { from: number; to: number; body: string }

export function drawingAt(text: string, cursor: number): DrawingAt {
  const block = /```drawing[ \t]*\n([\s\S]*?)```/g;
  for (let m = block.exec(text); m; m = block.exec(text)) {
    if (cursor >= m.index && cursor <= m.index + m[0].length) return { from: m.index, to: m.index + m[0].length, body: m[1] };
  }
  return { from: text.length, to: text.length, body: "" };
}

interface Shape { id: string; kind: string; colour: string; label: string; border: string; parent: string }
interface Wire { a: string; b: string; style: string; pin: string; label: string; bus: boolean; dash: string; colour: string; side: string; note: string }

const GROUPS: { title: string; help: string; kinds: [string, string][] }[] = [
  { title: "Shapes", help: "for block and flow diagrams", kinds: [["box", "Box"], ["rounded", "Rounded box"], ["terminator", "Start / End"], ["ellipse", "Ellipse"], ["diamond", "Diamond"], ["triangle", "Triangle"], ["parallelogram", "Parallelogram"], ["hexagon", "Hexagon"], ["cylinder", "Cylinder (memory)"], ["arrow", "Block arrow"], ["text", "Text only"]] },
  { title: "Logic", help: "gates and storage", kinds: [["and", "AND"], ["nand", "NAND"], ["or", "OR"], ["nor", "NOR"], ["xor", "XOR"], ["xnor", "XNOR"], ["not", "NOT"], ["buffer", "Buffer"], ["mux", "Multiplexer"], ["demux", "Demultiplexer"], ["dff", "Flip-flop"], ["latch", "Latch"]] },
];
const COLOURS = ["white", "blue", "green", "orange", "purple", "red", "yellow", "gray"];
const clean = (s: string) => s.replace(/["\n]/g, "");

/** Shapes and wires of the figure; every line the tables have no field for is kept as typed (``other``). */
function read(body: string): { shapes: Shape[]; wires: Wire[]; other: string[] } {
  const shapes: Shape[] = [], wires: Wire[] = [], other: string[] = [];
  for (const line of body.split("\n").map((l) => l.trim())) {
    if (!line || line === "direction down") continue;
    const s = /^shape\s+(\w+)\s+([a-z0-9]+)\s+(\w+)(?:\s+(dashed|dotted|solid))?\s+"([^"]*)"(?:\s+in\s+(\w+))?$/.exec(line);
    if (s) { shapes.push({ id: s[1], kind: s[2], colour: s[3], border: s[4] ?? "solid", label: s[5], parent: s[6] ?? "" }); continue; }
    const head = /^wire\s+(\w+)\s+(\w+)\b(.*)$/.exec(line);
    if (head) {
      let rest = head[3];
      const note = /\bnote\s+"([^"]*)"/.exec(rest);
      if (note) rest = rest.replace(note[0], "");
      const label = /"([^"]*)"/.exec(rest);
      if (label) rest = rest.replace(label[0], "");
      const w: Wire = { a: head[1], b: head[2], style: "arrow", pin: "", label: label?.[1] ?? "", bus: false, dash: "solid", colour: "", side: "", note: note?.[1] ?? "" };
      const words = rest.split(/\s+/).filter(Boolean);
      let known = true;
      for (let i = 0; i < words.length; i++) {
        const x = words[i];
        if (x === "arrow" || x === "line" || x === "both") w.style = x;
        else if (x === "bus") w.bus = true;
        else if (x === "dashed" || x === "dotted" || x === "solid") w.dash = x;
        else if (x === "top" || x === "bottom") w.side = x;
        else if (COLOURS.includes(x)) w.colour = x;
        else if (x === "pin" && /^\d+$/.test(words[i + 1] ?? "")) w.pin = words[++i];
        else known = false;
      }
      if (known) { wires.push(w); continue; }
    }
    other.push(line);
  }
  return { shapes, wires, other };
}

const write = (shapes: Shape[], wires: Wire[], other: string[]) => [
  ...shapes.map((s) => `shape ${s.id} ${s.kind} ${s.colour}${s.border !== "solid" ? ` ${s.border}` : ""} "${clean(s.label)}"${s.parent ? ` in ${s.parent}` : ""}`),
  ...wires.filter((w) => w.a && w.b).map((w) => ["wire", w.a, w.b, w.style, w.bus ? "bus" : "", w.dash !== "solid" ? w.dash : "", w.colour, w.pin ? `pin ${w.pin}` : "", w.side,
    w.label ? `"${clean(w.label)}"` : "", w.note ? `note "${clean(w.note)}"` : ""].filter(Boolean).join(" ")),
  ...other.map((l) => l.trim()).filter(Boolean),
].join("\n");

export function SpecDrawingEditor({ ip, section, figure, draft, setDraft, onClose }: {
  ip: string; section: string; figure: DrawingAt; draft: string; setDraft: (text: string) => void; onClose: () => void;
}) {
  const [start] = useState(() => read(figure.body));
  const [shapes, setShapes] = useState<Shape[]>(start.shapes);
  const [wires, setWires] = useState<Wire[]>(start.wires);
  const [other, setOther] = useState(start.other.join("\n"));
  const [down, setDown] = useState(/^direction down$/m.test(figure.body));
  const [page, setPage] = useState("");
  const source = () => (down ? "direction down\n" : "") + write(shapes, wires, other.split("\n"));
  const workflow = () => {
    if (shapes.length && !window.confirm("Replace the current shapes with the workflow example?")) return;
    setDown(true);
    setShapes([["s1", "terminator", "green", "Start"], ["s2", "box", "blue", "Load descriptor"], ["s3", "diamond", "yellow", "Valid?"], ["s4", "box", "blue", "Transfer data"], ["s5", "terminator", "red", "Stop"]].map(([id, kind, colour, label]) => ({ id, kind, colour, label, border: "solid", parent: "" })));
    setOther("");
    setWires([["s1", "s2", ""], ["s2", "s3", ""], ["s3", "s4", "yes"], ["s3", "s5", "no"], ["s4", "s2", "next"]].map(([a, b, label]) => ({ a, b, style: "arrow", pin: "", label, bus: false, dash: "solid", colour: "", side: "", note: "" })));
  };
  useEffect(() => {
    if (!shapes.length) { setPage(""); return; }
    let current = true;
    const timer = window.setTimeout(() => {
      api.specPreviewSection(ip, section, "```drawing\n" + source() + "\n```\n").then((r) => { if (current) setPage(r.html); }).catch(() => {});
    }, 250);
    return () => { current = false; window.clearTimeout(timer); };
  }, [ip, section, shapes, wires, down, other]);
  const add = () => {
    let n = shapes.length + 1;
    while (shapes.some((s) => s.id === `s${n}`)) n++;
    setShapes([...shapes, { id: `s${n}`, kind: "box", colour: "blue", label: "", border: "solid", parent: "" }]);
  };
  const shape = (i: number, next: Partial<Shape>) => setShapes(shapes.map((s, j) => (j === i ? { ...s, ...next } : s)));
  const wire = (i: number, next: Partial<Wire>) => setWires(wires.map((w, j) => (j === i ? { ...w, ...next } : w)));
  const remove = (i: number) => { const id = shapes[i].id; setShapes(shapes.filter((_s, j) => j !== i).map((s) => (s.parent === id ? { ...s, parent: "" } : s))); setWires(wires.filter((w) => w.a !== id && w.b !== id)); };
  const name = (s: Shape) => `${s.id}: ${s.label || s.kind}`;
  const put = () => {
    const text = "```drawing\n" + source() + "\n```";
    const before = draft.slice(0, figure.from), after = draft.slice(figure.to);
    setDraft(figure.from === figure.to ? `${before.replace(/\n*$/, "")}\n\n${text}\n` : `${before}${text}${after}`);
    onClose();
  };

  return (
    <div data-testid="spec-drawing-editor" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6, fontSize: 12 }}>
      <div>List the shapes, then say which connects to which. The diagram is arranged for you.</div>
      <div style={{ margin: "4px 0" }}>
        <label>Layout <select title="Left to right for blocks and logic; top to bottom for a workflow" aria-label="Layout" value={down ? "down" : "right"} onChange={(e) => setDown(e.target.value === "down")}><option value="right">left to right (blocks, logic)</option><option value="down">top to bottom (workflow)</option></select></label>{" "}
        <button title="Fill the tables with a small example workflow that you can change" onClick={workflow}>Start from a workflow example</button>
      </div>
      <b>Shapes</b>
      <table data-testid="spec-shapes">
        <thead><tr><th>Name</th><th>Shape</th><th>Text</th><th>Colour</th><th>Border</th><th>Inside</th></tr></thead>
        <tbody>{shapes.map((s, i) => (
          <tr key={s.id}>
            <td><code>{s.id}</code></td>
            <td><select title="Kind of shape or logic gate" aria-label={`Shape ${i + 1} type`} value={s.kind} onChange={(e) => shape(i, { kind: e.target.value })}>
              {GROUPS.map((g) => <optgroup key={g.title} label={`${g.title} (${g.help})`}>{g.kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</optgroup>)}
            </select></td>
            <td><input title="Text written in or under the shape" aria-label={`Shape ${i + 1} text`} value={s.label} onChange={(e) => shape(i, { label: e.target.value })} /></td>
            <td><select title="Fill colour of the shape" aria-label={`Shape ${i + 1} colour`} value={s.colour} onChange={(e) => shape(i, { colour: e.target.value })}>{COLOURS.map((c) => <option key={c}>{c}</option>)}</select></td>
            <td><select title="Dashed for planned or optional blocks" aria-label={`Shape ${i + 1} border`} value={s.border} onChange={(e) => shape(i, { border: e.target.value })}><option>solid</option><option>dashed</option><option>dotted</option></select></td>
            <td><select title="Parent block that contains this one" aria-label={`Shape ${i + 1} parent`} value={s.parent} onChange={(e) => shape(i, { parent: e.target.value })}>
              <option value="">-</option>{shapes.filter((x) => x.id !== s.id).map((x) => <option key={x.id} value={x.id}>{name(x)}</option>)}</select></td>
            <td><button title="Delete this shape and its connections" onClick={() => remove(i)}>{"\u00d7"}</button></td>
          </tr>
        ))}</tbody>
      </table>
      <button title="Add a shape" onClick={add}>+ Shape</button>
      <div style={{ marginTop: 8 }}><b>Connections</b> <span style={{ color: "#64748b" }}>(Input number: which input of the target, 1 = top; empty = next free one)</span></div>
      <table data-testid="spec-wires">
        <thead><tr><th>From</th><th>To</th><th>Input number</th><th>Line</th><th>Bus</th><th>Dash</th><th>Colour</th><th>Enters</th><th>Label</th><th>Note</th></tr></thead>
        <tbody>{wires.map((w, i) => (
          <tr key={i}>
            {(["a", "b"] as const).map((end) => (
              <td key={end}><select title="Shape at this end of the connection" aria-label={`Connection ${i + 1} ${end === "a" ? "from" : "to"}`} value={w[end]} onChange={(e) => wire(i, { [end]: e.target.value })}>
                <option value="">choose...</option>{shapes.map((s) => <option key={s.id} value={s.id}>{name(s)}</option>)}
              </select></td>
            ))}
            <td><input title="Which input of the target the wire enters, 1 = top; empty = next free" aria-label={`Connection ${i + 1} input`} value={w.pin} onChange={(e) => wire(i, { pin: e.target.value.replace(/\D/g, "").replace(/^0+/, "").slice(0, 2) })} style={{ width: 50 }} /></td>
            <td><select title="Arrow, plain line, or thick line for a bus" aria-label={`Connection ${i + 1} line`} value={w.style} onChange={(e) => wire(i, { style: e.target.value })}>
              <option value="arrow">arrow</option><option value="both">both ways</option><option value="line">plain line</option>
            </select></td>
            <td><input type="checkbox" title="Thick line for a bus" aria-label={`Connection ${i + 1} bus`} checked={w.bus} onChange={(e) => wire(i, { bus: e.target.checked })} /></td>
            <td><select title="Line style" aria-label={`Connection ${i + 1} dash`} value={w.dash} onChange={(e) => wire(i, { dash: e.target.value })}><option>solid</option><option>dashed</option><option>dotted</option></select></td>
            <td><select title="Line colour" aria-label={`Connection ${i + 1} colour`} value={w.colour} onChange={(e) => wire(i, { colour: e.target.value })}><option value="">black</option>{COLOURS.filter((c) => c !== "white").map((c) => <option key={c}>{c}</option>)}</select></td>
            <td><select title="Enter the target from the top or bottom (clock, reset, power)" aria-label={`Connection ${i + 1} side`} value={w.side} onChange={(e) => wire(i, { side: e.target.value })}><option value="">left</option><option>top</option><option>bottom</option></select></td>
            <td><input title="Text written on the wire" aria-label={`Connection ${i + 1} label`} value={w.label} onChange={(e) => wire(i, { label: e.target.value })} /></td>
            <td><input title="Numbered on the wire, listed under the drawing" aria-label={`Connection ${i + 1} note`} value={w.note} onChange={(e) => wire(i, { note: e.target.value })} /></td>
            <td><button title="Delete this connection" onClick={() => setWires(wires.filter((_x, j) => j !== i))}>{"\u00d7"}</button></td>
          </tr>
        ))}</tbody>
      </table>
      <button title="Connect two shapes" disabled={shapes.length < 2} onClick={() => setWires([...wires, { a: "", b: "", style: "arrow", pin: "", label: "", bus: false, dash: "solid", colour: "", side: "", note: "" }])}>+ Connection</button>
      <div style={{ marginTop: 6 }}>More lines: <code>group g1 blue dashed "PD_GPU" : s1 s2</code>, <code>note s1 "text"</code>, <code>legend "dashed = planned"</code>, <code>same s1 s2</code></div>
      <textarea aria-label="More drawing lines" rows={3} value={other} onChange={(e) => setOther(e.target.value)} style={{ width: "100%", fontFamily: "Consolas, monospace" }} />
      <div style={{ marginTop: 6 }}><b>How it will look</b></div>
      {page ? <iframe title="Drawing preview" data-testid="spec-drawing-preview" sandbox="" srcDoc={page} style={{ width: "100%", height: 260, border: "1px solid #cbd5e1" }} />
        : <div style={{ color: "#64748b" }}>Add a shape to see it.</div>}
      <button title="Write the drawing into the section text; press Save afterwards" disabled={!shapes.length} onClick={put}>Put into text</button>
      <button title="Close without changing the text" onClick={onClose}>Close</button>
    </div>
  );
}
