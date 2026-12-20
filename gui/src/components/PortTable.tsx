/* A table for the ports of a new module: name / direction / width per row, add and remove rows. The value travels as JSON text. */
import { useState } from "react";

export interface PortRow { name: string; direction: "input" | "output" | "inout"; width: number }
const IDENT = /^[A-Za-z_][A-Za-z0-9_$]*$/;

const read = (json: string): PortRow[] => { try { const x = json.trim() ? JSON.parse(json) : []; return Array.isArray(x) ? x : []; } catch { return []; } };

/** The rows of a port table as operations need them, or the reason they cannot be used. Blank rows are ignored. */
export function parsePorts(json: string): PortRow[] | string {
  const out: PortRow[] = [];
  const seen = new Set<string>();
  for (const r of read(json)) {
    const name = String(r.name ?? "").trim();
    if (!name) continue;
    if (!IDENT.test(name)) return `port name '${name}' is not a valid identifier`;
    if (seen.has(name)) return `port '${name}' is listed twice`;
    seen.add(name);
    const width = Number(r.width);
    if (!Number.isInteger(width) || width < 1) return `port '${name}': the width must be a whole number of at least 1`;
    out.push({ name, direction: r.direction === "output" || r.direction === "inout" ? r.direction : "input", width });
  }
  return out;
}

export function PortTable({ value, onChange }: { value: string; onChange: (json: string) => void }) {
  const [rows0] = useState<PortRow[]>(() => read(value));
  const rows = read(value).length || value.trim() ? read(value) : rows0;
  const set = (next: PortRow[]) => onChange(JSON.stringify(next));
  const edit = (i: number, patch: Partial<PortRow>) => set(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const add = (r: PortRow = { name: "", direction: "input", width: 1 }) => set([...rows, r]);
  const dup = (n: string) => !!n && rows.filter((r) => r.name === n).length > 1;
  const bad = (n: string) => !!n && !IDENT.test(n);
  return (
    <div className="porttable" data-testid="port-table">
      <table className="grid">
        <thead><tr><th style={{ width: 28 }}>#</th><th>Port name</th><th style={{ width: 110 }}>Direction</th><th style={{ width: 80 }}>Width</th><th style={{ width: 32 }} /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} data-testid={`pt-row-${i}`}>
              <td className="muted">{i + 1}</td>
              <td><input data-testid={`pt-name-${i}`} className={dup(r.name) || bad(r.name) ? "bad" : ""} value={r.name} placeholder="name"
                         title={dup(r.name) ? "listed twice" : bad(r.name) ? "not a valid identifier" : ""} onChange={(e) => edit(i, { name: e.target.value })} /></td>
              <td><select data-testid={`pt-dir-${i}`} value={r.direction} onChange={(e) => edit(i, { direction: e.target.value as PortRow["direction"] })}>
                <option value="input">input</option><option value="output">output</option><option value="inout">inout</option></select></td>
              <td><input data-testid={`pt-width-${i}`} type="number" min={1} value={r.width} onChange={(e) => edit(i, { width: Number(e.target.value) || 1 })} /></td>
              <td><button className="small" title="Remove this port" data-testid={`pt-del-${i}`} onClick={() => set(rows.filter((_, j) => j !== i))}>x</button></td>
            </tr>))}
          {!rows.length && <tr><td colSpan={5} className="muted small">No port yet. Add one below (a module without ports is allowed).</td></tr>}
        </tbody>
      </table>
      <div className="xrow small">
        <button data-testid="pt-add" onClick={() => add()}>+ Add port</button>
        <button data-testid="pt-add-clk" disabled={rows.some((r) => r.name === "clk")} onClick={() => add({ name: "clk", direction: "input", width: 1 })}>+ clk</button>
        <button data-testid="pt-add-rst" disabled={rows.some((r) => r.name === "rst_n")} onClick={() => add({ name: "rst_n", direction: "input", width: 1 })}>+ rst_n</button>
        <span className="muted">{rows.length} port{rows.length === 1 ? "" : "s"}</span>
      </div>
    </div>
  );
}
