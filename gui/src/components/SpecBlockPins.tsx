/** The pins of one draft block: typed by hand, or taken from an RTL module, a catalog IP or an IO Studio definition. */
import { useState } from "react";
import { api } from "../api";

type Row = Record<string, unknown>;

export function SpecBlockPins({ blocks, modules, ips, onChange, onMessage }: {
  blocks: Row[]; modules: string[]; ips: Row[]; onChange: (blocks: Row[]) => void; onMessage: (lines: string[]) => void;
}) {
  const [at, setAt] = useState(-1);
  const [module, setModule] = useState("");
  const [ip, setIp] = useState("");
  const block = blocks[at];
  const text = (v: unknown) => String(v ?? "");
  const pins = ((block?.pins as Row[] | undefined) ?? []);
  const fixed = block?.source === "rtl";
  const set = (next: Row) => onChange(blocks.map((b, i) => (i === at ? next : b)));
  const setPin = (i: number, key: string, value: string) => set({ ...block, pins: pins.map((p, j) => (j === i ? { ...p, [key]: value } : p)) });
  const say = (e: unknown) => onMessage([e instanceof Error ? e.message : String(e)]);
  const fromRtl = async () => {
    try {
      const { pins: found, bus, params } = await api.specRtlPins(module);
      set({ ...block, module, source: "rtl", state: "real", ip: undefined, ip_spec: undefined, pins: found, bus, params });
      onMessage([`${text(block.name)} is now the RTL module ${module} (${found.length} pins). Check the connection warnings, then save.`]);
    } catch (e) { say(e); }
  };
  const fromIp = () => {
    const found = ips.find((b) => text(b.ip) === ip);
    if (!found) return;
    set({ ...found, name: block.name, color: block.color, copies: block.copies });
    onMessage([`${text(block.name)} is now the IP ${ip}. Check the connection warnings, then save.`]);
  };
  const fromIo = async () => {
    try {
      const r = await api.ioState(text(block.module) || text(block.name));
      const found = r.state.rows.map((x) => ({ name: x.port, direction: x.direction ?? "input", width: String(x.width ?? 1) }));
      set({ ...block, source: undefined, bus: undefined, pins: found });
      onMessage([`Took ${found.length} pins of ${text(block.name)} from its IO Studio definition. Save to keep them.`]);
    } catch (e) { say(e); }
  };

  return (
    <div data-testid="spec-block-pins" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 8 }}>
      <b>Pins of one block</b>
      <div style={{ color: "#64748b", fontSize: 12 }}>Choose a block. Type its pins, copy them from IO Studio, or replace it with a real RTL module or a catalog IP.</div>
      <select aria-label="Block to edit" value={at} onChange={(e) => setAt(Number(e.target.value))} title="Choose a block to see or change its pins">
        <option value={-1}>choose a block...</option>
        {blocks.map((b, i) => <option key={i} value={i}>{text(b.name) || `row ${i + 1}`}</option>)}
      </select>
      {block && (
        <>
          <span style={{ color: "#64748b", marginLeft: 8 }}>
            {fixed ? `from ${block.ip ? `IP ${text(block.ip)}` : `RTL module ${text(block.module)}`} (read only)` : "planned: type the pins"}
          </span>
          {pins.map((p, i) => (
            <div key={i} style={{ display: "flex", gap: 4, marginTop: 3 }}>
              <input title="Pin name" aria-label={`Pin ${i + 1} name`} value={text(p.name)} disabled={fixed} onChange={(e) => setPin(i, "name", e.target.value)} />
              <select title="Direction of the pin, seen from the block" aria-label={`Pin ${i + 1} direction`} value={text(p.direction) || "input"} disabled={fixed} onChange={(e) => setPin(i, "direction", e.target.value)}>
                {["input", "output", "inout"].map((d) => <option key={d}>{d}</option>)}
              </select>
              <input aria-label={`Pin ${i + 1} width`} value={text(p.width)} disabled={fixed} onChange={(e) => setPin(i, "width", e.target.value)} style={{ width: 70 }} title="Number of bits" />
              {!fixed && <button title="Delete this pin" onClick={() => set({ ...block, pins: pins.filter((_x, j) => j !== i) })}>{"\u00d7"}</button>}
            </div>
          ))}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
            {!fixed && <button title="Add a pin" onClick={() => set({ ...block, pins: [...pins, { name: "", direction: "input", width: "1" }] })}>+ Pin</button>}
            <button title="Ports saved in IO Studio for the module of this block" onClick={fromIo}>Copy pins from IO Studio</button>
            <select aria-label="Map to module" value={module} onChange={(e) => setModule(e.target.value)} title="An RTL module of this design">
              <option value="">RTL module...</option>{modules.map((m) => <option key={m}>{m}</option>)}
            </select>
            <button disabled={!module} title="Use this RTL module for the block; name, colour and connections stay" onClick={fromRtl}>Use this RTL module</button>
            {ips.length > 0 && <>
              <select aria-label="Map to IP" value={ip} onChange={(e) => setIp(e.target.value)} title="An IP of the catalog">
                <option value="">catalog IP...</option>{ips.map((b) => <option key={text(b.ip)}>{text(b.ip)}</option>)}
              </select>
              <button disabled={!ip} title="Use this IP for the block; name and connections stay" onClick={fromIp}>Use this IP</button>
            </>}
          </div>
        </>
      )}
    </div>
  );
}