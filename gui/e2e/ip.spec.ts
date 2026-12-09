import { expect, test, type Page } from "@playwright/test";

// IP catalog in the GUI: browse, inspect, add an IP to the design (reviewed + validated), see it appear.
// Private writable copy of soc_v1 + the sample catalog (E2E_DB5 / E2E_PROJECT5 / E2E_CATALOG5, port E2E_PORT5).
const port = Number(process.env.E2E_PORT5 ?? 8795);
test.use({ baseURL: `http://127.0.0.1:${port}` });
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });

test("IP catalog: search, inspect the manifest, nothing connected is placed open, drag onto the schematic, add the IP", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("tab-ip").click();
  await expect(page.getByTestId("ip-panel")).toBeVisible();
  // the catalog lists every version; broken manifests are reported, not hidden
  await expect(page.getByTestId("ip-row-0")).toBeVisible({ timeout: 60000 });
  await expect(page.getByTestId("ip-problems")).toContainText("could not be loaded");
  await page.getByTestId("ip-search").fill("overflow");
  await expect(page.getByTestId("ip-row-0")).toContainText("timer");
  await expect(page.getByTestId("ip-row-1")).toHaveCount(0);
  await page.getByTestId("ip-row-0").click();
  await expect(page.getByTestId("ip-detail")).toContainText("timer_top");
  await expect(page.getByTestId("ip-port-clk")).toContainText("required");
  await expect(page.getByTestId("ip-port-enable")).toContainText("tie 1'b1");
  await expect(page.getByTestId("ip-param-WIDTH")).toBeVisible();

  // nothing connected yet: not refused - the inputs are placed open, to connect afterwards (e.g. pin to pin)
  await expect(page.getByTestId("ip-open-note")).toContainText("clk");
  await expect(page.getByTestId("ip-conn-clk")).toHaveAttribute("placeholder", "open: connect later");
  await page.getByTestId("btn-ip-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("plan-patch")).toContainText(".clk()");

  // drag a catalog row onto the schematic: the IP is chosen, placed in the module being viewed
  await page.getByTestId("ip-search").fill("");
  await page.getByTestId("ip-search").fill("overflow");
  await expect(page.getByTestId("ip-row-1")).toHaveCount(0);
  await page.getByTestId("ip-parent").fill("elsewhere");
  await page.getByTestId("ip-row-0").dragTo(page.getByTestId("schem-wrap"));
  await expect(page.getByTestId("ip-parent")).toHaveValue("soc_top");
  await expect(page.getByTestId("ip-inst")).toHaveValue("u_timer");
  await expect(page.getByTestId("ip-param-WIDTH")).toBeVisible();

  await page.getByTestId("ip-conn-clk").fill("clk_sys");
  await page.getByTestId("ip-conn-rst_n").fill("rst_sys_n");
  await page.getByTestId("ip-param-WIDTH").fill("24");
  await page.getByTestId("btn-ip-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("plan-patch")).toContainText("timer_top #(.WIDTH(24)) u_timer");
  await expect(page.getByTestId("plan-patch")).toContainText(".enable(1'b1)");
  await expect(page.getByTestId("plan-patch")).toContainText("ip/timer/1.0.0/rtl/timer_top.sv");
  await shot(page, "15-ip-add");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("connect-done")).toContainText("Recompiled");
  // the design reloaded: the new instance is part of the schematic
  await expect(page.getByTestId("node-soc_top.u_timer")).toBeVisible();
});
