import { expect, test, type Page } from "@playwright/test";

// Editing ON the schematic (EDA style): context menus on pins / wires / instances / canvas, Ctrl+click multi-selection,
// fan-out by dropping a wire on a selected pin, Del, Ctrl+Z. Every action = one validated, reviewed plan.
// Private writable copy of soc_v1 (E2E_DB7 / E2E_PROJECT7, port E2E_PORT7).
const port = Number(process.env.E2E_PORT7 ?? 8793);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB7, "needs the schematic-edit server (E2E_DB7)");
const S = "soc_top";
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });

async function openTopPins(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("view-pins").click();
  await expect(page.getByTestId(`pin-${S}.u_smmu.bypass`)).toBeVisible();
  await page.waitForTimeout(600);   // the view fits after layout
}

async function settled(page: Page, id: string) {
  const loc = page.getByTestId(id);
  let prev = JSON.stringify(await loc.boundingBox());
  for (let i = 0; i < 40; i++) {
    await page.waitForTimeout(100);
    const cur = JSON.stringify(await loc.boundingBox());
    if (cur === prev && i > 3) return (await loc.boundingBox())!;
    prev = cur;
  }
  throw new Error(`${id} never settled`);
}

async function applyPlan(page: Page) {
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("edit-done")).toBeVisible({ timeout: 60000 });
}

test("pin context menu: tie an input to a constant", async ({ page }) => {
  await openTopPins(page);
  await page.getByTestId(`pin-${S}.u_smmu.bypass`).click({ button: "right" });
  await expect(page.getByTestId("ctxmenu")).toBeVisible();
  await expect(page.getByTestId("cm-pin-disconnect")).toBeVisible();
  await page.getByTestId("cm-pin-tie").hover();
  await shot(page, "70-pin-menu");
  await page.getByTestId("cm-pin-tie0").click();
  await expect(page.getByTestId("edit-panel")).toBeVisible();
  await expect(page.getByTestId("edit-ops")).toContainText(`reconnect ${S}.u_smmu.bypass ← 1'b0`);
  await expect(page.getByTestId("plan-patch")).toContainText("1'b0", { timeout: 60000 });
  await applyPlan(page);
  await page.getByTestId("ctab-schematic").click();
  await expect(page.getByTestId(`pin-${S}.u_smmu.bypass`)).toHaveAttribute("title", /= 1'b0/, { timeout: 30000 });  // the constant is drawn on the wire
});

test("Ctrl+click several pins: selection bar and connect them all to a new wire", async ({ page }) => {
  await openTopPins(page);
  await page.getByTestId(`pin-${S}.u_smmu.bypass`).click({ modifiers: ["Control"] });
  await page.getByTestId(`pin-${S}.u_noc.s1_awvalid`).click({ modifiers: ["Control"] });
  await expect(page.getByTestId("selbar-count")).toHaveText("2 pins selected");
  await page.getByTestId("selbar-actions").click();
  await page.getByTestId("cm-multi-newwire").click();
  await page.getByTestId("edit-f-name").fill("dbg_w");
  await expect(page.getByTestId("edit-ops")).toContainText("connect 2 port(s) ← dbg_w (replace)");
  await page.getByTestId("edit-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("plan-patch")).toContainText("logic dbg_w;");
  await shot(page, "71-multi-pin-new-wire");
  // queue instead of applying
  await page.getByTestId("edit-queue").click();
  await expect(page.locator("[data-testid^=cs-op-]")).toHaveCount(2);
  await page.getByTestId("cs-clear").click().catch(() => undefined);
});

test("fan out by dragging a driver onto one of the selected pins", async ({ page }) => {
  await openTopPins(page);
  await page.getByTestId(`pin-${S}.u_smmu.bypass`).click({ modifiers: ["Control"] });
  await page.getByTestId(`pin-${S}.u_noc.s1_awvalid`).click({ modifiers: ["Control"] });
  const a = await settled(page, `handle-${S}.scan_mode`), b = await settled(page, `handle-${S}.u_smmu.bypass`);
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 15 });
  await page.mouse.up();
  await expect(page.getByTestId("edit-title")).toContainText("Fan out scan_mode → 2 pin(s)");
  await expect(page.getByTestId("edit-ops")).toContainText(`connect 2 port(s) ← ${S}.scan_mode (replace)`);
  await shot(page, "72-fanout-drag");
  await applyPlan(page);
});

test("wire context menu: disconnect (accepting the finding it creates)", async ({ page }) => {
  await openTopPins(page);
  const lbl = page.locator('[data-testid^="edge-label-"]', { hasText: "cfg_bus" }).first();
  await lbl.click({ button: "right" });
  await page.getByTestId("cm-edge-disconnect").click();
  await expect(page.getByTestId("edit-ops")).toContainText("disconnect");
  await page.getByTestId("edit-accept").check();
  await page.getByTestId("edit-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await shot(page, "73-wire-disconnect");
});

test("instance menus: move into a sibling; Ctrl+click two instances and group them into a new module", async ({ page }) => {
  await openTopPins(page);
  await page.getByTestId(`node-${S}.u_smmu`).locator(".pin-head").click({ button: "right" });
  await page.getByTestId("cm-node-move").hover();
  await page.getByTestId("cm-node-move-u_cluster").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await page.getByTestId("ctab-schematic").click();
  await page.getByTestId(`node-${S}.u_smmu`).locator(".pin-head").click({ modifiers: ["Control"] });
  await page.getByTestId(`node-${S}.u_ddr`).locator(".pin-head").click({ modifiers: ["Control"] });
  await expect(page.getByTestId("selbar-count")).toHaveText("2 instances selected");
  await page.getByTestId(`node-${S}.u_ddr`).locator(".pin-head").click({ button: "right" });
  await page.getByTestId("cm-nodes-group").click();
  await page.getByTestId("edit-f-module").fill("periph_ss");
  await page.getByTestId("edit-f-name").fill("u_periph");
  await page.getByTestId("edit-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await shot(page, "74-group-instances");
});

test("canvas menu adds a wire; Ctrl+Z undoes the last applied change", async ({ page }) => {
  await openTopPins(page);
  await page.locator(".react-flow__pane").click({ button: "right", position: { x: 30, y: 30 } });
  await page.getByTestId("cm-pane-addsig").click();
  await page.getByTestId("edit-f-name").fill("spare_w");
  await expect(page.getByTestId("edit-ops")).toContainText("add logic spare_w to soc_top");
  await page.getByTestId("edit-preview").click();
  await applyPlan(page);
  await page.getByTestId("ctab-schematic").click();
  await page.locator(".react-flow__pane").click({ position: { x: 30, y: 30 } });
  page.once("dialog", (d) => d.accept());
  await page.keyboard.press("Control+z");
  await expect(page.getByTestId("toast")).toContainText("Undone", { timeout: 60000 });
});

test("Properties panel: quick tie / float on a port row (hover buttons and right-click)", async ({ page }) => {
  await openTopPins(page);
  await page.getByTestId(`node-${S}.u_smmu`).locator(".pin-head").click();
  await expect(page.getByTestId("props-title")).toHaveText("u_smmu");
  const row = page.getByTestId("port-bypass");
  await row.scrollIntoViewIfNeeded();
  await row.hover();
  await page.getByTestId("qa-float-bypass").click();                  // tied to 1'b0 by the first test: float it
  await expect(page.getByTestId("edit-title")).toContainText("Float bypass");
  await expect(page.getByTestId("edit-ops")).toContainText(`disconnect ${S}.u_smmu.bypass`);
  await expect(page.getByTestId("edit-accept")).toBeChecked();         // leaving it open is the point
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await row.click({ button: "right" });
  await expect(page.getByTestId("ctxmenu")).toBeVisible();
  await page.getByTestId("cm-pp-tie").hover();
  await page.getByTestId("cm-pp-tie1").click();
  await expect(page.getByTestId("edit-ops")).toContainText(`reconnect ${S}.u_smmu.bypass ← 1'b1`);
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await shot(page, "75-props-tie-float");
});

test("new module: the RTL editor completes, and a reserved name is refused", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("node-soc_top.u_cluster")).toBeVisible();
  await page.locator(".react-flow__pane").first().click({ button: "right", position: { x: 20, y: 20 } });
  await page.getByText(/^New module in /).click();
  await page.getByTestId("edit-f-module").fill("new");
  await page.getByTestId("edit-f-inst").fill("u_new");
  const editor = page.getByTestId("edit-f-body").locator(".monaco-editor");
  await expect(editor).toBeVisible();
  await editor.click();
  await page.keyboard.type("alwa");
  await expect(page.locator(".suggest-widget")).toContainText("always_ff");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("edit-preview")).toBeDisabled();
  await expect(page.getByText("reserved word").first()).toBeVisible();
});
