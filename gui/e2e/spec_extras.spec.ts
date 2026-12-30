/** Export Create / Skip, value suggestions, block colour, subsection placement. Writable soc_v1 copy (E2E_DB7). */
import { expect, test, type Page } from "@playwright/test";

const port = Number(process.env.E2E_PORT7 ?? 8793);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB7, "needs a writable copy (E2E_DB7)");

async function menu(page: Page, item: string) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await page.getByTestId("menu-file-btn").click();
  await (item === "export" ? page.getByTestId("menu-export") : page.getByText(item)).click();
}

test("export offers Create or Skip for a missing IO definition and spec", async ({ page }) => {
  await menu(page, "export");
  const spec = page.getByTestId("xd-missing-spec"), io = page.getByTestId("xd-missing-io");
  await expect(spec).toContainText("No specification for soc_top");
  await expect(io).toContainText("No IO definition");
  await io.getByRole("button", { name: "Skip", exact: true }).click();
  await expect(io).toContainText("Skipped: the I/O comes from the RTL.");
  await io.getByRole("button", { name: "Undo skip" }).click();
  await expect(io.getByRole("button", { name: "Create in IO Studio" })).toBeVisible();
  await spec.getByRole("button", { name: "Create in Spec Studio" }).click();
  await expect(page.getByTestId("spec-panel")).toBeVisible();
});

test("import from design makes an editable draft", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("copy");
  await panel.getByTestId("spec-import").click();
  await expect(panel).toContainText("Tied to a constant, not copied: u_smmu.bypass");
  await panel.getByTestId("spec-tables-button").click();
  await expect(panel.getByLabel("Blocks 1 name")).toHaveValue("u_cluster");
  await expect(panel.getByLabel("Connections 1 from")).not.toHaveValue("");
  await panel.getByTestId("spec-preview-button").click();
  await expect(page.frameLocator('[data-testid="spec-preview"]').locator("svg").first()).toContainText("u_noc");
});

test("value suggestions, block colour and subsection placement", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("extras");
  await panel.getByRole("button", { name: "New draft (no RTL)" }).click();
  await panel.getByTestId("spec-tables-button").click();
  await panel.getByTestId("spec-table-ports").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Ports 1 name").fill("clk");
  await panel.getByTestId("spec-table-blocks").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Blocks 1 name").fill("gpc");
  // suggestions follow the rows typed above
  await panel.getByTestId("spec-table-connections").getByRole("button", { name: "+ Add row" }).click();
  await expect(panel.locator('#spec-blocks option[value="gpc"]')).toBeAttached();
  await expect(panel.locator('#spec-from option[value="clk"]')).toBeAttached();
  await panel.getByLabel("Connections 1 from").fill("clk");
  await panel.getByLabel("Connections 1 to").fill("gpc.clk");

  const drawing = async (colour: string) => {
    await panel.getByLabel("Blocks 1 color").selectOption(colour);
    await panel.getByTestId("spec-tables-save").click();
    await expect(panel).toContainText("Saved the tables");
    await panel.getByTestId("spec-preview-button").click();
    const svg = page.frameLocator('[data-testid="spec-preview"]').locator("svg").first();
    await expect(svg).toContainText("gpc");
    return svg;
  };
  const red = await (await drawing("red")).innerHTML();
  await page.screenshot({ path: "e2e-shots/colour-red.png" });
  await page.reload();
  await page.getByTestId("menu-file-btn").click();
  await page.getByText("Spec Studio...").click();
  await panel.getByTestId("spec-list").getByRole("button", { name: "extras", exact: true }).click();
  await panel.getByTestId("spec-tables-button").click();
  await expect(panel.getByLabel("Blocks 1 color")).toHaveValue("red");
  const green = await (await drawing("green")).innerHTML();
  expect(green).not.toEqual(red);

  // a subsection goes where the picker says, not at the end
  await panel.getByTestId("spec-sec-design").click();
  await panel.locator("textarea").fill("## First\n\nA\n\n## Second\n\nB\n");
  await panel.getByRole("button", { name: "+ Add subsection" }).click();
  await panel.getByLabel("Subsection title").fill("Between");
  await panel.getByLabel("Subsection place").selectOption({ label: "after First" });
  await panel.getByRole("button", { name: "Add", exact: true }).click();
  await expect(panel.locator("textarea")).toHaveValue(/## First\n\nA\n\n## Between\n\nTODO\n\n## Second/);
});