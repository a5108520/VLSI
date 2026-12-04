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
