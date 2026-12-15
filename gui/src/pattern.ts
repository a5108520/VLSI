// Name / path patterns: the same syntax as the server (socrtl/services/pattern.py), for every filter box.
//   plain text   substring (filters) / exact / prefix, depending on the box
//   glob         *  any characters inside one hierarchy level (no "."),  **  across levels,  ?  one character
//                ( [ ] are literal, so g_gpc[3] matches the generate copy )
//   regex        re:<expr>  or  /<expr>/   (JavaScript syntax, searched anywhere; anchor with ^ $)
// Case-insensitive. An invalid regex matches nothing and `patternError` says why.

export type Plain = "substring" | "exact" | "prefix";

function regexBody(t: string): string | null {
  if (t.startsWith("re:")) return t.slice(3);
  if (t.length >= 2 && t.startsWith("/") && t.endsWith("/")) return t.slice(1, -1);
  return null;
}

export const isPattern = (t: string) => regexBody(t) !== null || t.includes("*") || t.includes("?");

export function globRegex(t: string): string {
  let out = "";
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (c === "*") { if (t[i + 1] === "*") { out += ".*"; i++; } else out += "[^.]*"; }
    else if (c === "?") out += "[^.]";
    else out += c.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
  }
  return out;
}

export function patternError(t: string): string | null {
  const b = regexBody(t.trim());
  if (b === null) return null;
  try { new RegExp(b, "i"); return null; } catch (e) { return (e as Error).message; }
}

/** A predicate for one filter text. Empty text matches everything. */
export function matcher(text: string, plain: Plain = "substring"): (s: string) => boolean {
  const t = text.trim();
  if (!t) return () => true;
  const b = regexBody(t);
  if (b !== null) {
    try { const rx = new RegExp(b, "i"); return (s) => rx.test(s); } catch { return () => false; }
  }
  if (t.includes("*") || t.includes("?")) {
    const rx = new RegExp(`^(?:${globRegex(t)})$`, "i");
    return (s) => rx.test(s);
  }
  const low = t.toLowerCase();
  if (plain === "exact") return (s) => s.toLowerCase() === low;
  if (plain === "prefix") return (s) => { const x = s.toLowerCase(); return x === low || x.startsWith(low + ".") || x.startsWith(low + "["); };
  return (s) => s.toLowerCase().includes(low);
}

/** Matches when ANY of the fields matches (e.g. a port's name or its connection expression). */
export function anyMatcher(text: string, plain: Plain = "substring"): (fields: (string | null | undefined)[]) => boolean {
  const m = matcher(text, plain);
  return (fields) => fields.some((f) => f != null && m(f));
}

export const PATTERN_HELP = "plain text · glob: * (one level) ** (any levels) ? · regex: re:^scan_ or /_(i|o)$/";

// ------------------------------------------------------------------------------------------------
// The schematic's pin filter speaks the Pattern Search language (SearchDialog) for what the schematic itself knows:
//   name:  free words  dir:input|output|inout  state:open|connected  unconnected  width:N  def:module  inst:instance
// Words only the server can answer (kind: scope: driver: state:driven|undriven) are kept in `serverOnly`: the
// schematic ignores them and offers to run the whole query in Pattern Search. Text without any key: word is matched
// exactly as before (one pattern against the pin name or its connection).

export interface PinQuery {
  structured: boolean;   // false: plain text, use `text` as one pattern (the old behaviour)
  text: string;
  words: string[];       // free words: each must match the pin name or its connection
  name?: string;
  dir?: string;
  state?: "open" | "connected";
  width?: number;
  def?: string;
  inst?: string;
  serverOnly: string[];  // key:value words the schematic cannot evaluate
  problems: string[];    // malformed words (e.g. width:abc), shown to the user
}

const LOCAL_KEYS = new Set(["name", "dir", "state", "width", "def", "inst"]);
const SERVER_KEYS = new Set(["kind", "scope", "driver"]);

/** Words of a query: `key:value`, `key:"a b"`, `"a b"` or a plain word (an unknown key such as re: stays one word). */
export function queryWords(t: string): { key: string | null; value: string; raw: string }[] {
  const out: { key: string | null; value: string; raw: string }[] = [];
  const rx = /(?:([A-Za-z_]+):)?(?:"([^"]*)"|(\S+))/g;
  let m: RegExpExecArray | null;
  while ((m = rx.exec(t)) !== null) {
    const key = m[1]?.toLowerCase() ?? null;
    const value = m[2] ?? m[3] ?? "";
    if (key && (LOCAL_KEYS.has(key) || SERVER_KEYS.has(key))) out.push({ key, value, raw: m[0] });
    else out.push({ key: null, value: m[0].replace(/^"|"$/g, ""), raw: m[0] });
  }
  return out;
}

let lastPq: { t: string; q: PinQuery } | null = null;

export function parsePinQuery(text: string): PinQuery {
  const t = text.trim();
  if (lastPq && lastPq.t === t) return lastPq.q;   // called for every node of a layout: parse once
  const q: PinQuery = { structured: false, text: t, words: [], serverOnly: [], problems: [] };
  for (const w of queryWords(t)) {
    if (w.key === null) {
      if (w.value.toLowerCase() === "unconnected") { q.structured = true; q.state = "open"; }
      else q.words.push(w.value);
      continue;
    }
    q.structured = true;
    const v = w.value.trim();
    if (SERVER_KEYS.has(w.key)) { q.serverOnly.push(w.raw); continue; }
    switch (w.key) {
      case "name": q.name = v; break;
      case "def": q.def = v; break;
      case "inst": q.inst = v; break;
      case "dir":
        if (["input", "output", "inout"].includes(v.toLowerCase())) q.dir = v.toLowerCase();
        else q.problems.push(`dir:${v} (input, output or inout)`);
        break;
      case "state":
        if (v === "open" || v === "connected") q.state = v;
        else if (v === "driven" || v === "undriven") q.serverOnly.push(w.raw);
        else q.problems.push(`state:${v} (open or connected)`);
        break;
      case "width":
        if (/^\d+$/.test(v)) q.width = Number(v);
        else q.problems.push(`width:${v} (a number)`);
        break;
    }
  }
  for (const p of [q.name, q.def, q.inst, ...q.words]) { const e = p ? patternError(p) : null; if (e) q.problems.push(`${p}: ${e}`); }
  lastPq = { t, q };
  return q;
}

export const PIN_QUERY_HELP = PATTERN_HELP + "\nFilters (as in Pattern Search): name:  dir:input|output|inout  state:open|connected  " +
  "unconnected  width:N  def:module  inst:instance — combine with spaces (AND). kind: scope: driver: run in Pattern Search (Bulk…).";
