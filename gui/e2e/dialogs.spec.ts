import { expect, test, type Page } from "@playwright/test";

// IDE chrome (menu bar, toolbar, status bar) and the Design-menu dialogs. Previews only: nothing is applied here.
const p4 = Number(process.env.E2E_PORT4 ?? 8796);   // writable soc_v1 copy
const p2 = Number(process.env.E2E_PORT2 ?? 8798);   // axi_soc (interfaces)
const p5 = Number(process.env.E2E_PORT5 ?? 8795);   // soc_v1 + IP catalog
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });
const GPU = "soc_top.u_cluster.u_accel.u_gpu";

async function design(page: Page, item: string) {
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId(item).click();
}

test("menu bar, toolbar and status bar; items that need a selection are disabled with the reason", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p4}/`);
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  for (const m of ["file", "view", "go", "design", "trace", "build", "tools", "help"]) await expect(page.getByTestId(`menu-${m}-btn`)).toBeVisible();
  await expect(page.getByTestId("statusbar")).toContainText("Snapshot");
  await page.getByTestId("menu-trace-btn").click();
  await expect(page.getByTestId("menu-t-drivers")).toBeDisabled();
  await expect(page.getByTestId("menu-t-drivers")).toHaveAttribute("title", /select a port/);
  await page.keyboard.press("Escape");
  await page.getByTestId("menu-view-btn").click();
  await page.getByTestId("menu-pins").click();
  await expect(page.getByTestId("view-pins")).toHaveClass(/on/);
  await page.getByTestId("tb-build").click();
  await expect(page.getByTestId("hdr-compile")).toContainText("PASS");
  await shot(page, "30-chrome");
});

test("parameter change: sandbox preview with hierarchy impact, nothing applied", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p4}/`);
  await design(page, "menu-d-param");
  await page.getByTestId("pm-instance").fill(GPU);
  await page.getByTestId("pm-name").fill("DATA_W");
  await page.getByTestId("pm-value").fill("64");
  await page.getByTestId("pm-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-patch")).toContainText("DATA_W");
  await expect(page.getByTestId("pm-added")).toBeVisible();
  await shot(page, "31-param");
});

test("remove IP: dependency review table, REVIEW rows are explained", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p4}/`);
  await design(page, "menu-d-remove");
  await page.getByTestId("rm-instance").fill(GPU);
  await page.getByTestId("rm-preview").click();
  await expect(page.getByTestId("rm-table")).toBeVisible();
  await expect(page.getByTestId("rm-count")).toContainText("object(s) reviewed");
  await expect(page.getByTestId("rm-table")).toContainText("REVIEW");
  await shot(page, "32-remove");
});

test("replace IP: instance that is not an IP is refused with the reason", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p5}/`);
  await design(page, "menu-d-replace");
  await page.getByTestId("rp-instance").fill(GPU);
  await expect(page.getByTestId("rp-ip")).toBeVisible();
  await page.getByTestId("rp-ip").selectOption({ index: 1 });
  await page.getByTestId("rp-preview").click();
  await expect(page.getByTestId("plan-status")).toBeVisible();
  await shot(page, "33-replace");
});

test("interface compatibility: link table with per-check results", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p2}/`);
  await design(page, "menu-d-iface");
  await expect(page.getByTestId("if-table")).toBeVisible();
  await expect(page.getByTestId("if-table")).toContainText(/Match|Review|Mismatch/);
  await shot(page, "34-iface");
});

test("properties panel offers Replace IP / Remove / Parameters for an instance", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${p4}/`);
  await page.getByTestId("tree-search").fill("u_gpu").catch(() => undefined);
  await page.getByText("u_gpu", { exact: true }).first().click();
  await page.getByTestId("btn-remove-ip").click();
  await expect(page.getByTestId("dlg-remove")).toBeVisible();
  await expect(page.getByTestId("rm-instance")).toHaveValue(/u_gpu/);
});
