/* Group instances into a new module: the nets of the group. Boundary nets become ports anyway; nets only the group uses
   (internal) can be ticked to be promoted to output ports. The value travels as a JSON array of the ticked net names. */
import { useEffect, useState } from "react";
import { api } from "../api";

interface NetRow { net: string; direction: string; width: number; pins: string[]; kind: string; promotable: boolean }

export function NetPicker({ instances, value, onChange }: { instances: string[]; value: string; onChange: (json: string) => void }) {
  const [rows, setRows] = useState<NetRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { api.groupNets(instances).then((r) => setRows(r.nets)).catch((e) => setErr(e.message)); }, [instances.join("|")]);   // eslint-disable-line react-hooks/exhaustive-deps
  const on: string[] = (() => { try { return JSON.parse(value || "[]"); } catch { return []; } })();
  const set = (n: string, v: boolean) => onChange(JSON.stringify(v ? [...new Set([...on, n])] : on.filter((x) => x !== n)));
  if (err) return <div className="err small">{err}</div>;
  if (!rows) return <div className="muted small">looking for the nets of the group...</div>;
  const shown = rows.filter((r) => !q || r.net.toLowerCase().includes(q.toLowerCase()));
  const inner = rows.filter((r) => r.promotable);
  const lab = (d: string) => (d === "INBOUND" ? "input port" : d === "OUTBOUND" ? "output port" : d === "BIDIRECTIONAL" ? "inout port" : "internal");
  return (
    <div className="porttable nettable" data-testid="net-picker">
      <div className="xrow small">
        <input placeholder="filter nets" value={q} onChange={(e) => setQ(e.target.value)} />
        <button disabled={!inner.length} onClick={() => onChange(JSON.stringify(inner.map((r) => r.net)))}>Promote all internal ({inner.length})</button>
        <button disabled={!on.length} onClick={() => onChange("[]")}>None</button>
        <span className="muted">{on.length} promoted</span>
      </div>
      <div className="xtable" style={{ maxHeight: 200 }}>
        <table className="grid"><thead><tr><th style={{ width: 28 }} /><th>Net</th><th style={{ width: 54 }}>Width</th><th style={{ width: 100 }}>In the new module</th><th>Pins</th></tr></thead>
          <tbody>{shown.map((r) => (
            <tr key={r.net} data-testid={`net-${r.net}`}>
              <td>{r.promotable ? <input type="checkbox" data-testid={`net-pick-${r.net}`} checked={on.includes(r.net)} onChange={(e) => set(r.net, e.target.checked)} /> : <span className="muted" title="already a port: it crosses the group's boundary">{"\u2714"}</span>}</td>
              <td><code>{r.net}</code></td><td>{r.width}</td>
              <td>{r.promotable ? (on.includes(r.net) ? "output port (promoted)" : "wire inside") : lab(r.direction)}</td>
              <td className="muted small">{r.pins.join(", ")}</td></tr>))}
            {!shown.length && <tr><td colSpan={5} className="muted small">No net.</td></tr>}</tbody></table>
      </div>
    </div>
  );
}
