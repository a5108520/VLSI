import { expect, test, type Page } from "@playwright/test";

// Logic Detail: the glue logic of a scope drawn as operators (GET /api/logic), reached by double-clicking the glue-logic block.
// Read-only: runs against the shared soc_v1 server (E2E_DB, port E2E_PORT).
const port = Number(process.env.E2E_PORT ?? 8799);
test.use({ baseURL: `http://127.0.0.1:${port}` });
const SOC = "soc_top";
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });

async function openTop(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", SOC);
}

test("double-click the glue-logic block: the operator view opens and Abstract brings the schematic back", async ({ page }) => {
  await openTop(page);
  await expect(page.getByTestId("logic-view")).toHaveCount(0);            // nothing is extracted until asked for
  await page.getByTestId("node-<logic>").dblclick();
  const view = page.getByTestId("logic-view");
  await expect(view).toBeVisible();
  await expect(view).toHaveAttribute("data-instance", SOC);
  await expect(page.locator('[data-testid^="lnode-"]').first()).toBeVisible();
  expect(await page.locator('[data-testid^="lnode-"]').count()).toBeGreaterThan(2);
  await expect(page.getByTestId("logic-stat")).toContainText("operators");
  await shot(page, "logic-detailed");

  await page.getByTestId("logic-abstract").click();
  await expect(page.getByTestId("logic-view")).toHaveCount(0);
  await expect(page.getByTestId("node-<logic>")).toBeVisible();           // the schematic stayed mounted
});

test("the Detailed button works without a trace, and a selected operator shows its RTL location", async ({ page }) => {
  await openTop(page);
  await page.getByTestId("logic-detailed").click();
  await expect(page.getByTestId("logic-view")).toBeVisible();
  const ops = page.locator('[data-testid^="lnode-"]:not([data-op="SIGNAL"]):not([data-op="CONST"])');
  await expect(ops.first()).toBeVisible();
  await ops.first().click();
  const box = page.getByTestId("logic-inspect");
  await expect(box).toBeVisible();
  const goto = page.getByTestId("logic-goto");
  if (await goto.count()) await expect(goto).toContainText(".sv:");        // a real file:line:col, never made up
  else await expect(box).toContainText("no RTL location");
});