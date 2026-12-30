/** Connectivity tab: change one connection and get the validated preview (nothing is applied). */
import { expect, test } from "@playwright/test";

test("edit connections from the connectivity view", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await page.getByTestId("tree-node-soc_top.u_cluster").click();
  await page.getByTestId("btn-connectivity").click();
  const table = page.getByTestId("ic-table");
  await table.locator('[data-testid^="ce-off-"]').first().click();
  await page.getByTestId("ce-review").click();
  await expect(page.getByTestId("edit-title")).toContainText("Change 1 connection(s) of soc_top.u_cluster");
  await expect(page.getByTestId("edit-ops")).toContainText("u_cluster");
  await expect(page.getByTestId("edit-panel").getByTestId("edit-preview")).toBeEnabled();
  // proposals answer (here: something or nothing), without an error
  await page.getByTestId("btn-connectivity").click();
  await page.getByTestId("ce-by-name").click();
  await expect(page.getByTestId("ce-note").or(page.getByTestId("ce-proposals")).first()).toBeVisible();
  await page.getByLabel("Port pattern").fill("*");
  await page.getByTestId("ce-off-matching").click();
  await expect(page.getByTestId("ce-review")).toContainText("Review");
});
