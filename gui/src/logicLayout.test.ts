import { beforeEach, describe, expect, it, vi } from "vitest";
import type { LGraph, LNode } from "./logicTypes";

const mockElkLayout = vi.fn(async (g: { children?: { id: string; width: number; height: number }[]; edges?: { id: string }[] }) => ({
  children: (g.children ?? []).map((c, idx) => ({
    id: c.id,
    x: idx * 120,
    y: idx * 20,
    width: c.width,
    height: c.height,
  })),
  edges: (g.edges ?? []).map((e, idx) => ({
    id: e.id,
    sections: [{ startPoint: { x: idx * 10, y: 10 }, endPoint: { x: idx * 10 + 80, y: 10 } }],
  })),
}));

vi.mock("./layout", () => ({
  elkLayout: (...args: unknown[]) => mockElkLayout(...(args as [any])),
}));

import {
  clearLogicLayoutCache,
  layoutLogic,
  LOGIC_LAYOUT_CACHE_MAX,
  logicLayoutCacheStats,
  logicLayoutKey,
} from "./logicLayout";

function makeNode(id: string, overrides: Partial<LNode> = {}): LNode {
  return {
    id,
    op: "SIGNAL",
    label: id,
    width: 1,
    signed: false,
    pins: [],
    instance_path: "top.u0",
    language: "sv",
    endpoint_id: null,
    const: null,
    params: {},
    expression_ids: [],
    region_id: null,
    expr_text: null,
    process_tree_id: null,
    reason: null,
    param_context: {},
    is_output: false,
    is_input: false,
    ...overrides,
  };
}

function makeGraph(tag: string, extraNode = false): LGraph {
  const nodes: LNode[] = [
    makeNode(`in_${tag}`, { is_input: true }),
    makeNode(`op_${tag}`, { op: "AND", label: "AND", pins: [{ name: "a", src: `in_${tag}`, lo: 0, width: 1 }] }),
    makeNode(`out_${tag}`, { is_output: true, pins: [{ name: "d", src: `op_${tag}`, lo: 0, width: 1 }] }),
  ];
  if (extraNode) {
    nodes.push(makeNode(`extra_${tag}`, { op: "CONST", label: "1'b1" }));
  }
  return {
    graph_id: `g_${tag}`,
    snapshot_id: "snap1",
    instance_path: `top.u_${tag}`,
    nodes,
    boundaries: [],
    partial: false,
    notes: [],
    limits: {},
  };
}

describe("layoutLogic LRU cache", () => {
  beforeEach(() => {
    clearLogicLayoutCache();
    mockElkLayout.mockClear();
  });

  it("returns cached geometry on identical graph structure without re-running ELK", async () => {
    const g1 = makeGraph("a");
    const r1 = await layoutLogic(g1);
    expect(mockElkLayout).toHaveBeenCalledTimes(1);
    expect(logicLayoutCacheStats().size).toBe(1);

    // Distinct graph object with the exact same structure hits cache
    const g2 = makeGraph("a");
    const r2 = await layoutLogic(g2);
    expect(mockElkLayout).toHaveBeenCalledTimes(1);
    expect(r2.width).toBe(r1.width);
    expect(r2.height).toBe(r1.height);
    expect(r2.nodes.map((n) => ({ id: n.id, pos: n.position }))).toEqual(
      r1.nodes.map((n) => ({ id: n.id, pos: n.position })),
    );

    // Returned node positions are defensive copies (mutating r1 does not corrupt cache)
    r1.nodes[0].position.x = 99999;
    const r3 = await layoutLogic(makeGraph("a"));
    expect(mockElkLayout).toHaveBeenCalledTimes(1);
    expect(r3.nodes[0].position.x).toBe(0);
  });

  it("misses cache when topology, node size, or extra layout options change", async () => {
    const g = makeGraph("m");
    await layoutLogic(g);
    expect(mockElkLayout).toHaveBeenCalledTimes(1);

    // Extra option changes key -> miss
    await layoutLogic(g, { "elk.spacing.nodeNode": "40" });
    expect(mockElkLayout).toHaveBeenCalledTimes(2);
    // Same extra options again -> hit
    await layoutLogic(g, { "elk.spacing.nodeNode": "40" });
    expect(mockElkLayout).toHaveBeenCalledTimes(2);

    // Structural change (extra node) -> miss
    const gExtra = makeGraph("m", true);
    expect(logicLayoutKey(gExtra)).not.toBe(logicLayoutKey(g));
    await layoutLogic(gExtra);
    expect(mockElkLayout).toHaveBeenCalledTimes(3);
  });

  it("evicts the least-recently-used entry once capacity is exceeded", async () => {
    // Fill cache to capacity: g_0 (oldest) .. g_{MAX-1} (newest)
    for (let i = 0; i < LOGIC_LAYOUT_CACHE_MAX; i++) {
      await layoutLogic(makeGraph(`n${i}`));
    }
    expect(mockElkLayout).toHaveBeenCalledTimes(LOGIC_LAYOUT_CACHE_MAX);
    expect(logicLayoutCacheStats().size).toBe(LOGIC_LAYOUT_CACHE_MAX);

    // Touch n0 so n1 becomes the least-recently-used entry
    await layoutLogic(makeGraph("n0"));
    expect(mockElkLayout).toHaveBeenCalledTimes(LOGIC_LAYOUT_CACHE_MAX);

    // Insert one more graph -> evicts n1, keeps n0
    await layoutLogic(makeGraph("overflow"));
    expect(mockElkLayout).toHaveBeenCalledTimes(LOGIC_LAYOUT_CACHE_MAX + 1);
    expect(logicLayoutCacheStats().size).toBe(LOGIC_LAYOUT_CACHE_MAX);

    // n0 must still be a cache hit
    await layoutLogic(makeGraph("n0"));
    expect(mockElkLayout).toHaveBeenCalledTimes(LOGIC_LAYOUT_CACHE_MAX + 1);

    // n1 was evicted -> cache miss
    await layoutLogic(makeGraph("n1"));
    expect(mockElkLayout).toHaveBeenCalledTimes(LOGIC_LAYOUT_CACHE_MAX + 2);
  });
});
