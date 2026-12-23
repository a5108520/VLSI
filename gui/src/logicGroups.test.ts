import { describe, expect, it } from "vitest";
import { collapseGroups, groupLogic } from "./logicGroups";
import type { LGraph, LNode } from "./logicTypes";

const node = (id: string, op: string, pins: { name: string; src: string | null }[] = [], label = id): LNode => ({
  id, op, label, width: 8, signed: false, pins: pins.map((p) => ({ ...p, lo: 0, width: null })), instance_path: "t", language: "SV",
  endpoint_id: null, const: null, params: {}, expression_ids: [], region_id: null, expr_text: null, process_tree_id: null,
  reason: null, param_context: {}, is_output: false, is_input: false,
});
const graph = (nodes: LNode[]): LGraph => ({
  graph_id: "g", snapshot_id: "s", instance_path: "t", nodes, boundaries: [], partial: false, notes: [], limits: {},
});

const A = [
  node("data", "SIGNAL"), node("mask", "SIGNAL"), node("en", "SIGNAL"), node("zero", "CONST"), node("clk", "SIGNAL"), node("rst", "SIGNAL"),
  node("and", "AND", [{ name: "a", src: "data" }, { name: "b", src: "mask" }]),
  node("mux", "MUX", [{ name: "sel", src: "en" }, { name: "true", src: "and" }, { name: "false", src: "zero" }]),
  node("sel_data", "SIGNAL", [{ name: "d", src: "mux" }]),
  node("a5", "CONST"), node("eq", "EQ", [{ name: "a", src: "sel_data" }, { name: "b", src: "a5" }]),
  node("dff", "DFF", [{ name: "d", src: "eq" }, { name: "clk", src: "clk" }, { name: "rst", src: "rst" }]),
  node("done", "SIGNAL", [{ name: "d", src: "dff" }]),
  node("hdr", "SIGNAL"), node("ror", "ROR", [{ name: "a", src: "hdr" }]), node("nz", "SIGNAL", [{ name: "d", src: "ror" }]),
];

describe("groupLogic", () => {
  it("groups the example by structure: the AND joins the MUX, EQ / DFF / reduction stand alone", () => {
    const gs = groupLogic(graph(A));
    const by = Object.fromEntries(gs.map((x) => [x.id, x]));
    expect(Object.keys(by).sort()).toEqual(["dff", "eq", "mux", "ror"]);
    expect(by.mux.kind).toBe("select");
    expect(by.mux.members.sort()).toEqual(["and", "mux"]);
    expect(by.eq.kind).toBe("compare");
    expect(by.dff.kind).toBe("register");
    expect(by.ror.kind).toBe("reduction");
  });
  it("a group lists what feeds it and what it feeds (the register group gets clock and reset)", () => {
    const by = Object.fromEntries(groupLogic(graph(A)).map((x) => [x.id, x]));
    expect(by.mux.inputs.sort()).toEqual(["data", "en", "mask", "zero"]);
    expect(by.mux.outputs).toEqual(["sel_data"]);
    expect(by.dff.inputs.sort()).toEqual(["clk", "eq", "rst"]);
    expect(by.dff.outputs).toEqual(["done"]);
  });
  it("every operator is in exactly one group, and signals / constants are in none", () => {
    const gs = groupLogic(graph(A));
    const all = gs.flatMap((x) => x.members).sort();
    expect(all).toEqual(["and", "dff", "eq", "mux", "ror"]);
  });
  it("an operator with two consumers is not absorbed; names never decide a group", () => {
    const g = graph([
      node("a", "SIGNAL"), node("b", "SIGNAL"),
      node("x", "AND", [{ name: "a", src: "a" }, { name: "b", src: "b" }], "is_a_register_next"),   // a misleading label
      node("n1", "NOT", [{ name: "a", src: "x" }]), node("n2", "ROR", [{ name: "a", src: "x" }]),
      node("o1", "SIGNAL", [{ name: "d", src: "n1" }]), node("o2", "SIGNAL", [{ name: "d", src: "n2" }]),
    ]);
    const by = Object.fromEntries(groupLogic(g).map((x) => [x.id, x]));
    expect(by.x.kind).toBe("logic");
    expect(Object.keys(by).sort()).toEqual(["n1", "n2", "x"]);
  });
  it("opaque nodes stay visible as their own group; a loop terminates", () => {
    const g = graph([
      node("p", "PROCESS"), node("u", "UNKNOWN"),
      node("x", "NOT", [{ name: "a", src: "y" }]), node("y", "NOT", [{ name: "a", src: "x" }]),
    ]);
    const by = Object.fromEntries(groupLogic(g).map((x) => [x.id, x]));
    expect(by.p.kind).toBe("process");
    expect(by.u.kind).toBe("expression");
    expect(Object.values(by).flatMap((x) => x.members).sort()).toEqual(["p", "u", "x", "y"]);
  });
});

describe("collapseGroups", () => {
  const g = graph(A);
  const groups = groupLogic(g);
  it("a closed group is one node fed by its inputs and read by what the group drove", () => {
    const c = collapseGroups(g, groups, new Set());
    const ids = c.nodes.map((n) => n.id).sort();
    expect(ids).not.toContain("and");
    expect(ids).not.toContain("mux");
    expect(ids).toContain("G:mux");
    const grp = c.nodes.find((n) => n.id === "G:mux")!;
    expect(grp.op).toBe("GROUP");
    expect(grp.pins.map((p) => p.src).sort()).toEqual(["data", "en", "mask", "zero"]);
    expect(c.nodes.find((n) => n.id === "sel_data")!.pins[0].src).toBe("G:mux");
    expect(c.nodes.find((n) => n.id === "G:dff")!.pins.map((p) => p.src).sort()).toEqual(["G:eq", "clk", "rst"]);
  });
  it("an open group keeps its operators, and closing again gives the same graph", () => {
    const open = collapseGroups(g, groups, new Set(["mux"]));
    expect(open.nodes.map((n) => n.id)).toContain("and");
    expect(open.nodes.map((n) => n.id)).not.toContain("G:mux");
    expect(collapseGroups(g, groups, new Set(groups.map((x) => x.id))).nodes.map((n) => n.id).sort()).toEqual(g.nodes.map((n) => n.id).sort());
  });
});
