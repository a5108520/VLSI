/** Editing inside the Connectivity table. Nothing is written here: the changes go to the Edit tab, where they are
 *  previewed, validated and shown as an RTL diff before they can be applied. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { anyMatcher, patternError, PATTERN_HELP } from "../pattern";
import { describe, type Op } from "./ChangeSet";
import type { EditSpec } from "./SchematicEdit";

export function useConnEdit(path: string, onEdit: ((spec: EditSpec) => void) | undefined) {
  const [connected, setConnected] = useState<Record<string, boolean>>({});   // input ports that can be edited
  const [drivers, setDrivers] = useState<{ value: string; label: string }[]>([]);
  const [instances, setInstances] = useState<string[]>([]);
  const [changes, setChanges] = useState<Record<string, string | null>>({});   // port -> new source; null = disconnect
  const [outs, setOuts] = useState<Record<string, boolean>>({});   // output ports -> connected
  const [now, setNow] = useState<Record<string, string>>({});
  const [sinks, setSinks] = useState<{ value: string; label: string }[]>([]);
  const [proposals, setProposals] = useState<{ label: string; ops: Op[]; on: boolean }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [other, setOther] = useState("");
  const [portPat, setPortPat] = useState("");

  useEffect(() => {
    setConnected({}); setChanges({}); setDrivers([]); setOuts({}); setSinks([]); setProposals(null); setNote("");
    let current = true;
    (async () => {
      const all = (await api.hierarchy(undefined, 6)).map((x) => x.path);
      if (current) setInstances(all);
      const d = await api.instance(path);
      if (!onEdit || d.is_top) return;
      const mine = d.port_groups.flatMap((g) => g.ports);
      const inputs = mine.filter((p) => p.direction === "input"), outputs = mine.filter((p) => p.direction === "output");
      if (current) { setConnected(Object.fromEntries(inputs.map((p) => [p.name, p.connected]))); setOuts(Object.fromEntries(outputs.map((p) => [p.name, p.connected]))); setNow(Object.fromEntries(mine.map((p) => [p.name, p.expression ?? ""]))); }
      const parent = path.slice(0, path.lastIndexOf("."));
      const found: { value: string; label: string }[] = [];
      const up = await api.instance(parent);
      for (const p of up.port_groups.flatMap((g) => g.ports)) if (p.direction !== "output") found.push({ value: `${parent}.${p.name}`, label: `port of ${up.definition}, ${p.width ?? "?"} bit` });
      for (const sibling of all.filter((x) => x.startsWith(`${parent}.`) && x !== path && !x.slice(parent.length + 1).includes("."))) {
        const s = await api.instance(sibling);
        for (const p of s.port_groups.flatMap((g) => g.ports)) if (p.direction === "output" && p.expression && /^[A-Za-z_]\w*$/.test(p.expression)) found.push({ value: `${parent}.${p.expression}`, label: `net driven by ${s.name}.${p.name}, ${p.width ?? "?"} bit` });
      }
      const takers = up.port_groups.flatMap((g) => g.ports).filter((p) => p.direction === "output").map((p) => ({ value: `${parent}.${p.name}`, label: `output port of ${up.definition}, ${p.width ?? "?"} bit` }));
      if (current) { setDrivers(found); setSinks(takers); }
    })().catch(() => {});
    return () => { current = false; };
  }, [path, !onEdit]);

  const set = (port: string, value: string | null | undefined) => setChanges((old) => {
    const next = { ...old };
    if (value === undefined || value === "") delete next[port]; else next[port] = value;
    return next;
  });
  const review = () => {
    const ops: Op[] = Object.entries(changes).map(([port, source]) => {
      const destination = `${path}.${port}`;
      if (source === null) return { operation: "disconnect", port: destination } as Op;
      const used = port in outs ? outs[port] : connected[port];
      return (used ? { operation: "reconnect", source: source.trim(), destination }
        : { operation: "connect", source: source.trim(), destination, strategy: port in outs ? "SAME_SCOPE" : "PROMOTE_THROUGH_PORTS" }) as Op;
    });
    onEdit?.({ title: `Change ${ops.length} connection(s) of ${path}`,
      lines: Object.entries(changes).map(([k, v]) => `${k}: ${now[k] || "unconnected"} \u2192 ${v === null ? "disconnected" : v}`), build: () => ops });
  };

  const parent = path.slice(0, path.lastIndexOf("."));
  const isSibling = (x: string) => x !== path && x.startsWith(`${parent}.`) && !x.slice(parent.length + 1).includes(".");
  // unconnected pins matched with a sibling pin (or parent port) of the same name, or with a sibling's opposite bus
  const propose = async (by: "name" | "protocol") => {
    setBusy(true); setNote(""); setProposals(null);
    try {
      const wanted = other.trim();
      const match = anyMatcher(portPat), peerMatch = anyMatcher(wanted);
      const mine = (await api.instance(path)).port_groups.flatMap((g) => g.ports).filter((p) => match([p.name]));
      const peers = instances.filter((x) => isSibling(x) && (!wanted || x === wanted || peerMatch([x.slice(parent.length + 1), x])));
      const up = (await api.instance(parent)).port_groups.flatMap((g) => g.ports);
      const found: { label: string; ops: Op[]; on: boolean }[] = [];
      const taken = new Set<string>();
      const short = (p: string) => p.slice(parent.length + 1) || p;
      const wire = async (from: string, to: string) => {
        if (taken.has(to)) return;
        const r = await api.propose({ from_pin: from, to_pin: to, scope: parent });
        if (r.needs_bits) return;   // different widths: never guessed
        taken.add(to);
        const ops = r.operations as Op[];
        found.push({ label: `${short(from)} \u2192 ${short(to)}: ${ops.map(describe).join("; ")}`, ops, on: true });
      };
      for (const peerPath of peers) {
        const theirs = (await api.instance(peerPath)).port_groups.flatMap((g) => g.ports);
        // m_axi_awaddr pairs with s_axi_awaddr: the same signal after the bus prefix
        const bus = (n: string) => /^[ms]_(axi|ahb|apb)_(\w+)$/.exec(n);
        for (const p of mine) {
          const a = bus(p.name);
          const q = theirs.find((x) => x.direction !== p.direction && x.width === p.width
            && (by === "name" ? x.name === p.name : !!a && bus(x.name)?.[1] === a[1] && bus(x.name)?.[2] === a[2]));
          if (!q) continue;
          if (p.direction === "input" && !p.connected) await wire(`${peerPath}.${q.name}`, `${path}.${p.name}`);
          if (p.direction === "output" && !q.connected) await wire(`${path}.${p.name}`, `${peerPath}.${q.name}`);
        }
      }
      if (by === "name") {
        for (const p of mine.filter((x) => !x.connected && x.direction === "input")) {
          if (up.some((x) => x.name === p.name && x.direction === "input" && x.width === p.width)) await wire(`${parent}.${p.name}`, `${path}.${p.name}`);
        }
      }
      setProposals(found);
      setNote(found.length ? "" : `No proposal: nothing unconnected matches by ${by === "name" ? "name" : "interface"}.`);
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const reviewProposals = () => {
    const chosen = (proposals ?? []).filter((x) => x.on);
    onEdit?.({ title: `Connect ${chosen.length} proposed wire(s) of ${path}`, lines: chosen.map((x) => x.label.split(":")[0]), build: () => [...new Map(chosen.flatMap((x) => x.ops).map((o) => [JSON.stringify(o), o])).values()] });   // one net for an output that feeds several pins
  };
  const count = Object.keys(changes).length;
  const disconnectMatching = () => {
    const match = anyMatcher(portPat);
    const names = [...Object.keys(connected), ...Object.keys(outs)].filter((n) => (connected[n] || outs[n]) && match([n]));
    setChanges((old) => ({ ...old, ...Object.fromEntries(names.map((n) => [n, null])) }));
    setNote(`${names.length} port(s) marked to disconnect.`);
  };
  return {
    instances,
    changed: (port: string) => port in changes,
    /** The input of the Net column, or null when this row cannot be edited (outputs, the top, part of a bus). */
    net: (port: string, shown: string) => (port in connected || port in outs
      ? <input aria-label={`New source ${port}`} list={port in outs ? "ce-sinks" : "ce-drivers"} value={changes[port] ?? ""} placeholder={changes[port] === null ? "(disconnect)" : shown || "unconnected"}
               title={`${port in outs ? "New net, or output port of the parent, that this drives" : "New source of the whole port (all bits)"}. Empty keeps: ${now[port] || "unconnected"}`}
               onChange={(e) => set(port, e.target.value)} style={{ width: "100%", minWidth: 160 }} />
      : null),
    disconnect: (port: string) => (connected[port] || outs[port]
      ? <button title={changes[port] === null ? "Keep the connection" : "Disconnect"} data-testid={`ce-off-${port}`} onClick={() => set(port, changes[port] === null ? undefined : null)}>{changes[port] === null ? "keep" : "\u2702"}</button>
      : null),
    bar: (
      <>
        <datalist id="ce-drivers">{drivers.map((d, i) => <option key={i} value={d.value} label={d.label} />)}</datalist>
        <datalist id="ce-sinks">{sinks.map((d, i) => <option key={i} value={d.value} label={d.label} />)}</datalist>
        {Object.keys(connected).length + Object.keys(outs).length > 0 && (
          <div className="pm-bar" data-testid="ce-propose">
            <span className="muted small">Propose connections with</span>
            <input aria-label="Peer instance" list="ce-instances" placeholder="any sibling; name, u_axi* or re:..." title={patternError(other) ?? PATTERN_HELP} value={other} onChange={(e) => setOther(e.target.value)} />
            <input aria-label="Port pattern" placeholder="only ports, e.g. s_axi_aw* or re:..." value={portPat} onChange={(e) => setPortPat(e.target.value)} title={patternError(portPat) ?? PATTERN_HELP} />
            <button disabled={!portPat.trim() || !!patternError(portPat)} data-testid="ce-off-matching" title="Mark every connected port matching the pattern to be disconnected" onClick={disconnectMatching}>Disconnect matching</button>
            <button disabled={busy} data-testid="ce-by-name" title="Unconnected pins with the same name and width" onClick={() => propose("name")}>By name</button>
            <button disabled={busy} data-testid="ce-by-protocol" title="m_axi_* with s_axi_* (also ahb, apb): same signal and width" onClick={() => propose("protocol")}>By interface</button>
            <span className="muted small" data-testid="ce-note">{busy ? "searching..." : note}</span>
          </div>
        )}
        {proposals && proposals.length > 0 && (
          <div data-testid="ce-proposals" style={{ maxHeight: 180, overflow: "auto", border: "1px solid #64748b", padding: 6 }}>
            {proposals.map((x, i) => (
              <label key={i} className="small" style={{ display: "block" }}>
                <input type="checkbox" checked={x.on} onChange={(e) => setProposals(proposals.map((y, j) => (j === i ? { ...y, on: e.target.checked } : y)))} /> {x.label}
              </label>
            ))}
            <button data-testid="ce-review-proposals" title="Preview and validate the ticked wires; nothing is written yet" disabled={!proposals.some((x) => x.on)} onClick={reviewProposals}>Review ticked</button>
            <button title="Drop the proposals" onClick={() => setProposals(null)}>Discard</button>
          </div>
        )}
        {count > 0 && (
          <div className="pm-bar" data-testid="conn-edit">
            <button data-testid="ce-review" title="Open these changes in the Edit tab: preview, validate and check the RTL diff before applying" onClick={review}>Review {count} change(s)</button>
            <button title="Forget all changes typed in this table" onClick={() => setChanges({})}>Reset</button>
            <span className="muted small">Nothing changes until you check the RTL diff and apply it.</span>
          </div>
        )}
      </>
    ),
  };
}
