import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "../api";

/* Shipped guides (GET /api/help/{name}) rendered from Markdown: headings, paragraphs, lists, tables, code blocks and inline
   code / bold / italic / links. Built as React elements (no HTML injection). */

/* [text](help:NAME) in a guide opens guide NAME */
const OpenGuide = createContext<((name: string) => void) | undefined>(undefined);

export function HelpViewer({ name, onClose, onOpen }: { name: string; onClose: () => void; onOpen?: (name: string) => void }) {
  const [doc, setDoc] = useState<{ title: string; markdown: string } | null>(null);
  const [list, setList] = useState<{ name: string; title: string }[]>([]);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setDoc(null); setErr(null); api.help(name).then(setDoc).catch((e) => setErr(e.message)); }, [name]);
  useEffect(() => { api.helpList().then(setList).catch(() => setList([])); }, []);
  return (
    <div className="xmodal-bg" style={{ zIndex: 1500 }} onClick={onClose}>
      <div className="xmodal dlg help-dlg" data-testid="help-viewer" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>{doc?.title ?? "Help"}</h4>
          <span className="help-nav"><select data-testid="help-pick" value={name} title="Every guide" onChange={(e) => onOpen?.(e.target.value)}>
            {list.map((g) => <option key={g.name} value={g.name}>{g.title}</option>)}</select>
            {name !== "gui-index" && <button className="small" data-testid="help-go-gui-index" onClick={() => onOpen?.("gui-index")}>What's where</button>}
            {list.filter((g) => g.name !== name && g.name.startsWith("io-studio")).map((g) => <button key={g.name} className="small" data-testid={`help-go-${g.name}`} onClick={() => onOpen?.(g.name)}>{g.title}</button>)}</span>
          <button data-testid="help-close" onClick={onClose}>✕</button></div>
        <div className="help-body" data-testid="help-body">
          {err && <div className="xnote bad">{err}</div>}
          {!doc && !err && <div className="empty">loading…</div>}
          {doc && <OpenGuide.Provider value={onOpen}><Markdown text={doc.markdown} /></OpenGuide.Provider>}
        </div>
      </div>
    </div>
  );
}

export function Markdown({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const out: ReactNode[] = [];
  let i = 0;
  const key = () => out.length;
  while (i < lines.length) {
    const ln = lines[i];
    if (ln.startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      out.push(<pre key={key()} className="help-code">{body.join("\n")}</pre>);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(ln);
    if (h) {
      const lvl = h[1].length;
      const content = inline(h[2]);
      out.push(lvl === 1 ? <h2 key={key()}>{content}</h2> : lvl === 2 ? <h3 key={key()}>{content}</h3> : <h4 key={key()}>{content}</h4>);
      i++;
      continue;
    }
    if (ln.trim().startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        const cells = splitRow(lines[i]);
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c.trim()))) rows.push(cells);
        i++;
      }
      const [head, ...body] = rows;
      out.push(<table key={key()} className="xtable help-table"><thead><tr>{head.map((c, j) => <th key={j}>{inline(c)}</th>)}</tr></thead>
        <tbody>{body.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody></table>);
      continue;
    }
    if (/^\s*([*-]|\d+\.)\s+/.test(ln)) {
      const ordered = /^\s*\d+\./.test(ln);
      const items: string[] = [];
      while (i < lines.length && lines[i].trim() !== "" && !lines[i].startsWith("```")) {
        if (/^\s*([*-]|\d+\.)\s+/.test(lines[i])) items.push(lines[i].replace(/^\s*([*-]|\d+\.)\s+/, ""));
        else items[items.length - 1] += " " + lines[i].trim();     // continuation line
        i++;
      }
      const lis = items.map((t, k) => <li key={k}>{inline(t)}</li>);
      out.push(ordered ? <ol key={key()}>{lis}</ol> : <ul key={key()}>{lis}</ul>);
      continue;
    }
    if (ln.trim() === "") { i++; continue; }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() !== "" && !/^(#{1,4}\s|```|\s*\||\s*([*-]|\d+\.)\s)/.test(lines[i])) para.push(lines[i++].trim());
    out.push(<p key={key()}>{inline(para.join(" "))}</p>);
  }
  return <div className="help-md">{out}</div>;
}

function splitRow(line: string): string[] {
  // split on | that are not inside `code` and not escaped (\|)
  const s = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  const cells: string[] = [];
  let cur = "", code = false;
  for (let k = 0; k < s.length; k++) {
    const ch = s[k];
    if (ch === "`") code = !code;
    if (ch === "\\" && s[k + 1] === "|") { cur += "|"; k++; continue; }
    if (ch === "|" && !code) { cells.push(cur.trim()); cur = ""; continue; }
    cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}

function GuideLink({ name, text }: { name: string; text: string }) {
  const open = useContext(OpenGuide);
  return <a href="#" className="help-link" data-testid={`help-link-${name}`} onClick={(e) => { e.preventDefault(); open?.(name); }}>{text}</a>;
}

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\))/g;
  let last = 0, m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    const k = out.length;
    if (t.startsWith("`")) out.push(<code key={k}>{t.slice(1, -1)}</code>);
    else if (t.startsWith("**")) out.push(<b key={k}>{inline(t.slice(2, -2))}</b>);
    else if (t.startsWith("[")) {
      const lm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(t)!;
      out.push(/^https?:/.test(lm[2]) ? <a key={k} href={lm[2]} target="_blank" rel="noreferrer">{lm[1]}</a>
        : lm[2].startsWith("help:") ? <GuideLink key={k} name={lm[2].slice(5)} text={lm[1]} />
        : <span key={k} className="help-ref" title={lm[2]}>{lm[1]}</span>);       // a file in the package: name only
    } else out.push(<i key={k}>{t.slice(1, -1)}</i>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
