/** Connectivity tab: APPLY a split and a picked pin. Private writable copy of soc_v1 (E2E_DB7 / E2E_PROJECT7). */
import { expect, test, type Page } from "@playwright/test";

const port = Number(process.env.E2E_PORT7 ?? 8793);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB7, "needs a writable copy (E2E_DB7)");

async function open(page: Page, inst: string) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await page.getByTestId(`tree-node-${inst}`).click();
  await page.getByTestId("btn-connectivity").click();
  await expect(page.getByTestId("ic-table")).toBeVisible();
}

async function previewAndApply(page: Page, inPatch: string[]) {
  await page.getByTestId("ce-review").click();
  await page.getByTestId("edit-panel").getByTestId("edit-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  for (const text of inPatch) await expect(page.getByTestId("plan-patch")).toContainText(text);
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("edit-done")).toBeVisible({ timeout: 60000 });
}

test("apply a split input", async ({ page }) => {
  await open(page, "soc_top.u_cluster");
  page.once("dialog", (d) => d.accept("8"));
  await page.getByTestId("ce-split-btn-cfg_bus").click();
  // both ranges are prefilled from the current plain source
  await expect(page.getByLabel("Source cfg_bus [23:8]")).toHaveValue("cfg_bus[23:8]");
  await expect(page.getByLabel("Source cfg_bus [7:0]")).toHaveValue("cfg_bus[7:0]");
  await page.getByLabel("Source cfg_bus [7:0]").fill("8'h00");
  await previewAndApply(page, ["cfg_bus[23:8]", "8'h00"]);
});

test("apply a picked pin suggestion", async ({ page }) => {
  await open(page, "soc_top.u_smmu");
  await page.getByLabel("New source bypass").fill("soc_top.u_ddr.awready");
  await expect(page.locator('#ce-drivers option[value="soc_top.u_ddr.awready"]')).toBeAttached();
  await previewAndApply(page, ["ddr_awready"]);
});