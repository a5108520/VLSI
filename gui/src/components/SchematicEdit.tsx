import { NetPicker } from "./NetPicker";
import { PortTable, parsePorts } from "./PortTable";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { SchEdge, SchGraph, SchNode, SchPin } from "../types";
import { describe, type Op } from "./ChangeSet";
import { PlanView, usePlan } from "./ConnectPanel";

/* Schematic editing, EDA style: context menus on pins / wires / instances / canvas, multi-selection, fan-out by drag,
   keyboard (Del = disconnect, Ctrl+Z = undo, Esc = clear). Every action becomes ONE plan of semantic operations that is
   validated in a temporary copy and reviewed before it is applied - or queued in the Change set. Nothing here edits text. */
/* eslint-disable @typescript-eslint/no-explicit-any */

// ------------------------------------------------------------------------------------------------ context menu
export interface MenuItem { id: string; label: string; run?: () => void; disabled?: string; danger?: boolean; sub?: MenuItem[]; hint?: string }
export type MenuEntry = MenuItem | "-";
export interface MenuState { x: number; y: number; title: string; items: MenuEntry[] }

export function ContextMenu({ menu, onClose }: { menu: MenuState; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [subOpen, setSubOpen] = useState<string | null>(null);
  const [pos, setPos] = useState({ x: menu.x, y: menu.y });
  useEffect(() => {
    const down = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    // capture phase: the schematic canvas (React Flow / d3-zoom) stops mouse presses from bubbling, so a bubbling
    // listener never saw a left click on the canvas and the menu stayed open; pointerdown too (cancelling it suppresses mousedown)
    window.addEventListener("pointerdown", down, true); window.addEventListener("mousedown", down, true); window.addEventListener("keydown", key, true);
    return () => { window.removeEventListener("pointerdown", down, true); window.removeEventListener("mousedown", down, true); window.removeEventListener("keydown", key, true); };
  }, [onClose]);
  useEffect(() => {   // keep the menu inside the window
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    setPos({ x: Math.min(menu.x, window.innerWidth - r.width - 8), y: Math.min(menu.y, window.innerHeight - r.height - 8) });
  }, [menu]);
  const item = (it: MenuItem, nested = false) => (
    <div key={it.id} className={`cm-item ${it.disabled ? "dis" : ""} ${it.danger ? "danger" : ""}`} data-testid={`cm-${it.id}`}
         title={it.disabled || it.hint || undefined}
         onMouseEnter={() => !nested && setSubOpen(it.sub ? it.id : null)}
         onClick={(e) => { e.stopPropagation(); if (it.disabled || it.sub) { if (it.sub) setSubOpen(it.id); return; } onClose(); it.run?.(); }}>
      <span>{it.label}</span>{it.sub && <span className="cm-arrow">▸</span>}
      {it.sub && subOpen === it.id && (
        <div className="ctxmenu sub" data-testid={`cm-sub-${it.id}`}>{it.sub.map((s) => item(s, true))}</div>)}
    </div>);
  return (
    <div ref={ref} className="ctxmenu" data-testid="ctxmenu" style={{ left: pos.x, top: pos.y }} onContextMenu={(e) => e.preventDefault()}>
      <div className="cm-title">{menu.title}</div>
      {menu.items.map((it, i) => it === "-" ? <hr key={`s${i}`} /> : item(it))}
    </div>);
}

// ------------------------------------------------------------------------------------------------ edit panel
const RtlEditor = lazy(() => import("./RtlEditor"));   // Monaco is loaded only when the box is shown

// SystemVerilog words that cannot name a module, instance, port or signal
const RESERVED = new Set(("always and assign automatic begin bit break buf byte case cell chandle class clocking config const " +
  "context continue cover cross deassign default design disable dist do edge else end enum event expect export extends extern " +
  "final for force foreach forever fork function generate genvar global if iff ignore import incdir include initial inout input " +
  "inside instance int integer interface join large let liblist library local localparam logic longint macromodule matches " +
  "medium modport module nand negedge new nor not null or output package packed parameter posedge primitive priority program " +
  "property protected pull0 pull1 pulsestyle pure rand randc randcase real realtime ref reg release repeat restrict return " +
  "scalared sequence shortint shortreal signed small solve specify specparam static string strong struct super supply0 " +
  "supply1 table tagged task this throughout time timeprecision timeunit tran tri triand trior trireg type typedef union " +
  "unique unsigned until use uwire var vectored virtual void wait wand weak while wildcard wire with within wor xnor xor").split(" "));
function reservedUse(names: string[], body: string): string | null {
  const declared = [...body.matchAll(/\b(?:logic|wire|reg|bit|int)\b\s*(?:\[[^\]]*\]\s*)?([A-Za-z_]\w*)/g)].map((m) => m[1]);
  const bad = [...names, ...declared].find((n) => RESERVED.has(n));
  return bad ? `"${bad}" is a SystemVerilog reserved word: use another name` : null;
}
function formPorts(json: string) {
  const ports = parsePorts(json);
  return typeof ports === "string" ? [] : ports.map((p) => ({ name: p.name, direction: p.direction, width: Number(p.width) || 1, type: "logic" }));
}

export interface Field { key: string; label: string; value: string; placeholder?: string; options?: string[]; kind?: "ports" | "nets" | "text"; instances?: string[] }
export interface EditSpec {
  title: string;
  lines?: string[];
  fields?: Field[];
  toggles?: { key: string; label: string; value: boolean }[];
  build: (v: Record<string, string>, t: Record<string, boolean>) => Op[] | string;
  accept?: boolean;           // start with "accept new findings" ticked (e.g. an explicit disconnect of a driver)
}

const IDENT = /^[A-Za-z_][A-Za-z0-9_$]*$/;
// `reconnect` has no strategy (it re-binds in the destination's own scope)
const norm = (b: Op[] | string): Op[] | string => (typeof b === "string" ? b
  : b.map((o) => { if (o.operation !== "reconnect") return o; const { strategy: _s, ...rest } = o; void _s; return rest as Op; }));

export function EditPanel({ spec, onApplied, onQueue, readOnly }: { spec: EditSpec; onApplied: () => void; onQueue: (ops: Op[]) => void; readOnly?: boolean }) {
  const init = () => Object.fromEntries((spec.fields ?? []).map((f) => [f.key, f.value]));
  const initT = () => Object.fromEntries((spec.toggles ?? []).map((f) => [f.key, f.value]));
  const [v, setV] = useState<Record<string, string>>(init);
  const [t, setT] = useState<Record<string, boolean>>(initT);
  const [accept, setAccept] = useState(!!spec.accept);
  const P = usePlan(onApplied);
  const built = norm(spec.build(v, t));
  const ops = typeof built === "string" ? null : built;
  const go = (a = accept) => { if (ops) P.preview(ops, a); };
  useEffect(() => { setV(init()); setT(initT()); setAccept(!!spec.accept); P.reset();   // eslint-disable-line react-hooks/exhaustive-deps
    const b = norm(spec.build(init(), initT()));
    if (typeof b !== "string" && !(spec.fields ?? []).length && !readOnly) P.preview(b, !!spec.accept);   // nothing to fill in: preview at once
  }, [spec]);  // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="connect edit-panel" data-testid="edit-panel">
      <div className="connect-cands drawinfo">
        <div className="trace-head" data-testid="edit-title">{spec.title}</div>
        {spec.lines?.length ? <ul className="summary">{spec.lines.map((l) => <li key={l}>{l}</li>)}</ul> : null}
        <div className="form">
          {(spec.fields ?? []).map((f) => f.kind === "ports" ? (
            <div key={f.key} className="pt-field"><div className="small muted">{f.label}</div><PortTable value={v[f.key] ?? ""} onChange={(s) => setV({ ...v, [f.key]: s })} /></div>
          ) : f.kind === "text" ? (
            <div key={f.key} className="pt-field"><div className="small muted">{f.label}</div>
              <Suspense fallback={<div className="small muted">loading editor...</div>}>
                <RtlEditor value={v[f.key] ?? ""} module={(v.module ?? "").trim()} ports={formPorts(v.ports ?? "[]")} onChange={(body) => setV((old) => ({ ...old, [f.key]: body }))} />
              </Suspense></div>
          ) : f.kind === "nets" ? (
            <div key={f.key} className="pt-field"><div className="small muted">{f.label}</div><NetPicker instances={f.instances ?? []} value={v[f.key] ?? ""} onChange={(s) => setV({ ...v, [f.key]: s })} /></div>
          ) : (
            <label key={f.key}>{f.label} {f.options
              ? <select data-testid={`edit-f-${f.key}`} value={v[f.key] ?? ""} onChange={(e) => setV({ ...v, [f.key]: e.target.value })}>
                  {f.options.map((o) => <option key={o} value={o}>{o}</option>)}</select>
              : <input data-testid={`edit-f-${f.key}`} value={v[f.key] ?? ""} placeholder={f.placeholder}
                       onChange={(e) => setV({ ...v, [f.key]: e.target.value })} onKeyDown={(e) => { if (e.key === "Enter") go(); }} />}</label>))}
        </div>
        <div className="edit-toggles">
          {(spec.toggles ?? []).map((f) => (
            <label key={f.key}><input type="checkbox" data-testid={`edit-t-${f.key}`} checked={!!t[f.key]}
              onChange={(e) => setT({ ...t, [f.key]: e.target.checked })} /> {f.label}</label>))}
          <label title="new error findings (e.g. a net left without driver) are listed but do not block the plan">
            <input type="checkbox" data-testid="edit-accept" checked={accept} onChange={(e) => setAccept(e.target.checked)} /> accept new findings (e.g. leave a net floating on purpose)</label>
        </div>
        <div className="trace-head">Operations</div>
        {typeof built === "string" ? <div className="err" data-testid="edit-invalid">{built}</div>
          : <ol className="summary" data-testid="edit-ops">{built.map((o, i) => <li key={i}><code>{describe(o)}</code></li>)}</ol>}
      </div>
      <div className="connect-plan">
        {P.done && <div className="okbox" data-testid="edit-done">{P.done}</div>}
        <div className="xrow">
          <button className="primary" data-testid="edit-preview" disabled={!ops || P.busy || readOnly} onClick={() => go()}>{P.busy ? "Validating…" : "Preview & validate"}</button>
          <button className="cs-btn has-items" data-testid="edit-queue" disabled={!ops || readOnly} title="add these operations to the Change set and plan them together with others"
                  onClick={() => ops && onQueue(ops)}>Add to Change set</button>
        </div>
        {P.busy && !P.plan && <div className="muted small" data-testid="edit-progress">{P.progressText ?? "Validating in a temporary copy…"}</div>}
        {P.err && <div className="err" data-testid="edit-error">{P.err}</div>}
        {P.plan && <PlanView plan={P.plan} busy={P.busy} onApply={P.apply} progressText={P.progressText} readOnly={readOnly} noQueue />}
      </div>
    </div>);
}

// ------------------------------------------------------------------------------------------------ the design facts the menus need
export interface PinRef { path: string; pin: SchPin; node: SchNode; owner: string; kind: "child" | "boundary"; members: string[] }

export function findPin(graph: SchGraph | null, path: string): PinRef | null {
  for (const n of graph?.nodes ?? []) {
    const p = n.pins?.find((x) => x.path === path);
    if (!p) continue;
    const owner = n.kind === "boundary" ? graph!.scope : (n.members[0] ?? n.id);
    const members = n.kind === "instance" && n.members.length > 1 ? n.members.map((m) => `${m}.${p.name}`) : [p.path];
    return { path, pin: p, node: n, owner, kind: n.kind === "boundary" ? "boundary" : "child", members };
  }
  return null;
}

const leaf = (p: string) => p.split(".").pop() ?? p;
const instName = (p: string) => leaf(p).replace(/\[(\d+)\]/g, "_$1");
// Verilog/SystemVerilog literals (1'b0, 8'hA5, '0, 123) and VHDL literals ('0', '1', "0101", x"FF", (others => '0'))
const CONST = /^(\d*'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_]+|'[01xXzZ]|\d+|'[01xXzZuUwWlLhH-]'|[bBoOxX]?"[0-9a-fA-FxXzZuUwWlLhH_-]+"|\(\s*others\s*=>\s*'[01xXzZuUwWlLhH-]'\s*\))$/;

/** Source expression a pin offers when it DRIVES something (fan-out): the scope's own input, or the net an output feeds. */
function driverOf(scope: string, scopeDef: string, r: PinRef): { source: string; pre: Op[]; note: string } | string {
  if (r.kind === "boundary") {
    if (r.pin.direction === "output") return `${r.pin.name} is an output of ${scopeDef}: it cannot drive pins inside`;
    return { source: r.path, pre: [], note: `source: input port ${r.pin.name} of ${scopeDef}` };
  }
  if (r.pin.direction !== "output") return `${r.pin.name} is an ${r.pin.direction} of ${leaf(r.owner)}: drag from a driver (an output pin, or an input port of ${scopeDef})`;
  if (r.members.length > 1) return `${r.pin.name} belongs to ${r.members.length} copies of a generate statement: pick one driver`;
  const e = r.pin.expression?.trim() ?? "";
  if (r.pin.connected && IDENT.test(e)) return { source: `${scope}.${e}`, pre: [], note: `source: net ${e} (driven by ${leaf(r.owner)}.${r.pin.name})` };
  if (r.pin.connected) return `${leaf(r.owner)}.${r.pin.name} drives the expression '${e}': connect it to a plain wire first`;
  const w = `${instName(r.owner)}_${r.pin.name}`;
  return { source: w, pre: [{ operation: "add_signal", module: scopeDef, name: w, width: r.pin.width ?? 1 },
                             { operation: "connect", source: w, destination: r.path }],
           note: `a new wire ${w} in ${scopeDef} is driven by ${leaf(r.owner)}.${r.pin.name}` };
}

/** One source -> many input pins, in ONE plan (bulk_connect: shared generate statements edited once, routes built once). */
export function fanOutSpec(scope: string, scopeDef: string, src: PinRef, targets: PinRef[]): EditSpec | string {
  const d = driverOf(scope, scopeDef, src);
  if (typeof d === "string") return d;
  const dests = [...new Set(targets.flatMap((t) => t.members))].filter((p) => p !== src.path);
  const bad = targets.filter((t) => t.kind === "boundary" || t.pin.direction !== "input");
  if (bad.length) return `only input pins of instances can be fanned out to (${bad.map((b) => b.pin.name).join(", ")} is not)`;
  const anyConnected = targets.some((t) => t.pin.connected);
  return {
    title: `Fan out ${leaf(src.path)} → ${dests.length} pin(s)`,
    lines: [d.note, ...dests.slice(0, 8).map((x) => `→ ${x}`), ...(dests.length > 8 ? [`… ${dests.length - 8} more`] : [])],
    toggles: [{ key: "replace", label: "replace existing connections", value: anyConnected }],
    build: (_v, t) => [...d.pre, { operation: "bulk_connect", source: d.source, destinations: dests, mode: t.replace ? "reconnect" : "connect",
                                   strategy: d.source.includes(".") ? "PROMOTE_THROUGH_PORTS" : "SAME_SCOPE" }],
  };
}

export interface Ctx {
  scope: string; scopeDef: string; scopeParent: string | null; graph: SchGraph | null; selPins: string[]; selNodes: string[];
  readOnly?: boolean;
  run: (s: EditSpec) => void; fail: (msg: string) => void;
  onConnect: (port: string) => void; onTrace: (ep: string, dir: string) => void; onOpenSource: (obj: string) => void;
  onSelectPinList: (p: string[]) => void; onSelectNodes: (p: string[]) => void; onDrill: (p: string) => void;
  onProps: (sel: { type: "instance" | "endpoint"; path: string }) => void; onPortMap: (p: string) => void; onConnectivity?: (p: string) => void; onIoStudio?: (p: string) => void;
  onSpecStudio?: (p: string) => void;
  onLogicDetail?: (p: string) => void;
  onDesign: (kind: "replace" | "remove" | "param", inst: string) => void; onSearch: (query: string | null, source: string) => void;
  onUp: () => void; onAddIp: () => void; onToggleView: () => void; detail: boolean; instDef: (path: string) => Promise<{ definition: string; ports: { name: string; connected: boolean; direction: string }[] }>;
}

const RO_MSG = "read-only: viewing an older snapshot";
const roDis = (c: Ctx, reason?: string) => (c.readOnly ? RO_MSG : reason);

const tieSub = (c: Ctx, ids: string, paths: string[], connected: boolean, width?: number): MenuItem[] => tieItems(c.run, ids, paths, connected, width);

/** Tie instance input(s) to a constant: 1'b0, 1'b1, '0, or one typed in. ONE plan, previewed before it is applied. */
export function tieSpec(paths: string[], connected: boolean, k: string): EditSpec {
  const op = paths.length === 1
    ? { operation: connected ? "reconnect" : "connect", source: k, destination: paths[0], strategy: "SAME_SCOPE" }
    : { operation: "bulk_connect", source: k, destinations: paths, mode: connected ? "reconnect" : "connect", strategy: "SAME_SCOPE" };
  return { title: `Tie ${paths.length === 1 ? leaf(paths[0]) : `${paths.length} pins`} to ${k}`, lines: paths.slice(0, 8), build: () => [op as Op] };
}

/** Float = leave the port unconnected on purpose (`.port()`); the open input / output is reported, accepted by default. */
export function floatSpec(paths: string[], current?: string): EditSpec {
  return { title: `Float ${paths.length === 1 ? leaf(paths[0]) : `${paths.length} pins`} (leave unconnected)`,
    lines: [...(current ? [`currently: ${current}`] : []), ...paths.slice(0, 8)], accept: true,
    build: () => [paths.length === 1 ? { operation: "disconnect", port: paths[0] } : { operation: "bulk_disconnect", ports: paths }] };
}

export function tieItems(run: (s: EditSpec) => void, ids: string, paths: string[], connected: boolean, width?: number): MenuItem[] {
  const one = (k: string) => (paths.length === 1
    ? { operation: connected ? "reconnect" : "connect", source: k, destination: paths[0], strategy: "SAME_SCOPE" }
    : { operation: "bulk_connect", source: k, destinations: paths, mode: connected ? "reconnect" : "connect", strategy: "SAME_SCOPE" });
  const spec = (k: string): EditSpec => tieSpec(paths, connected, k);
  const wide = (width ?? 1) > 1;
  const zero = wide ? "'0" : "1'b0";
  const high = wide ? "'1" : "1'b1";
  return [
    { id: `${ids}-tie0`, label: wide ? "'0 (all bits)" : "1'b0", run: () => run(spec(zero)) },
    { id: `${ids}-tie1`, label: wide ? "'1 (all bits)" : "1'b1", run: () => run(spec(high)) },
    { id: `${ids}-tiez`, label: wide ? "1'b0 (1-bit)" : "'0 (all bits)", run: () => run(spec(wide ? "1'b0" : "'0")) },
    { id: `${ids}-tie1all`, label: wide ? "1'b1 (1-bit)" : "'1 (all bits)", run: () => run(spec(wide ? "1'b1" : "'1")) },
    { id: `${ids}-tiec`, label: "Constant…", run: () => run({
      title: `Tie ${paths.length === 1 ? leaf(paths[0]) : `${paths.length} pins`} to a constant`, lines: paths.slice(0, 8),
      fields: [{ key: "k", label: "constant", value: "", placeholder: wide ? `${width}'h0, '0, (others => '0')` : "1'b0, 8'hA5, '0, '0'" }],
      build: (v) => (CONST.test(v.k.trim()) ? [one(v.k.trim()) as Op] : "enter a constant such as 1'b0, 8'hFF, '0, '0', \"0101\", (others => '0')") }) },
  ];
}

// ------------------------------------------------------------------------------------------------ pins
export function pinMenu(c: Ctx, path: string): MenuState["items"] {
  const r = findPin(c.graph, path);
  if (!r) return [{ id: "nopin", label: "pin not in this view", disabled: "switch to the Pins view" }];
  const multi = c.selPins.length > 1 && c.selPins.includes(path);
  if (multi) return multiPinMenu(c);
  const { pin } = r;
  const items: MenuEntry[] = [];
  const conn = pin.connected;
  const isIn = pin.direction === "input", isOut = pin.direction === "output";
  const others = c.selPins.filter((p) => p !== path).map((p) => findPin(c.graph, p)).filter((x): x is PinRef => !!x);
  const disc = (): EditSpec => ({
    title: `Disconnect ${r.members.length > 1 ? `${pin.name} of ${r.members.length} copies` : `${leaf(r.owner)}.${pin.name}`}`,
    lines: [pin.expression ? `currently: .${pin.name}(${pin.expression})` : ""].filter(Boolean),
    accept: isOut, build: () => [r.members.length > 1 ? { operation: "bulk_disconnect", ports: r.members } : { operation: "disconnect", port: path }] });

  if (r.kind === "child") {
    if (isIn && r.members.length === 1) items.push({ id: "pin-connect", label: "Connect… (pick a source)", disabled: roDis(c), run: () => c.onConnect(path) });
    items.push({ id: "pin-disconnect", label: "Disconnect (float)", hint: "Del", disabled: roDis(c, conn ? undefined : "not connected"), run: () => c.run(disc()) });
    if (isIn) items.push({ id: "pin-tie", label: "Tie to", disabled: roDis(c), sub: c.readOnly ? undefined : tieSub(c, "pin", r.members, conn, pin.width ?? 1) });
    items.push({ id: "pin-newwire", label: "Connect to a new wire…", disabled: roDis(c), run: () => c.run({
      title: `New wire for ${leaf(r.owner)}.${pin.name}`,
      fields: [{ key: "name", label: "wire name", value: `${instName(r.owner)}_${pin.name}` }],
      toggles: conn ? [{ key: "replace", label: `replace .${pin.name}(${pin.expression})`, value: true }] : [],
      build: (v, t) => {
        if (!IDENT.test(v.name.trim())) return "enter a wire name";
        if (conn && !t.replace) return "the pin is connected: tick replace";
        return [{ operation: "add_signal", module: c.scopeDef, name: v.name.trim(), width: pin.width ?? 1 },
                r.members.length > 1 ? { operation: "bulk_connect", source: v.name.trim(), destinations: r.members, mode: conn ? "reconnect" : "connect", strategy: "SAME_SCOPE" }
                  : { operation: conn ? "reconnect" : "connect", source: v.name.trim(), destination: path, strategy: "SAME_SCOPE" }];
      } }) });
    items.push({ id: "pin-export", label: `Export as ${pin.direction} port of ${c.scopeDef}…`, disabled: roDis(c, isIn || isOut ? undefined : "inout / interface pins"),
      run: () => c.run({
        title: `Export ${leaf(r.owner)}.${pin.name} as a port of ${c.scopeDef}`,
        lines: [`adds ${pin.direction} port to module ${c.scopeDef} (every instance of it gets the port)`],
        fields: [{ key: "name", label: "port name", value: pin.name }],
        toggles: conn ? [{ key: "replace", label: `replace .${pin.name}(${pin.expression})`, value: true }] : [],
        accept: isOut && conn,
        build: (v, t) => {
          if (!IDENT.test(v.name.trim())) return "enter a port name";
          if (conn && !t.replace) return "the pin is connected: tick replace";
          if (isOut && r.members.length > 1) return "an output of several generate copies cannot drive one port";
          return [{ operation: "add_port", module: c.scopeDef, name: v.name.trim(), direction: pin.direction, width: pin.width ?? 1 },
                  r.members.length > 1 ? { operation: "bulk_connect", source: v.name.trim(), destinations: r.members, mode: conn ? "reconnect" : "connect", strategy: "SAME_SCOPE" }
                    : { operation: conn ? "reconnect" : "connect", source: v.name.trim(), destination: path, strategy: "SAME_SCOPE" }];
        } }) });
    if (isOut) {
      items.push({ id: "pin-fanout-sel", label: `Fan out to the ${others.length} selected pin(s)`, disabled: roDis(c, others.length ? undefined : "Ctrl+click the input pins to drive first"),
        run: () => { const s = fanOutSpec(c.scope, c.scopeDef, r, others); typeof s === "string" ? c.fail(s) : c.run(s); } });
      const d = driverOf(c.scope, c.scopeDef, r);
      items.push({ id: "pin-bulkfrom", label: "Bulk connect from here (Pattern Search)…",
        disabled: roDis(c, typeof d === "string" || d.pre.length ? "connect it to a plain wire first" : undefined),
        run: () => { if (typeof d !== "string") c.onSearch(null, d.source); } });
    }
    if (isIn) items.push({ id: "pin-same", label: `Find every open '${pin.name}' input…`, run: () => c.onSearch(`kind:port name:${pin.name} dir:input state:open`, "") });
  } else {
    // the scope's own port (boundary)
    if (isIn) {
      items.push({ id: "pin-bulkfrom", label: "Bulk connect from here (Pattern Search)…", disabled: roDis(c), run: () => c.onSearch(null, path) });
      items.push({ id: "pin-fanout-sel", label: `Connect to the ${others.length} selected pin(s)`, disabled: roDis(c, others.length ? undefined : "Ctrl+click the input pins to drive first"),
        run: () => { const s = fanOutSpec(c.scope, c.scopeDef, r, others); typeof s === "string" ? c.fail(s) : c.run(s); } });
    }
    items.push({ id: "pin-remove-port", label: `Remove port ${pin.name} from ${c.scopeDef}`, danger: true, disabled: roDis(c), run: () => c.run({
      title: `Remove port ${pin.name} from ${c.scopeDef}`, lines: ["refused while the port is still used inside the module; its bindings in every parent are removed"],
      build: () => [{ operation: "remove_port", module: c.scopeDef, name: pin.name }] }) });
  }
  items.push("-",
    { id: "pin-trace-d", label: "Trace drivers", run: () => c.onTrace(path, "drivers") },
    { id: "pin-trace-l", label: "Trace loads", run: () => c.onTrace(path, "loads") },
    { id: "pin-rtl", label: "Open RTL", run: () => c.onOpenSource(path) },
    { id: "pin-props", label: "Properties", run: () => c.onProps({ type: "endpoint", path }) });
  return items;
}

export function multiPinMenu(c: Ctx): MenuState["items"] {
  const refs = c.selPins.map((p) => findPin(c.graph, p)).filter((x): x is PinRef => !!x);
  const childIn = refs.filter((r) => r.kind === "child" && r.pin.direction === "input");
  const paths = [...new Set(refs.filter((r) => r.kind === "child").flatMap((r) => r.members))];
  const inPaths = [...new Set(childIn.flatMap((r) => r.members))];
  const connected = refs.filter((r) => r.pin.connected);
  const anyConn = childIn.some((r) => r.pin.connected);
  const w = childIn[0]?.pin.width ?? 1;
  const drivers = refs.filter((r) => typeof driverOf(c.scope, c.scopeDef, r) !== "string");
  return [
    { id: "multi-disconnect", label: `Disconnect ${connected.length} pin(s)`, hint: "Del", disabled: roDis(c, connected.length ? undefined : "none of them is connected"),
      run: () => c.run({ title: `Disconnect ${connected.length} pins`, lines: connected.map((r) => r.path).slice(0, 10),
        accept: connected.some((r) => r.pin.direction === "output"),
        build: () => [{ operation: "bulk_disconnect", ports: [...new Set(connected.filter((r) => r.kind === "child").flatMap((r) => r.members))] }] }) },
    { id: "multi-tie", label: `Tie ${inPaths.length} input(s) to`, disabled: roDis(c, inPaths.length ? undefined : "no instance inputs selected"), sub: c.readOnly ? undefined : tieSub(c, "multi", inPaths, anyConn, w) },
    { id: "multi-source", label: `Connect ${inPaths.length} input(s) to a signal…`, disabled: roDis(c, inPaths.length ? undefined : "no instance inputs selected"),
      run: () => c.run({ title: `Connect ${inPaths.length} inputs to one source`, lines: inPaths.slice(0, 10),
        fields: [{ key: "src", label: "source", value: "", placeholder: `a signal of ${c.scopeDef}, or a path such as ${c.scope}.x` }],
        toggles: [{ key: "replace", label: "replace existing connections", value: anyConn }],
        build: (v, t) => (!v.src.trim() ? "enter the source signal" : [{ operation: "bulk_connect", source: v.src.trim(), destinations: inPaths,
          mode: t.replace ? "reconnect" : "connect", strategy: v.src.includes(".") ? "PROMOTE_THROUGH_PORTS" : "SAME_SCOPE" }]) }) },
    { id: "multi-newwire", label: `Connect ${inPaths.length} input(s) to a new wire…`, disabled: roDis(c, inPaths.length ? undefined : "no instance inputs selected"),
      run: () => c.run({ title: `New wire for ${inPaths.length} inputs`, lines: inPaths.slice(0, 10),
        fields: [{ key: "name", label: "wire name", value: "" , placeholder: "identifier" }, { key: "w", label: "width", value: String(w) }],
        toggles: [{ key: "replace", label: "replace existing connections", value: anyConn }],
        build: (v, t) => (!IDENT.test(v.name.trim()) ? "enter a wire name" : [
          { operation: "add_signal", module: c.scopeDef, name: v.name.trim(), width: Math.max(1, Number(v.w) || 1) },
          { operation: "bulk_connect", source: v.name.trim(), destinations: inPaths, mode: t.replace ? "reconnect" : "connect", strategy: "SAME_SCOPE" }]) }) },
    { id: "multi-fanout-from", label: "Fan out from one of them ▸", disabled: roDis(c, drivers.length && inPaths.length ? undefined : "select one driver (output pin / input port of this module) and the inputs"),
      sub: c.readOnly ? undefined : drivers.map((d) => ({ id: `multi-from-${d.pin.name}`, label: `${leaf(d.owner)}.${d.pin.name}`,
        run: () => { const s = fanOutSpec(c.scope, c.scopeDef, d, childIn.filter((x) => x.path !== d.path)); typeof s === "string" ? c.fail(s) : c.run(s); } })) },
    "-",
    { id: "multi-clear", label: "Clear selection", hint: "Esc", run: () => c.onSelectPinList([]) },
    { id: "multi-count", label: `${refs.length} selected (${paths.length} instance pin(s))`, disabled: "information" },
  ];
}

// ------------------------------------------------------------------------------------------------ wires
export function edgeMenu(c: Ctx, edge: SchEdge): MenuState["items"] {
  const depth = c.scope.split(".").length;
  const childPin = (p: string) => p.startsWith(c.scope + ".") && p.slice(c.scope.length + 1).split(".").length === 2;
  const loads = [...new Set(edge.signals.map((s) => s.load).filter(childPin))];
  const drivers = [...new Set(edge.signals.map((s) => s.driver).filter(childPin))];
  const targets = loads.length ? loads : drivers;
  const localNets = [...new Set(edge.signals.map((s) => s.name)
    .filter((n) => n.startsWith(c.scope + ".") && !n.slice(c.scope.length + 1).includes(".")))];
  const singleNet = localNets.length === 1 ? leaf(localNets[0]) : null;
  const singleSig = edge.signals.length === 1 ? edge.signals[0] : null;
  const singleWidth = singleSig?.width ?? 1;
  void depth;
  return [
    { id: "edge-disconnect", label: `Disconnect${targets.length > 1 ? ` (${targets.length} pins)` : ""}`, hint: "Del",
      disabled: roDis(c, targets.length ? undefined : "no instance pin on this wire"),
      run: () => c.run({ title: `Disconnect wire ${edge.label}`, lines: targets.map((t) => `unbind ${t}`), accept: !loads.length,
        build: () => [targets.length === 1 ? { operation: "disconnect", port: targets[0] } : { operation: "bulk_disconnect", ports: targets }] }) },
    ...(singleNet && IDENT.test(singleNet) ? [
      { id: "edge-rename", label: `Rename wire ${singleNet}…`, disabled: roDis(c),
        run: () => c.run({ title: `Rename signal ${singleNet} in ${c.scopeDef}`,
          fields: [{ key: "name", label: "new name", value: singleNet }],
          build: (v) => (!IDENT.test(v.name.trim()) || v.name.trim() === singleNet ? "enter a different valid identifier"
            : [{ operation: "rename_local_signal", module: c.scopeDef, old_name: singleNet, new_name: v.name.trim() }]) }) },
      { id: "edge-export-port", label: `Export net ${singleNet} as port of ${c.scopeDef}…`, disabled: roDis(c, drivers.length === 1 ? undefined : "needs one driven pin in this scope"),
        run: () => c.run({ title: `Export ${singleNet} as an output port of ${c.scopeDef}`,
          lines: [`adds an output port on ${c.scopeDef} and reconnects ${drivers[0]} to it`],
          fields: [{ key: "name", label: "port name", value: singleNet }],
          accept: loads.length > 0,
          build: (v) => (!IDENT.test(v.name.trim()) ? "enter a valid port name"
            : [{ operation: "add_port", module: c.scopeDef, name: v.name.trim(), direction: "output", width: singleWidth },
               ...(loads.length ? [{ operation: "bulk_connect", source: v.name.trim(), destinations: [drivers[0], ...loads], mode: "reconnect", strategy: "SAME_SCOPE" }]
                 : [{ operation: "reconnect", source: v.name.trim(), destination: drivers[0] }])]) }) },
    ] : []),
    { id: "edge-select", label: "Select its pins", run: () => c.onSelectPinList([...new Set([...c.selPins, ...loads, ...drivers])]) },
    "-",
    { id: "edge-trace", label: "Trace from the driver", disabled: edge.signals[0] ? undefined : "no signal", run: () => c.onTrace(edge.signals[0].driver, "loads") },
    { id: "edge-props", label: "Show the signals", run: () => c.onProps({ type: "endpoint", path: edge.signals[0]?.driver ?? "" }) },
  ];
}

// ------------------------------------------------------------------------------------------------ restructuring
const pathsOf = (n: SchNode) => (n.members.length ? n.members : [n.id]);

export function groupSpec(c: Ctx, nodes: SchNode[]): EditSpec | string {
  const paths = nodes.flatMap(pathsOf);
  if (!paths.length) return "select the instances to group (Ctrl+click)";
  return {
    title: `Group ${paths.length} instance(s) into a new module`, lines: [...paths, `→ a new level inside ${leaf(c.scope)}; nets only they use move inside`],
    fields: [{ key: "module", label: "new module", value: "", placeholder: "e.g. periph_ss" }, { key: "name", label: "instance name", value: "", placeholder: "e.g. u_periph" },
             { key: "expose", label: "Nets of the group: tick the internal ones to promote them to output ports of the new module", value: "[]", kind: "nets", instances: paths }],
    build: (v) => {
      if (!IDENT.test(v.module.trim()) || !IDENT.test(v.name.trim())) return "enter the module and instance names";
      let expose: string[] = [];
      try { expose = JSON.parse(v.expose || "[]"); } catch { expose = []; }
      return [{ operation: "extract_hierarchy", instances: paths, module: v.module.trim(), instance_name: v.name.trim(), ...(expose.length ? { expose } : {}) }];
    },
  };
}

export function ungroupSpec(c: Ctx, n: SchNode): EditSpec | string {
  if (!n.children) return `${n.label} is a leaf: nothing to ungroup`;
  if (n.group_size > 1) return `${n.label} is a group of generate copies: ungroup is per instance`;
  const inst = pathsOf(n)[0];
  return { title: `Ungroup ${leaf(inst)} (flatten one level into ${leaf(c.scope)})`,
           lines: [`its ${n.children} child instance(s) and internal nets move up into ${c.scopeDef}`, "parameters are replaced by this instance's values",
                   "structural modules only (no logic of their own)"],
           build: () => [{ operation: "flatten_instance", instance: inst }] };
}

export function moveIntoSpec(_c: Ctx, nodes: SchNode[], target: SchNode): EditSpec | string {
  if (target.kind !== "instance" || target.group_size > 1) return `${target.label} cannot receive instances`;
  const paths = nodes.filter((n) => n.id !== target.id).flatMap(pathsOf);
  if (!paths.length) return "nothing to move";
  if (nodes.some((n) => n.group_size > 1)) return "generate copies cannot be moved";
  const into = pathsOf(target)[0];
  return { title: `Move ${paths.length === 1 ? leaf(paths[0]) : `${paths.length} instances`} into ${target.label}`,
           lines: [...paths.map((p) => `${p} → ${into}.${leaf(p)}`), `module ${target.definition} gets the ports they need`],
           build: () => paths.map((p) => ({ operation: "move_instance", instance: p, into })) };
}

export function moveOutSpec(c: Ctx, nodes: SchNode[]): EditSpec | string {
  if (!c.scopeParent) return `${leaf(c.scope)} is the top: there is no level above`;
  if (nodes.some((n) => n.group_size > 1)) return "generate copies cannot be moved";
  const paths = nodes.flatMap(pathsOf);
  return { title: `Move ${paths.length === 1 ? leaf(paths[0]) : `${paths.length} instances`} out of ${leaf(c.scope)}`,
           lines: [...paths.map((p) => `${p} → ${c.scopeParent}.${leaf(p)}`),
                   `${c.scopeDef} loses the output ports only they drove and gains ports for nets it still shares with them`],
           build: () => paths.map((p) => ({ operation: "move_instance_out", instance: p })) };
}

export function cloneSpec(c: Ctx, nodes: SchNode[]): EditSpec | string {
  if (nodes.some((n) => n.group_size > 1)) return "generate copies cannot be cloned";
  const paths = nodes.flatMap(pathsOf);
  if (!paths.length) return "select the instances to clone";
  const one = paths.length === 1;
  return {
    title: `Clone ${one ? leaf(paths[0]) : `${paths.length} instances`} in ${leaf(c.scope)}`,
    lines: [...paths.slice(0, 8), "same module; parameters copied (override later with Set parameter); outputs stay open"],
    fields: [{ key: "name", label: one ? "new instance name" : "name suffix", value: one ? "" : "_copy", placeholder: one ? "e.g. u_gpu2" : "_copy" },
             { key: "inh", label: "inputs", value: "no", options: ["no", "yes"] }],
    build: (v) => {
      const nm = v.name.trim();
      if (!nm || !IDENT.test(one ? nm : `x${nm}`)) return one ? "enter a valid instance name" : "enter a suffix of letters, digits and _";
      return paths.map((p) => ({ operation: "clone_instance", instance: p, instance_name: one ? nm : `${leaf(p)}${nm}`, inherit_inputs: v.inh === "yes" }));
    },
  };
}

const runOr = (c: Ctx, s: EditSpec | string) => (typeof s === "string" ? c.fail(s) : c.run(s));

// ------------------------------------------------------------------------------------------------ instances
export function nodeMenu(c: Ctx, node: SchNode): MenuState["items"] {
  const inst = node.members[0] ?? node.id;
  const def = node.definition ?? "?";
  const sel = c.selNodes.includes(node.id) && c.selNodes.length > 1
    ? c.selNodes.map((id) => c.graph?.nodes.find((n) => n.id === id)).filter((n): n is SchNode => !!n && n.kind === "instance") : [];
  const selPaths = sel.flatMap((n) => n.members.length ? n.members : [n.id]);
  const siblings = (c.graph?.nodes ?? []).filter((n) => n.kind === "instance" && n.id !== node.id && n.group_size === 1);
  const generated = node.group_size > 1;
  const items: MenuEntry[] = [];
  if (sel.length > 1) {
    items.push(
      { id: "nodes-group", label: `Group ${sel.length} instances into a new module…`, hint: "Ctrl+G", disabled: roDis(c), run: () => runOr(c, groupSpec(c, sel)) },
      { id: "nodes-move", label: `Move ${sel.length} instances into ▸`, disabled: roDis(c, siblings.filter((s) => !c.selNodes.includes(s.id)).length ? undefined : "no other sibling"),
        sub: c.readOnly ? undefined : siblings.filter((s) => !c.selNodes.includes(s.id)).map((s) => ({ id: `nodes-move-${s.label}`, label: `${s.label} (${s.definition})`,
          run: () => runOr(c, moveIntoSpec(c, sel, s)) })) },
      { id: "nodes-out", label: `Move ${sel.length} instances out to ${c.scopeParent ? leaf(c.scopeParent) : "—"}`,
        disabled: roDis(c, c.scopeParent ? undefined : "this is the top level"), run: () => runOr(c, moveOutSpec(c, sel)) },
      { id: "nodes-param", label: `Set a parameter on ${selPaths.length} instances…`, disabled: roDis(c), run: () => c.run({
        title: `Set a parameter on ${selPaths.length} instances`, lines: selPaths,
        fields: [{ key: "name", label: "parameter", value: "" }, { key: "value", label: "value", value: "" }],
        build: (v) => (!v.name.trim() || !v.value.trim() ? "enter the parameter and its value"
          : [{ operation: "bulk_set_parameter", instances: selPaths, name: v.name.trim(), value: /^-?\d+$/.test(v.value.trim()) ? Number(v.value.trim()) : v.value.trim() }]) }) },
      { id: "nodes-remove", label: `Remove ${sel.length} instances`, danger: true, disabled: roDis(c), run: () => c.run({
        title: `Remove ${sel.length} instances`, lines: selPaths, accept: false,
        build: () => selPaths.map((p) => ({ operation: "remove_ip", instance: p })) }) },
      { id: "nodes-clone", label: `Clone ${sel.length} instances…`, disabled: roDis(c), run: () => runOr(c, cloneSpec(c, sel)) },
      { id: "nodes-clear", label: "Clear selection", run: () => c.onSelectNodes([]) }, "-");
  }
  items.push(
    { id: "node-props", label: "Properties", run: () => c.onProps({ type: "instance", path: inst }) },
    { id: "node-drill", label: "Drill in", disabled: node.children ? undefined : "no children", run: () => c.onDrill(inst) },
    { id: "node-rtl", label: "Open RTL", run: () => c.onOpenSource(inst) },
    { id: "node-ports", label: "Port map", run: () => c.onPortMap(inst) },
    ...(c.onConnectivity ? [{ id: "node-conn", label: "Connectivity trace (connected instances)", run: () => c.onConnectivity!(inst) }] : []),
    ...(c.onLogicDetail ? [{ id: "node-logic", label: "Logic Detail", run: () => c.onLogicDetail!(inst) }] : []),
    ...(c.onIoStudio ? [{ id: "node-io", label: "IO Studio (.io)…", run: () => c.onIoStudio!(inst) }] : []),
      ...(c.onSpecStudio ? [{ id: "node-spec", label: "Spec Studio\u2026", run: () => c.onSpecStudio!(inst) }] : []), "-",
    { id: "node-addport", label: `Add port to ${def}…`, disabled: roDis(c), run: () => c.run({
      title: `Add a port to module ${def}`, lines: [`every instance of ${def} gets the port (unconnected)`],
      fields: [{ key: "name", label: "name", value: "" }, { key: "dir", label: "direction", value: "input", options: ["input", "output", "inout"] }, { key: "w", label: "width", value: "1" }],
      build: (v) => (!IDENT.test(v.name.trim()) ? "enter a port name"
        : [{ operation: "add_port", module: def, name: v.name.trim(), direction: v.dir, width: Math.max(1, Number(v.w) || 1) }]) }) },
    { id: "node-disc-all", label: "Disconnect all inputs…", disabled: roDis(c), run: () => {
      c.instDef(inst).then((d) => {
        const ps = d.ports.filter((p) => p.connected && p.direction === "input").map((p) => node.members.length > 1 ? node.members.map((m) => `${m}.${p.name}`) : [`${inst}.${p.name}`]).flat();
        if (!ps.length) { c.fail(`${leaf(inst)} has no connected input`); return; }
        c.run({ title: `Disconnect every input of ${leaf(inst)}${generated ? ` (${node.members.length} copies)` : ""}`, lines: ps.slice(0, 12), accept: true,
                build: () => [{ operation: "bulk_disconnect", ports: ps }] });
      }).catch((e) => c.fail(e.message));
    } },
    { id: "node-named", label: "Convert to named connections", disabled: roDis(c, generated ? "a generate copy: convert the statement from one copy's RTL" : undefined),
      run: () => c.run({ title: `Convert the connections of ${leaf(inst)} to .port(expr)`, build: () => [{ operation: "convert_named", instance: inst }] }) },
    { id: "node-param", label: "Parameters…", disabled: roDis(c), run: () => c.onDesign("param", inst) }, "-",
    { id: "node-restructure", label: "Restructure ▸", disabled: roDis(c), sub: c.readOnly ? undefined : [
      { id: "node-flatten", label: `Ungroup (flatten into ${leaf(c.scope)})`, hint: "Ctrl+Shift+G",
        disabled: !node.children ? "a leaf: nothing to ungroup" : generated ? "generate copies" : undefined, run: () => runOr(c, ungroupSpec(c, node)) },
      { id: "node-out", label: `Move out to ${c.scopeParent ? leaf(c.scopeParent) : "—"} (one level up)`,
        disabled: !c.scopeParent ? "this is the top level" : generated ? "generate copies" : undefined, run: () => runOr(c, moveOutSpec(c, [node])) },
      { id: "node-wrap", label: "Wrap in a new module…", disabled: generated ? "generate copies: select the group in its parent" : undefined,
        run: () => runOr(c, groupSpec(c, [node])) },
      { id: "node-clone", label: "Clone…", disabled: generated ? "generate copies cannot be cloned" : undefined, run: () => runOr(c, cloneSpec(c, [node])) },
    ] },
    { id: "node-move", label: "Move into ▸", disabled: roDis(c, siblings.length && !generated ? undefined : "no sibling instance"), sub: c.readOnly ? undefined : siblings.map((s) => ({
      id: `node-move-${s.label}`, label: `${s.label} (${s.definition})`, run: () => runOr(c, moveIntoSpec(c, [node], s)) })) },
    { id: "node-replace", label: "Replace IP…", disabled: roDis(c, generated ? "generate copies" : undefined), run: () => c.onDesign("replace", inst) },
    { id: "node-remove", label: "Remove instance…", danger: true, disabled: roDis(c, generated ? "generate copies" : undefined), hint: "Del", run: () => c.onDesign("remove", inst) },
  );
  return items;
}

// ------------------------------------------------------------------------------------------------ canvas
export function paneMenu(c: Ctx): MenuState["items"] {
  return [
    { id: "pane-addsig", label: `Add wire to ${c.scopeDef}…`, disabled: roDis(c), run: () => c.run({
      title: `Add a wire to ${c.scopeDef}`, fields: [{ key: "name", label: "name", value: "" }, { key: "w", label: "width", value: "1" }],
      build: (v) => (!IDENT.test(v.name.trim()) ? "enter a name" : [{ operation: "add_signal", module: c.scopeDef, name: v.name.trim(), width: Math.max(1, Number(v.w) || 1) }]) }) },
    { id: "pane-addport", label: `Add port to ${c.scopeDef}…`, disabled: roDis(c), run: () => c.run({
      title: `Add a port to ${c.scopeDef}`,
      fields: [{ key: "name", label: "name", value: "" }, { key: "dir", label: "direction", value: "input", options: ["input", "output", "inout"] }, { key: "w", label: "width", value: "1" }],
      build: (v) => (!IDENT.test(v.name.trim()) ? "enter a name" : [{ operation: "add_port", module: c.scopeDef, name: v.name.trim(), direction: v.dir, width: Math.max(1, Number(v.w) || 1) }]) }) },
    { id: "pane-addip", label: "Add IP…", disabled: roDis(c), run: c.onAddIp },
    { id: "pane-newmod", label: `New module in ${c.scopeDef}…`, disabled: roDis(c), run: () => c.run({
      title: `A new module, instantiated in ${c.scopeDef}`, lines: ["a new file in the project (listed in project.yaml); the instance has every port open"],
      fields: [{ key: "module", label: "module name", value: "" }, { key: "inst", label: "instance name", value: "" },
               { key: "ports", label: "Ports of the new module", value: "[]", kind: "ports" },
               { key: "body", label: "RTL of the module (optional, goes below the port list; leave empty to write it later in the editor)", value: "", kind: "text",
                 placeholder: "assign dout = din;\n\nalways_ff @(posedge clk) ..." }],
      build: (v) => {
        if (!IDENT.test(v.module.trim()) || !IDENT.test(v.inst.trim())) return "enter the module and instance names";
        const ports = parsePorts(v.ports);
        if (typeof ports === "string") return ports;
        const bad = reservedUse([v.module.trim(), v.inst.trim(), ...ports.map((p) => p.name)], v.body ?? "");
        if (bad) return bad;
        return [{ operation: "create_module", module: v.module.trim(), ports, body: v.body ?? "", parent: c.scope, instance_name: v.inst.trim() }];
      } }) },
    { id: "pane-ungroup", label: `Ungroup this level (flatten ${leaf(c.scope)} into ${c.scopeParent ? leaf(c.scopeParent) : "—"})`,
      disabled: roDis(c, c.scopeParent ? undefined : "the top cannot be ungrouped"),
      run: () => c.run({ title: `Ungroup ${leaf(c.scope)} (flatten it into ${c.scopeParent ? leaf(c.scopeParent) : ""})`,
        lines: [`every child of ${c.scopeDef} and its internal nets move up into the parent`, "structural modules only (no logic of their own)"],
        build: () => [{ operation: "flatten_instance", instance: c.scope }] }) },
    "-",
    { id: "pane-view", label: c.detail ? "Grouped view" : "Pins view (pin-level editing)", run: c.onToggleView },
    { id: "pane-up", label: "Up one level", run: c.onUp },
    ...(c.selPins.length || c.selNodes.length ? [{ id: "pane-clear", label: "Clear selection", hint: "Esc", run: () => { c.onSelectPinList([]); c.onSelectNodes([]); } }] : []),
  ];
}

// ------------------------------------------------------------------------------------------------ selection bar
export function SelectionBar({ c, onMenu }: { c: Ctx; onMenu: (m: MenuState) => void }) {
  if (c.selPins.length < 2 && c.selNodes.length < 2) return null;
  const pins = c.selPins.length >= 2;
  const open = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    if (pins) onMenu({ x: r.left, y: r.bottom + 2, title: `${c.selPins.length} pins`, items: multiPinMenu(c) });
    else {
      const n = c.graph?.nodes.find((x) => x.id === c.selNodes[0]);
      if (n) onMenu({ x: r.left, y: r.bottom + 2, title: `${c.selNodes.length} instances`, items: nodeMenu(c, n).slice(0, 7) });
    }
  };
  return (
    <div className="selbar" data-testid="selbar">
      <b data-testid="selbar-count">{pins ? `${c.selPins.length} pins` : `${c.selNodes.length} instances`} selected</b>
      <button className="primary" data-testid="selbar-actions" onClick={open}>Actions ▾</button>
      <button data-testid="selbar-clear" onClick={() => { c.onSelectPinList([]); c.onSelectNodes([]); }}>Clear (Esc)</button>
      <span className="muted small">{pins ? "drag a wire from a driver onto any selected pin to fan out · Del disconnects"
        : "Ctrl+G groups · drag onto a sibling to move into it · drag onto the parent breadcrumb to move out"}</span>
    </div>);
}


/** The structure actions as ONE list: the toolbar buttons and the Build menu both come from here (right-click shows the same items for what you clicked). */
function selectedInstances(c: Ctx): SchNode[] { return (c.graph?.nodes ?? []).filter((n) => c.selNodes.includes(n.id) && n.kind === "instance"); }
const PICK = "select instances first (Ctrl+click, or Shift+drag a box on the canvas)";

export function toolActions(c: Ctx): { id: string; label: string; title: string; disabled?: string; run: () => void }[] {
  const sel = selectedInstances(c);
  const pick = sel.length ? undefined : PICK;
  const pane = paneMenu(c);
  const item = (id: string) => pane.find((i): i is MenuItem => i !== "-" && i.id === id);
  return [
    { id: "tool-clone", label: "Clone", title: "Copy the selected instances (same module and parameters, outputs open)", disabled: pick, run: () => runOr(c, cloneSpec(c, sel)) },
    { id: "tool-wrap", label: "Wrap", title: "Put the selected instances into a new module (outer wrapper); internal nets can be promoted to ports", disabled: pick, run: () => runOr(c, groupSpec(c, sel)) },
    { id: "tool-newmod", label: "New module", title: "A new module with a port table, instantiated in this level", run: () => item("pane-newmod")?.run?.() },
    { id: "tool-addip", label: "Add IP", title: "Pick an IP from the catalog (or drag it onto the canvas; drop it on an instance to put it inside)", run: c.onAddIp },
  ];
}

export function buildMenu(c: Ctx): MenuState["items"] {
  const sel = selectedInstances(c);
  const anchor = sel[0];
  const keep = new Set(["node-wrap", "node-clone", "node-flatten", "node-addport"]);
  const fromNodes = anchor ? nodeMenu(c, anchor).filter((i): i is MenuItem => i !== "-" && (i.id.startsWith("nodes-") || keep.has(i.id)) && i.id !== "nodes-clear") : [];
  const pane = paneMenu(c);
  const pick = (...ids: string[]) => pane.filter((i): i is MenuItem => i !== "-" && ids.includes(i.id));
  return [
    ...(fromNodes.length ? [{ id: "bm-sel", label: `${sel.length} instance${sel.length === 1 ? "" : "s"} selected`, disabled: "heading" } as MenuItem, ...fromNodes]
      : [{ id: "bm-none", label: "Selected instances: " + PICK, disabled: PICK } as MenuItem]),
    "-",
    ...pick("pane-newmod", "pane-addip", "pane-ungroup"),
    "-",
    { id: "bm-wraptop", label: "Wrap the whole design in a new top module...",
      run: () => c.run({ title: "Wrap the whole design in a new top module", lines: ["a new module with the same ports as the current top, one instance of it, and it becomes the project's top"],
        fields: [{ key: "module", label: "New top module", value: "", placeholder: "chip_top" }, { key: "name", label: "Instance name", value: "u_core" }],
        build: (v) => (/^[A-Za-z_][A-Za-z0-9_$]*$/.test((v.module ?? "").trim()) && /^[A-Za-z_][A-Za-z0-9_$]*$/.test((v.name ?? "").trim())
          ? [{ operation: "wrap_top", module: v.module.trim(), instance_name: v.name.trim() }] : "enter valid module and instance names") }) },
    { id: "bm-settop", label: "Set an existing module as the top...",
      run: () => c.run({ title: "Set the project's top", lines: ["the design is rebuilt from this module"],
        fields: [{ key: "top", label: "Top module", value: "", placeholder: "module name" }],
        build: (v) => (/^[A-Za-z_][A-Za-z0-9_$]*$/.test((v.top ?? "").trim()) ? [{ operation: "set_top", top: v.top.trim() }] : "enter a module name") }) },
  ];
}
