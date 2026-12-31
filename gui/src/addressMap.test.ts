import { describe, expect, it } from "vitest";
import { parseAddress, readMap, writeMap } from "./addressMap";

const reg = (block: string, offset: string, name: string) => ({ block, offset, name, bits: "31:0", access: "RW", reset: "0" });

describe("address map", () => {
  it("reads offsets as the RTL writes them", () => {
    expect([`8'h04`, `x"04"`, `"0100"`, "0x04", "12'd4", "4"].map(parseAddress)).toEqual([4n, 4n, 4n, 4n, 4n, 4n]);
    expect(parseAddress("BASE + 4")).toBeNull();
  });
  it("adds the base, sorts, reports overlaps and keeps typed text when built again", () => {
    const regs = [reg("u_b", "8'h00", "ctrl"), reg("u_a", "8'h04", "ctrl")];
    const first = writeMap("# Registers\n", regs, { u_a: "0x1000", u_b: "0x2000" });
    expect(first.problems).toEqual([]);
    expect(first.text.indexOf("0x00001004")).toBeLessThan(first.text.indexOf("0x00002000"));
    const noted = first.text.replace("| 0x00002000 | u_b | 8'h00 | ctrl | 31:0 | RW | 0 |  |", "| 0x00002000 | u_b | 8'h00 | ctrl | 31:0 | RW | 0 | Start bit |");
    expect(readMap(noted).bases).toEqual({ u_a: "0x00001000", u_b: "0x00002000" });
    const again = writeMap(noted, regs, readMap(noted).bases);
    expect(again.text).toContain("Start bit");
    expect(again.text.match(/Table: Address map/g)).toHaveLength(1);
    expect(writeMap("", regs, { u_a: "0x1000", u_b: "0x1004" }).problems[0]).toContain("0x00001004 is used by both");
    expect(writeMap("", regs, {}).problems[0]).toContain("No base address for");
  });
});
