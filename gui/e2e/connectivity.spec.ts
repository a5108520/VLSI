import { expect, test } from "@playwright/test";

// Instance connectivity trace: connected instances/cells summary chips and per-port net / from / to detail table.
// Read-only: runs against the shared soc_v1 server (E2E_DB, port E2E_PORT).
test.use({ baseURL: `http://127.0.0.1:${Number(process.env.E2E_PORT ?? 8799)}` });

test("instance connectivity tab shows connected peers, port/net/from/to table, peer filter, modes, and CSV", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");

  // Select u_gpu via hierarchy search (now server-side!) and open its Connectivity table
  await page.getByTestId("tree-search").fill("u_gpu");
  await expect(page.getByTestId("tree-node-soc_top.u_cluster.u_accel.u_gpu")).toBeVisible();
  await page.getByTestId("tree-node-soc_top.u_cluster.u_accel.u_gpu").click();
  await expect(page.getByTestId("btn-connectivity")).toBeVisible();
  await page.getByTestId("btn-connectivity").click();

  await expect(page.getByTestId("inst-connectivity")).toBeVisible();
  await expect(page.getByTestId("ic-summary")).toContainText("connected peer");
  await expect(page.getByTestId("ic-peers")).toBeVisible();
  await expect(page.getByTestId("ic-table")).toContainText("scan_mode");
  await expect(page.getByTestId("ic-table")).toContainText("<const>");

  // Filter by first peer chip
  const beforeRows = await page.locator("[data-testid^=ic-row-]").count();
  await page.getByTestId("ic-peer-0").click();
  const afterRows = await page.locator("[data-testid^=ic-row-]").count();
  expect(afterRows).toBeGreaterThan(0);
  expect(afterRows).toBeLessThanOrEqual(beforeRows);
  await page.getByTestId("ic-peer-all").click();

  // Switch to Direct mode
  await page.getByTestId("ic-mode-direct").click();
  await expect(page.getByTestId("ic-mode-direct")).toHaveClass(/on/);
  await expect(page.getByTestId("ic-table")).toContainText("u_accel");

  // CSV export
  const dl = page.waitForEvent("download");
  await page.getByTestId("ic-csv").click();
  expect((await dl).suggestedFilename()).toMatch(/^u_gpu_connectivity_direct\.csv$/);
});
