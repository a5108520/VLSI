/** Editing inside the Connectivity table. Nothing is written here: the changes go to the Edit tab, where they are
 *  previewed, validated and shown as an RTL diff before they can be applied. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { anyMatcher, patternError, PATTERN_HELP } from "../pattern";
import { describe, type Op } from "./ChangeSet";
import type { EditSpec } from "./SchematicEdit";

// the actions that stand out
const PINK = { background: "#db2777", borderColor: "#db2777", color: "#fff", fontWeight: 600 };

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
  const [splits, setSplits] = useState<Record<string, { hi: number; lo: number; src: string }[]>>({});
  const [sizes, setSizes] = useState<Record<string, number>>({});
  const [portPat, setPortPat] = useState("");
  const [replace, setReplace] = useState(false);

  useEffect(() => {
    setConnected({}); setChanges({}); setDrivers([]); setOuts({}); setSinks([]); setProposals(null); setNote(""); setSplits({});
    let current = true;
    (async () => {
      const all = (await api.hierarchy(undefined, 6)).map((x) => x.path);
      if (current) setInstances(all);
      const d = await api.instance(path);
      if (!onEdit || d.is_top) return;
      const mine = d.port_groups.flatMap((g) => g.ports);
      const inputs = mine.filter((p) => p.direction === "input"), outputs = mine.filter((p) => p.direction === "output");
      if (current) { setConnected(Object.fromEntries(inputs.map((p) => [p.name, p.connected]))); setSizes(Object.fromEntries(mine.map((p) => [p.name, p.width ?? 1]))); setOuts(Object.fromEntries(outputs.map((p) => [p.name, p.connected]))); setNow(Object.fromEntries(mine.map((p) => [p.name, p.expression ?? ""]))); }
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

  // an instance typed in a source / sink field: offer all its pins
  const [typing, setTyping] = useState("");
  const [pinList, setPinList] = useState<{ value: string; label: string; dir: string }[]>([]);
  const [pinNets, setPinNets] = useState<Record<string, { dir: string; net: string | null }>>({});
  const typedInstance = (() => {
    const t = typing.trim();
    const full = instances.filter((x) => t === x || t.startsWith(`${x}.`)).sort((a, b) => b.length - a.length)[0];
    if (full && full.includes(".")) return full;
    const named = instances.filter((x) => x.slice(x.lastIndexOf(".") + 1) === t.split(".")[0]);
    return named.length === 1 ? named[0] : "";
  })();
  useEffect(() => {
    if (!typedInstance || typedInstance === path) { setPinList([]); return; }
    let current = true;
    api.instance(typedInstance).then((d) => {
      if (!current) return;
      const up = typedInstance.slice(0, typedInstance.lastIndexOf("."));
      const all = d.port_groups.flatMap((g) => g.ports).map((p) => {
        const net = p.expression && /^[A-Za-z_]\w*$/.test(p.expression) ? `${up}.${p.expression}` : null;
        return { value: `${typedInstance}.${p.name}`, dir: p.direction, net, label: `${p.direction} ${p.width ?? "?"} bit, ${net ? `net ${p.expression}` : p.connected ? "expression" : "unconnected"}` };
      });
      setPinList(all);
      setPinNets((old) => ({ ...old, ...Object.fromEntries(all.map((x) => [x.value, { dir: x.dir, net: x.net }])) }));
    }).catch(() => setPinList([]));
    return () => { current = false; };
  }, [typedInstance, path]);
  const set = (port: string, value: string | null | undefined) => setChanges((old) => {
    const next = { ...old };
    setTyping(value ?? "");
    if (value === undefined || value === "") delete next[port]; else next[port] = value;
    return next;
  });
  const review = async () => {
    try {
      const ops: Op[] = [];
      const near = (pin: string) => pin.slice(0, pin.lastIndexOf(".")).slice(0, pin.slice(0, pin.lastIndexOf(".")).lastIndexOf(".")) === parent;
      // the net behind a picked pin, inside a split too
      const netOf = (text: string) => {
        const pin = pinNets[text];
        if (!pin) return text;
        if (!pin.net) throw new Error(`${text} has no plain net to take the signal from`);
        return pin.net;
      };
      for (const [port, source] of Object.entries(changes)) {
        const destination = `${path}.${port}`;
        if (source === null) { ops.push({ operation: "disconnect", port: destination } as Op); continue; }
        const picked = pinNets[source.trim()];
        // a pin of a neighbouring instance on the other end of the wire: the wire engine creates or reuses the net
        if (picked && near(source.trim()) && (port in outs ? picked.dir === "input" : picked.dir === "output")) {
          const r = await api.propose(port in outs ? { from_pin: destination, to_pin: source.trim(), scope: parent } : { from_pin: source.trim(), to_pin: destination, scope: parent });
          if (r.needs_bits) throw new Error(`${source} and ${port} have different widths: use split`);
          ops.push(...(r.operations as Op[]));
          continue;
        }
        const from = source.startsWith("{") ? source.replace(/=([^,}]+)/g, (_m, x: string) => `=${netOf(x.trim())}`) : netOf(source.trim());
        const used = port in outs ? outs[port] : connected[port];
        const otherScope = !from.startsWith("{") && instances.includes(from.slice(0, from.lastIndexOf("."))) && from.slice(0, from.lastIndexOf(".")) !== parent;
        if (otherScope && !(port in outs)) ops.push({ operation: "connect", source: from, destination, strategy: "PROMOTE_THROUGH_PORTS", replace_existing: used } as unknown as Op);
        else ops.push((used ? { operation: "reconnect", source: from, destination }
          : { operation: "connect", source: from, destination, strategy: port in outs || from.startsWith("{") ? "SAME_SCOPE" : "PROMOTE_THROUGH_PORTS" }) as Op);
      }
      const unique = [...new Map(ops.map((o) => [JSON.stringify(o), o])).values()];
      onEdit?.({ title: `Change ${Object.keys(changes).length} connection(s) of ${path}`,
        lines: Object.entries(changes).map(([k, v]) => `${k}: ${now[k] || "unconnected"} \u2192 ${v === null ? "disconnected" : v}`), build: () => unique });
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); }
  };

  const parent = path.slice(0, path.lastIndexOf("."));
  const isSibling = (x: string) => x !== path && x.startsWith(`${parent}.`) && !x.slice(parent.length + 1).includes(".");
  // empty: the neighbours. Else the neighbours that match; only when none does, any instance of the design
  const findPeers = (wanted: string) => {
    const peerMatch = anyMatcher(wanted);
    const named = (x: string) => x !== path && (x === wanted || peerMatch([x.slice(x.lastIndexOf(".") + 1), x]));
    const near = instances.filter((x) => isSibling(x) && (!wanted || named(x)));
    return near.length || !wanted ? near : instances.filter((x) => named(x) && !x.startsWith(`${path}.`) && !path.startsWith(`${x}.`) && x.includes("."));
  };
  const searching = () => {
    const wanted = other.trim(), found = findPeers(wanted);
    if (!found.length) return wanted ? `No instance matches "${wanted}".` : `No neighbour in ${parent}: name an instance.`;
    const where = found.every(isSibling) ? `neighbour(s) inside ${parent}` : "instance(s) at another level (no neighbour matches)";
    return `Matches ${found.length} ${where}${found.length > 1 ? "; click one to pick it" : ""}:`;
  };
  // the ports the filter hits, shown before anything is proposed (own ports, and those of the one chosen instance)
  const [peerPorts, setPeerPorts] = useState<{ path: string; names: string[] }>({ path: "", names: [] });
  const found = findPeers(other.trim());
  const only = other.trim() && found.length === 1 ? found[0] : "";
  useEffect(() => {
    if (!only) return;
    let current = true;
    api.instance(only).then((d) => { if (current) setPeerPorts({ path: only, names: d.port_groups.flatMap((g) => g.ports).map((p) => p.name) }); }).catch(() => {});
    return () => { current = false; };
  }, [only]);
  const hits = (who: string, names: string[]) => {
    const match = anyMatcher(portPat), got = names.filter((n) => match([n]));
    return `${who}: ${got.length} of ${names.length}${got.length ? ` (${got.slice(0, 6).join(", ")}${got.length > 6 ? " ..." : ""})` : ""}`;
  };
  // unconnected pins matched with a sibling pin (or parent port) of the same name, or with a sibling's opposite bus
  const propose = async (by: "name" | "protocol") => {
    setBusy(true); setNote(""); setProposals(null);
    try {
      const wanted = other.trim();
      const match = anyMatcher(portPat);
      const mine = (await api.instance(path)).port_groups.flatMap((g) => g.ports);
      const peers = findPeers(wanted);
      let noNet = 0;
      if (wanted && !peers.length) { setNote(`No instance matches "${wanted}".`); setBusy(false); return; }
      let inUse = 0;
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
        const peerParent = peerPath.slice(0, peerPath.lastIndexOf("."));
        // another level: route the net the driving pin already has through new ports
        const far = (net: string | null, netScope: string, to: string, busy: boolean) => {
          if (taken.has(to)) return;
          if (!net || !/^[A-Za-z_]\w*$/.test(net)) { noNet++; return; }
          taken.add(to);
          const op = { operation: "connect", source: `${netScope}.${net}`, destination: to, strategy: "PROMOTE_THROUGH_PORTS", replace_existing: busy } as unknown as Op;
          found.push({ label: `${netScope}.${net} \u2192 ${to}${busy ? " (replaces the current source)" : ""}: through ports`, ops: [op], on: true });
        };
        // m_axi_awaddr pairs with s_axi_awaddr: the same signal after the bus prefix
        const bus = (n: string) => /^[ms]_(axi|ahb|apb)_(\w+)$/.exec(n);
        for (const p of mine) {
          const a = bus(p.name);
          const q = theirs.find((x) => x.direction !== p.direction && x.width === p.width
            && (by === "name" ? x.name === p.name : !!a && bus(x.name)?.[1] === a[1] && bus(x.name)?.[2] === a[2]));
          if (!q || !(match([p.name]) || match([q.name]))) continue;
          const input = p.direction === "input", load = input ? p : q;
          if (load.connected && !replace) { inUse++; continue; }
          if (peerParent === parent) {
            if (p.connected && q.connected && p.expression === q.expression) continue;   // already this pair
            await (input ? wire(`${peerPath}.${q.name}`, `${path}.${p.name}`) : wire(`${path}.${p.name}`, `${peerPath}.${q.name}`));
          } else if (input) far(q.expression, peerParent, `${path}.${p.name}`, p.connected);
          else far(p.expression, parent, `${peerPath}.${q.name}`, q.connected);
        }
      }
      if (by === "name") {
        for (const p of mine.filter((x) => !x.connected && x.direction === "input" && match([x.name]))) {
          if (up.some((x) => x.name === p.name && x.direction === "input" && x.width === p.width)) await wire(`${parent}.${p.name}`, `${path}.${p.name}`);
        }
      }
      setProposals(found);
      const locked = inUse ? ` ${inUse} matching pin(s) are already connected: tick Replace existing to move them.` : "";
      const skipped = locked + (noNet ? ` ${noNet} pin(s) skipped: the driving output has no plain net yet.` : "");
      setNote(found.length ? skipped.trim() : `No proposal: nothing ${replace ? "" : "unconnected "}matches by ${by === "name" ? "name" : "interface"}.${skipped}`);
    } catch (e) { setNote(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const reviewProposals = () => {
    const chosen = (proposals ?? []).filter((x) => x.on);
    onEdit?.({ title: `Connect ${chosen.length} proposed wire(s) of ${path}`, lines: chosen.map((x) => x.label.split(":")[0]), build: () => [...new Map(chosen.flatMap((x) => x.ops).map((o) => [JSON.stringify(o), o])).values()] });   // one net for an output that feeds several pins
  };
  const count = Object.keys(changes).length;
  // a split port: bit ranges from high to low, each with its own source, written as one concatenation
  const pieces = (port: string, next: { hi: number; lo: number; src: string }[] | null) => {
    setSplits((old) => { const all = { ...old }; if (next) all[port] = next; else delete all[port]; return all; });
    set(port, next && next.every((x) => x.src.trim()) ? `{${next.map((x) => `${x.hi - x.lo + 1}=${x.src.trim()}`).join(", ")}}` : undefined);
  };
  const cut = (port: string, hi: number, lo: number) => {
    const text = window.prompt(`Split [${hi}:${lo}]: lowest bit of the upper part (${lo + 1} to ${hi})`, String(lo + Math.ceil((hi - lo) / 2)));
    const at = Number(text);
    if (!text || !Number.isInteger(at) || at <= lo || at > hi) return;
    // an unchanged range keeps its bits of the current source, when that is one plain signal
    const keep = (h: number, l: number) => (/^[A-Za-z_]\w*$/.test(now[port] ?? "") ? `${now[port]}[${h === l ? h : `${h}:${l}`}]` : "");
    const all = splits[port] ?? [{ hi: (sizes[port] ?? 1) - 1, lo: 0, src: "" }];
    pieces(port, all.flatMap((x) => (x.hi === hi && x.lo === lo ? [{ hi, lo: at, src: keep(hi, at) }, { hi: at - 1, lo, src: keep(at - 1, lo) }] : [x])));
  };
  const splitLines = (port: string) => (
    <div data-testid={`ce-split-${port}`}>
      {splits[port].map((x, i) => (
        <div key={`${x.hi}:${x.lo}`} style={{ display: "flex", gap: 4, alignItems: "center" }}>
          <code style={{ minWidth: 56 }}>[{x.hi}:{x.lo}]</code>
          <input aria-label={`Source ${port} [${x.hi}:${x.lo}]`} list="ce-drivers" value={x.src} placeholder="signal, signal[msb:lsb] or 8'h00"
                 title="Source of these bits: a signal of the parent, a slice of one, or a sized constant; it must be exactly this wide"
                 onChange={(e) => (setTyping(e.target.value), pieces(port, splits[port].map((y, j) => (j === i ? { ...y, src: e.target.value } : y))))} style={{ flex: 1 }} />
          {x.hi > x.lo && <button className="small" title="Split this range again" onClick={() => cut(port, x.hi, x.lo)}>split</button>}
        </div>
      ))}
      <button className="small" title="Back to one source for the whole port" onClick={() => pieces(port, null)}>remove split</button>
      {!splits[port].every((x) => x.src.trim()) && <span className="small muted"> fill every range</span>}
    </div>
  );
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
    net: (port: string, shown: string) => (port in splits ? splitLines(port) : port in connected || port in outs
      ? <input aria-label={`New source ${port}`} list={port in outs ? "ce-sinks" : "ce-drivers"} value={changes[port] ?? ""} placeholder={changes[port] === null ? "(disconnect)" : shown || "unconnected"}
               title={`Type an instance name to list its pins. ${port in outs ? "New net, output port of the parent, or input pin that this drives" : "New source of the whole port (all bits)"}. Empty keeps: ${now[port] || "unconnected"}`}
               onChange={(e) => set(port, e.target.value)} style={{ width: "100%", minWidth: 160 }} />
      : null),
    split: (port: string) => (port in connected && (sizes[port] ?? 1) > 1 && !(port in splits)
      ? <button data-testid={`ce-split-btn-${port}`} title="Split into bit ranges, each with its own source" onClick={() => cut(port, sizes[port] - 1, 0)}>split</button>
      : null),
    disconnect: (port: string) => (connected[port] || outs[port]
      ? <button title={changes[port] === null ? "Keep the connection" : "Disconnect"} data-testid={`ce-off-${port}`} onClick={() => set(port, changes[port] === null ? undefined : null)}>{changes[port] === null ? "keep" : "\u2702"}</button>
      : null),
    bar: (
      <>
        <datalist id="ce-drivers">{[...pinList, ...drivers].map((d, i) => <option key={i} value={d.value} label={d.label} />)}</datalist>
        <datalist id="ce-sinks">{[...pinList, ...sinks].map((d, i) => <option key={i} value={d.value} label={d.label} />)}</datalist>
        {Object.keys(connected).length + Object.keys(outs).length > 0 && (
          <div className="pm-bar" data-testid="ce-propose" style={{ padding: "8px 0", flexWrap: "wrap" }}>
            <b style={{ color: "#ec4899" }}>Bulk connect</b>
            <code>{path.slice(path.lastIndexOf(".") + 1)}</code><span>to instance</span>
            <input aria-label="Peer instance" list="ce-instances" placeholder="empty = neighbours; or any name, e.g. u_cpu" title={patternError(other) ?? PATTERN_HELP} value={other} onChange={(e) => setOther(e.target.value)} />
            <span title="A filter on port names">port filter (source or destination)</span>
            <input aria-label="Port pattern" placeholder="empty = all; e.g. s_axi_aw*" value={portPat} onChange={(e) => setPortPat(e.target.value)} title={patternError(portPat) ?? `Optional filter on port names (not an instance). It may name either side: s_axi_* or m_axi_*. ${PATTERN_HELP}`} />
            <button disabled={!portPat.trim() || !!patternError(portPat)} data-testid="ce-off-matching" style={PINK} title="Mark every connected port matching the pattern to be disconnected" onClick={disconnectMatching}>Disconnect matching</button>
            <label className="small" style={{ display: "inline-flex", gap: 4, alignItems: "center", whiteSpace: "nowrap" }} title="Also propose pins that are already connected; each row shows what it replaces in the review"><input type="checkbox" data-testid="ce-replace" style={{ width: "auto", flex: "none", margin: 0 }} checked={replace} onChange={(e) => setReplace(e.target.checked)} /> Replace existing</label>
            <button disabled={busy} data-testid="ce-by-name" style={PINK} title="Unconnected pins with the same name and width" onClick={() => propose("name")}>By name</button>
            <button disabled={busy} data-testid="ce-by-protocol" style={PINK} title="m_axi_* with s_axi_* (also ahb, apb): same signal and width" onClick={() => propose("protocol")}>By interface</button>
            <div className="small" data-testid="ce-scope" style={{ flexBasis: "100%", color: "#ec4899" }}>{searching()}{other.trim() && found.slice(0, 20).map((x) => (
              <button key={x} className="small" data-testid="ce-match" title="Use this instance" style={{ marginLeft: 6 }} onClick={() => setOther(x)}>{x}</button>
            ))}{other.trim() && found.length > 20 ? ` +${found.length - 20} more` : ""}</div>
            {portPat.trim() && (
              <div className="small" data-testid="ce-port-hits" style={{ flexBasis: "100%" }}>
                Ports matching the filter. {hits(path.slice(path.lastIndexOf(".") + 1), [...Object.keys(connected), ...Object.keys(outs)])}
                {only && peerPorts.path === only ? ` | ${hits(only.slice(only.lastIndexOf(".") + 1), peerPorts.names)}` : ""}
              </div>
            )}
            <div className="muted small" style={{ flexBasis: "100%" }}>By name / By interface keep a wire when the filter matches the source port or the destination port. Disconnect matching uses only {path.slice(path.lastIndexOf(".") + 1)}'s own ports.</div>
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
            <button data-testid="ce-review-proposals" style={PINK} title="Preview and validate the ticked wires; nothing is written yet" disabled={!proposals.some((x) => x.on)} onClick={reviewProposals}>Review ticked</button>
            <button title="Drop the proposals" onClick={() => setProposals(null)}>Discard</button>
          </div>
        )}
        {count > 0 && (
          <div className="pm-bar" data-testid="conn-edit">
            <button data-testid="ce-review" style={PINK} title="Open these changes in the Edit tab: preview, validate and check the RTL diff before applying" onClick={review}>Review {count} change(s)</button>
            <button title="Forget all changes typed in this table" onClick={() => setChanges({})}>Reset</button>
            <span className="muted small">Nothing changes until you check the RTL diff and apply it.</span>
          </div>
        )}
      </>
    ),
  };
}
