import { expect, test, type Page } from "@playwright/test";

// Restructuring ON the schematic: move out (one level up), move into a sibling by drag & drop, move out by dropping on the
// parent breadcrumb, group (Ctrl+G), ungroup (Ctrl+Shift+G), ungroup a whole level, undo. Each = one validated plan.
// Private writable copy of soc_v1 (E2E_DB8 / E2E_PROJECT8, port E2E_PORT8).
const port = Number(process.env.E2E_PORT8 ?? 8792);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB8, "needs the restructure server (E2E_DB8)");
const CL = "soc_top.u_cluster";
const AC = `${CL}.u_accel`;
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });
const exists = async (page: Page, p: string) => (await page.request.get(`/api/instance?path=${encodeURIComponent(p)}`)).status() === 200;

async function scopeTo(page: Page, path: string) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  const parts = path.split(".");
  for (let i = 2; i <= parts.length; i++) {
    const p = parts.slice(0, i).join(".");
    await page.getByTestId(`tree-node-${p}`).click();
    if (i < parts.length) await page.getByTestId(`tree-toggle-${p}`).click();
  }
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", path === "soc_top" ? "soc_top" : path);
  await page.waitForTimeout(800);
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

async function dragTo(page: Page, from: string, to: string) {
  const a = await settled(page, from), b = await settled(page, to);
  await page.keyboard.down("Alt");
  try {
    await page.mouse.move(a.x + a.width / 2, a.y + 12);
    await page.mouse.down();
    await page.mouse.move(a.x + a.width / 2 + 20, a.y + 30, { steps: 5 });
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 20 });
    await page.mouse.up();
  } finally {
    await page.keyboard.up("Alt");
  }
}

async function applyPlan(page: Page) {
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 90000 });
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("edit-done")).toBeVisible({ timeout: 90000 });
}

test("instance menu: Restructure ▸ Move out (one level up)", async ({ page }) => {
  await scopeTo(page, AC);
  await page.getByTestId(`node-${AC}.u_gpu`).click({ button: "right" });
  await page.getByTestId("cm-node-restructure").hover();
  await shot(page, "80-restructure-menu");
  await page.getByTestId("cm-node-out").click();
  await expect(page.getByTestId("edit-title")).toContainText("Move u_gpu out of u_accel");
  await applyPlan(page);
  await expect.poll(() => exists(page, `${CL}.u_gpu`), { timeout: 30000 }).toBe(true);
  expect(await exists(page, `${AC}.u_gpu`)).toBe(false);
});

test("drag an instance onto the parent breadcrumb: move it out again", async ({ page }) => {
  await scopeTo(page, CL);
  await dragTo(page, `node-${CL}.u_gpu`, "crumb-soc_top");
  await expect(page.getByTestId("edit-title")).toContainText("Move u_gpu out of u_cluster");
  await applyPlan(page);
  await expect.poll(() => exists(page, "soc_top.u_gpu"), { timeout: 30000 }).toBe(true);
});

test("drag an instance onto a sibling: move it into that module (regroup)", async ({ page }) => {
  await scopeTo(page, "soc_top");
  await dragTo(page, "node-soc_top.u_smmu", "node-soc_top.u_noc");
  await expect(page.getByTestId("edit-title")).toContainText("Move u_smmu into u_noc");
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 90000 });
  await shot(page, "81-drag-move-into");
});

test("Ctrl+G groups the selection, Ctrl+Shift+G ungroups it again, Ctrl+Z undoes", async ({ page }) => {
  await scopeTo(page, "soc_top");
  await page.getByTestId("node-soc_top.u_smmu").click({ modifiers: ["Control"] });
  await page.getByTestId("node-soc_top.u_ddr").click({ modifiers: ["Control"] });
  await expect(page.getByTestId("selbar-count")).toHaveText("2 instances selected");
  await page.keyboard.press("Control+g");
  await page.getByTestId("edit-f-module").fill("periph_ss");
  await page.getByTestId("edit-f-name").fill("u_periph");
  await page.getByTestId("edit-preview").click();
  await applyPlan(page);
  await expect.poll(() => exists(page, "soc_top.u_periph.u_smmu"), { timeout: 30000 }).toBe(true);
  await page.getByTestId("ctab-schematic").click();
  await page.getByTestId("node-soc_top.u_periph").click();
  await page.keyboard.press("Control+Shift+G");
  await expect(page.getByTestId("edit-title")).toContainText("Ungroup u_periph");
  await applyPlan(page);
  await expect.poll(() => exists(page, "soc_top.u_smmu"), { timeout: 30000 }).toBe(true);
  // undo the ungroup: u_periph is back
  await page.getByTestId("ctab-schematic").click();
  await page.locator(".react-flow__pane").click({ position: { x: 20, y: 20 } });
  page.once("dialog", (d) => d.accept());
  await page.keyboard.press("Control+z");
  await expect(page.getByTestId("toast")).toContainText("Undone", { timeout: 90000 });
  await expect.poll(() => exists(page, "soc_top.u_periph"), { timeout: 30000 }).toBe(true);
});

test("canvas menu: ungroup this level", async ({ page }) => {
  await scopeTo(page, CL);
  await page.locator(".react-flow__pane").click({ button: "right", position: { x: 30, y: 30 } });
  await page.getByTestId("cm-pane-ungroup").click();
  await expect(page.getByTestId("edit-title")).toContainText("Ungroup u_cluster");
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 90000 });
  await shot(page, "82-ungroup-level");
});
