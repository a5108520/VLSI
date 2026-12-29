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
  await page.getByText("Spec Studio...").click();
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("top");
  await panel.getByRole("button", { name: "New", exact: true }).click();
  await expect(panel).toContainText("Created");
  await panel.getByTestId("spec-sec-design").click();
  await panel.locator("textarea").fill("Written in the browser.\n");
  await panel.getByRole("button", { name: "Insert FSM" }).click();
  await panel.getByRole("button", { name: "Save" }).click();
  await expect(panel).toContainText("Saved Design description");
  await panel.getByRole("button", { name: "Check" }).click();
  await expect(panel).toContainText("section overview");
  await panel.getByRole("button", { name: "Export" }).click();
  await expect(panel).toContainText("spec_top.html");
  await panel.getByTestId("spec-preview-button").click();
  const view = page.frameLocator('[data-testid="spec-preview"]');
  await expect(view.locator("body")).toContainText("Written in the browser.");
  await expect(view.locator('svg[aria-label="state machine"]')).toBeVisible();
  page.once("dialog", (d) => d.accept("Security"));
  await panel.getByRole("button", { name: "+ Add section" }).click();
  await expect(panel).toContainText("Added Security");
  await panel.getByTestId("spec-sec-security").click();
  page.once("dialog", (d) => d.accept());
  await panel.getByRole("button", { name: "Remove section" }).click();
  await expect(panel).toContainText("Removed Security");
  // cancel drops the typed text; Esc closes the panel; an existing spec opens from the list
  await panel.getByTestId("spec-sec-design").click();
  await panel.locator("textarea").fill("thrown away");
  page.once("dialog", (d) => d.accept());
  await panel.getByRole("button", { name: "Cancel" }).click();
  await expect(panel.locator("textarea")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
  await page.getByTestId("menu-file-btn").click();
  await page.getByText("Spec Studio...").click();
  await panel.getByTestId("spec-list").getByRole("button", { name: "top" }).click();
  await expect(panel.locator("textarea")).toBeVisible();
  expect(errors).toEqual([]);
});