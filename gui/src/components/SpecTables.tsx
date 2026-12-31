/** Tables for the ports, blocks and connections of a draft spec (spec.yaml), so nothing has to be typed as YAML. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { SpecBlockPins } from "./SpecBlockPins";

export type Row = Record<string, unknown>;
type Key = "ports" | "blocks" | "connections" | "parameters" | "interfaces" | "outer" | "outer_links";

const LABELS: Record<string, string> = { from: "From (driver)", to: "To (receiver)", signals: "Width", block: "Block (empty = this module)", copies: "Copies", sideband: "Sideband (name:width)", outer: "Outer block", port: "Port or interface of this design", label: "What goes over it", prefix: "Signal prefix (empty = name_)", module: "Module", color: "Colour in diagram" };
const HELP: Record<Key, string> = {
  ports: "The pins of the block you are specifying.",
  blocks: "The sub-blocks inside it. New: type a name; its pins come from the connections. From RTL: pick a module of the compiled design; its real pins are filled in.",
  parameters: "Configuration values of this module or of a block. Type is the Verilog type, e.g. int, bit [3:0] or string (may stay empty). Value is its default, e.g. 16.",
  interfaces: "A whole bus in one row (AXI3, AXI4, AXI4-Lite, AHB, APB); its signals are generated. Block empty = a bus of this module. Addr, data, id are widths (empty = 32, 32, 4). Sideband adds signals, e.g. awuser:8, ruser:4:s2m (s2m = slave to master); list the same ones on both ends. Connect master to slave with one Connections row, e.g. gpc.m_axi \u2192 msys.s_axi.",
  outer: "Blocks around this design, not part of it (a host CPU, a memory, a board part). They appear in the System context diagram.",
  outer_links: "Which port or interface of this design talks to which outer block, seen from this design: into it, out of it, or both.",
  connections: "One row per wire: where the signal starts, and where it goes. Use a port name, a block name or block.pin (e.g. clk \u2192 gpc.clk). Width is only needed between two blocks.",
};
type Lists = Record<Key, Row[]> & { version: string };

const TABLES: { key: Key; title: string; columns: string[]; row: Row }[] = [
  { key: "ports", title: "Ports", columns: ["name", "direction", "width", "description"], row: { direction: "input", width: "1", state: "planned" } },
  { key: "blocks", title: "Blocks", columns: ["name", "module", "copies", "color"], row: { copies: 1, state: "planned", review: "ok" } },
  { key: "interfaces", title: "Interfaces", columns: ["block", "name", "protocol", "role", "addr", "data", "id", "sideband", "prefix"], row: { protocol: "AXI4", role: "master", addr: "40", data: "128", id: "4" } },
  { key: "connections", title: "Connections", columns: ["from", "to", "signals"], row: {} },
  { key: "parameters", title: "Parameters", columns: ["block", "name", "type", "value", "description"], row: {} },
  { key: "outer", title: "Outer blocks (outside this design)", columns: ["name", "description"], row: {} },
  { key: "outer_links", title: "Connections to outer blocks", columns: ["outer", "port", "direction", "label"], row: { direction: "in" } },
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
  const [ips, setIps] = useState<Row[]>([]);
  const [ipPick, setIpPick] = useState("");
  useEffect(() => { api.specIpBlocks().then((r) => setIps(r.blocks)).catch(() => setIps([])); }, []);
  const [found, setFound] = useState<{ on: boolean; label: string; block?: string; row?: Row; link?: { from: string; to: string; replaces: [string, string][] } }[]>([]);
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
  // buses seen in the blocks' pins and wiring: added only when ticked
  const findBuses = async () => {
    try {
      const r = await api.specFindInterfaces({ blocks: lists.blocks, interfaces: lists.interfaces, connections: lists.connections });
      setFound([...r.interfaces.map((x) => ({ on: true, label: `${x.block}.${x.row.name}: ${x.row.protocol} ${x.row.role}`, block: x.block, row: x.row })),
        ...r.connections.map((x) => ({ on: true, label: `${x.from} \u2192 ${x.to}: ${x.protocol}, replaces ${x.replaces.length} single wire(s)`, link: x }))]);
      if (!r.interfaces.length && !r.connections.length) onMessage(["No new interface found. Pins need a common prefix (e.g. m_axi_) with the protocol's signal names."]);
    } catch (e) { say(e); }
  };
  const addBuses = () => {
    const chosen = found.filter((x) => x.on);
    const rowsFor = new Map<string, Row[]>();
    for (const x of chosen) if (x.row) rowsFor.set(x.block!, [...(rowsFor.get(x.block!) ?? []), x.row]);
    const links = chosen.flatMap((x) => (x.link ? [x.link] : []));
    const gone = new Set(links.flatMap((l) => l.replaces.map(([a, b]) => `${a}>${b}`)));
    setLists({ ...lists,
      blocks: lists.blocks.map((b) => (rowsFor.has(text(b.name)) ? { ...b, bus: [...((b.bus as Row[] | undefined) ?? []), ...rowsFor.get(text(b.name))!] } : b)),
      connections: [...lists.connections.filter((c) => !gone.has(`${text(c.from)}>${text(c.to)}`)), ...links.map((l) => ({ from: l.from, to: l.to }))] });
    mark(true);
    setFound([]);
    onMessage([`Added ${chosen.length} item(s). A block that is typed by hand or from IO Studio now counts as having these interfaces. Save to keep them.`]);
  };
  const addIp = () => {
    const found = ips.find((b) => text(b.ip) === ipPick);
    if (!found) return;
    let name = text(found.name);
    for (let n = 2; names.includes(name); n++) name = `${text(found.name)}_${n}`;
    change("blocks", [...lists.blocks, { ...found, name }]);
    onMessage([`Added ${name} from the IP catalog${found.ip_spec ? ", with the IP's spec" : " (the IP has no spec beside its ip.yaml)"}. Save the tables to keep it.`]);
  };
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
  const complete = (key: Key, row: Row, column: string, at: number): Row => {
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
      const used = new Set(lists.interfaces.filter((x, n) => n !== at && text(x.block) === text(row.block)).map((x) => text(x.name)));
      let name = stem;
      for (let n = 2; used.has(name); n++) name = `${stem}${n}`;
      const next: Row = auto ? { ...row, name } : { ...row };
      const same = column === "protocol" && [...lists.interfaces, ...fromRtl].find((x, n) => n !== at && text(x.protocol) === text(row.protocol));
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
      <datalist id="spec-outer">{(lists.outer ?? []).map((o) => <option key={text(o.name)} value={text(o.name)} />)}</datalist>
      <datalist id="spec-top-ports">{lists.ports.map((o) => <option key={text(o.name)} value={text(o.name)} />)}</datalist>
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
                const set = (column: string, value: string) => change(key, lists[key].map((x, j) => (j === i ? complete(key, { ...x, [column]: value }, column, j) : x)));
                return (
                  <tr key={i}>
                    {columns.map((c) => (
                      <td key={c}>
                        {c === "direction" && key !== "outer_links" ? (
                          <select title="Direction of the port" aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "input")} onChange={(e) => set(c, e.target.value)}>
                            {["input", "output", "inout"].map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : c === "protocol" || c === "role" ? (
                          <select title="Master or slave, or the bus protocol" aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} onChange={(e) => set(c, e.target.value)}>
                            {(c === "role" ? ["master", "slave"] : ["AXI3", "AXI4", "AXI4-Lite", "AXI4-Stream", "AHB", "APB"]).map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : c === "direction" && key === "outer_links" ? (
                          <select aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "in")} onChange={(e) => set(c, e.target.value)} title="Seen from this design">
                            <option value="in">into this design</option><option value="out">out of this design</option><option value="both">both ways</option>
                          </select>
                        ) : c === "color" ? (
                          <select title="Colour of the block in the diagram; automatic picks one by its function" aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} onChange={(e) => set(c, e.target.value)}>
                            <option value="">automatic</option>
                            {["blue", "green", "orange", "purple", "red", "yellow", "gray"].map((d) => <option key={d}>{d}</option>)}
                          </select>
                        ) : (
                          <>{c === "name" && key === "parameters" && <datalist id={`spec-param-${i}`}>{paramsOf(text(r.block)).map((p, n) => <option key={n} value={text(p.name)} />)}</datalist>}
                          <input title="Value of this cell; suggestions appear while you type" aria-label={`${title} ${i + 1} ${c}`} value={String(r[c] ?? "")} list={c === "outer" ? "spec-outer" : c === "port" ? "spec-top-ports" : c === "from" || c === "to" ? `spec-${c}` : c === "block" ? "spec-blocks" : c === "type" ? "spec-types" : c === "name" && key === "parameters" ? `spec-param-${i}` : c === "name" && key === "ports" ? "spec-pins" : undefined}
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
                  <input title="Tick to add this row" type="checkbox" checked={p.on} onChange={(e) => setProposals(proposals.map((x, j) => (j === i ? { ...x, on: e.target.checked } : x)))} />
                  {` ${text(p.row.from)} \u2192 ${text(p.row.to)}`}
                </label>
              ))}
              <button title="Add the ticked rows to the table" disabled={!proposals.some((p) => p.on)} onClick={() => { change("connections", [...lists.connections, ...proposals.filter((p) => p.on).map((p) => p.row)]); setProposals([]); }}>Add ticked rows</button>
              <button title="Drop the proposals" onClick={() => setProposals([])} style={{ marginLeft: 6 }}>Discard</button>
            </div>
          )}
          <button title="Add an empty row" onClick={() => change(key, [...lists[key], { ...row }])}>+ Add row</button>
          {key === "blocks" && (
            <span style={{ marginLeft: 12 }}>
              <span style={{ display: "inline-block", border: "2px solid #2563eb", background: "#dbeafe", color: "#1e3a8a", borderRadius: 6, padding: 4, marginRight: 12 }}><b>From this design: </b><select title="RTL module of the compiled design to add as a block" aria-label="RTL module" value={module} onChange={(e) => setModule(e.target.value)}>
                <option value="">{modules.length ? "module from the design..." : "no compiled design"}</option>
                {modules.map((m) => <option key={m}>{m}</option>)}
              </select>
              <button title="Add the chosen module as a block with its real pins" disabled={!module} onClick={addRtl} style={{ marginLeft: 6, background: "#2563eb", borderColor: "#2563eb", color: "#fff" }}>Add from existing RTL</button></span>
              {ips.length > 0 && <span data-testid="spec-ip-add" style={{ display: "inline-block", border: "2px solid #7c3aed", background: "#ede9fe", color: "#4c1d95", borderRadius: 6, padding: 4 }}><b>From the IP library: </b><select aria-label="Catalog IP" value={ipPick} onChange={(e) => setIpPick(e.target.value)} title="An IP of the catalog, with its ports, interfaces, parameters and spec">
                <option value="">catalog IP...</option>{ips.map((b) => <option key={text(b.ip)}>{text(b.ip)}</option>)}</select>
                <button style={{ marginLeft: 6, background: "#7c3aed", borderColor: "#7c3aed", color: "#fff" }} disabled={!ipPick} onClick={addIp} title="Add this IP as a block">Add from IP catalog</button></span>}
            </span>
          )}
          {key === "blocks" && <SpecBlockPins blocks={lists.blocks} modules={modules} ips={ips} onChange={(next) => change("blocks", next)} onMessage={onMessage} />}
          {key === "interfaces" && (
            <span style={{ marginLeft: 12 }}>
              <button data-testid="spec-find-buses" onClick={findBuses} title="Group the pins of the blocks (from RTL, typed, or copied from IO Studio) into buses, using their wiring">Find interfaces from pins and wiring</button>
              {found.length > 0 && (
                <div data-testid="spec-found-buses" style={{ border: "1px solid #64748b", padding: 6, marginTop: 4 }}>
                  {found.map((x, i) => <label key={x.label} style={{ display: "block" }}><input title="Tick to add this item" type="checkbox" checked={x.on} onChange={(e) => setFound(found.map((y, j) => (j === i ? { ...y, on: e.target.checked } : y)))} /> {x.label}</label>)}
                  <button title="Add the ticked items to the tables" disabled={!found.some((x) => x.on)} onClick={addBuses}>Add ticked</button>
                  <button title="Drop the proposals" onClick={() => setFound([])}>Discard</button>
                </div>
              )}
            </span>
          )}
          {key === "connections" && knownPins.length > 0 && <button title="Propose connections from the real pins of blocks taken from RTL" onClick={proposePins} style={{ marginLeft: 8 }}>Propose pin connections</button>}
          {key === "connections" && buses.length > 0 && <button title="Propose connections between master and slave interfaces" onClick={propose} style={{ marginLeft: 8 }}>Propose interface connections</button>}
          {key === "connections" && (
            <div data-testid="spec-bulk" style={{ marginTop: 6, display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <span>Connect</span>
              <input title="Source to connect to many blocks, e.g. clk" aria-label="Bulk source" list="spec-from" placeholder="source, e.g. clk" value={source} onChange={(e) => setSource(e.target.value)} />
              <span>to pin</span>
              <input title="Pin name on each block; empty = the same name as the source" aria-label="Bulk pin" placeholder={source.split(".").pop() || "same name"} value={pin} onChange={(e) => setPin(e.target.value)} />
              <button title="Connect the source to that pin of every block" disabled={!source.trim() || !blocks.length} onClick={connectAll}>of every block</button>
            </div>
          )}
        </div>
      ))}
      <button title="Write the tables to spec.yaml" disabled={!dirty} onClick={save} data-testid="spec-tables-save">Save tables</button>
      <button title="Drop unsaved changes and reload the tables" disabled={!dirty} onClick={load} style={{ marginLeft: 8 }}>Cancel changes</button>
      {dirty && <span style={{ marginLeft: 8 }}>not saved</span>}
    </div>
  );
}