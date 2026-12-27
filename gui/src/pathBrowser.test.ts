import { describe, expect, it } from "vitest";
import { relOrFullPath, toDisplayRelPath } from "./components/PathBrowser";

describe("PathBrowser path helpers", () => {
  it("computes project-relative POSIX paths for children", () => {
    expect(toDisplayRelPath("/proj/soc/catalog/ips", "/proj/soc")).toBe("catalog/ips");
    expect(toDisplayRelPath("/proj/soc/waivers/team.yaml", "/proj/soc/")).toBe("waivers/team.yaml");
    expect(toDisplayRelPath("/proj/soc", "/proj/soc")).toBe(".");
  });

  it("handles Windows paths and case-insensitive drive letters", () => {
    expect(toDisplayRelPath("C:\\Work\\Soc\\catalog\\v1", "c:/work/soc")).toBe("catalog/v1");
    expect(relOrFullPath("C:\\Work\\Soc\\waivers\\a.yaml", "C:\\Work\\Soc")).toBe("waivers/a.yaml");
  });

  it("returns null / normalized full path when outside project root", () => {
    expect(toDisplayRelPath("/other/catalog", "/proj/soc")).toBeNull();
    expect(toDisplayRelPath("/proj/soc_other/catalog", "/proj/soc")).toBeNull();
    expect(relOrFullPath("/other/catalog/", "/proj/soc")).toBe("/other/catalog");
    expect(relOrFullPath("D:\\shared\\waivers.yaml", null)).toBe("D:/shared/waivers.yaml");
  });
});
