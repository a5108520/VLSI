import { describe, expect, it } from "vitest";
import { traceLogic, wireId } from "./logicTrace";
import type { LGraph, LNode } from "./logicTypes";

const node = (id: string, op: string, pins: { name: string; src: string | null }[] = []): LNode => ({
  id, op, label: id, width: 8, signed: false, pins: pins.map((p) => ({ ...p, lo: 0, width: null })), instance_path: "t", language: "SV",
  endpoint_id: null, const: null, params: {}, expression_ids: [], region_id: null, expr_text: null, process_tree_id: null,
  reason: null, param_context: {}, is_output: false, is_input: false,
});
const graph = (nodes: LNode[], partial = false): LGraph => ({
  graph_id: "g", snapshot_id: "s", instance_path: "t", nodes, boundaries: [], partial, notes: [], limits: {},
});

// path A: data, mask -> AND -> MUX(sel=en, false=zero) -> sel_data -> EQ(const) -> DFF(clk, rst) -> done      path B: hdr -> ROR -> nz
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

describe("traceLogic", () => {
  it("fan-in of done is path A (clock and reset included) and leaves path B alone", () => {
    const r = traceLogic(graph(A), "done", "in");
    expect([...r.nodes].sort()).toEqual(["a5", "and", "clk", "data", "dff", "done", "en", "eq", "mask", "mux", "rst", "sel_data", "zero"]);
    expect(r.nodes.has("hdr") || r.nodes.has("ror") || r.nodes.has("nz")).toBe(false);
    expect(r.wires.has(wireId("en", "mux", "sel"))).toBe(true);
    expect(r.wires.has(wireId("hdr", "ror", "a"))).toBe(false);
  });
  it("fan-out of data reaches done through the flop but not the clock or the other path", () => {
    const r = traceLogic(graph(A), "data", "out");
    expect([...r.nodes].sort()).toEqual(["and", "data", "dff", "done", "eq", "mux", "sel_data"]);
    expect(r.nodes.has("clk")).toBe(false);
  });
  it("both = fan-in plus fan-out; fan-out is not followed from the fan-in side", () => {
    const r = traceLogic(graph(A), "eq", "both");
    expect(r.nodes.has("dff") && r.nodes.has("done")).toBe(true);        // out
    expect(r.nodes.has("data") && r.nodes.has("a5")).toBe(true);         // in
    expect(r.nodes.has("clk")).toBe(false);                              // clk only feeds the DFF: a sibling input, not on eq's cone
    expect(r.nodes.has("rst")).toBe(false);
  });
  it("a combinational loop ends the walk", () => {
    const loop = graph([node("x", "NOT", [{ name: "a", src: "y" }]), node("y", "NOT", [{ name: "a", src: "x" }])]);
    expect([...traceLogic(loop, "x", "in").nodes].sort()).toEqual(["x", "y"]);
  });
  it("a partial graph says so, and an unknown root is empty", () => {
    expect(traceLogic(graph(A, true), "done", "in").partial).toBe(true);
    const r = traceLogic(graph(A), "nope", "in");
    expect(r.nodes.size).toBe(0);
  });
});