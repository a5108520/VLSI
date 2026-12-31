/** A menu that inserts a symbol at the cursor of a text box. */
import type { RefObject } from "react";

const GROUPS: [string, string][] = [
  ["Arrows", "\u2192 \u2190 \u2194 \u21d2 \u21d0 \u21d4 \u2191 \u2193"],
  ["Maths", "\u00d7 \u00f7 \u00b1 \u2264 \u2265 \u2260 \u2248 \u2261 \u221e \u221a \u2211 \u00b2 \u00b3 \u00b0 \u00b5"],
  ["Logic", "\u2227 \u2228 \u00ac \u2295 \u2200 \u2203 \u2208 \u2209 \u2282 \u222a \u2229"],
  ["Greek", "\u03b1 \u03b2 \u03b3 \u03b4 \u0394 \u03b8 \u03bb \u03c0 \u03c3 \u03a3 \u03c4 \u03c6 \u03c9 \u03a9"],
  ["Other", "\u2022 \u2026 \u2014 \u00a9 \u00ae \u2122 \u2713 \u2717 \u26a0"],
];

export function SpecSymbols({ text, setText, area }: { text: string; setText: (t: string) => void; area: RefObject<HTMLTextAreaElement | null> }) {
  const put = (symbol: string) => {
    const a = area.current?.selectionStart ?? text.length, b = area.current?.selectionEnd ?? a;
    setText(text.slice(0, a) + symbol + text.slice(b));
    window.setTimeout(() => { area.current?.focus(); area.current?.setSelectionRange(a + symbol.length, a + symbol.length); }, 0);
  };
  return (
    <select aria-label="Symbol" value="" title="Insert a symbol at the cursor" onChange={(e) => { if (e.target.value) put(e.target.value); }}>
      <option value="">Symbol...</option>
      {GROUPS.map(([name, all]) => <optgroup key={name} label={name}>{all.split(" ").map((c) => <option key={c} value={c}>{c}</option>)}</optgroup>)}
    </select>
  );
}
