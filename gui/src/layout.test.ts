import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import type { SchEdge, SchGraph, SchNode, SchPin } from "./types";
import type { LGraph, LNode } from "./logicTypes";
import {
  clearSchematicLayoutCache,
  elk,
  LayoutCancelledError,
  layoutDetail,
  layoutGraph,
  SCHEMATIC_LAYOUT_CACHE_MAX,
  schematicLayoutCacheStats,
  type PinFilter,
  type Pt,
} from "./layout";
import { clearLogicLayoutCache, layoutLogic } from "./logicLayout";

function makePin(inst: string, name: string, direction: "input" | "output", expr: string | null = null): SchPin {
  return {
    name,
    path: `${inst}.${name}`,
    direction,
    width: 1,
    msb: null,
    lsb: null,
    group: "misc",
    connected: expr !== null,
    expression: expr,
    issue: null,
  };
}

function makeGroupedGraph(tag: string, opts?: { edgeLabel?: string; extraNode?: boolean; widthBump?: boolean }): SchGraph {
  const portGroupsA = opts?.widthBump
    ? [
        { group: "ctrl", count: 2, inputs: 1, outputs: 1, names: ["a", "b"], interfaces: [] },
        { group: "data", count: 2, inputs: 1, outputs: 1, names: ["c", "d"], interfaces: [] },
      ]
    : [{ group: "ctrl", count: 1, inputs: 0, outputs: 1, names: ["out"], interfaces: [] }];

  const nodes: SchNode[] = [
    {
      id: `top.u_src_${tag}`,
      kind: "instance",
      label: `u_src_${tag}`,
      definition: "src_mod",
      children: 0,
      port_groups: portGroupsA,
      issues: {},
      group_size: 1,
      group_label: null,
      members: [`top.u_src_${tag}`],
      expanded: false,
      pins: [makePin(`top.u_src_${tag}`, "out", "output", `sig_${tag}`)],
    },
    {
      id: `top.u_dst_${tag}`,
      kind: "instance",
      label: `u_dst_${tag}`,
      definition: "dst_mod",
      children: 0,
      port_groups: [{ group: "ctrl", count: 1, inputs: 1, outputs: 0, names: ["in"], interfaces: [] }],
      issues: {},
      group_size: 1,
      group_label: null,
      members: [`top.u_dst_${tag}`],
      expanded: false,
      pins: [makePin(`top.u_dst_${tag}`, "in", "input", `sig_${tag}`)],
    },
  ];
  if (opts?.extraNode) {
    nodes.push({
      id: `top.u_extra_${tag}`,
      kind: "instance",
      label: `u_extra_${tag}`,
      definition: "extra_mod",
      children: 0,
      port_groups: [],
      issues: {},
      group_size: 1,
      group_label: null,
      members: [`top.u_extra_${tag}`],
      expanded: false,
      pins: [],
    });
  }
  const edges: SchEdge[] = [
    {
      id: `e_${tag}`,
      source: `top.u_src_${tag}`,
      target: `top.u_dst_${tag}`,
      label: opts?.edgeLabel ?? `sig_${tag}`,
      signal_count: 1,
      signals: [
        {
          name: opts?.edgeLabel ?? `sig_${tag}`,
          width: 1,
          driver: `top.u_src_${tag}.out`,
          load: `top.u_dst_${tag}.in`,
        },
      ],
      kind: "wire",
      issue: null,
      width: 1,
      bidirectional: false,
      interfaces: [],
    },
  ];
  return {
    scope: `top_${tag}`,
    nodes,
    edges,
    truncated: false,
    max_nodes: 500,
    notes: [],
  };
}

function makeLargeGraph(nodeCount: number, edgeCount: number): SchGraph {
  const bnd: SchNode = {
    id: "<boundary>",
    kind: "boundary",
    label: "top",
    definition: "top",
    children: nodeCount,
    port_groups: [{ group: "io", count: 2, inputs: 1, outputs: 1, names: ["in0", "out0"], interfaces: [] }],
    issues: {},
    group_size: 1,
    group_label: null,
    members: ["top"],
    expanded: false,
    pins: [makePin("top", "in0", "input", "in0"), makePin("top", "out0", "output", "out0")],
  };
  const nodes: SchNode[] = [bnd];
  for (let i = 0; i < nodeCount; i++) {
    const id = `top.u_${i}`;
    nodes.push({
      id,
      kind: "instance",
      label: `u_${i}`,
      definition: `mod_${i % 10}`,
      children: 0,
      port_groups: [{ group: "io", count: 2, inputs: 1, outputs: 1, names: ["d", "q"], interfaces: [] }],
      issues: {},
      group_size: 1,
      group_label: null,
      members: [id],
      expanded: false,
      pins: [makePin(id, "d", "input", `n_${i}`), makePin(id, "q", "output", `n_${i + 1}`)],
    });
  }
  const edges: SchEdge[] = [];
  edges.push({
    id: "e_bnd_in",
    source: "<boundary>",
    target: "top.u_0",
    label: "in0",
    signal_count: 1,
    signals: [{ name: "in0", width: 1, driver: "top.in0", load: "top.u_0.d" }],
    kind: "wire",
    issue: null,
    width: 1,
    bidirectional: false,
    interfaces: [],
  });
  for (let i = 0; i < edgeCount; i++) {
    const s = i % Math.max(1, nodeCount - 1);
    const span = 1 + (i % 5);
    const t = Math.min(nodeCount - 1, s + span);
    if (s === t) continue;
    edges.push({
      id: `e_${i}`,
      source: `top.u_${s}`,
      target: `top.u_${t}`,
      label: `w_${i}`,
      signal_count: 1,
      signals: [{ name: `w_${i}`, width: 1, driver: `top.u_${s}.q`, load: `top.u_${t}.d` }],
      kind: "wire",
      issue: null,
      width: 1,
      bidirectional: false,
      interfaces: [],
    });
  }
  edges.push({
    id: "e_bnd_out",
    source: `top.u_${nodeCount - 1}`,
    target: "<boundary>",
    label: "out0",
    signal_count: 1,
    signals: [{ name: "out0", width: 1, driver: `top.u_${nodeCount - 1}.q`, load: "top.out0" }],
    kind: "wire",
    issue: null,
    width: 1,
    bidirectional: false,
    interfaces: [],
  });
  return { scope: "top", nodes, edges, truncated: false, max_nodes: 1000, notes: [] };
}

function makeLargeLogicGraph(nodeCount: number): LGraph {
  const nodes: LNode[] = [];
  for (let i = 0; i < nodeCount; i++) {
    const isIn = i === 0;
    const isOut = i === nodeCount - 1;
    nodes.push({
      id: `n_${i}`,
      op: isIn || isOut ? "SIGNAL" : "AND",
      label: isIn ? "in0" : isOut ? "out0" : "AND",
      width: 1,
      signed: false,
      pins: i === 0 ? [] : [{ name: "a", src: `n_${i - 1}`, lo: 0, width: 1 }],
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
      is_input: isIn,
      is_output: isOut,
    });
  }
  return {
    graph_id: `lg_${nodeCount}`,
    snapshot_id: "s1",
    instance_path: "top.u0",
    nodes,
    boundaries: [],
    partial: false,
    notes: [],
    limits: {},
  };
}

describe("schematic ELK layout LRU cache", () => {
  let layoutSpy: MockInstance;

  beforeEach(() => {
    clearSchematicLayoutCache();
    clearLogicLayoutCache();
    layoutSpy = vi.spyOn(elk, "layout").mockImplementation(async (g: any) => ({
      children: (g.children ?? []).map((c: any, idx: number) => ({
        id: c.id,
        x: idx * 200,
        y: idx * 30,
        width: c.width,
        height: c.height,
      })),
      edges: (g.edges ?? []).map((e: any, idx: number) => ({
        id: e.id,
        sections: [{ startPoint: { x: idx * 20, y: 15 }, bendPoints: [{ x: idx * 20 + 40, y: 15 }], endPoint: { x: idx * 20 + 90, y: 25 } }],
      })),
    }));
  });

  afterEach(() => {
    layoutSpy.mockRestore();
  });

  it("caches layoutGraph hits and returns defensive copies isolated from caller mutations", async () => {
    const r1 = await layoutGraph(makeGroupedGraph("a"));
    expect(layoutSpy).toHaveBeenCalledTimes(1);
    expect(r1.layoutMode).toBe("elk");
    expect(schematicLayoutCacheStats()).toEqual({ size: 1, max: SCHEMATIC_LAYOUT_CACHE_MAX });

    // Distinct SchGraph object with identical structure hits cache
    const r2 = await layoutGraph(makeGroupedGraph("a"));
    expect(layoutSpy).toHaveBeenCalledTimes(1);
    expect(r2.width).toBe(r1.width);
    expect(r2.height).toBe(r1.height);
    expect(r2.nodes.map((n) => ({ id: n.id, pos: n.position }))).toEqual(
      r1.nodes.map((n) => ({ id: n.id, pos: n.position })),
    );

    // Mutate returned node positions and edge points -> cached geometry stays intact
    r1.nodes[0].position.x = 99999;
    r1.nodes[0].position.y = 88888;
    const pts1 = (r1.edges[0].data as { points: Pt[] }).points;
    pts1[0].x = 77777;
    pts1.push({ x: 55555, y: 55555 });

    const r3 = await layoutGraph(makeGroupedGraph("a"));
    expect(layoutSpy).toHaveBeenCalledTimes(1);
    expect(r3.nodes[0].position).toEqual({ x: 0, y: 0 });
    const pts3 = (r3.edges[0].data as { points: Pt[] }).points;
    expect(pts3[0].x).toBe(0);
    expect(pts3).toHaveLength(3);
  });

  it("invalidates cache on node, dimension, edge label, or grouped-vs-pins mode changes", async () => {
    const emptyFilter: PinFilter = { q: "", unconnectedOnly: false };
    await layoutGraph(makeGroupedGraph("m"));
    expect(layoutSpy).toHaveBeenCalledTimes(1);

    // Edge label changed -> miss
    await layoutGraph(makeGroupedGraph("m", { edgeLabel: "renamed_sig" }));
    expect(layoutSpy).toHaveBeenCalledTimes(2);

    // Node dimensions changed (more port groups) -> miss
    await layoutGraph(makeGroupedGraph("m", { widthBump: true }));
    expect(layoutSpy).toHaveBeenCalledTimes(3);

    // Extra node added -> miss
    await layoutGraph(makeGroupedGraph("m", { extraNode: true }));
    expect(layoutSpy).toHaveBeenCalledTimes(4);

    // Pins mode uses distinct cache key from grouped mode
    const d1 = await layoutDetail(makeGroupedGraph("m"), emptyFilter);
    expect(layoutSpy).toHaveBeenCalledTimes(5);

    // Repeat pins mode with same filter -> hit
    const d2 = await layoutDetail(makeGroupedGraph("m"), emptyFilter);
    expect(layoutSpy).toHaveBeenCalledTimes(5);
    expect(d2.nodes.map((n) => n.position)).toEqual(d1.nodes.map((n) => n.position));

    // Mutate detail result -> cache remains protected
    d1.nodes[0].position.x = 12345;
    const d3 = await layoutDetail(makeGroupedGraph("m"), emptyFilter);
    expect(layoutSpy).toHaveBeenCalledTimes(5);
    expect(d3.nodes[0].position.x).toBe(0);

    // Different pin filter -> miss
    await layoutDetail(makeGroupedGraph("m"), { q: "out", unconnectedOnly: false });
    expect(layoutSpy).toHaveBeenCalledTimes(6);
  });

  it("evicts the least-recently-used entry when exceeding 32 entries", async () => {
    expect(SCHEMATIC_LAYOUT_CACHE_MAX).toBe(32);

    // Fill cache to capacity: g0 (oldest) .. g31 (newest)
    for (let i = 0; i < SCHEMATIC_LAYOUT_CACHE_MAX; i++) {
      await layoutGraph(makeGroupedGraph(`g${i}`));
    }
    expect(layoutSpy).toHaveBeenCalledTimes(SCHEMATIC_LAYOUT_CACHE_MAX);
    expect(schematicLayoutCacheStats().size).toBe(SCHEMATIC_LAYOUT_CACHE_MAX);

    // Touch g0 so g1 becomes the least-recently-used entry
    await layoutGraph(makeGroupedGraph("g0"));
    expect(layoutSpy).toHaveBeenCalledTimes(SCHEMATIC_LAYOUT_CACHE_MAX);

    // Insert 33rd unique graph -> evicts g1, keeps g0
    await layoutGraph(makeGroupedGraph("overflow"));
    expect(layoutSpy).toHaveBeenCalledTimes(SCHEMATIC_LAYOUT_CACHE_MAX + 1);
    expect(schematicLayoutCacheStats().size).toBe(SCHEMATIC_LAYOUT_CACHE_MAX);

    // g0 is still cached (hit)
    await layoutGraph(makeGroupedGraph("g0"));
    expect(layoutSpy).toHaveBeenCalledTimes(SCHEMATIC_LAYOUT_CACHE_MAX + 1);

    // g1 was evicted (miss)
    await layoutGraph(makeGroupedGraph("g1"));
    expect(layoutSpy).toHaveBeenCalledTimes(SCHEMATIC_LAYOUT_CACHE_MAX + 2);
  });

  it("uses adaptive fast ELK tuning for large scopes (41..150 nodes) while keeping small scopes unchanged", async () => {
    const small = makeGroupedGraph("small");
    const rs = await layoutGraph(small);
    expect(rs.layoutMode).toBe("elk");
    const smallOpts = (layoutSpy.mock.calls[0][0] as any).layoutOptions;
    expect(smallOpts["elk.layered.mergeEdges"]).toBe("false");
    expect(smallOpts["elk.layered.crossingMinimization.greedySwitch.type"]).toBeUndefined();

    const large = makeLargeGraph(65, 110);
    const rl = await layoutGraph(large);
    expect(rl.layoutMode).toBe("elk-fast");
    const largeOpts = (layoutSpy.mock.calls[1][0] as any).layoutOptions;
    expect(largeOpts["elk.layered.thoroughness"]).toBe("1");
    expect(largeOpts["elk.layered.crossingMinimization.greedySwitch.type"]).toBe("OFF");
    expect(largeOpts["elk.layered.nodePlacement.strategy"]).toBe("SIMPLE");
    expect(largeOpts["elk.layered.mergeEdges"]).toBe("true");
  });

  it("lays out a huge 300-node / 1,000-edge schematic in < 200ms via pure-JS fastLayeredLayout and supports forceElk", async () => {
    const huge = makeLargeGraph(300, 1000);
    const t0 = performance.now();
    const r = await layoutGraph(huge);
    const elapsed = performance.now() - t0;

    expect(r.layoutMode).toBe("fast");
    expect(layoutSpy).toHaveBeenCalledTimes(0); // ELK completely bypassed
    expect(elapsed).toBeLessThan(200);
    expect(r.nodes.length).toBeGreaterThanOrEqual(300);
    expect(r.width).toBeGreaterThan(0);
    expect(r.height).toBeGreaterThan(0);
    for (const n of r.nodes) {
      expect(Number.isFinite(n.position.x)).toBe(true);
      expect(Number.isFinite(n.position.y)).toBe(true);
    }
    expect(r.edges.length).toBeGreaterThan(500);
    for (const e of r.edges) {
      const pts = (e.data as { points: Pt[] }).points;
      expect(pts.length).toBeGreaterThanOrEqual(2);
    }

    // Pins view on the same huge graph also uses instant fast layout
    const rd = await layoutDetail(huge, { q: "", unconnectedOnly: false });
    expect(rd.layoutMode).toBe("fast");
    expect(layoutSpy).toHaveBeenCalledTimes(0);
    expect(rd.nodes.length).toBeGreaterThanOrEqual(300);

    // forceElk opts into elk-fast on demand and caches separately
    const rf = await layoutGraph(huge, {}, null, { forceElk: true });
    expect(rf.layoutMode).toBe("elk-fast");
    expect(layoutSpy).toHaveBeenCalledTimes(1);
  });

  it("rejects immediately when passed an already-aborted AbortSignal", async () => {
    layoutSpy.mockRestore();
    const ac = new AbortController();
    ac.abort();
    await expect(layoutGraph(makeGroupedGraph("aborted"), {}, null, { signal: ac.signal })).rejects.toBeInstanceOf(LayoutCancelledError);
  });

  it("uses instant topological layout for huge logic graphs (> 400 nodes) in < 100ms", async () => {
    const hugeLogic = makeLargeLogicGraph(450);
    const t0 = performance.now();
    const r = await layoutLogic(hugeLogic);
    const elapsed = performance.now() - t0;

    expect(r.layoutMode).toBe("fast");
    expect(layoutSpy).toHaveBeenCalledTimes(0);
    expect(elapsed).toBeLessThan(100);
    expect(r.nodes).toHaveLength(450);
    expect(r.edges).toHaveLength(449);
    expect(r.width).toBeGreaterThan(0);
    expect(r.height).toBeGreaterThan(0);
  });
});
