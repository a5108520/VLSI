import { SpecSymbols } from "./SpecSymbols";
/** Formatting buttons, a table grid and a live preview for one section of a spec. The file stays plain Markdown. */
import { useEffect, useRef, useState, type RefObject } from "react";
import { api } from "../api";

type Grid = { from: number; to: number; title: string; anchor: string; cells: string[][] };

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const cellsOf = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** The table around the cursor (with its "Table:" line), or an empty one at the cursor. */
function tableAt(text: string, at: number): Grid {
  const lines = text.split("\n");
  let line = text.slice(0, at).split("\n").length - 1;
  if (/^Table:/.test(lines[line] ?? "")) line += 1;
  const isRow = (n: number) => (lines[n] ?? "").trim().startsWith("|");
  if (!isRow(line)) return { from: at, to: at, title: "", anchor: "", cells: [["", ""], ["", ""]] };
  let first = line, last = line;
  while (isRow(first - 1)) first -= 1;
  while (isRow(last + 1)) last += 1;
  const caption = /^Table:\s*(.*?)\s*(?:\{#([\w-]+)\})?$/.exec(lines[first - 1] ?? "");
  const start = caption ? first - 1 : first;
  const offset = (n: number) => lines.slice(0, n).reduce((sum, l) => sum + l.length + 1, 0);
  const cells = lines.slice(first, last + 1).map(cellsOf).filter((r) => !r.every((c) => /^:?-+:?$/.test(c)));
  return { from: offset(start), to: Math.min(offset(last + 1) - 1, text.length), title: caption?.[1] ?? "", anchor: caption?.[2] ?? "", cells };
}

export function SpecToolbar({ ip, section, draft, setDraft, area, onMessage }: {
  ip: string; section: string; draft: string; setDraft: (text: string) => void;
  area: RefObject<HTMLTextAreaElement | null>; onMessage: (lines: string[]) => void;
}) {
  const [grid, setGrid] = useState<Grid | null>(null);
  const [live, setLive] = useState(true);
  const [page, setPage] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const say = (e: unknown) => onMessage([e instanceof Error ? e.message : String(e)]);

  useEffect(() => {
    if (!live) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api.specPreviewSection(ip, section, draft).then((r) => { if (current) setPage(r.html.replace("<head>", '<head><base href="about:srcdoc">')); }).catch(say);
    }, 500);
    return () => { current = false; window.clearTimeout(timer); };
  }, [ip, section, draft, live]);

  const range = (): [number, number] => [area.current?.selectionStart ?? draft.length, area.current?.selectionEnd ?? draft.length];
  const wrap = (before: string, after: string, sample: string) => {
    const [a, b] = range();
    setDraft(draft.slice(0, a) + before + (draft.slice(a, b) || sample) + after + draft.slice(b));
  };
  const block = (text: string, from: number, to: number) => {
    const before = draft.slice(0, from).replace(/\n*$/, ""), after = draft.slice(to).replace(/^\n*/, "");
    setDraft(`${before}${before ? "\n\n" : ""}${text}\n${after ? `\n${after}` : ""}`);
  };
  const bullets = () => {
    const [a, b] = range();
    const start = draft.lastIndexOf("\n", a - 1) + 1;
    setDraft(draft.slice(0, start) + draft.slice(start, b).split("\n").map((l) => (l.startsWith("- ") ? l : `- ${l}`)).join("\n") + draft.slice(b));
  };
  const link = () => {
    const url = window.prompt("Link address (https://...)", "https://");
    if (url && url !== "https://") wrap("[", `](${url.trim().replace(/\)/g, "%29").replace(/\s/g, "%20")})`, "link text");
  };
  const reference = () => {
    const found = [...draft.matchAll(/\{#([\w-]+)\}/g)].map((m) => m[1]);
    const id = window.prompt(`Refer to which label?${found.length ? ` In this section: ${found.join(", ")}` : " Add a table, figure or subsection label first."}`, found[0] ?? "");
    if (id) wrap(`[@${id.trim()}]`, "", "");
  };
  const picture = (chosen: File | undefined) => {
    if (!chosen) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const dot = chosen.name.lastIndexOf(".");
        const name = `${slug(chosen.name.slice(0, dot)) || "figure"}${chosen.name.slice(dot).toLowerCase()}`;
        const r = await api.specImage(ip, name, String(reader.result).split(",")[1] ?? "");
        const title = window.prompt("Figure caption", name.slice(0, name.lastIndexOf("."))) || "Figure";
        const [a] = range();
        block(`![${title.replace(/[[\]]/g, "")}](${r.path}){#fig-${slug(title) || "figure"}}`, a, a);
      } catch (e) { say(e); }
    };
    reader.readAsDataURL(chosen);
  };

  const setCell = (r: number, c: number, value: string) => grid && setGrid({ ...grid, cells: grid.cells.map((row, i) => (i === r ? row.map((x, j) => (j === c ? value : x)) : row)) });
  const apply = () => {
    if (!grid) return;
    const row = (cells: string[]) => `| ${cells.map((c) => c.replace(/\|/g, "/").replace(/\n/g, " ")).join(" | ")} |`;
    const [head, ...rest] = grid.cells;
    const anchor = grid.anchor || (grid.title ? `tbl-${slug(grid.title)}` : "");
    const caption = grid.title ? `Table: ${grid.title}${anchor ? ` {#${anchor}}` : ""}\n` : "";
    block(caption + [row(head), `|${head.map(() => "---").join("|")}|`, ...rest.map(row)].join("\n"), grid.from, grid.to);
    setGrid(null);
  };
  const columns = grid?.cells[0]?.length ?? 0;

  return (
    <div data-testid="spec-toolbar" style={{ fontSize: 12, marginTop: 6 }}>
      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
        <button onClick={() => wrap("**", "**", "bold")} title="Bold"><b>B</b></button>
        <button onClick={() => wrap("*", "*", "italic")} title="Italic"><i>I</i></button>
        <button onClick={() => wrap("==", "==", "important")} title="Highlight">Highlight</button>
        <select title="Colour the selected text" aria-label="Text colour" value="" onChange={(e) => { if (e.target.value) wrap(`{${e.target.value}:`, "}", "text"); }}>
          <option value="">Colour...</option>
          {["red", "green", "blue", "orange", "purple", "gray"].map((c) => <option key={c}>{c}</option>)}
        </select>
        <button onClick={bullets} title="Bulleted list">List</button>
        <SpecSymbols text={draft} setText={setDraft} area={area} />
        <button onClick={() => setGrid(tableAt(draft, range()[0]))} title="New table, or edit the table at the cursor">Table</button>
        <button onClick={() => file.current?.click()} title="Insert a picture file">Figure</button>
        <input ref={file} type="file" accept=".png,.jpg,.jpeg,.gif,.svg" style={{ display: "none" }} aria-label="Figure file"
               onChange={(e) => { picture(e.target.files?.[0]); e.target.value = ""; }} />
        <button onClick={link} title="Link to a web page">Link</button>
        <button onClick={reference} title="Refer to a table, figure or subsection; its number follows by itself">Reference</button>
        <label style={{ marginLeft: "auto" }}><input title="Show the finished section while you type" type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Live preview</label>
      </div>
      <div style={{ color: "#64748b" }}>Select text, then click a button. Tables and figures are numbered by themselves; give one a caption to refer to it.</div>
      {grid && (
        <div data-testid="spec-grid" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6, overflow: "auto" }}>
          <input title="Caption of the table; needed to number it and refer to it" aria-label="Table caption" placeholder="Caption (needed to number and refer to it)" value={grid.title}
                 onChange={(e) => setGrid({ ...grid, title: e.target.value })} style={{ width: "100%" }} />
          <table style={{ marginTop: 6 }}>
            <tbody>
              {grid.cells.map((row, r) => (
                <tr key={r}>{row.map((c, i) => <td key={i}><input title="Content of this cell; the first row is the heading" aria-label={`Cell ${r + 1},${i + 1}`} value={c} onChange={(e) => setCell(r, i, e.target.value)} style={{ fontWeight: r === 0 ? 700 : 400 }} /></td>)}
                  <td>{r > 0 && <button title="Delete row" onClick={() => setGrid({ ...grid, cells: grid.cells.filter((_x, i) => i !== r) })}>{"\u00d7"}</button>}</td></tr>
              ))}
            </tbody>
          </table>
          <button title="Add a row" onClick={() => setGrid({ ...grid, cells: [...grid.cells, Array(columns).fill("")] })}>+ Row</button>
          <button title="Add a column" onClick={() => setGrid({ ...grid, cells: grid.cells.map((row) => [...row, ""]) })}>+ Column</button>
          <button title="Remove the last column" disabled={columns < 2} onClick={() => setGrid({ ...grid, cells: grid.cells.map((row) => row.slice(0, -1)) })}>- Column</button>
          <button title="Write the table into the section text" onClick={apply} style={{ marginLeft: 12 }}>Put into text</button>
          <button title="Close without changing the text" onClick={() => setGrid(null)}>Close table</button>
        </div>
      )}
      {live && page && <iframe title="Section preview" data-testid="spec-live" sandbox="" srcDoc={page}
                               style={{ width: "100%", height: "36vh", marginTop: 6, border: "1px solid #cbd5e1" }} />}
    </div>
  );
}