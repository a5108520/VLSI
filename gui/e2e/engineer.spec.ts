import { expect, test, type Page } from "@playwright/test";

// Engineer workbench: quick open / command palette, design overview, port map, path finder, problems triage, shortcuts.
// Read-only against the regression SoC (server 1).
const GPU = "soc_top.u_cluster.u_accel.u_gpu";
const shot = (page: Page, name: string) =>
  page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${name}.png` });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
});

test("quick open finds a deep instance by fuzzy name; the command palette runs commands", async ({ page }) => {
  await page.keyboard.press("Control+p");
  await expect(page.getByTestId("palette")).toBeVisible();
  await page.getByTestId("palette-input").fill("ugpu");                      // fuzzy: u_gpu
  await expect(page.getByTestId("palette-item").first()).toContainText("u_gpu");
  await shot(page, "50-quick-open");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("palette")).toHaveCount(0);
  await expect(page.getByTestId("props-title")).toHaveText("u_gpu");
  // the title-bar search box opens the same palette; '>' switches to commands
  await page.getByTestId("tb-quickopen").click();
  await page.getByTestId("palette-input").fill(">overview");
  await expect(page.getByTestId("palette-item").first()).toContainText("Design overview");
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("overview")).toBeVisible();
});

test("design overview: module table with instance counts, filters, and findings that jump to Problems", async ({ page }) => {
  await page.getByTestId("act-overview").click();
  await expect(page.getByTestId("overview")).toBeVisible();
  await expect(page.getByTestId("ov-def-gpc_top")).toContainText("4");
  await page.getByTestId("ov-filter").fill("gpc");
  await expect(page.locator("[data-testid^=ov-def-]")).toHaveCount(1);
  await shot(page, "51-overview");
  await page.getByTestId("ov-checks").getByText("CONN001").click();
  await expect(page.getByTestId("pb-filter")).toHaveValue("CONN001");
  const rows = page.locator("[data-testid=issues-list] .issue");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("CONN001");
  // the Errors / Warnings tiles list that severity only in Problems
  const tile = page.getByTestId("ov-card-warnings");
  if (await tile.count()) {
    await tile.click();
    await expect(page.getByTestId("pb-filter")).toHaveValue("");
    await expect(page.getByTestId("pb-sev-warning")).toHaveClass(/on/);
    await expect(page.getByTestId("pb-sev-error")).not.toHaveClass(/on/);
    await expect(page.getByTestId("pb-sev-note")).not.toHaveClass(/on/);
  }
});

test("port map: every port with its connection and status; filter to what needs attention; CSV export", async ({ page }) => {
  await page.keyboard.press("Control+p");
  await page.getByTestId("palette-input").fill("u_gpu");
  await expect(page.getByTestId("palette-item").first()).toContainText("u_gpu");
  await page.keyboard.press("Enter");
  await page.getByTestId("btn-portmap").click();
  await expect(page.getByTestId("portmap")).toBeVisible();
  await expect(page.getByTestId("pm-row-scan_mode")).toContainText("unconnected");
  await page.getByTestId("pm-status").selectOption("unconnected");
  await expect(page.locator("[data-testid^=pm-row-]")).toHaveCount(1);
  await page.getByTestId("pm-status").selectOption("all");
  await page.getByTestId("pm-filter").fill("cfg");
  await expect(page.getByTestId("pm-count")).toContainText("1 of");
  await shot(page, "52-portmap");
  const dl = page.waitForEvent("download");
  await page.getByTestId("pm-csv").click();
  expect((await dl).suggestedFilename()).toBe("u_gpu_ports.csv");
  await page.getByTestId("pm-row-cfg_i").click();                          // cross-probe into Properties
  await expect(page.getByTestId("props-endpoint")).toBeVisible();
});

test("path finder: hop-by-hop connection from a top port to a generate copy, highlighted on the schematic", async ({ page }) => {
  await page.getByTestId("menu-trace-btn").click();
  await page.getByTestId("menu-t-path").click();
  await page.getByTestId("pf-from").fill("soc_top.dft_en");
  await page.getByTestId("pf-to").fill(`${GPU}.g_gpc[0].u_gpc.scan_en`);
  await page.getByTestId("pf-go").click();
  await expect(page.getByTestId("pf-hop-0")).toContainText("soc_top.dft_en");
  await expect(page.getByTestId("pf-result")).toContainText("g_gpc[0].u_gpc.scan_en");
  await shot(page, "53-path");
  await page.getByTestId("pf-show").click();
  await expect(page.getByTestId("schematic")).toBeVisible();
  await page.getByTestId("pf-to").isHidden();
  // only the path is lit: in the pins view one wire and one port terminal (dft_en), not the other wires of the bundle
  // or the other loads of the net
  await page.getByTestId("view-pins").click();
  await expect(page.locator(".port-term.hl")).toHaveCount(1);
  await expect(page.locator(".port-term.hl")).toContainText("dft_en");
  await expect(page.locator(".react-flow__edge.edge-on")).toHaveCount(1);
  await shot(page, "53-path-highlight");
  await page.getByTestId("view-grouped").click();
});

test("path finder over patterns: glob destination = every matching pair, shortest first, pick one to see its hops", async ({ page }) => {
  await page.getByTestId("menu-trace-btn").click();
  await page.getByTestId("menu-t-path").click();
  await page.getByTestId("pf-from").fill("soc_top.dft_en");
  await page.getByTestId("pf-to").fill("soc_top.u_cluster.**.scan*");         // ** crosses levels, * stays in one name
  await page.getByTestId("pf-go").click();
  await expect(page.getByTestId("pf-many")).toContainText("5 paths");
  await expect(page.getByTestId("pf-path-0")).toContainText("scan_enable");     // the shortest (2 hops) first
  await page.getByTestId("pf-path-1").click();
  await expect(page.getByTestId("pf-result")).toContainText("g_gpc[0].u_gpc.scan_en");
  // a regex works the same way; a bad one is refused with the reason, never an empty answer
  await page.getByTestId("pf-to").fill("re:scan_(en$");
  await page.getByTestId("pf-go").click();
  await expect(page.getByTestId("pf-error")).toContainText("bad regular expression");
  await shot(page, "54-path-patterns");
});

test("filters take glob and regex: problems, hierarchy and the schematic pin filter", async ({ page }) => {
  await page.getByTestId("pb-filter").fill("re:^CONN00[0-9]");
  await expect(page.locator("[data-testid=issues-list] .issue").first()).toBeVisible();
  const n = await page.locator("[data-testid=issues-list] .issue").count();
  expect(n).toBeGreaterThan(0);
  await page.getByTestId("pb-filter").fill("re:(");                             // invalid: flagged, matches nothing
  await expect(page.getByTestId("pb-filter")).toHaveClass(/bad/);
  await page.getByTestId("pb-filter").fill("");
  await page.getByTestId("tree-search").fill("u_g?c");                           // glob on instance names
  await expect(page.getByTestId("hierarchy")).toContainText("u_gpc");
  await page.getByTestId("tree-search").fill("");
});

test("problems triage: severity toggles, text filter, grouping", async ({ page }) => {
  const rows = page.locator("[data-testid=issues-list] .issue");
  await expect(rows.first()).toBeVisible();
  const all = await rows.count();
  expect(all).toBeGreaterThan(2);
  await page.getByTestId("pb-sev-note").click();                           // hide notes
  await expect.poll(() => rows.count()).toBeLessThan(all);
  await page.getByTestId("pb-sev-note").click();
  await expect(rows).toHaveCount(all);
  await page.getByTestId("pb-group").selectOption("check");
  await expect(page.locator(".pb-group").first()).toContainText("CONN");
  await page.getByTestId("pb-filter").fill("accel_orphan");
  await expect(rows).toHaveCount(1);
});

test("keyboard: Ctrl+B / Ctrl+J toggle the docks like VS Code", async ({ page }) => {
  await page.locator("body").click({ position: { x: 5, y: 940 } });
  await page.keyboard.press("Control+b");
  await expect(page.getByTestId("left-dock")).toHaveCount(0);
  await page.keyboard.press("Control+b");
  await expect(page.getByTestId("left-dock")).toBeVisible();
  await page.keyboard.press("Control+j");
  await expect(page.getByTestId("issues-list")).toHaveCount(0);
  await page.keyboard.press("Control+j");
  await expect(page.getByTestId("issues-list")).toBeVisible();
});
