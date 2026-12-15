import { expect, test, type Page } from "@playwright/test";

// Tracing on from the trace schematic, Verdi-like: from any traced pin (hover arrows, right-click), and from the
// other pins of an instance box (right-click the box).
const SOC = "soc_top";
const GPU = "soc_top.u_cluster.u_accel.u_gpu";
const shot = (page: Page, name: string) =>
  page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${name}.png` });

test("trace other pins of an instance box and from a traced pin, into the same trace", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId(`tree-node-${SOC}`).click();
  await page.getByTestId("port-dft_en").click();
  await page.getByTestId("btn-trace-loads").click();
  await expect(page.getByTestId("trace-head")).toContainText("hierarchical");
  await expect(page.getByTestId("tr-pin-soc_top.dft_en")).toHaveClass(/root/);
  const before = await page.locator("[data-testid^='tr-pin-']").count();

  // right-click the u_gpu box: all its ports; trace the loads of `cfg_i` (not part of this trace)
  await page.getByTestId(`tr-group-${GPU}`).click({ button: "right", position: { x: 20, y: 8 } });
  await expect(page.getByTestId("tr-ports")).toBeVisible();
  await page.getByTestId("tr-ports-filter").fill("cfg");
  await page.getByTestId("tr-port-ld-cfg_i").click();
  await expect(page.getByTestId("trace-expanded")).toContainText("+1 traced from pins");
  await expect(page.getByTestId(`tr-pin-${GPU}.cfg_i`)).toBeVisible();
  await expect.poll(() => page.locator("[data-testid^='tr-pin-']").count()).toBeGreaterThan(before);
  await expect(page.getByTestId("tr-pin-soc_top.dft_en")).toBeVisible();          // the first trace is still there
  await shot(page, "trace-expand-instance-pin");

  // a traced pin: hover shows ◂ / ▸; right-click offers more
  await page.getByTestId(`tr-pin-${GPU}.cfg_i`).hover();
  await expect(page.getByTestId(`tr-drv-${GPU}.cfg_i`)).toBeVisible();
  await page.getByTestId(`tr-pin-${GPU}.cfg_i`).click({ button: "right" });
  await expect(page.getByTestId("tr-menu")).toBeVisible();
  await page.getByTestId("tr-mi-drivers").click();
  await expect(page.getByTestId("trace-expanded")).toContainText("+2 traced from pins");
  // a new trace from a pin replaces it
  await page.getByTestId(`tr-pin-${GPU}.cfg_i`).click({ button: "right" });
  await page.getByTestId("tr-mi-new-loads").click();
  await expect(page.getByTestId("trace-head")).toContainText(`${GPU}.cfg_i`);
  await expect(page.getByTestId("trace-expanded")).toHaveCount(0);
});
