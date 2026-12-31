/** Address map: offsets as the RTL writes them, plus a typed base address per block. */
export interface Register { offset: string; name: string; bits: string; access: string; reset: string; block: string }

/** 8'h04, x"04", "0100", 0x04 or 12; null when it cannot be read (a parameter expression, don't-care bits). */
export function parseAddress(text: string): bigint | null {
  const t = text.trim().replace(/_/g, "");
  let m: RegExpExecArray | null;
  if ((m = /^(?:\d*'[sS]?[hH]|[xX]"|0[xX])([0-9a-fA-F]+)"?$/.exec(t))) return BigInt(`0x${m[1]}`);
  if ((m = /^(?:\d*'[sS]?[bB]|[bB]?")([01]+)"?$/.exec(t))) return BigInt(`0b${m[1]}`);
  if ((m = /^\d*'[sS]?[oO]([0-7]+)$/.exec(t))) return BigInt(`0o${m[1]}`);
  if ((m = /^(?:\d*'[sS]?[dD])?(\d+)$/.exec(t))) return BigInt(m[1]);
  return null;
}

export const hex = (value: bigint) => `0x${value.toString(16).toUpperCase().padStart(8, "0")}`;

const HEAD = "| Address | Block | Offset | Name | Bits | Access | Reset | Description |";
export const MAP_CAPTION = "Table: Address map {#tbl-address-map}";
const cells = (line: string) => line.split(/(?<!\\)\|/).slice(1, -1).map((c) => c.trim().replace(/\\\|/g, "|"));
const cell = (v: string) => v.replace(/\|/g, "\\|");
const mapAt = /Table: Address map \{#tbl-address-map\}\n(\|.*(?:\n\|.*)*)/;

/** Base addresses and descriptions already in the section's map, so building it again keeps them. */
export function readMap(text: string): { bases: Record<string, string>; notes: Record<string, string> } {
  const bases: Record<string, string> = {}, notes: Record<string, string> = {};
  for (const line of (mapAt.exec(text)?.[1] ?? "").split("\n").slice(2)) {
    const [address, block, offset, name, , , , note] = cells(line);
    const a = parseAddress(address ?? ""), o = parseAddress(offset ?? "");
    const key = block === "(this block)" ? "" : block ?? "";
    if (a !== null && o !== null && a >= o) bases[key] = hex(a - o);
    if (note) notes[`${key}/${name}`] = note;
  }
  return { bases, notes };
}

/** The section text with the address map written (replacing an earlier one), and what needs a look. */
export function writeMap(text: string, registers: Register[], bases: Record<string, string>): { text: string; problems: string[] } {
  const { notes } = readMap(text);
  const problems: string[] = [];
  const rows = registers.map((r) => {
    const base = parseAddress(bases[r.block] ?? ""), offset = parseAddress(r.offset);
    const address = base !== null && offset !== null ? base + offset : null;
    if (offset === null) problems.push(`${r.block || "this block"} ${r.name}: offset ${r.offset} cannot be read`);
    return { r, address };
  });
  rows.sort((a, b) => (a.address === null || b.address === null ? Number(a.address === null) - Number(b.address === null)
    : a.address < b.address ? -1 : a.address > b.address ? 1 : 0));
  const taken = new Map<bigint, string>();
  for (const { r, address } of rows) {
    if (address === null) continue;
    const other = taken.get(address);
    if (other !== undefined && other !== r.block) problems.push(`${hex(address)} is used by both ${other || "this block"} and ${r.block || "this block"}`);
    taken.set(address, r.block);
  }
  const missing = [...new Set(registers.map((r) => r.block))].filter((b) => parseAddress(bases[b] ?? "") === null);
  if (missing.length) problems.push(`No base address for: ${missing.map((b) => b || "this block").join(", ")}`);
  const table = [HEAD, `|${HEAD.split("|").slice(1, -1).map(() => "---").join("|")}|`,
    ...rows.map(({ r, address }) => `| ${[address === null ? "?" : hex(address), r.block || "(this block)", r.offset, r.name, r.bits, r.access, r.reset,
      notes[`${r.block}/${r.name}`] ?? ""].map(cell).join(" | ")} |`)].join("\n");
  const whole = `${MAP_CAPTION}\n${table}`;
  return { text: mapAt.test(text) ? text.replace(mapAt, () => whole) : `${text.replace(/\n*$/, "")}\n\n${whole}\n`, problems };
}