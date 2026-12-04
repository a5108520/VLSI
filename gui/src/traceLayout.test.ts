import { describe, expect, it } from "vitest";
import { commonScope, edgeLabel, traceGraph } from "./traceLayout";
import type { TraceEdge, TraceNode, TraceResult } from "./types";

const n = (path: string, inst: string, kind = "port"): TraceNode =>
  ({ endpoint_id: path, path, kind, instance_path: inst, width: 1, depth: 0, direction: "input" });
const e = (source: string, target: string, x: Partial<TraceEdge> = {}): TraceEdge =>
  ({ source, target, kind: "connection", layer: "net", mapping: "full", source_lsb: null, target_lsb: null,
     width: 1, target_width: 1, hops: 1, via: [], detail: null, ...x });

describe("trace schematic layout", () => {
  it("finds the deepest common scope", () => {
    expect(commonScope(["top.a.b", "top.a.c", "top.a"])).toBe("top.a");
    expect(commonScope(["top.ab", "top.a"])).toBe("top");   // by segment, not by character
    expect(commonScope([])).toBe("");
  });

  it("labels only partial connections", () => {
    expect(edgeLabel(e("a", "b"))).toBe("");
    expect(edgeLabel(e("a", "b", { source_lsb: 0, target_lsb: 0, width: 8, target_width: 8 }))).toBe("");
    expect(edgeLabel(e("a", "b", { source_lsb: 0, target_lsb: 12, width: 4, target_width: 16 }))).toBe("[3:0]→[15:12]");
  });

  it("nests endpoints in their instance boxes, only what the trace reached", () => {
    const t: TraceResult = {
      root: "top.clk", direction: "loads", mode: "hierarchical", max_depth: 9, max_nodes: 99, truncated: false,
      nodes: [n("top.clk", "top"), n("top.u_a.clk", "top.u_a"), n("top.u_a.u_b.clk", "top.u_a.u_b"), n("top.u_c.clk", "top.u_c")],
      edges: [e("top.clk", "top.u_a.clk"), e("top.u_a.clk", "top.u_a.u_b.clk"), e("top.clk", "top.u_c.clk"), e("top.clk", "top.gone")],
      groups: [], notes: [],
    };
    const g = traceGraph(t);
    const top = g.children[0];
    expect(top.id).toBe("g:top");
    const ids = (x: any): string[] => [x.id, ...(x.children ?? []).flatMap(ids)];
    expect(ids(top).sort()).toEqual(["g:top", "g:top.u_a", "g:top.u_a.u_b", "g:top.u_c", "top.clk", "top.u_a.clk", "top.u_a.u_b.clk", "top.u_c.clk"].sort());
    const ua = top.children.find((c: any) => c.id === "g:top.u_a");
    expect(ua.children.map((c: any) => c.id).sort()).toEqual(["g:top.u_a.u_b", "top.u_a.clk"]);
    expect(g.edges).toHaveLength(3);   // an edge to an endpoint the trace does not list is dropped
  });
});
