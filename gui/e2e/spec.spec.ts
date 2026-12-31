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

  // the right panel offers the spec of the clicked instance
  await page.getByTestId("tree-node-soc_top.u_cluster").click();
  await expect(page.getByTestId("props-spec")).toBeVisible();
  await page.getByTestId("menu-file-btn").click();
  await page.getByText("Spec Studio...").click();
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("top");
  await panel.getByRole("button", { name: "New from RTL", exact: true }).click();
  await expect(panel).toContainText("Created");
  await panel.getByTestId("spec-help").click();
  await expect(page.getByTestId("help-viewer")).toContainText("Interfaces (AXI3");
  await page.getByTestId("help-viewer").click({ position: { x: 5, y: 5 } });
  await page.mouse.click(5, 5);
  await expect(page.getByTestId("help-viewer")).toHaveCount(0);
  await panel.getByTestId("spec-sec-design").click();
  await panel.locator("textarea").fill("Written in the browser.\n");
  await panel.getByRole("button", { name: "State machine diagram" }).click();
  await panel.getByTestId("spec-fsm-editor").getByRole("button", { name: "Put into text" }).click();
  await panel.getByTestId("spec-toolbar").getByRole("button", { name: "Table" }).click();
  await panel.getByLabel("Table caption").fill("Priorities");
  await panel.getByLabel("Cell 1,1").fill("Channel");
  await panel.getByRole("button", { name: "Put into text" }).click();
  await expect(panel.locator("textarea")).toHaveValue(/Table: Priorities \{#tbl-priorities\}/);
  await expect(page.frameLocator('[data-testid="spec-live"]').locator("body")).toContainText("Table 6-1. Priorities");
  await panel.getByRole("button", { name: "Save", exact: true }).click();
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
  // a draft is filled in through tables
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("fresh");
  await panel.getByRole("button", { name: "New blank (no RTL)" }).click();
  await panel.getByTestId("spec-tables-button").click();
  await panel.getByTestId("spec-table-ports").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Ports 1 name").fill("clk");
  await panel.getByTestId("spec-table-blocks").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Blocks 1 name").fill("gpc");
  await panel.getByLabel("Bulk source").fill("clk");
  await panel.getByRole("button", { name: "of every block" }).click();
  await expect(panel.getByLabel("Connections 1 to")).toHaveValue("gpc.clk");
  await panel.getByLabel("RTL module").selectOption({ index: 1 });
  await panel.getByRole("button", { name: "Add from existing RTL" }).click();
  await expect(panel).toContainText("pins from the RTL");
  await expect(panel.getByLabel("Blocks 2 name")).toHaveValue(/^u_/);
  await panel.getByTestId("spec-tables-save").click();
  await expect(panel).toContainText("Saved the tables");
  await panel.getByTestId("spec-tables-button").click();
  await panel.getByTestId("spec-tables-button").click();
  await expect(panel.getByLabel("Ports 1 name")).toHaveValue("clk");
  // a whole bus in one row: two interfaces, a proposed connection, the label in the drawing
  await panel.getByTestId("spec-table-blocks").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Blocks 3 name").fill("msys");
  const buses = panel.getByTestId("spec-table-interfaces");
  for (const [n, block, name, role] of [["1", "gpc", "m_axi", "master"], ["2", "msys", "s_axi", "slave"]]) {
    await buses.getByRole("button", { name: "+ Add row" }).click();
    await panel.getByLabel(`Interfaces ${n} block`).fill(block);
    await panel.getByLabel(`Interfaces ${n} name`).fill(name);
    await panel.getByLabel(`Interfaces ${n} role`).selectOption(role);
  }
  await panel.getByRole("button", { name: "Propose interface connections" }).click();
  await panel.getByRole("button", { name: "Add ticked rows" }).click();
  await expect(panel.getByLabel("Connections 2 from")).toHaveValue("gpc.m_axi");
  await expect(panel.getByLabel("Connections 2 to")).toHaveValue("msys.s_axi");
  await panel.getByTestId("spec-tables-save").click();
  await expect(panel).toContainText("Saved the tables");
  await panel.getByTestId("spec-preview-button").click();
  await expect(view.locator("body")).toContainText("AXI4: m_axi \u2192 s_axi");
  expect(errors).toEqual([]);
});