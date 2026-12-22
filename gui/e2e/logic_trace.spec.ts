import { expect, test, type Page } from "@playwright/test";

// Trace on the operator view: independent of Logic Detail, same graph, Clear keeps level / expansion / positions.
// Read-only: runs against the shared soc_v1 server (E2E_DB, port E2E_PORT).
const port = Number(process.env.E2E_PORT ?? 8799);
test.use({ baseURL: `http://127.0.0.1:${port}` });

async function openDetailed(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", "soc_top");
  await page.getByTestId("logic-detailed").click();
  await expect(page.getByTestId("logic-view")).toBeVisible();
  await expect(page.locator('[data-testid^="lnode-"]').first()).toBeVisible();
  await page.waitForTimeout(1500);   // the view animates to fit after the layout
}

async function boxes(page: Page) {
  return page.locator('[data-testid^="lnode-"]').evaluateAll((els) =>
    els.map((e) => { const r = e.getBoundingClientRect(); return `${e.getAttribute("data-testid")}@${Math.round(r.x)},${Math.round(r.y)}`; }).sort());
}

test("trace fan-in highlights a path, Show Only hides the rest, Clear restores everything where it was", async ({ page }) => {
  await openDetailed(page);
  const before = await boxes(page);
  const total = before.length;
  expect(total).toBeGreaterThan(2);
  await expect(page.getByTestId("logic-tracebar")).toHaveCount(0);

  const target = page.locator('[data-testid^="lnode-"]:not([data-op="SIGNAL"]):not([data-op="CONST"])').first();
  await target.click({ button: "right" });
  await page.getByTestId("trace-in").click();
  await expect(page.getByTestId("logic-tracebar")).toContainText("fan-in");
  expect(await page.locator(".lop.hot").count()).toBeGreaterThanOrEqual(1);
  const dim = await page.locator(".lop.dim").count();

  await page.getByTestId("trace-only").click();                       // hide what is not traced: the nodes stay in the graph
  await expect(page.getByTestId("trace-only")).toHaveText("Show All Logic");
  expect(await page.locator('[data-testid^="lnode-"]').count()).toBe(total - dim);
  await page.getByTestId("trace-only").click();
  expect(await page.locator('[data-testid^="lnode-"]').count()).toBe(total);

  await page.getByTestId("trace-clear").click();                      // Clear Trace: still the Detailed level, same nodes, same places
  await expect(page.getByTestId("logic-tracebar")).toHaveCount(0);
  await expect(page.getByTestId("logic-view")).toBeVisible();
  expect(await page.locator(".lop.hot, .lop.dim").count()).toBe(0);
  expect(await boxes(page)).toEqual(before);
});

test("trace works with no other state: fan-out and both directions from the context menu", async ({ page }) => {
  await openDetailed(page);
  const target = page.locator('[data-testid^="lnode-"]:not([data-op="CONST"])').first();
  await target.click({ button: "right" });
  await page.getByTestId("trace-out").click();
  await expect(page.getByTestId("logic-tracebar")).toContainText("fan-out");
  await target.click({ button: "right" });
  await page.getByTestId("trace-both").click();
  await expect(page.getByTestId("logic-tracebar")).toContainText("both directions");
  await page.getByTestId("logic-abstract").click();                   // Trace is independent of the level: leaving and returning is fine
  await page.getByTestId("logic-detailed").click();
  await expect(page.getByTestId("logic-view")).toBeVisible();
});