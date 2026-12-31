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

interface Shape { id: string; kind: string; colour: string; label: string }
interface Wire { a: string; b: string; style: string; pin: string; label: string }

const GROUPS: { title: string; help: string; kinds: [string, string][] }[] = [
  { title: "Shapes", help: "for block and flow diagrams", kinds: [["box", "Box"], ["rounded", "Rounded box"], ["terminator", "Start / End"], ["ellipse", "Ellipse"], ["diamond", "Diamond"], ["triangle", "Triangle"], ["parallelogram", "Parallelogram"], ["hexagon", "Hexagon"], ["cylinder", "Cylinder (memory)"], ["arrow", "Block arrow"], ["text", "Text only"]] },
  { title: "Logic", help: "gates and storage", kinds: [["and", "AND"], ["nand", "NAND"], ["or", "OR"], ["nor", "NOR"], ["xor", "XOR"], ["xnor", "XNOR"], ["not", "NOT"], ["buffer", "Buffer"], ["mux", "Multiplexer"], ["demux", "Demultiplexer"], ["dff", "Flip-flop"], ["latch", "Latch"]] },
];
const COLOURS = ["white", "blue", "green", "orange", "purple", "red", "yellow", "gray"];
const clean = (s: string) => s.replace(/["\n]/g, "");

function read(body: string): { shapes: Shape[]; wires: Wire[] } {
  const shapes: Shape[] = [], wires: Wire[] = [];
  for (const line of body.split("\n").map((l) => l.trim())) {
    const s = /^shape\s+(\w+)\s+([a-z0-9]+)\s+(\w+)\s+"(.*)"$/.exec(line);
    if (s) shapes.push({ id: s[1], kind: s[2], colour: s[3], label: s[4] });
    const w = /^wire\s+(\w+)\s+(\w+)(?:\s+(arrow|line|bus))?(?:\s+pin\s+(\d+))?(?:\s+"(.*)")?$/.exec(line);
    if (w) wires.push({ a: w[1], b: w[2], style: w[3] ?? "arrow", pin: w[4] ?? "", label: w[5] ?? "" });
  }
  return { shapes, wires };
}

const write = (shapes: Shape[], wires: Wire[]) => [
  ...shapes.map((s) => `shape ${s.id} ${s.kind} ${s.colour} "${clean(s.label)}"`),
  ...wires.filter((w) => w.a && w.b).map((w) => `wire ${w.a} ${w.b} ${w.style}${w.pin ? ` pin ${w.pin}` : ""}${w.label ? ` "${clean(w.label)}"` : ""}`),
].join("\n");

export function SpecDrawingEditor({ ip, section, figure, draft, setDraft, onClose }: {
  ip: string; section: string; figure: DrawingAt; draft: string; setDraft: (text: string) => void; onClose: () => void;
}) {
  const [start] = useState(() => read(figure.body));
  const [shapes, setShapes] = useState<Shape[]>(start.shapes);
  const [wires, setWires] = useState<Wire[]>(start.wires);
  const [down, setDown] = useState(/^direction down$/m.test(figure.body));
  const [page, setPage] = useState("");
  const source = () => (down ? "direction down\n" : "") + write(shapes, wires);
  const workflow = () => {
    if (shapes.length && !window.confirm("Replace the current shapes with the workflow example?")) return;
    setDown(true);
    setShapes([["s1", "terminator", "green", "Start"], ["s2", "box", "blue", "Load descriptor"], ["s3", "diamond", "yellow", "Valid?"], ["s4", "box", "blue", "Transfer data"], ["s5", "terminator", "red", "Stop"]].map(([id, kind, colour, label]) => ({ id, kind, colour, label })));
    setWires([["s1", "s2", ""], ["s2", "s3", ""], ["s3", "s4", "yes"], ["s3", "s5", "no"], ["s4", "s2", "next"]].map(([a, b, label]) => ({ a, b, style: "arrow", pin: "", label })));
  };
  useEffect(() => {
    if (!shapes.length) { setPage(""); return; }
    let current = true;
    const timer = window.setTimeout(() => {
      api.specPreviewSection(ip, section, "```drawing\n" + source() + "\n```\n").then((r) => { if (current) setPage(r.html); }).catch(() => {});
    }, 250);
    return () => { current = false; window.clearTimeout(timer); };
  }, [ip, section, shapes, wires, down]);
  const add = () => {
    let n = shapes.length + 1;
    while (shapes.some((s) => s.id === `s${n}`)) n++;
    setShapes([...shapes, { id: `s${n}`, kind: "box", colour: "blue", label: "" }]);
  };
  const shape = (i: number, next: Partial<Shape>) => setShapes(shapes.map((s, j) => (j === i ? { ...s, ...next } : s)));
  const wire = (i: number, next: Partial<Wire>) => setWires(wires.map((w, j) => (j === i ? { ...w, ...next } : w)));
  const remove = (i: number) => { const id = shapes[i].id; setShapes(shapes.filter((_s, j) => j !== i)); setWires(wires.filter((w) => w.a !== id && w.b !== id)); };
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
        <thead><tr><th>Name</th><th>Shape</th><th>Text</th><th>Colour</th></tr></thead>
        <tbody>{shapes.map((s, i) => (
          <tr key={s.id}>
            <td><code>{s.id}</code></td>
            <td><select title="Kind of shape or logic gate" aria-label={`Shape ${i + 1} type`} value={s.kind} onChange={(e) => shape(i, { kind: e.target.value })}>
              {GROUPS.map((g) => <optgroup key={g.title} label={`${g.title} (${g.help})`}>{g.kinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</optgroup>)}
            </select></td>
            <td><input title="Text written in or under the shape" aria-label={`Shape ${i + 1} text`} value={s.label} onChange={(e) => shape(i, { label: e.target.value })} /></td>
            <td><select title="Fill colour of the shape" aria-label={`Shape ${i + 1} colour`} value={s.colour} onChange={(e) => shape(i, { colour: e.target.value })}>{COLOURS.map((c) => <option key={c}>{c}</option>)}</select></td>
            <td><button title="Delete this shape and its connections" onClick={() => remove(i)}>{"\u00d7"}</button></td>
          </tr>
        ))}</tbody>
      </table>
      <button title="Add a shape" onClick={add}>+ Shape</button>
      <div style={{ marginTop: 8 }}><b>Connections</b> <span style={{ color: "#64748b" }}>(Input number: which input of the target, 1 = top; empty = next free one)</span></div>
      <table data-testid="spec-wires">
        <thead><tr><th>From</th><th>To</th><th>Input number</th><th>Line</th><th>Label</th></tr></thead>
        <tbody>{wires.map((w, i) => (
          <tr key={i}>
            {(["a", "b"] as const).map((end) => (
              <td key={end}><select title="Shape at this end of the connection" aria-label={`Connection ${i + 1} ${end === "a" ? "from" : "to"}`} value={w[end]} onChange={(e) => wire(i, { [end]: e.target.value })}>
                <option value="">choose...</option>{shapes.map((s) => <option key={s.id} value={s.id}>{name(s)}</option>)}
              </select></td>
            ))}
            <td><input title="Which input of the target the wire enters, 1 = top; empty = next free" aria-label={`Connection ${i + 1} input`} value={w.pin} onChange={(e) => wire(i, { pin: e.target.value.replace(/\D/g, "").replace(/^0+/, "").slice(0, 2) })} style={{ width: 50 }} /></td>
            <td><select title="Arrow, plain line, or thick line for a bus" aria-label={`Connection ${i + 1} line`} value={w.style} onChange={(e) => wire(i, { style: e.target.value })}>
              <option value="arrow">arrow</option><option value="line">plain line</option><option value="bus">bus (thick)</option>
            </select></td>
            <td><input title="Text written on the wire" aria-label={`Connection ${i + 1} label`} value={w.label} onChange={(e) => wire(i, { label: e.target.value })} /></td>
            <td><button title="Delete this connection" onClick={() => setWires(wires.filter((_x, j) => j !== i))}>{"\u00d7"}</button></td>
          </tr>
        ))}</tbody>
      </table>
      <button title="Connect two shapes" disabled={shapes.length < 2} onClick={() => setWires([...wires, { a: "", b: "", style: "arrow", pin: "", label: "" }])}>+ Connection</button>
      <div style={{ marginTop: 6 }}><b>How it will look</b></div>
      {page ? <iframe title="Drawing preview" data-testid="spec-drawing-preview" sandbox="" srcDoc={page} style={{ width: "100%", height: 260, border: "1px solid #cbd5e1" }} />
        : <div style={{ color: "#64748b" }}>Add a shape to see it.</div>}
      <button title="Write the drawing into the section text; press Save afterwards" disabled={!shapes.length} onClick={put}>Put into text</button>
      <button title="Close without changing the text" onClick={onClose}>Close</button>
    </div>
  );
}
