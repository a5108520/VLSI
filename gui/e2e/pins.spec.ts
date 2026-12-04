import { expect, test, type Page } from "@playwright/test";

// Pins view: exact ports and bits, filtering, drag-to-connect, new pins, type-ahead search, creating wires.
// Runs against a private writable copy of soc_v1 (E2E_DB4 / E2E_PROJECT4, port E2E_PORT4).
const port = Number(process.env.E2E_PORT4 ?? 8796);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
const AC = "soc_top.u_cluster.u_accel";
const GPU = `${AC}.u_gpu`;
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });

async function openAccelPins(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("tree-node-soc_top.u_cluster").click();
  await page.getByTestId("tree-toggle-soc_top.u_cluster").click();
  await page.getByTestId(`tree-node-${AC}`).click();
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", AC);
  await page.getByTestId("view-pins").click();
  await expect(page.getByTestId(`pin-${GPU}.scan_mode`)).toBeVisible();
}

// the view animates to fit after every layout: only a position that stopped moving is a position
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

async function drag(page: Page, from: string, to: string) {
  const a = await settled(page, from), b = await settled(page, to);
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 15 });
  await page.mouse.up();
}

test("pins view: every port is a row with its exact bits and binding", async ({ page }) => {
  await openAccelPins(page);
  const gpu = page.getByTestId(`node-${GPU}`);
  await expect(gpu).toContainText("11 pins");
  for (const n of ["clk", "rst_n", "dft_in", "scan_mode", "tie_lo", "cfg_i", "m_awaddr", "m_awvalid", "m_awready", "m_wdata", "irq"]) {
    await expect(page.getByTestId(`pin-${GPU}.${n}`)).toBeVisible();
  }
  await expect(page.getByTestId(`pin-${GPU}.m_awaddr`)).toContainText("[39:0]");
  // the net name is drawn at the net (on the wire next to the pin), not inside the node
  await expect(page.locator('[data-testid^="edge-label-"].at-pin', { hasText: "scan_enable" }).first()).toBeVisible();
  await expect(page.getByTestId(`pin-${GPU}.dft_in`)).not.toContainText("scan_enable");
  await expect(page.getByTestId(`pin-${GPU}.scan_mode`)).toContainText("unconnected");
  await expect(page.getByTestId(`pin-${GPU}.scan_mode`)).toHaveClass(/unconn/);
  // wires are drawn pin to pin, labelled with the net and its bits (not bundled)
  await expect(page.locator('[data-testid^="edge-label-"]', { hasText: "cfg_i" }).first()).toContainText("[7:0]");
  await shot(page, "11-pins-view");
});

test("pins view: filter by name and show only unconnected pins", async ({ page }) => {
  await openAccelPins(page);
  await page.getByTestId("pin-filter").fill("scan");
  await expect(page.getByTestId(`pin-${GPU}.scan_mode`)).toBeVisible();
  await expect(page.getByTestId(`pin-${GPU}.cfg_i`)).toHaveCount(0);
  await expect(page.getByTestId(`node-${GPU}`)).toContainText("hidden by the filter");
  await page.getByTestId("pin-filter").fill("");
  await page.getByTestId("pin-unconnected").check();
  await expect(page.getByTestId(`pin-${GPU}.scan_mode`)).toBeVisible();
  await expect(page.getByTestId(`pin-${GPU}.clk`)).toHaveCount(0);
});

test("type-ahead search finds any signal and flags what cannot be used; create a new wire", async ({ page }) => {
  await openAccelPins(page);
  await page.getByTestId(`pin-${GPU}.scan_mode`).click();
  await page.getByTestId("btn-connect").click();
  await page.getByTestId("connect-search").fill("irq");
  await expect(page.getByTestId("connect-panel")).toContainText("irq");
  await page.getByTestId("connect-search").fill("cfg");
  await expect(page.getByTestId("connect-panel")).toContainText("cfg_bus");
  // create a brand-new wire and connect to it
  await page.getByTestId("connect-search").fill("");
  await page.getByTestId("new-name").fill("my_scan_wire");
  await page.getByTestId("btn-new-wire").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-patch")).toContainText("logic my_scan_wire;");
  await expect(page.getByTestId("plan-patch")).toContainText("(my_scan_wire)");
  await shot(page, "12-create-new-wire");
});

test("draw a wire from a boundary pin to a pin: proposal, validation, apply, finding resolved", async ({ page }) => {
  await openAccelPins(page);
  const before = await page.getByTestId("hdr-issues").innerText();
  await drag(page, `handle-${AC}.scan_enable`, `handle-${GPU}.scan_mode`);
  await expect(page.getByTestId("draw-panel")).toBeVisible();
  await expect(page.getByTestId("draw-summary")).toContainText("connect");
  await expect(page.getByTestId("draw-summary")).toContainText("scan_enable");
  await page.getByTestId("btn-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-resolved")).toContainText("CONN001");
  await shot(page, "13-draw-wire");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("connect-done")).toContainText("Recompiled");
  await expect(page.getByTestId("hdr-issues")).not.toHaveText(before);   // the summary refreshes after the recompile
});

test("dropping a wire on the new-pin row creates the port and connects it", async ({ page }) => {
  await openAccelPins(page);
  await drag(page, `handle-${AC}.cfg_i`, `newpin-in-${GPU}`);
  await expect(page.getByTestId("draw-summary")).toContainText("add input port");
  await page.getByTestId("draw-pin-name").fill("cfg_copy");
  await page.getByTestId("btn-update-proposal").click();
  await expect(page.getByTestId("draw-summary")).toContainText("cfg_copy");
  await page.getByTestId("btn-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-patch")).toContainText("input logic [15:0] cfg_copy");
  await shot(page, "14-new-pin");
});

test("impossible wires are explained, nothing is proposed", async ({ page }) => {
  await openAccelPins(page);
  await drag(page, `handle-${AC}.scan_enable`, `handle-${AC}.clk`); // two boundary inputs: both drivers
  await expect(page.getByTestId("draw-error")).toContainText("both pins are drivers");
  await expect(page.getByTestId("btn-preview")).toHaveCount(0);
});
