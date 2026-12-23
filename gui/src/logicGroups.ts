// Functional grouping (Logic Detail: Functional) of the operator-level logic graph. Pure function over the SAME LGraph:
// groups come from OPERATOR STRUCTURE only (what an operator is and who consumes it), never from signal names.
//   root     a DFF / PROCESS / unmodelled node, or an operator whose output is not consumed by exactly one combinational operator
//   absorb   an operator whose only consumer is a combinational operator joins that consumer's group
//   label    the category of the root operator; anything that cannot be classified reliably is a generic "Expression"
// Signals and constants are not grouped: they are the group's inputs and outputs.
import type { LGraph, LNode } from "./logicTypes";

export type GroupKind = "select" | "compare" | "register" | "reduction" | "arithmetic" | "logic" | "bits" | "process" | "expression";

export interface LogicGroup {
  id: string;                 // the root node's id: stable across requests, like the node ids
  kind: GroupKind;
  label: string;
  root: string;
  members: string[];          // operator node ids, the root included
  inputs: string[];           // nodes outside the group that drive a member (signals, constants, other groups' operators)
  outputs: string[];          // nodes outside the group that a member drives
}

const CAT: Record<string, GroupKind> = {
  MUX: "select", DFF: "register", PROCESS: "process",
  EQ: "compare", NE: "compare", CEQ: "compare", CNE: "compare", WEQ: "compare", WNE: "compare", LT: "compare", LE: "compare", GT: "compare", GE: "compare",
  RAND: "reduction", ROR: "reduction", RXOR: "reduction", RNAND: "reduction", RNOR: "reduction", RXNOR: "reduction",
  ADD: "arithmetic", SUB: "arithmetic", MUL: "arithmetic", DIV: "arithmetic", MOD: "arithmetic", POW: "arithmetic", NEG: "arithmetic", PLUS: "arithmetic",
  SHL: "arithmetic", SHR: "arithmetic", ASHL: "arithmetic", ASHR: "arithmetic",
  AND: "logic", OR: "logic", XOR: "logic", XNOR: "logic", NOT: "logic", LAND: "logic", LOR: "logic", LNOT: "logic",
  CONCAT: "bits", DYN_SELECT: "bits", REPLICATE: "bits", BIT_SELECT: "bits", PART_SELECT: "bits", ZEXT: "bits", SEXT: "bits", TRUNC: "bits", SIGNED: "bits", UNSIGNED: "bits",
};
const LABEL: Record<GroupKind, string> = {
  select: "Select", compare: "Compare", register: "Register", reduction: "Reduction", arithmetic: "Arithmetic",
  logic: "Logic", bits: "Bit manipulation", process: "Process", expression: "Expression",
};
// operators that end a group: they are never absorbed into a consumer, and nothing is absorbed through them
const SEQUENTIAL = new Set(["DFF", "PROCESS"]);
const isLeaf = (n: LNode) => n.op === "SIGNAL" || n.op === "CONST" || n.op === "EXPAND";

export function groupLogic(g: LGraph): LogicGroup[] {
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  const consumers = new Map<string, string[]>();
  for (const n of g.nodes) for (const p of n.pins) {
    if (!p.src || !byId.has(p.src)) continue;
    const l = consumers.get(p.src);
    if (l) { if (!l.includes(n.id)) l.push(n.id); } else consumers.set(p.src, [n.id]);
  }
  // the group an operator belongs to: follow "my only consumer is a combinational operator" up to the root
  const rootOf = new Map<string, string>();
  const find = (id: string, seen: Set<string> = new Set()): string => {
    const hit = rootOf.get(id);
    if (hit) return hit;
    const n = byId.get(id)!;
    const cs = consumers.get(id) ?? [];
    let r = id;
    if (cs.length === 1 && !seen.has(id)) {
      const c = byId.get(cs[0])!;
      if (!isLeaf(c) && !SEQUENTIAL.has(c.op) && !SEQUENTIAL.has(n.op)) { seen.add(id); r = find(c.id, seen); }
    }
    rootOf.set(id, r);
    return r;
  };
  const ops = g.nodes.filter((n) => !isLeaf(n));
  const members = new Map<string, string[]>();
  for (const n of ops) {
    const r = find(n.id);
    const l = members.get(r);
    if (l) l.push(n.id); else members.set(r, [n.id]);
  }
  const out: LogicGroup[] = [];
  for (const [root, ids] of members) {
    const kind: GroupKind = CAT[byId.get(root)!.op] ?? "expression";
    const inside = new Set(ids);
    const inputs = new Set<string>(), outputs = new Set<string>();
    for (const id of ids) {
      for (const p of byId.get(id)!.pins) if (p.src && byId.has(p.src) && !inside.has(p.src)) inputs.add(p.src);
      for (const c of consumers.get(id) ?? []) if (!inside.has(c)) outputs.add(c);
    }
    out.push({ id: root, kind, label: LABEL[kind], root, members: ids, inputs: [...inputs], outputs: [...outputs] });
  }
  return out.sort((a, b) => (a.id < b.id ? -1 : 1));
}

export const GROUP_PREFIX = "G:";

/** The graph the Functional view draws: every group that is not in `open` becomes ONE node (id "G:<root>") whose pins are the
 *  nodes that drive the group; nodes outside it that read the group read that node. Groups in `open` stay as their operators.
 *  Derived from the full graph every time: nothing is lost, and the full graph is what Trace and the inspector work on. */
export function collapseGroups(g: LGraph, groups: LogicGroup[], open: Set<string>): LGraph {
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  const closed = groups.filter((x) => !open.has(x.id));
  const toGroup = new Map<string, string>();
  for (const x of closed) for (const m of x.members) toGroup.set(m, GROUP_PREFIX + x.id);
  const remap = (s: string | null) => (s ? (toGroup.get(s) ?? s) : s);
  const nodes: LNode[] = g.nodes.filter((n) => !toGroup.has(n.id)).map((n) => ({ ...n, pins: n.pins.map((p) => ({ ...p, src: remap(p.src) })) }));
  for (const x of closed) {
    const root = byId.get(x.root)!;
    const ops = x.members.map((m) => byId.get(m)!.op);
    nodes.push({
      ...root, id: GROUP_PREFIX + x.id, op: "GROUP", label: x.members.length > 1 ? `${x.label} \u00b7 ${x.members.length} ops` : x.label,
      pins: x.inputs.map((id, i) => ({ name: `in${i}`, src: remap(id), lo: 0, width: byId.get(id)?.width ?? null })),
      params: { kind: x.kind, members: String(x.members.length) }, expr_text: ops.join(" \u2192 "), is_input: false, is_output: false,
      expression_ids: x.members.flatMap((m) => byId.get(m)!.expression_ids), endpoint_id: null, const: null,
    });
  }
  return { ...g, nodes };
}
