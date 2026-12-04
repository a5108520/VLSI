import { expect, test, type Page } from "@playwright/test";

// Demo soc_v1_rs (private writable copy: E2E_DB6 / E2E_PROJECT6, port E2E_PORT6):
// add a top port `rs`, then the general bulk flow (Pattern Search -> bulk select -> connect, source preset by
// "Bulk connect from here…"): every dangling deep `rs` (4 generate copies at depth 5 + 2 power controllers at depth 3)
// is driven from the top in ONE validated plan, routed through new ports built once.
const port = Number(process.env.E2E_PORT6 ?? 8794);
test.use({ baseURL: `http://127.0.0.1:${port}` });
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });
test.skip(!process.env.E2E_DB6, "needs the soc_v1_rs server (E2E_DB6)");

test("deep fan-out: add top port rs, group the 6 dangling deep rs inputs, connect them all in one plan", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1_rs");
  const open = async () => (await (await page.request.get("/api/search?q=kind:port%20name:rs%20dir:input%20state:open")).json()).total;
  expect(await open()).toBe(6);

  // 1. add the top port: select soc_top -> Add port…
  await page.getByTestId("crumb-soc_top").click();
  await page.getByTestId("btn-addport").click();
  await expect(page.getByTestId("changeset")).toBeVisible();
  await expect(page.getByTestId("cs-module")).toHaveValue("soc_top");
  await page.getByTestId("cs-name").fill("rs");
  await page.getByTestId("cs-add").click();
  await page.getByTestId("cs-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("cs-done")).toBeVisible({ timeout: 60000 });

  // 2. select the new port -> Bulk connect from here… (only the source is preset), then search and select
  await page.getByTestId("ctab-schematic").click();
  await page.getByTestId("crumb-soc_top").click();
  await page.getByTestId("port-rs").click();
  await expect(page.getByTestId("props-endpoint")).toContainText("soc_top.rs");
  await page.getByTestId("btn-bulkfrom").click();
  await expect(page.getByTestId("dlg-search")).toBeVisible();
  await expect(page.getByTestId("sr-bulk-source")).toHaveValue("soc_top.rs");
  await expect(page.getByTestId("sr-selcount")).toHaveText("0 selected");
  await page.getByTestId("sr-query").fill("kind:port name:rs dir:input state:open");
  await page.getByTestId("sr-go").click();
  await expect(page.getByTestId("sr-summary")).toContainText("6 elaborated objects", { timeout: 30000 });
  await page.getByTestId("sr-all").click();
  await expect(page.getByTestId("sr-selcount")).toHaveText("6 selected");

  // 3. play with the grouping
  await page.getByTestId("sr-groupby-module").click();
  await expect(page.getByTestId("sr-groups")).toContainText("gpc_top");
  await expect(page.getByTestId("sr-groups")).toContainText("pwr_ctl");
  await page.getByTestId("sr-groupby-statement").click();
  await expect(page.locator("[data-testid^=sr-group-]")).toHaveCount(3);       // 1 generate statement + 2 instance statements
  await shot(page, "60-fanout-grouped");
  // a partial selection of the generate statement is refused (never widened): drop the gpc group, keep pwr only... then all
  await page.getByTestId("sr-groupby-module").click();
  await page.locator("[data-testid^=sr-group-]", { hasText: "gpc_top" }).getByRole("checkbox").uncheck();
  await expect(page.getByTestId("sr-selcount")).toHaveText("2 selected");
  await page.getByTestId("sr-all").click();
  await expect(page.getByTestId("sr-selcount")).toHaveText("6 selected");

  // 4. one plan: route built once, the generate statement edited once
  await page.getByTestId("sr-bulk-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 120000 });
  await expect(page.getByTestId("sr-bulk-report")).toContainText("ONE edit changes 4 instances");
  await expect(page.getByTestId("sr-bulk-routes")).toContainText("cluster_top.rs (input)");
  await expect(page.getByTestId("sr-bulk-routes")).toContainText("gpu_top.rs (input)");
  await shot(page, "61-fanout-plan");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("sr-bulk-done")).toBeVisible({ timeout: 60000 });
  await expect.poll(open, { timeout: 60000 }).toBe(0);
});
