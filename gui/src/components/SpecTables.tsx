/** Tables for the ports, blocks and connections of a draft spec (spec.yaml), so nothing has to be typed as YAML. */
import { useEffect, useState } from "react";
import { api } from "../api";

export type Row = Record<string, unknown>;
type Key = "ports" | "blocks" | "connections" | "parameters" | "interfaces";

const LABELS: Record<string, string> = { from: "From (driver)", to: "To (receiver)", signals: "Width", block: "Block (empty = this module)", copies: "Copies", sideband: "Sideband (name:width)", module: "Module", color: "Colour in diagram" };
const HELP: Record<Key, string> = {
  ports: "The pins of the block you are specifying.",
  blocks: "The sub-blocks inside it. New: type a name; its pins come from the connections. From RTL: pick a module of the compiled design; its real pins are filled in.",
  parameters: "Configuration values of this module or of a block. Type is the Verilog type, e.g. int, bit [3:0] or string (may stay empty). Value is its default, e.g. 16.",
  interfaces: "A whole bus in one row (AXI3, AXI4, AXI4-Lite, AHB, APB); its signals are generated. Block empty = a bus of this module. Addr, data, id are widths (empty = 32, 32, 4). Sideband adds signals, e.g. awuser:8, ruser:4:s2m (s2m = slave to master); list the same ones on both ends. Connect master to slave with one Connections row, e.g. gpc.m_axi \u2192 msys.s_axi.",
  connections: "One row per wire: where the signal starts, and where it goes. Use a port name, a block name or block.pin (e.g. clk \u2192 gpc.clk). Width is only needed between two blocks.",
};
type Lists = Record<Key, Row[]> & { version: string };

const TABLES: { key: Key; title: string; columns: string[]; row: Row }[] = [
  { key: "ports", title: "Ports", columns: ["name", "direction", "width", "description"], row: { direction: "input", width: "1", state: "planned" } },
  { key: "blocks", title: "Blocks", columns: ["name", "module", "copies", "color"], row: { copies: 1, state: "planned", review: "ok" } },
  { key: "interfaces", title: "Interfaces", columns: ["block", "name", "protocol", "role", "addr", "data", "id", "sideband"], row: { protocol: "AXI4", role: "master", addr: "40", data: "128", id: "4" } },
  { key: "connections", title: "Connections", columns: ["from", "to", "signals"], row: {} },
  { key: "parameters", title: "Parameters", columns: ["block", "name", "type", "value", "description"], row: {} },
];

export function SpecTables({ ip, onDirty, onMessage, onSaved }: {
  ip: string; onSaved: () => void; onDirty: (dirty: boolean) => void; onMessage: (lines: string[]) => void;
}) {
  const [lists, setLists] = useState<Lists | null>(null);
  const [dirty, setDirty] = useState(false);
  const [source, setSource] = useState("");
  const [pin, setPin] = useState("");
  const [modules, setModules] = useState<string[]>([]);
  const [module, setModule] = useState("");
  const [proposals, setProposals] = useState<{ row: Row; on: boolean }[]>([]);
  useEffect(() => { api.specRtlModules().then((r) => setModules(r.modules)).catch(say); }, []);
  const mark = (value: boolean) => { setDirty(value); onDirty(value); };
  const say = (e: unknown) => onMessage([e instanceof Error ? e.message : String(e)]);
  const load = () => api.specLists(ip).then((r) => { setLists(r); mark(false); }).catch(say);
  useEffect(() => { load(); return () => onDirty(false); }, [ip]);
  if (!lists) return null;

  const change = (key: Key, rows: Row[]) => { setLists({ ...lists, [key]: rows }); mark(true); };
  const text = (v: unknown) => String(v ?? "").trim();
  const ports = new Map(lists.ports.map((r) => [text(r.name), text(r.direction) || "input"]));
  const blocks = lists.blocks.map((r) => text(r.name)).filter(Boolean);
  const rtl = lists.blocks.flatMap((b) => ((b.pins as Row[] | undefined) ?? []).map((p) => ({ end: `${text(b.name)}.${text(p.name)}`, direction: text(p.direction) })));
  const addRtl = async () => {
    try {
      const { pins: found, bus, params } = await api.specRtlPins(module);
      const used = new Set(names);
      let name = `u_${module}`;
      for (let n = 2; used.has(name); n++) name = `u_${module}_${n}`;
      change("blocks", [...lists.blocks, { name, module, copies: 1, state: "real", review: "ok", source: "rtl", pins: found, bus, params }]);
      onMessage([`Added ${name} with ${found.length} pins from the RTL; interfaces: ${bus.map((b) => `${String(b.name)} (${String(b.protocol)} ${String(b.role)})`).join(", ") || "none detected"}. Save the tables to keep it.`]);
    } catch (e) { say(e); }
  };
  const names = [...lists.ports, ...lists.blocks].map((r) => text(r.name));
  const pins = lists.connections.flatMap((c) => [text(c.from), text(c.to)]).filter((x) => x.includes("."));
  const fromRtl = lists.blocks.flatMap((b) => ((b.bus as Row[] | undefined) ?? []).map((r): Row => ({ ...r, block: b.name })));
  const buses = [...lists.interfaces, ...fromRtl].filter((r) => text(r.name)).map((r) => {
    const end = text(r.block) ? `${text(r.block)}.${text(r.name)}` : text(r.name);
    return { end, protocol: text(r.protocol), widths: `${text(r.addr) || "32"}/${text(r.data) || "32"}/${["AXI3", "AXI4"].includes(text(r.protocol)) ? text(r.id) || "4" : ""}/${text(r.sideband)}`, drives: (text(r.role) === "master") === !!text(r.block) };
  });
  const busEnds = new Set(buses.map((b) => b.end));
  const propose = () => {
    const taken = new Set(lists.connections.flatMap((c) => [text(c.from), text(c.to)]));
    const added: Row[] = [];
    for (const from of buses.filter((b) => b.drives && !taken.has(b.end))) {
      const to = buses.find((b) => !b.drives && !taken.has(b.end) && b.protocol === from.protocol && b.widths === from.widths && b.end.split(".")[0] !== from.end.split(".")[0]);
      if (to) { added.push({ from: from.end, to: to.end }); taken.add(to.end); }
    }
    setProposals(added.map((row) => ({ row, on: true })));
    onMessage([added.length ? `${added.length} proposals (same protocol and widths, paired in table order): tick the ones you want.` : "No free master and slave with the same protocol and widths."]);
  };
  const ends = (not: string) => [...new Set([...[...ports].filter(([n, d]) => n && d !== not).map(([n]) => n), ...blocks,
    ...buses.filter((b) => b.drives === (not === "output")).map((b) => b.end),
    ...rtl.filter((p) => p.direction !== (not === "output" ? "input" : "output")).map((p) => p.end),
    ...blocks.flatMap((b) => [...ports.keys()].filter(Boolean).map((n) => `${b}.${n}`)), ...pins])];
  // shown beside each suggestion, so "blocka." lists what that block has
  const about = (end: string) => {
    const bus = buses.find((b) => b.end === end);
    if (bus) return `${bus.protocol} interface`;
    const pinned = lists.blocks.flatMap((b) => rows(b, "pins").map((p) => ({ end: `${text(b.name)}.${text(p.name)}`, p }))).find((x) => x.end === end);
    if (pinned) return `${text(pinned.p.direction)} ${text(pinned.p.width)} bit, RTL pin`;
    if (ports.has(end)) return `${ports.get(end)} port`;
    return blocks.includes(end) ? "block" : "pin";
  };
  const problem = (c: Row) => {
    const from = text(c.from), to = text(c.to), width = text(c.signals);
    if (!from || !to) return "fill From and To";
    if (busEnds.has(from) || busEnds.has(to)) return busEnds.has(from) && busEnds.has(to) ? "" : "an interface connects to an interface only";
    for (const end of [from, to]) {
      const [name, p] = end.split(".");
      if (p !== undefined ? !blocks.includes(name) : !blocks.includes(name) && !ports.has(name)) return `no ${p !== undefined ? "block" : "port or block"} named ${name}`;
    }
    if (ports.get(from) === "output") return `${from} is an output: it can only be in To`;
    if (ports.get(to) === "input") return `${to} is an input: it can only be in From`;
    return width && !/^[1-9]\d*$/.test(width) ? "Width is a number, or empty" : "";
  };
  const connectAll = () => {
    const from = source.trim(), name = pin.trim() || from.split(".").pop();
    const added = blocks.filter((b) => b !== from.split(".")[0] && !lists.connections.some((c) => text(c.to) === `${b}.${name}`))
      .map((b) => ({ from, to: `${b}.${name}` }));
    change("connections", [...lists.connections, ...added]);
    onMessage([added.length ? `Added ${added.length} rows. Check them, then save.` : "Every block already has that pin connected."]);
  };
  const rows = (b: Row, key: string) => (b[key] as Row[] | undefined) ?? [];
  const paramsOf = (block: string) => lists.blocks.filter((b) => !block || text(b.name) === block).flatMap((b) => rows(b, "params"));
  const knownPins = lists.blocks.flatMap((b) => rows(b, "pins"));
  // what follows from the value just typed: only empty or default cells are filled
  const complete = (key: Key, row: Row, column: string): Row => {
    if (key === "parameters" && column === "name") {
      const known = paramsOf(text(row.block)).find((p) => text(p.name) === text(row.name));
      if (known) return { ...row, type: text(row.type) || known.type, value: text(row.value) || known.value };
    }
    if (key === "ports" && column === "name") {
      const known = knownPins.find((p) => text(p.name) === text(row.name));
      if (known) return { ...row, direction: known.direction, width: known.width };
    }
    if (key === "interfaces" && (column === "protocol" || column === "role" || column === "block")) {
      const auto = !text(row.name) || /^[ms]_(axi|ahb|apb)\d*$/.test(text(row.name));
      const stem = `${text(row.role) === "slave" ? "s" : "m"}_${text(row.protocol).slice(0, 3).toLowerCase()}`;
      const used = new Set(lists.interfaces.filter((x) => x !== row && text(x.block) === text(row.block)).map((x) => text(x.name)));
      let name = stem;
      for (let n = 2; used.has(name); n++) name = `${stem}${n}`;
      const next: Row = auto ? { ...row, name } : { ...row };
      const same = column === "protocol" && [...lists.interfaces, ...fromRtl].find((x) => x !== row && text(x.protocol) === text(row.protocol));
      if (same) for (const k of ["addr", "data", "id"]) if (same[k]) next[k] = String(same[k]);
      return next;
    }
    return row;
  };
  const proposePins = () => {
    const taken = new Set(lists.connections.map((c) => text(c.to)));
    const added: Row[] = [];
    for (const b of lists.blocks) {
      for (const p of rows(b, "pins")) {
        const name = text(p.name), end = `${text(b.name)}.${name}`, side = ports.get(name);
        if (side === "input" && text(p.direction) === "input" && !taken.has(end)) added.push({ from: name, to: end });
        if (side === "output" && text(p.direction) === "output" && !taken.has(name)) { added.push({ from: end, to: name }); taken.add(name); }
      }
    }
    setProposals(added.map((row) => ({ row, on: true })));
    onMessage([added.length ? `${added.length} proposals: tick the ones you want.` : "No unconnected RTL pin has the name of a port."]);
  };
  const save = async () => {
    try {
      const r = await api.specSaveLists(ip, lists);
      setLists({ ...lists, version: r.version });
      mark(false);
      onMessage(["Saved the tables"]);
      onSaved();
    } catch (e) { say(e); }
  };

  return (
    <div data-testid="spec-tables" style={{ marginTop: 8, fontSize: 12 }}>
      <datalist id="spec-pins">{[...new Set(knownPins.map((p) => text(p.name)))].filter((n) => !ports.has(n)).map((n) => <option key={n} value={n} />)}</datalist>
      <datalist id="spec-blocks">{blocks.map((n) => <option key={n} value={n} />)}</datalist>
      <datalist id="spec-types">{["int", "integer", "bit", "logic [7:0]", "string", "real"].map((n) => <option key={n} value={n} />)}</datalist>
      <datalist id="spec-from">{ends("output").map((n) => <option key={n} value={n} label={about(n)} />)}</datalist>
      <datalist id="spec-to">{ends("input").map((n) => <option key={n} value={n} label={about(n)} />)}</datalist>
      {TABLES.map(({ key, title, columns, row }) => (
        <div key={key} data-testid={`spec-table-${key}`} style={{ marginBottom: 12 }}>
          <b>{title}</b>
          <div style={{ color: "#64748b" }}>{HELP[key]}</div>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead><tr>{columns.map((c) => <th key={c} style={{ textAlign: "left" }}>{LABELS[c] ?? c}</th>)}<th /></tr></thead>
            <tbody>
              {lists[key].map((r, i) => {
                const set = (column: string, value: string) => change(key, lists[key].map((x, j) => (j === i ? complete(key, Object.assign(x, { [column]: value }), column) : x)));
                return (
                  <tr key={i}>
                    {columns.map((c) => (
                      <td key={c}>
                        {c === "direction" ? (
                          <select aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "input")} onChange={(e) => set(c, e.target.value)}>
                            {["input", "output", "inout"].map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : c === "protocol" || c === "role" ? (
                          <select aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} onChange={(e) => set(c, e.target.value)}>
                            {(c === "role" ? ["master", "slave"] : ["AXI3", "AXI4", "AXI4-Lite", "AHB", "APB"]).map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : c === "color" ? (
                          <select aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} onChange={(e) => set(c, e.target.value)}>
                            <option value="">automatic</option>
                            {["blue", "green", "orange", "purple", "red", "yellow", "gray"].map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : (
                          <>{c === "name" && key === "parameters" && <datalist id={`spec-param-${i}`}>{paramsOf(text(r.block)).map((p, n) => <option key={n} value={text(p.name)} />)}</datalist>}
                          <input aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} list={c === "from" || c === "to" ? `spec-${c}` : c === "block" ? "spec-blocks" : c === "type" ? "spec-types" : c === "name" && key === "parameters" ? `spec-param-${i}` : c === "name" && key === "ports" ? "spec-pins" : undefined}
                                 onChange={(e) => set(c, e.target.value)} style={{ width: "100%" }} /></>
                        )}
                      </td>
                    ))}
                    <td><button title="Delete row" onClick={() => change(key, lists[key].filter((_x, j) => j !== i))}>{"\u00d7"}</button></td>
                    {key === "connections" && problem(r) && <td role="alert" style={{ color: "#b45309" }}>{problem(r)}</td>}
                  </tr>
                );
              })}
              {key === "interfaces" && fromRtl.map((r, i) => (
                <tr key={`rtl-${i}`} data-testid="spec-rtl-interface" style={{ color: "#64748b" }} title="Detected on the RTL module; read only here">
                  {columns.map((c) => <td key={c}>{String(r[c] ?? "")}</td>)}<td>from RTL</td>
                </tr>
              ))}
            </tbody>
          </table>
          {key === "connections" && proposals.length > 0 && (
            <div data-testid="spec-proposals" style={{ border: "1px solid #cbd5e1", padding: 6, margin: "6px 0" }}>
              {proposals.map((p, i) => (
                <label key={i} style={{ display: "block" }}>
                  <input type="checkbox" checked={p.on} onChange={(e) => setProposals(proposals.map((x, j) => (j === i ? { ...x, on: e.target.checked } : x)))} />
                  {` ${text(p.row.from)} \u2192 ${text(p.row.to)}`}
                </label>
              ))}
              <button disabled={!proposals.some((p) => p.on)} onClick={() => { change("connections", [...lists.connections, ...proposals.filter((p) => p.on).map((p) => p.row)]); setProposals([]); }}>Add ticked rows</button>
              <button onClick={() => setProposals([])} style={{ marginLeft: 6 }}>Discard</button>
            </div>
          )}
          <button onClick={() => change(key, [...lists[key], { ...row }])}>+ Add row</button>
          {key === "blocks" && (
            <span style={{ marginLeft: 12 }}>
              <select aria-label="RTL module" value={module} onChange={(e) => setModule(e.target.value)}>
                <option value="">{modules.length ? "module from the design..." : "no compiled design"}</option>
                {modules.map((m) => <option key={m}>{m}</option>)}
              </select>
              <button disabled={!module} onClick={addRtl} style={{ marginLeft: 6 }}>Add from existing RTL</button>
            </span>
          )}
          {key === "connections" && knownPins.length > 0 && <button onClick={proposePins} style={{ marginLeft: 8 }}>Propose pin connections</button>}
          {key === "connections" && buses.length > 0 && <button onClick={propose} style={{ marginLeft: 8 }}>Propose interface connections</button>}
          {key === "connections" && (
            <div data-testid="spec-bulk" style={{ marginTop: 6, display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <span>Connect</span>
              <input aria-label="Bulk source" list="spec-from" placeholder="source, e.g. clk" value={source} onChange={(e) => setSource(e.target.value)} />
              <span>to pin</span>
              <input aria-label="Bulk pin" placeholder={source.split(".").pop() || "same name"} value={pin} onChange={(e) => setPin(e.target.value)} />
              <button disabled={!source.trim() || !blocks.length} onClick={connectAll}>of every block</button>
            </div>
          )}
        </div>
      ))}
      <button disabled={!dirty} onClick={save} data-testid="spec-tables-save">Save tables</button>
      <button disabled={!dirty} onClick={load} style={{ marginLeft: 8 }}>Cancel changes</button>
      {dirty && <span style={{ marginLeft: 8 }}>not saved</span>}
    </div>
  );
}