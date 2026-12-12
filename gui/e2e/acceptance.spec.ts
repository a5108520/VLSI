import { expect, test, type Page } from "@playwright/test";

// Acceptance workflow, steps 2-11 of the SoC Builder spec, against the real regression SoC.
const SOC = "soc_top";
const CL = "soc_top.u_cluster";
const AC = "soc_top.u_cluster.u_accel";
const GPU = "soc_top.u_cluster.u_accel.u_gpu";
const shot = (page: Page, name: string) =>
  page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${name}.png` });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
});

test("step 2-3: header shows project/top/compile/issues and the top-level schematic renders", async ({ page }) => {
  await expect(page.getByTestId("hdr-top")).toHaveText("soc_top");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await expect(page.getByTestId("hdr-issues")).toHaveText("Issues: 5");
  for (const n of ["u_cpu", "u_cluster", "u_noc", "u_smmu", "u_ddr"]) {
    await expect(page.getByTestId(`node-${SOC}.${n}`)).toBeVisible();
  }
  await expect(page.getByTestId("node-<boundary>-in")).toBeVisible();
  // the whole SoC is NOT drawn: only this scope (5 instances), not their children
  await expect(page.getByTestId(`node-${AC}`)).toHaveCount(0);
  await shot(page, "01-top-schematic");
});

test("step 4-5: navigate soc_top > u_cluster > u_accel > u_gpu; ports are grouped, never listed raw", async ({ page }) => {
  const sch = page.getByTestId("schematic");
  await expect(sch).toHaveAttribute("data-scope", SOC);

  await page.getByTestId(`tree-node-${CL}`).click();
  await expect(sch).toHaveAttribute("data-scope", CL);
  await expect(page.getByTestId(`node-${AC}`)).toBeVisible();

  await page.getByTestId(`tree-toggle-${CL}`).click();
  await page.getByTestId(`tree-node-${AC}`).click();
  await expect(sch).toHaveAttribute("data-scope", AC);
  await expect(page.getByTestId(`node-${GPU}`)).toBeVisible();

  await page.getByTestId(`tree-toggle-${AC}`).click();
  await page.getByTestId(`tree-node-${GPU}`).click();
  await expect(sch).toHaveAttribute("data-scope", GPU);
  // replicated GPCs are folded into ONE node (x4), not four
  const gpc = page.getByTestId(`node-${GPU}.g_gpc[0].u_gpc`);
  await expect(gpc).toBeVisible();
  await expect(gpc).toContainText("g_gpc[0:3].u_gpc");
  await expect(gpc).toContainText("x4");

  // properties: u_gpu's 11 ports appear as 5 groups
  await expect(page.getByTestId("props-title")).toHaveText("u_gpu");
  for (const g of ["Clock/Reset", "Interfaces", "Interrupts", "DFT", "Other"]) {
    await expect(page.getByTestId(`pgroup-${g}`)).toBeVisible();
  }
  await expect(page.getByTestId("unconnected-warning")).toContainText("scan_mode");
  await shot(page, "02-gpu-scope");

  // breadcrumbs reflect the path and navigate back up
  await page.getByTestId(`crumb-${AC}`).click();
  await expect(sch).toHaveAttribute("data-scope", AC);
});

test("step 6-9: trace scan_mode / dft_en, collapse pass-through, expand the full path", async ({ page }) => {
  // the unconnected scan_mode port of u_gpu
  await page.getByTestId(`tree-node-${CL}`).click();
  await page.getByTestId(`tree-toggle-${CL}`).click();
  await page.getByTestId(`tree-toggle-${AC}`).click();
  await page.getByTestId(`tree-node-${GPU}`).click();
  await page.getByTestId("port-scan_mode").click(); // the DFT group is open by default
  await expect(page.getByTestId("props-endpoint")).toBeVisible();
  await expect(page.getByTestId("ep-drivers")).toHaveText("0");
  await expect(page.getByTestId("ep-loads")).toHaveText("8");
  await expect(page.getByTestId("props-endpoint")).toContainText("NO"); // not fully driven

  await page.getByTestId("btn-trace-loads").click();
  await expect(page.getByTestId("tab-trace")).toHaveClass(/on/);
  await expect(page.getByTestId("trace-head")).toContainText("loads");
  await expect(page.getByTestId("trace-groups")).toContainText("g_gpc[0:3].u_gpc.scan_mode_i");

  // dft_en: 4 hierarchy levels. Collapsed = pass-through hierarchy hidden, hops counted.
  await page.getByTestId("ctab-schematic").click();                       // the trace opened as its own tab
  await page.getByTestId(`crumb-${SOC}`).click();
  await page.getByTestId("port-dft_en").click();
  await page.getByTestId("chk-collapse").check();
  await page.getByTestId("btn-trace-loads").click();
  await expect(page.getByTestId("trace-head")).toContainText("collapsed");
  const rows = page.getByTestId("trace-result");
  await expect(rows).toContainText("soc_top.dft_en");
  await expect(rows).toContainText("u_gpu.dft_in");
  // ... and drawn as a temporary schematic of only what the trace reached (the traced port highlighted)
  await expect(page.getByTestId("trace-schematic")).toBeVisible();
  await expect(page.getByTestId("tr-pin-soc_top.dft_en")).toHaveClass(/root/);
  await expect(rows).not.toContainText("soc_top.u_cluster.test_mode ");
  await shot(page, "03-trace-collapsed");

  // un-collapse: every hierarchy transition is listed
  await page.getByTestId("chk-collapse").uncheck();
  await page.getByTestId("btn-trace-loads").click();
  await expect(page.getByTestId("trace-head")).toContainText("hierarchical");
  await expect(rows).toContainText("soc_top.u_cluster.test_mode");
  await expect(rows).toContainText("soc_top.u_cluster.u_accel.scan_enable");
  await expect(rows).toContainText("u_gpu.dft_in");
  await shot(page, "04-trace-full");
});

test("step 10: select a connection and jump to the exact RTL", async ({ page }) => {
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", SOC);
  // the 24-bit cfg_bus connection between u_cpu and u_cluster
  await page.locator('[data-testid^="edge-label-"]', { hasText: "cfg_bus" }).first().click();
  await expect(page.getByTestId("tab-connections")).toHaveClass(/on/);
  await expect(page.getByTestId("connections-table")).toContainText("soc_top.cfg_bus");
  await expect(page.getByTestId("props-edge")).toBeVisible();

  await page.getByTestId("conn-row-0").click(); // selects the net's endpoint
  await expect(page.getByTestId("props-endpoint")).toContainText("soc_top.cfg_bus");
  await page.getByTestId("btn-open-rtl").click();
  await expect(page.getByTestId("tab-source")).toHaveClass(/on/);
  await expect(page.getByTestId("source-loc")).toContainText("rtl/soc_top.sv:");
  await expect(page.getByTestId("source-snippet")).toHaveText("cfg_bus");
  await expect(page.locator(".monaco-editor")).toBeVisible();
  // Monaco revealed the line and highlighted the exact range of the connection
  await expect(page.locator(".src-range").first()).toHaveText("cfg_bus");
  await expect(page.locator(".src-line").first()).toBeVisible();
  await shot(page, "05-source");
});

test("step 11: the unconnected scan_mode issue is displayed and jumps to its RTL", async ({ page }) => {
  await page.getByTestId("tab-issues").click();
  const list = page.getByTestId("issues-list");
  await expect(list).toContainText("CONN001");
  await expect(list).toContainText("Unconnected input");
  await expect(list).toContainText("CONN003");
  await expect(list).toContainText("CONN005");
  const f = page.getByTestId("finding-CONN001-0");
  await expect(f).toContainText("scan_mode");
  await f.click();
  await expect(page.getByTestId("tab-source")).toHaveClass(/on/);
  await expect(page.getByTestId("schematic")).toBeVisible();  // the RTL opens BESIDE the schematic, which goes to the instance
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", AC);
  await expect(page.getByTestId("source-loc")).toContainText("rtl/accel_top.sv:26");
  await expect(page.getByTestId("source-snippet")).toContainText(".scan_mode");
  await expect(page.getByTestId("props-endpoint")).toContainText("u_gpu.scan_mode");
  await shot(page, "06-issue-source");
});

test("expand / collapse an instance in place, and issue badges on nodes", async ({ page }) => {
  const cluster = `node-${CL}`;
  await expect(page.getByTestId(cluster).locator('[data-testid^="issue-badges"]')).toBeVisible(); // 3 errors + 1 note
  await expect(page.getByTestId(`node-${AC}`)).toHaveCount(0);
  await page.getByTestId(`toggle-${CL}`).click();
  await expect(page.getByTestId(`node-${AC}`)).toBeVisible(); // inner scope shown inside the box
  await shot(page, "07-expanded");
  await page.getByTestId(`toggle-${CL}`).click();
  await expect(page.getByTestId(`node-${AC}`)).toHaveCount(0);
});

test("double-click drills into an instance; search finds nested instances", async ({ page }) => {
  await page.getByTestId(`node-${CL}`).dblclick();
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", CL);
  await page.getByTestId("tree-search").fill("g_gpc");
  await expect(page.locator('[data-testid^="tree-node-"]', { hasText: "u_gpc" }).first()).toBeVisible();
  await page.getByTestId("tree-search").fill("zzzz-no-match");
  await expect(page.getByText("no match")).toBeVisible();
});

test("API errors surface to the user instead of a blank screen", async ({ page }) => {
  await page.route("**/api/graph*", (r) => r.fulfill({ status: 404, body: JSON.stringify({ detail: "unknown instance 'x'" }) }));
  await page.goto("/");
  await expect(page.getByTestId("schematic-error")).toContainText("unknown instance");
});

test("activity bar: line icons, the open panel in pink (light and dark)", async ({ page }) => {
  const bar = page.getByTestId("activity-bar");
  const on = page.getByTestId("act-hierarchy");
  if (!/\bon\b/.test((await on.getAttribute("class")) ?? "")) await on.click();
  await expect(on).toHaveClass(/\bon\b/);
  const ink = async (tid: string) => page.getByTestId(tid).evaluate((e) => getComputedStyle(e).color);
  for (const theme of ["dark", "light"]) {
    await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, theme);
    await page.waitForTimeout(400);                                 // the icon colour fades (.12s)
    const sel = await ink("act-hierarchy"), off = await ink("act-explorer");
    const [r, g, b] = sel.match(/\d+/g)!.map(Number);
    expect(r > g + 60 && b > g, `${theme}: selected icon is pink (${sel})`).toBeTruthy();
    expect(off).not.toBe(sel);
    expect(await on.evaluate((e) => getComputedStyle(e).borderLeftColor)).toBe(sel);
    await bar.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/activity-${theme}.png` });
  }
  await page.getByTestId("act-hierarchy").click();               // closes the panel: nothing pink
  await expect(page.getByTestId("left-dock")).toHaveCount(0);
  await expect(page.locator(".activity .act.on")).toHaveCount(0);
});
