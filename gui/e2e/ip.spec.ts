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

  // the IP opens in a large dialog; close it (Esc) and drag the catalog row onto the schematic: the dialog opens again,
  // the IP placed in the module being viewed
  await page.getByTestId("ip-parent").fill("elsewhere");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("ip-detail")).toHaveCount(0);
  await page.getByTestId("ip-row-0").dragTo(page.getByTestId("schem-wrap"));
  await expect(page.getByTestId("ip-detail")).toBeVisible();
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

test("New IP wizard: from a module of the design, review the inferred ip.yaml, an edit that does not verify is refused, create", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("tab-ip").click();
  await page.getByTestId("ip-new").click();
  await expect(page.getByTestId("ip-wizard")).toBeVisible();
  await page.getByTestId("ipw-module").fill("gpu_top");
  await expect(page.getByTestId("ipw-files")).toHaveValue(/rtl\/gpu_top\.sv/, { timeout: 30000 });   // the module's own file
  await expect(page.getByTestId("ipw-name")).toHaveValue("gpu_top");
  await page.getByTestId("ipw-name").fill("gpu");
  await page.getByTestId("ipw-catalog").fill("my_ips");                       // a new folder: register it afterwards
  await expect(page.getByTestId("ipw-unregistered")).toBeVisible();
  await page.getByTestId("ipw-preview").click();
  await expect(page.getByTestId("ipw-verify")).toContainText("Verified against the RTL", { timeout: 60000 });
  await expect(page.getByTestId("ipw-yaml")).toHaveValue(/module: gpu_top/);
  await shot(page, "15b-ip-new");
  // an edit that breaks the manifest: verified again, refused with the reason, nothing written
  const good = await page.getByTestId("ipw-yaml").inputValue();
  await page.getByTestId("ipw-yaml").fill(good.replace("module: gpu_top", "module: gpu_topx"));
  await page.getByTestId("ipw-create").click();
  await expect(page.getByTestId("ipw-error")).toContainText("gpu_topx", { timeout: 60000 });
  await expect(page.getByTestId("ipw-done")).toHaveCount(0);
  await page.getByTestId("ipw-yaml").fill(good);
  await page.getByTestId("ipw-create").click();
  await expect(page.getByTestId("ipw-done")).toContainText("my_ips/gpu/1.0.0", { timeout: 60000 });
  await expect(page.getByTestId("ipw-register")).toBeVisible();              // not a catalog of project.yaml yet
});
