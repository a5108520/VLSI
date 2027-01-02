import { SpecSymbols } from "./SpecSymbols";
/** Formatting buttons, a table grid and a live preview for one section of a spec. The file stays plain Markdown. */
import { useEffect, useRef, useState, type RefObject } from "react";
import { api } from "../api";
import { useDraftHistory } from "./useDraftHistory";

type Grid = { from: number; to: number; title: string; anchor: string; cells: string[][]; align: string[]; head: number; merge: boolean };

/** Unified-style difference of two texts, by longest common lines. */
function lineDiff(before: string, after: string): string {
  const a = before.replace(/\n+$/, "").split("\n"), b = after.replace(/\n+$/, "").split("\n");
  if (a.length * b.length > 4_000_000) return [...a.map((x) => `-${x}`), ...b.map((x) => `+${x}`)].join("\n");
  const n = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) n[i][j] = a[i] === b[j] ? n[i + 1][j + 1] + 1 : Math.max(n[i + 1][j], n[i][j + 1]);
  const out: string[] = [];
  for (let i = 0, j = 0; i < a.length || j < b.length;) {
    if (i < a.length && j < b.length && a[i] === b[j]) { out.push(` ${a[i++]}`); j++; }
    else if (j >= b.length || (i < a.length && n[i + 1][j] >= n[i][j + 1])) out.push(`-${a[i++]}`);
    else out.push(`+${b[j++]}`);
  }
  return out.join("\n");
}

const FILLS = ["green", "yellow", "red", "blue", "gray"];

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const cellsOf = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** The table around the cursor (with its "Table:" line), or an empty one at the cursor. */
function tableAt(text: string, at: number): Grid {
  const lines = text.split("\n");
  let line = text.slice(0, at).split("\n").length - 1;
  while (/^Table:/.test(lines[line] ?? "") || (lines[line] ?? "").trim() === "{merge}") line += 1;
  const isRow = (n: number) => (lines[n] ?? "").trim().startsWith("|");
  if (!isRow(line)) return { from: at, to: at, title: "", anchor: "", cells: [["", ""], ["", ""]], align: [], head: 1, merge: false };
  let first = line, last = line;
  while (isRow(first - 1)) first -= 1;
  while (isRow(last + 1)) last += 1;
  const merge = (lines[first - 1] ?? "").trim() === "{merge}";
  const above = first - (merge ? 2 : 1);
  const caption = /^Table:\s*(.*?)\s*(?:\{#([\w-]+)\})?$/.exec(lines[above] ?? "");
  const start = caption ? above : merge ? first - 1 : first;
  const offset = (n: number) => lines.slice(0, n).reduce((sum, l) => sum + l.length + 1, 0);
  const rows = lines.slice(first, last + 1).map(cellsOf);
  const rule = rows.findIndex((r, n) => n > 0 && r.every((c) => /^:?-+:?$/.test(c)));
  const align = rule < 0 ? [] : rows[rule].map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : ""));
  const cells = rows.filter((_r, n) => n !== rule);
  return { from: offset(start), to: Math.min(offset(last + 1) - 1, text.length), title: caption?.[1] ?? "", anchor: caption?.[2] ?? "", cells, align, head: rule < 0 ? 1 : rule, merge };
}

export function SpecToolbar({ ip, section, draft, setDraft, area, onMessage, saved }: {
  ip: string; section: string; draft: string; setDraft: (text: string) => void; saved: string;   // saved: the text on disk
  area: RefObject<HTMLTextAreaElement | null>; onMessage: (lines: string[]) => void;
}) {
  const [grid, setGrid] = useState<Grid | null>(null);
  const [live, setLive] = useState(true);
  const history = useDraftHistory(`${ip}/${section}`, draft, saved, setDraft);
  const [reuse, setReuse] = useState<{ at: number; sources: string[]; source: string; items: { id: string; kind: string; title: string }[] } | null>(null);
  const openReuse = async () => {
    const at = range()[0];
    try {
      const [specs, ecrs] = await Promise.all([api.specList(), api.ecrList()]);
      setReuse({ at, sources: [...specs.specs.map((s) => `spec/${s}`), ...ecrs.ecrs.map((e) => `ecr/${e.id}`)], source: "", items: [] });
    } catch (e) { say(e); }
  };
  const pickSource = async (source: string) => {
    if (!reuse) return;
    const [kind, name] = source.split("/");
    try { setReuse({ ...reuse, source, items: source ? (await api.reuseItems(kind, name)).items : [] }); } catch (e) { say(e); }
  };
  const use = async (id: string, how: "link" | "include" | "copy") => {
    if (!reuse) return;
    const [kind, name] = reuse.source.split("/");
    try {
      if (how === "link") setDraft(`${draft.slice(0, reuse.at)}[@${kind}:${name}#${id}]${draft.slice(reuse.at)}`);
      else block(how === "include" ? `{{include: ${kind}/${name}#${id}}}` : (await api.reuseCopy(kind, name, id, ip)).text, reuse.at, reuse.at);
      setReuse(null);
    } catch (e) { say(e); }
  };
  const [code, setCode] = useState<{ at: number; lang: string; title: string; diff: boolean; text: string; before: string } | null>(null);
  const putCode = () => {
    if (!code) return;
    const lang = code.diff ? "diff" : code.lang;
    const body = code.diff ? lineDiff(code.before, code.text) : code.text.replace(/\n+$/, "");
    const caption = code.title ? `Listing: ${code.title} {#code-${slug(code.title) || "snippet"}}\n` : "";
    const fence = body.includes("```") ? "````" : "```";
    block(`${caption}${fence}${lang}\n${body}\n${fence}`, code.at, code.at);
    setCode(null);
  };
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

  useEffect(() => {   // Ctrl+Z / Ctrl+Y and pasted screenshots, in the text box
    const box = area.current;
    if (!box) return;
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); history.undo(); }
      else if (k === "y" || (k === "z" && e.shiftKey)) { e.preventDefault(); history.redo(); }
    };
    const paste = (e: ClipboardEvent) => {
      const file = [...(e.clipboardData?.items ?? [])].find((x) => x.type.startsWith("image/"))?.getAsFile();
      if (!file) return;
      e.preventDefault();
      picture(new File([file], `pasted-${Date.now()}.${file.type.split("/")[1].replace("jpeg", "jpg").replace("svg+xml", "svg")}`, { type: file.type }));
    };
    box.addEventListener("keydown", key);
    box.addEventListener("paste", paste);
    return () => { box.removeEventListener("keydown", key); box.removeEventListener("paste", paste); };
  }, [draft, ip]);
  const prefixLines = (mark: (n: number) => string) => {
    const [a, b] = range();
    const start = draft.lastIndexOf("\n", a - 1) + 1;
    setDraft(draft.slice(0, start) + draft.slice(start, b).split("\n").map((l, n) => mark(n) + l.replace(/^(#{1,4}\s+|\d+[.)]\s+)/, "")).join("\n") + draft.slice(b));
  };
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
    const width = grid.cells[0].length, head = Math.min(grid.head, grid.cells.length);
    const rule = `|${Array.from({ length: width }, (_x, i) => ({ left: ":---", center: ":---:", right: "---:" } as Record<string, string>)[grid.align[i]] ?? "---").join("|")}|`;
    const anchor = grid.anchor || (grid.title ? `tbl-${slug(grid.title)}` : "");
    const caption = grid.title ? `Table: ${grid.title}${anchor ? ` {#${anchor}}` : ""}\n` : "";
    block(caption + (grid.merge ? "{merge}\n" : "") + [...grid.cells.slice(0, head).map(row), rule, ...grid.cells.slice(head).map(row)].join("\n"), grid.from, grid.to);
    setGrid(null);
  };
  const columns = grid?.cells[0]?.length ?? 0;
  const [cell, setCellAt] = useState<[number, number]>([0, 0]);   // the cell the grid buttons act on
  const [r, c] = grid ? [Math.min(cell[0], grid.cells.length - 1), Math.min(cell[1], columns - 1)] : [0, 0];
  const insertRow = (at: number) => grid && setGrid({ ...grid, cells: [...grid.cells.slice(0, at), Array(columns).fill(""), ...grid.cells.slice(at)] });
  const insertColumn = (at: number) => grid && setGrid({ ...grid, cells: grid.cells.map((x) => [...x.slice(0, at), "", ...x.slice(at)]), align: [...grid.align.slice(0, at), "", ...grid.align.slice(at)] });
  const moveRow = (by: number) => {
    if (!grid || r + by < 0 || r + by >= grid.cells.length) return;
    const cells = [...grid.cells];
    [cells[r], cells[r + by]] = [cells[r + by], cells[r]];
    setGrid({ ...grid, cells }); setCellAt([r + by, c]);
  };
  const merge = (down: boolean) => {
    if (!grid) return;
    const [y, x] = down ? [r + 1, c] : [r, c + 1];
    if (y >= grid.cells.length || x >= columns) return;
    setGrid({ ...grid, merge: true, cells: grid.cells.map((row, i) => row.map((v, j) => (i === y && j === x ? (down ? "^" : ">") : v))) });
  };
  const split = () => {   // this cell's mark, or (on the first cell of a merge) the marks joined to it
    if (!grid) return;
    const cells = grid.cells.map((row) => [...row]);
    const mark = (v: string) => v === ">" || v === "^";
    if (mark(cells[r][c])) cells[r][c] = "";
    else {
      let right = c + 1;
      while (cells[r][right] === ">") cells[r][right++] = "";
      for (let y = r + 1; y < cells.length && cells[y][c] === "^"; y++) for (let x = c; x < right; x++) if (mark(cells[y][x])) cells[y][x] = "";
    }
    setGrid({ ...grid, cells });
  };
  const pasteCells = (e: React.ClipboardEvent, y: number, x: number) => {   // tab-separated cells, as copied from Excel
    const text = e.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n+$/, "");
    if (!grid || !text.includes("\t")) return;
    e.preventDefault();
    const rows = text.split("\n").map((l) => l.split("\t"));
    const height = Math.max(grid.cells.length, y + rows.length), width = Math.max(columns, x + Math.max(...rows.map((l) => l.length)));
    setGrid({ ...grid, cells: Array.from({ length: height }, (_a, i) => Array.from({ length: width }, (_b, j) => rows[i - y]?.[j - x] ?? grid.cells[i]?.[j] ?? "")) });
  };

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
        <button onClick={() => prefixLines((n) => `${n + 1}. `)} title="Numbered list">1.</button>
        <select title="Make the line a heading" aria-label="Heading" value="" onChange={(e) => { const level = Number(e.target.value); if (e.target.value !== "") prefixLines(() => (level ? `${"#".repeat(level)} ` : "")); }}>
          <option value="">Heading...</option><option value="0">Paragraph</option><option value="2">Heading 2</option><option value="3">Heading 3</option><option value="4">Heading 4</option>
        </select>
        <select title="Size of the selected text" aria-label="Text size" value="" onChange={(e) => { if (e.target.value) wrap(`{${e.target.value}:`, "}", "text"); }}>
          <option value="">Size...</option><option value="small">Small</option><option value="large">Large</option>
        </select>
        <button onClick={() => wrap("~~", "~~", "removed")} title="Strikethrough"><s>S</s></button>
        <button onClick={() => wrap("`", "`", "name")} title="Signal or code name">{"<>"}</button>
        <button onClick={() => wrap("~", "~", "su")} title="Subscript: attach it to a word, e.g. t~su~">x&#8322;</button>
        <button onClick={() => wrap("^", "^", "32")} title="Superscript: e.g. 2^32^">x&#178;</button>
        <button onClick={() => wrap("!", "!", "rst_n")} title="Overbar for an active-low signal: !rst_n!" style={{ textDecoration: "overline" }}>sig</button>
        <select title="Insert a note, warning or divider" aria-label="Insert block" value="" onChange={(e) => { const v = e.target.value; if (v) { const [a] = range(); block(v === "---" ? v : `${v}: text`, a, a); } }}>
          <option value="">Callout...</option><option value="Note">Note</option><option value="Warning">Warning</option><option value="Important">Important</option><option value="---">Divider</option>
        </select>
        <button onClick={history.undo} title="Undo (Ctrl+Z)">Undo</button>
        <button onClick={history.redo} title="Redo (Ctrl+Y)">Redo</button>
        <SpecSymbols text={draft} setText={setDraft} area={area} />
        <button onClick={() => setGrid(tableAt(draft, range()[0]))} title="New table, or edit the table at the cursor">Table</button>
        <button onClick={() => setCode({ at: range()[0], lang: "tcl", title: "", diff: false, text: "", before: "" })} title="Insert a script, constraint or RTL snippet, or a before / after difference">Code / Diff</button>
        <button onClick={openReuse} title="Link, include or copy a table, figure, diagram or subsection of another spec or ECR">Insert from Spec / ECR...</button>
        <button onClick={() => file.current?.click()} title="Insert a picture file">Figure</button>
        <input ref={file} type="file" accept=".png,.jpg,.jpeg,.gif,.svg" style={{ display: "none" }} aria-label="Figure file"
               onChange={(e) => { picture(e.target.files?.[0]); e.target.value = ""; }} />
        <button onClick={link} title="Link to a web page">Link</button>
        <button onClick={reference} title="Refer to a table, figure or subsection; its number follows by itself">Reference</button>
        <label style={{ marginLeft: "auto" }}><input title="Show the finished section while you type" type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Live preview</label>
      </div>
      {history.recover !== null && (
        <div data-testid="spec-recover" style={{ color: "#b45309", margin: "4px 0" }}>Unsaved text from an earlier session was found.{" "}
          <button onClick={history.restore}>Restore it</button> <button onClick={history.forget}>Discard it</button></div>
      )}
      <div style={{ color: "#64748b" }}>Select text, then click a button. Tables and figures are numbered by themselves; give one a caption to refer to it.</div>
      {code && (
        <div data-testid="spec-code" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6 }}>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <label>Language <input list="code-langs" aria-label="Code language" value={code.lang} disabled={code.diff} onChange={(e) => setCode({ ...code, lang: e.target.value.trim() })} style={{ width: 90 }} /></label>
            <datalist id="code-langs">{["tcl", "perl", "sv", "vhdl", "sdc", "upf", "python", "bash", "yaml"].map((x) => <option key={x} value={x} />)}</datalist>
            <input aria-label="Code caption" title="Optional caption" placeholder="Caption (optional)" value={code.title} onChange={(e) => setCode({ ...code, title: e.target.value })} style={{ width: 260 }} />
            <label><input type="checkbox" checked={code.diff} onChange={(e) => setCode({ ...code, diff: e.target.checked })} /> Before / after difference</label>
          </div>
          <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
            {code.diff && <textarea aria-label="Code before" placeholder="Before" value={code.before} onChange={(e) => setCode({ ...code, before: e.target.value })} rows={8} style={{ flex: 1, fontFamily: "Consolas, monospace" }} />}
            <textarea aria-label="Code text" placeholder={code.diff ? "After" : "Paste the code"} value={code.text} onChange={(e) => setCode({ ...code, text: e.target.value })} rows={8} style={{ flex: 1, fontFamily: "Consolas, monospace" }} />
          </div>
          <button disabled={!code.text.trim() && !code.before.trim()} onClick={putCode}>Put into text</button>
          <button onClick={() => setCode(null)}>Close code</button>
        </div>
      )}
      {reuse && (
        <div data-testid="spec-reuse" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6 }}>
          <label>From <select aria-label="Reuse source" value={reuse.source} onChange={(e) => pickSource(e.target.value)}>
            <option value="">choose a spec or ECR...</option>{reuse.sources.map((s) => <option key={s}>{s}</option>)}</select></label>
          <button onClick={() => setReuse(null)} style={{ marginLeft: 8 }}>Close</button>
          {reuse.source && !reuse.items.length && <p>Nothing to reuse there: give tables, figures or subsections a label like {"{#tbl-name}"}.</p>}
          {reuse.items.map((x) => (
            <div key={x.id} style={{ display: "flex", gap: 6, marginTop: 4, alignItems: "center" }}>
              <span style={{ flex: 1 }}>{x.kind}: {x.title} <code>#{x.id}</code></span>
              <button title="Refer to it by title" onClick={() => use(x.id, "link")}>Link</button>
              <button title="Show it here; it follows the source" onClick={() => use(x.id, "include")}>Include</button>
              <button title="Copy its text here to edit on its own" onClick={() => use(x.id, "copy")}>Copy</button>
            </div>
          ))}
        </div>
      )}
      {grid && (
        <div data-testid="spec-grid" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6, overflow: "auto" }}>
          <input title="Caption of the table; needed to number it and refer to it" aria-label="Table caption" placeholder="Caption (needed to number and refer to it)" value={grid.title}
                 onChange={(e) => setGrid({ ...grid, title: e.target.value })} style={{ width: "100%" }} />
          <table style={{ marginTop: 6 }}>
            <tbody>
              {grid.cells.map((row, r) => (
                <tr key={r}>{row.map((c, i) => <td key={i}><input title="Content of this cell; the first row is the heading" aria-label={`Cell ${r + 1},${i + 1}`} value={c} onChange={(e) => setCell(r, i, e.target.value)} onFocus={() => setCellAt([r, i])} onPaste={(e) => pasteCells(e, r, i)} style={{ fontWeight: r < grid.head ? 700 : 400, textAlign: (grid.align[i] || "left") as "left" }} /></td>)}
                  <td>{r > 0 && <button title="Delete row" onClick={() => setGrid({ ...grid, cells: grid.cells.filter((_x, i) => i !== r) })}>{"\u00d7"}</button>}</td></tr>
              ))}
            </tbody>
          </table>
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap", margin: "4px 0", alignItems: "center" }}>
            <span>Cell {r + 1},{c + 1}:</span>
            <button title="Insert a row above" onClick={() => insertRow(r)}>Row above</button><button title="Insert a row below" onClick={() => insertRow(r + 1)}>Row below</button>
            <button title="Insert a column on the left" onClick={() => insertColumn(c)}>Col left</button><button title="Insert a column on the right" onClick={() => insertColumn(c + 1)}>Col right</button>
            <button title="Delete this column" disabled={columns < 2} onClick={() => setGrid({ ...grid, cells: grid.cells.map((x) => x.filter((_v, j) => j !== c)), align: grid.align.filter((_v, j) => j !== c) })}>Delete col</button>
            <button title="Move this row up" onClick={() => moveRow(-1)}>Up</button><button title="Move this row down" onClick={() => moveRow(1)}>Down</button>
            <button title="Join with the cell on the right" onClick={() => merge(false)}>Merge right</button><button title="Join with the cell below" onClick={() => merge(true)}>Merge down</button>
            <button title="Undo a merge of this cell" onClick={split}>Split</button>
            <select title="Alignment of this column" aria-label="Column alignment" value={grid.align[c] ?? ""} onChange={(e) => setGrid({ ...grid, align: Array.from({ length: columns }, (_x, i) => (i === c ? e.target.value : grid.align[i] ?? "")) })}>
              <option value="">align...</option><option value="left">left</option><option value="center">centre</option><option value="right">right</option></select>
            <select title="Shade this cell" aria-label="Cell colour" value={/^\{bg:(\w+)\}/.exec(grid.cells[r]?.[c] ?? "")?.[1] ?? ""} onChange={(e) => setCell(r, c, (e.target.value ? `{bg:${e.target.value}} ` : "") + (grid.cells[r]?.[c] ?? "").replace(/^\{bg:\w+\}\s*/, ""))}>
              <option value="">no fill</option>{FILLS.map((x) => <option key={x}>{x}</option>)}</select>
            <label title="How many rows form the heading">Heading rows <input type="number" min={1} max={Math.max(1, grid.cells.length)} value={grid.head} onChange={(e) => setGrid({ ...grid, head: Math.max(1, Number(e.target.value) || 1) })} style={{ width: 48 }} /></label>
          </div>
          <div style={{ color: "#64748b" }}>Paste cells copied from Excel into a box. Two lines in one cell: type \\ between them.</div>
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