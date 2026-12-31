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

test("FSM and timing editors write the figures", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("figs");
  await panel.getByTestId("spec-import").click();
  await panel.getByTestId("spec-sec-design").click();
  const text = panel.locator("textarea");
  await text.fill("Intro\n");
  await panel.getByRole("button", { name: "State machine diagram" }).click();
  await panel.getByRole("button", { name: "+ Transition" }).click();
  await panel.getByLabel("To 2").fill("DONE");
  await panel.getByLabel("Condition 2").fill("last");
  await panel.getByRole("button", { name: "Put into text" }).click();
  await expect(text).toHaveValue(/```fsm\nIDLE -> RUN : start\nRUN -> DONE : last\n```/);
  await panel.getByRole("button", { name: "Timing waveform" }).click();
  await expect(page.locator('#timing-signals option[value^="u_cpu."]').first()).toBeAttached();
  await panel.getByLabel("Signal 1 frequency").fill("250 MHz");
  await panel.getByRole("button", { name: "+ Signal" }).click();
  await panel.getByLabel("Signal 2 colour", { exact: true }).selectOption("red");
  await panel.getByLabel("Signal 2 cycle 3 colour").selectOption("yellow");
  await panel.getByLabel("Signal 2", { exact: true }).fill("u_cpu.irq_i");
  await panel.getByLabel("Signal 2 cycle 2", { exact: true }).fill("1");
  await panel.getByRole("button", { name: "Put into text" }).click();
  await expect(text).toHaveValue(/```timing\nclk : clock 6 250 MHz\nu_cpu\.irq_i \[red\] : \. 1 \.@yellow \. \. \.\n```/);
  const live = page.frameLocator('[data-testid="spec-live"]');
  await expect(live.locator('svg[aria-label="state machine"]')).toBeVisible();
  await expect(live.locator("body")).toContainText("u_cpu.irq_i");
  await expect(live.locator("body")).toContainText("clk (250 MHz)");
});

test("pins of a planned block are typed, then mapped to RTL", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("scratch");
  await panel.getByRole("button", { name: "New blank (no RTL)" }).click();
  await panel.getByTestId("spec-tables-button").click();
  await panel.getByTestId("spec-table-blocks").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Blocks 1 name").fill("u_new");
  await panel.getByLabel("Block to edit").selectOption({ label: "u_new" });
  await panel.getByRole("button", { name: "+ Pin" }).click();
  await panel.getByLabel("Pin 1 name").fill("req");
  await panel.getByTestId("spec-tables-save").click();
  await expect(panel).toContainText("Saved the tables");
  await panel.getByLabel("Map to module").selectOption("smmu");
  await panel.getByRole("button", { name: "Use this RTL module" }).click();
  await expect(panel).toContainText("is now the RTL module smmu");
  await expect(panel.getByLabel("Pin 1 name")).toBeDisabled();
  await panel.getByRole("button", { name: "Generate SystemVerilog shells" }).click();
  await expect(panel.getByTestId("spec-messages")).toContainText("Wrote ");
});

test("port map opens the editor; change set suggests instances and pins", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
  await page.getByTestId("tree-node-soc_top.u_cluster").click();
  await page.getByTestId("btn-portmap").click();
  await page.getByTestId("pm-edit").click();
  await expect(page.getByTestId("ic-table")).toBeVisible();
  await page.getByTestId("btn-changeset").click();
  await page.locator("select").filter({ has: page.locator('option[value="connect"]') }).selectOption("connect");
  await page.getByTestId("cs-source").fill("soc_top.u_cpu.");
  await expect(page.locator('#cs-pins option[value="soc_top.u_cpu.irq_i"]')).toBeAttached();
});

test("draw shapes and a gate, then open a spec from another folder", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("draws");
  await panel.getByRole("button", { name: "New blank (no RTL)" }).click();
  await panel.getByTestId("spec-sec-design").click();
  await panel.getByRole("button", { name: "Diagram from tables (shapes, gates)" }).click();
  await panel.getByRole("button", { name: "+ Shape" }).click();
  await panel.getByRole("button", { name: "+ Shape" }).click();
  await panel.getByLabel("Shape 1 text").fill("req");
  await panel.getByLabel("Shape 2 type").selectOption("and");
  await panel.getByRole("button", { name: "+ Connection" }).click();
  await panel.getByLabel("Connection 1 from").selectOption("s1");
  await panel.getByLabel("Connection 1 to").selectOption("s2");
  await panel.getByLabel("Connection 1 input").fill("2");
  await expect(page.frameLocator('[data-testid="spec-drawing-preview"]').locator('svg[aria-label="drawing"]')).toBeVisible();
  await page.screenshot({ path: "e2e-shots/drawing.png" });
  await panel.getByRole("button", { name: "Put into text" }).click();
  await expect(panel.locator("textarea")).toHaveValue(/```drawing\nshape s1 box .*\nshape s2 and .*\nwire s1 s2 arrow pin 2\n```/);
  await panel.getByRole("button", { name: "Save", exact: true }).click();
  await expect(panel).toContainText("Saved Design description");
  await panel.getByRole("button", { name: "Edit drawing 1" }).click();
  await expect(panel.getByLabel("Shape 1 text")).toHaveValue("req");
  await panel.getByRole("button", { name: "Start from a workflow example" }).isVisible();
  page.once("dialog", (d) => d.accept());
  await panel.getByRole("button", { name: "Start from a workflow example" }).click();
  await expect(page.frameLocator('[data-testid="spec-drawing-preview"]').locator("svg")).toContainText("Load descriptor");
  await panel.getByTestId("spec-drawing-editor").getByRole("button", { name: "Close", exact: true }).click();
  // the tables replace the editor; a section brings the editor back
  await panel.getByTestId("spec-tables-button").click();
  await expect(panel.getByTestId("spec-table-blocks")).toBeInViewport();
  await expect(panel.locator("textarea")).toHaveCount(0);
  await panel.getByRole("button", { name: "Check for problems" }).click();
  await expect(panel.getByTestId("spec-messages")).toBeInViewport();
  await panel.getByTestId("spec-sec-design").click();
  await expect(panel.locator("textarea")).toBeVisible();
  // the same spec, opened from its folder through Browse
  await panel.getByTestId("spec-browse").click();
  const folder = process.env.E2E_PROJECT7!.replace(/\\/g, "/").replace(/project\.yaml$/, "spec/draws");
  await page.getByTestId("pb-path").fill(folder);
  await page.getByTestId("pb-path").press("Enter");
  await page.getByTestId("pb-file-spec.yaml").click();
  await page.getByRole("button", { name: "Open read-only" }).click();
  await expect(panel.getByTestId("spec-other")).toContainText("Read-only:");
  await panel.getByRole("button", { name: "Edit the original" }).click();
  const source = panel.getByLabel("Original text");
  await expect(source).not.toHaveValue("");
  await source.fill("Edited in place ");
  await panel.getByTestId("spec-original").getByLabel("Symbol").selectOption("\u2192");
  await expect(source).toHaveValue("Edited in place \u2192");
  await panel.getByRole("button", { name: "Save to the original" }).click();
  await expect(panel).toContainText("Saved in the original folder.");
  await panel.getByLabel("Name of the copy").fill("draws_copy");
  await panel.getByRole("button", { name: "Copy into this project" }).click();
  await expect(panel).toContainText("Copied to");
  await expect(panel.getByTestId("spec-list")).toContainText("draws_copy");
});

test("outer blocks are drawn around the design, and the address map is built", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("outer");
  await panel.getByTestId("spec-import").click();
  await panel.getByTestId("spec-tables-button").click();
  await panel.getByTestId("spec-table-outer").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Outer blocks (outside this design) 1 name").fill("Host CPU");
  await panel.getByTestId("spec-table-outer_links").getByRole("button", { name: "+ Add row" }).click();
  await panel.getByLabel("Connections to outer blocks 1 outer").fill("Host CPU");
  await panel.getByLabel("Connections to outer blocks 1 label").fill("commands");
  await panel.getByLabel("Connections to outer blocks 1 direction").selectOption("out");
  await panel.getByTestId("spec-find-buses").click();
  await panel.getByTestId("spec-tables-save").click();
  await expect(panel).toContainText("Saved the tables");
  await panel.getByTestId("spec-preview-button").click();
  const view = page.frameLocator('[data-testid="spec-preview"]');
  await expect(view.locator("body")).toContainText("System context");
  await expect(view.locator("body")).toContainText("Host CPU");
  await panel.getByTestId("spec-sec-registers").click();
  await panel.getByTestId("spec-map-button").click();
  await expect(panel.getByTestId("spec-address-map")).toContainText("No address decode found");
});

test("value suggestions, block colour and subsection placement", async ({ page }) => {
  await menu(page, "Spec Studio...");
  const panel = page.getByTestId("spec-panel");
  await panel.getByPlaceholder("Spec name, e.g. dma").fill("extras");
  await panel.getByRole("button", { name: "New blank (no RTL)" }).click();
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