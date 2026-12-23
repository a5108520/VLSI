import { expect, test, type Page } from "@playwright/test";

// Logic Detail: Functional. Groups come from operator structure; each group expands to its operators on its own.
// Read-only: runs against the shared soc_v1 server (E2E_DB, port E2E_PORT).
const port = Number(process.env.E2E_PORT ?? 8799);
test.use({ baseURL: `http://127.0.0.1:${port}` });

async function openFunctional(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", "soc_top");
  await page.getByTestId("node-<logic>").dblclick();          // the glue-logic block opens Level 2
  await expect(page.getByTestId("logic-view")).toBeVisible();
  await expect(page.getByTestId("logic-functional")).toHaveClass(/on/);
  await expect(page.locator('[data-testid^="lnode-"]').first()).toBeVisible();
  await page.waitForTimeout(1500);
}
const ops = (page: Page) => page.locator('[data-testid^="lnode-"]:not([data-op="SIGNAL"]):not([data-op="CONST"]):not([data-op="EXPAND"])');

test("double-click opens Functional: groups, not operators; expand all / collapse all; Detailed shows the operators", async ({ page }) => {
  await openFunctional(page);
  await expect(page.getByTestId("logic-groupbar")).toBeVisible();
  const groups = await page.locator('[data-op="GROUP"]').count();
  expect(groups).toBeGreaterThan(0);
  expect(await ops(page).count()).toBe(groups);                // only groups are drawn, no individual operator

  await page.getByTestId("groups-expand-all").click();
  await expect(page.locator('[data-op="GROUP"]')).toHaveCount(0);
  expect(await ops(page).count()).toBeGreaterThanOrEqual(groups);
  await page.getByTestId("groups-collapse-all").click();
  await expect(page.locator('[data-op="GROUP"]')).toHaveCount(groups);

  await page.getByTestId("logic-detailed").click();            // Detailed = every operator, independent of groups
  await expect(page.getByTestId("logic-groupbar")).toHaveCount(0);
  await expect(page.locator('[data-op="GROUP"]')).toHaveCount(0);
});

test("a single group expands on its own, and Trace works on groups without changing the level", async ({ page }) => {
  await openFunctional(page);
  const g = page.locator('[data-op="GROUP"]').first();
  const before = await page.locator('[data-op="GROUP"]').count();
  await g.dblclick();                                          // expand this group only
  await expect(page.locator('[data-op="GROUP"]')).toHaveCount(before - 1);
  await page.waitForTimeout(1200);
  const target = page.locator('[data-testid^="lnode-"]:not([data-op="CONST"])').first();
  await target.click({ button: "right" });
  await page.getByTestId("trace-both").click();
  await expect(page.getByTestId("logic-tracebar")).toBeVisible();
  await page.getByTestId("trace-clear").click();
  await expect(page.getByTestId("logic-functional")).toHaveClass(/on/);          // Clear keeps the level
  await expect(page.locator('[data-op="GROUP"]')).toHaveCount(before - 1);       // ... and the expansion
});

test("a collapsed group keeps its wires attached: every input handle sits inside its box, and the label uses the middle dot", async ({ page }) => {
  await openFunctional(page);
  const r = await page.locator('[data-op="GROUP"]').evaluateAll((els) => els.map((e) => {
    const b = e.getBoundingClientRect();
    const hs = [...e.querySelectorAll(".react-flow__handle")].map((h) => h.getBoundingClientRect());
    return { inside: hs.every((h) => h.top >= b.top - 2 && h.bottom <= b.bottom + 2), label: e.querySelector(".lop-title")?.textContent ?? "" };
  }));
  expect(r.length).toBeGreaterThan(0);
  for (const g of r) { expect(g.inside).toBe(true); expect(g.label).not.toContain("?"); }
});
