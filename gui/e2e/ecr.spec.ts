/** ECR screen: create, fill, save, preview, export (soc_v1 on the first server). */
import { expect, test } from "@playwright/test";

test("create an ECR, write it, preview and export it", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await page.getByTestId("menu-file-btn").click();
  await page.getByText("Spec Studio...").click();
  await page.getByTestId("spec-ecr-button").click();
  const ecr = page.getByTestId("ecr-panel");
  await ecr.getByLabel("New ECR number").fill("ECR0001");
  await ecr.getByLabel("New ECR title").fill("Add Q-channel");
  await ecr.getByRole("button", { name: "New ECR" }).click();
  await ecr.getByLabel("IPs").fill("soc_top");
  await ecr.getByLabel("RTL impacted").selectOption("yes");
  await ecr.getByLabel("RTL summary").fill("handshake pins");
  await ecr.getByLabel("Rationale text").fill("## Background\n\nPower gating is needed.\n");
  await ecr.getByTestId("spec-toolbar").getByRole("button", { name: "Table" }).click();
  await ecr.getByRole("button", { name: "Put into text" }).click();
  await ecr.getByRole("button", { name: "State machine diagram" }).click();
  await ecr.getByTestId("spec-fsm-editor").getByRole("button", { name: "Put into text" }).click();
  await ecr.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByTestId("spec-messages")).toContainText("Saved ECR0001");
  await ecr.getByRole("button", { name: "Preview", exact: true }).click();
  const view = page.frameLocator('[data-testid="ecr-preview"]');
  await expect(view.locator("body")).toContainText("Power gating is needed.");
  await expect(view.locator("body")).toContainText("handshake pins");
  await page.screenshot({ path: "e2e-shots/ecr.png" });
  await ecr.getByRole("button", { name: "Export HTML" }).click();
  await expect(page.getByTestId("spec-messages")).toContainText("ECR0001_review.html");

  // the apply form offers the ECR to tick
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-changeset").click();
  await page.getByTestId("cs-kind").selectOption("add_signal");
  await page.getByTestId("cs-module").fill("soc_top");
  await page.getByTestId("cs-name").fill("dbg_ecr");
  await page.getByTestId("cs-add").click();
  await page.getByTestId("cs-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await page.getByTestId("ecr-pick").getByLabel(/ECR0001/).check();
  await expect(page.getByTestId("ecr-refs")).toHaveValue("ECR0001");
  await page.screenshot({ path: "e2e-shots/ecr_pick.png" });
  expect(errors).toEqual([]);
});