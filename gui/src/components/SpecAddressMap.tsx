/** Full address map: every register of every block, at base address (typed here) + offset (from the RTL). */
import { useEffect, useState } from "react";
import { api } from "../api";
import { parseAddress, readMap, writeMap, type Register } from "../addressMap";

export function SpecAddressMap({ ip, draft, setDraft, onMessage, onClose }: {
  ip: string; draft: string; setDraft: (text: string) => void; onMessage: (lines: string[]) => void; onClose: () => void;
}) {
  const [registers, setRegisters] = useState<Register[] | null>(null);
  const [bases, setBases] = useState<Record<string, string>>(() => readMap(draft).bases);
  useEffect(() => { api.specRegisters(ip).then((r) => setRegisters(r.registers)).catch((e) => { onMessage([e instanceof Error ? e.message : String(e)]); onClose(); }); }, [ip]);
  if (!registers) return <div style={{ fontSize: 12 }}>Reading the RTL...</div>;
  const blocks = [...new Set(registers.map((r) => r.block))].sort();
  const build = () => {
    const made = writeMap(draft, registers, bases);
    setDraft(made.text);
    onMessage([`Address map of ${registers.length} register(s) in ${blocks.length} block(s) written into the text. Check it, then Save.`, ...made.problems]);
    onClose();
  };
  return (
    <div data-testid="spec-address-map" style={{ border: "1px solid #cbd5e1", padding: 8, marginTop: 6, fontSize: 12 }}>
      <div>Type the base address of each block (e.g. 0x40000000). Address = base + offset. Only registers behind an address <code>case</code> are found.</div>
      {!registers.length && <div>No address decode found in the RTL.</div>}
      {blocks.map((b) => (
        <div key={b} style={{ marginTop: 3 }}>
          <input title="Base address of this block; register address = base + offset" aria-label={`Base address of ${b || "this block"}`} placeholder="0x..." value={bases[b] ?? ""} onChange={(e) => setBases({ ...bases, [b]: e.target.value })} style={{ width: 130 }} />{" "}
          <code>{b || "(this block)"}</code> <span style={{ color: "#64748b" }}>{registers.filter((r) => r.block === b).length} register(s)</span>
          {!!bases[b] && parseAddress(bases[b]) === null && <span style={{ color: "#b45309" }}> not a number</span>}
        </div>
      ))}
      <button title="Write the address table into the section text; press Save afterwards" disabled={!registers.length} onClick={build}>Put address map into text</button>
      <button title="Close without changing the text" onClick={onClose}>Close</button>
    </div>
  );
}