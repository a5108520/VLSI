import { describe, expect, it } from "vitest";
import {
  BOUNDARY, breadcrumbs, filterTree, findingsFor, highlightFromTrace, ownerNode, parentPath,
  scopeFor, sortFindings, totalIssues, worstSeverity, type TreeNode,
} from "./model";
import type { Finding, SchGraph, TraceResult } from "./types";

const node = (id: string, kind: "instance" | "boundary" = "instance", members: string[] = []) => ({
  id, kind, label: id, definition: "d", children: 0, port_groups: [], issues: {},
  group_size: members.length || 1, group_label: null, members, expanded: false,
});

const graph: SchGraph = {
  scope: "top.a",
  nodes: [node("top.a.u1"), node("top.a.g[0].u2", "instance", ["top.a.g[0].u2", "top.a.g[1].u2"]), node(BOUNDARY, "boundary")] as never,
  edges: [{
    id: "top.a.u1>top.a.g[0].u2", source: "top.a.u1", target: "top.a.g[0].u2", label: "x", signal_count: 1,
    signals: [{ name: "top.a.net", width: 1, driver: "top.a.u1.q", load: "top.a.g[0].u2.d" }],
    kind: "wire", issue: null, width: 1, bidirectional: false, interfaces: [],
  }, {
    id: "other", source: BOUNDARY, target: "top.a.u1", label: "y", signal_count: 1,
    signals: [{ name: "top.a.clk", width: 1, driver: "top.a.clk", load: "top.a.u1.clk" }],
    kind: "wire", issue: null, width: 1, bidirectional: false, interfaces: [],
  }],
  truncated: false, max_nodes: 500, notes: [],
};

describe("paths and scope", () => {
  it("breadcrumbs keep bracketed indices intact", () => {
    expect(breadcrumbs("soc.g[0].u")).toEqual([
      { label: "soc", path: "soc" }, { label: "g[0]", path: "soc.g[0]" }, { label: "u", path: "soc.g[0].u" }]);
  });
  it("parentPath", () => {
    expect(parentPath("a.b.c")).toBe("a.b");
    expect(parentPath("a")).toBeNull();
  });
  it("selecting a leaf shows its parent scope, a branch shows itself", () => {
    expect(scopeFor("soc.u_cluster", 1)).toBe("soc.u_cluster");
    expect(scopeFor("soc.u_ddr", 0)).toBe("soc");
    expect(scopeFor("soc", 0)).toBe("soc");
  });
});

describe("ownerNode", () => {
  it("maps endpoint instances onto nodes, longest prefix wins", () => {
    expect(ownerNode(graph, "top.a")).toBe(BOUNDARY);
    expect(ownerNode(graph, "top.a.u1")).toBe("top.a.u1");
    expect(ownerNode(graph, "top.a.u1.deeper.inst")).toBe("top.a.u1");
  });
  it("replicated members resolve to the folded node", () => {
    expect(ownerNode(graph, "top.a.g[1].u2")).toBe("top.a.g[0].u2");
    expect(ownerNode(graph, "top.a.g[1].u2.leaf")).toBe("top.a.g[0].u2");
  });
  it("outside the scope there is no owner", () => {
    expect(ownerNode(graph, "elsewhere.x")).toBeNull();
    expect(ownerNode(graph, "top.a.u10")).toBeNull(); // 'u1' must not match 'u10'
  });
});

describe("highlightFromTrace", () => {
  const trace = {
    root: "top.a.u1.q", direction: "loads", mode: "hierarchical", max_depth: 3, max_nodes: 500,
    truncated: false, groups: [], notes: [], edges: [],
    nodes: [
      { endpoint_id: "ep:1", path: "top.a.u1.q", kind: "PORT", instance_path: "top.a.u1", width: 1, depth: 0, direction: "root" },
      { endpoint_id: "ep:2", path: "top.a.g[1].u2.d", kind: "PORT", instance_path: "top.a.g[1].u2", width: 1, depth: 1, direction: "loads" },
    ],
  } as TraceResult;
  it("highlights owner nodes and only the edges that carry traced endpoints", () => {
    const h = highlightFromTrace(graph, trace);
    expect([...h.nodes].sort()).toEqual(["top.a.g[0].u2", "top.a.u1"]);
    expect([...h.edges]).toEqual(["top.a.u1>top.a.g[0].u2"]);   // g[1] on the path = the folded g[0] drawing
    expect([...h.signals]).toEqual(["top.a.u1.q>top.a.g[0].u2.d"]);
  });
  it("a path along a fanned-out net lights only its own wire, not the bundle's other signals or the net's other loads", () => {
    const g: SchGraph = {
      scope: "top", truncated: false, max_nodes: 500, notes: [],
      nodes: [node("top.u_many"), node("top.u_x"), node(BOUNDARY, "boundary")] as never,
      edges: [{
        id: "b>many", source: BOUNDARY, target: "top.u_many", label: "", signal_count: 3, kind: "wire", issue: null, width: 1,
        bidirectional: false, interfaces: [], signals: [
          { name: "top.clk_sys", width: 1, driver: "top.clk_sys", load: "top.u_many.clk" },
          { name: "top.clk_sys", width: 1, driver: "top.clk_sys", load: "top.u_many.clk_dbg" },   // same net, other pin
          { name: "top.rst", width: 1, driver: "top.rst", load: "top.u_many.rst" }],
      }, {
        id: "b>x", source: BOUNDARY, target: "top.u_x", label: "", signal_count: 1, kind: "wire", issue: null, width: 1,
        bidirectional: false, interfaces: [], signals: [{ name: "top.clk_sys", width: 1, driver: "top.clk_sys", load: "top.u_x.clk" }],
      }],
    };
    const path = { root: "top.clk_sys", direction: "path", mode: "", max_depth: 0, max_nodes: 0, truncated: false, groups: [], notes: [],
      edges: [], nodes: [
        { endpoint_id: "1", path: "top.clk_sys", kind: "PORT", instance_path: "top", width: 1, depth: 0, direction: "root" },
        { endpoint_id: "2", path: "top.u_many.clk", kind: "PORT", instance_path: "top.u_many", width: 1, depth: 1, direction: "loads" }],
    } as TraceResult;
    const h = highlightFromTrace(g, path);
    expect([...h.edges]).toEqual(["b>many"]);
    expect([...h.signals]).toEqual(["top.clk_sys>top.u_many.clk"]);
    expect(h.pins.has("top.clk_sys") && h.pins.has("top.u_many.clk") && !h.pins.has("top.rst")).toBe(true);
  });
  it("no trace, no highlight", () => {
    const h = highlightFromTrace(graph, null);
    expect(h.nodes.size + h.edges.size + h.signals.size + h.pins.size).toBe(0);
  });
});

describe("tree filtering", () => {
  const t = (path: string, children: TreeNode[] | null = null): TreeNode =>
    ({ path, name: path.split(".").pop()!, definition: "def_" + path.split(".").pop(), childCount: children?.length ?? 0, children });
  const root = t("soc", [t("soc.u_gpu", [t("soc.u_gpu.u_gpc")]), t("soc.u_noc", [])]);
  it("keeps ancestors of matches and prunes the rest", () => {
    const f = filterTree(root, "gpc")!;
    expect(f.children!.map((c) => c.path)).toEqual(["soc.u_gpu"]);
    expect(f.children![0].children!.map((c) => c.path)).toEqual(["soc.u_gpu.u_gpc"]);
  });
  it("empty query is identity, no match is null", () => {
    expect(filterTree(root, "")).toBe(root);
    expect(filterTree(root, "zzz")).toBeNull();
  });
  it("matches on definition names too", () => {
    expect(filterTree(root, "def_u_noc")!.children!.map((c) => c.path)).toEqual(["soc.u_noc"]);
  });
  it("unloaded subtrees are not dropped", () => {
    const lazy = t("soc", null);
    expect(filterTree(lazy, "soc")).toBe(lazy);
  });
});

describe("issues", () => {
  it("worst severity and totals", () => {
    expect(worstSeverity({ note: 2, error: 1 })).toBe("error");
    expect(worstSeverity({ note: 0 })).toBeNull();
    expect(worstSeverity(undefined)).toBeNull();
    expect(totalIssues({ error: 3, note: 2 })).toBe(5);
  });
  const f = (check: string, sev: Finding["severity"], inst: string): Finding => ({
    id: check + inst, check_id: check, severity: sev, category: "c", instance_path: inst,
    endpoint_path: null, title: "t", message: "m", file: null, line: null, column: null,
    region_id: null, evidence: {}, suggested_actions: [], fingerprint: "x",
  });
  it("findingsFor respects path-segment boundaries", () => {
    const fs = [f("A", "error", "soc.u_gpu"), f("B", "note", "soc.u_gpu2"), f("C", "error", "soc.u_gpu.u_gpc")];
    expect(findingsFor(fs, "soc.u_gpu").map((x) => x.check_id)).toEqual(["A", "C"]);
    expect(findingsFor(fs, null)).toHaveLength(3);
  });
  it("sortFindings is severity-first and stable", () => {
    const s = sortFindings([f("B", "note", "x"), f("A", "error", "x"), f("C", "warning", "x")]);
    expect(s.map((x) => x.severity)).toEqual(["error", "warning", "note"]);
  });
});
