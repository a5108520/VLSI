import { describe, expect, it } from "vitest";
import { anyMatcher, isPattern, matcher, patternError } from "./pattern";
import { hubItems } from "./layout";

describe("pattern matcher (same syntax as the server)", () => {
  it("plain text keeps each box's meaning", () => {
    expect(matcher("scan")("u_scan_en")).toBe(true);                       // substring by default
    expect(matcher("scan", "exact")("u_scan_en")).toBe(false);
    expect(matcher("soc_top.u_a", "prefix")("soc_top.u_a.x")).toBe(true);
    expect(matcher("soc_top.u_a", "prefix")("soc_top.u_ab")).toBe(false);
    expect(matcher("")("anything")).toBe(true);
  });
  it("glob: * stays inside one level, ** crosses levels, [ ] are literal", () => {
    expect(matcher("soc_top.*.clk")("soc_top.u_cpu.clk")).toBe(true);
    expect(matcher("soc_top.*.clk")("soc_top.u_a.u_b.clk")).toBe(false);
    expect(matcher("soc_top.**.clk")("soc_top.u_a.u_b.clk")).toBe(true);
    expect(matcher("g_gpc[2].u_?pc")("g_gpc[2].u_gpc")).toBe(true);
    expect(matcher("g_gpc[2].u_gpc")("g_gpc2.u_gpc")).toBe(false);
    expect(matcher("SCAN_*")("scan_en")).toBe(true);                         // case-insensitive
  });
  it("regex: re:... and /.../, searched; a bad one matches nothing and says why", () => {
    expect(matcher("re:_(i|o)$")("data_o")).toBe(true);
    expect(matcher("/^irq/")("irq_gpu")).toBe(true);
    expect(matcher("/^irq/")("x_irq")).toBe(false);
    expect(matcher("re:(")("x")).toBe(false);
    expect(patternError("re:(")).toBeTruthy();
    expect(patternError("plain")).toBeNull();
    expect(isPattern("a*")).toBe(true);
    expect(isPattern("plain")).toBe(false);
  });
  it("anyMatcher: one of several fields", () => {
    expect(anyMatcher("re:cfg")([null, "x", "cfg_bus[3:0]"])).toBe(true);
    expect(anyMatcher("nope")(["a", undefined])).toBe(false);
  });
});

describe("net flags for high-fanout nets", () => {
  it("keeps one routed connection per hub, flags the rest; small scopes untouched", () => {
    const items = Array.from({ length: 20 }, (_, i) => ({ s: "<boundary>#in", t: `u${i}` }));
    const f = hubItems(items, (x) => x.s, (x) => x.t, true);
    expect(f.size).toBe(19);
    expect(f.has(items[0])).toBe(false);
    expect(hubItems(items, (x) => x.s, (x) => x.t, false).size).toBe(0);
    expect(hubItems(items.slice(0, 5), (x) => x.s, (x) => x.t, true).size).toBe(0);
  });
});
