/** Spec Studio and the first screen served from per-block data (soc_v1 on the first server). */
import { expect, test } from "@playwright/test";

test("first screen, then create, edit, save and export a spec", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await expect(page.getByTestId("node-soc_top.u_cluster")).toBeVisible();
  await expect(page.getByTestId("tree-node-soc_top.u_cluster")).toBeVisible();

  await page.getByTestId("menu-file-btn").click();
  await page.getByText("Specification...").click();
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("top");
  await panel.getByRole("button", { name: "New" }).click();
  await expect(panel).toContainText("Created");
  await panel.getByTestId("spec-section").selectOption("function");
  await panel.locator("textarea").fill("Written in the browser.\n");
  await panel.getByRole("button", { name: "Save" }).click();
  await expect(panel).toContainText("Saved Functional description");
  await panel.getByRole("button", { name: "Check" }).click();
  await expect(panel).toContainText("section operation");
  await panel.getByRole("button", { name: "Export" }).click();
  await expect(panel).toContainText("spec_top.html");
  expect(errors).toEqual([]);
});