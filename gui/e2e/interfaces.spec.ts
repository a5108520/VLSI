import { expect, test } from "@playwright/test";

// Phase F in the browser: a connected AXI pair is ONE logical connection with a compatibility table.
// Runs against the axi_soc design (second server, port E2E_PORT2).
const port = Number(process.env.E2E_PORT2 ?? 8798);
test.use({ baseURL: `http://127.0.0.1:${port}` });
const GPU = "axi_soc.u_gpu";

test("interfaces: AXI4 shown as one connection, nodes list interfaces, compatibility table", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("axi_soc");

  // 30 AXI ports are not drawn: the node lists ONE logical interface
  const gpu = page.getByTestId(`node-${GPU}`);
  await expect(gpu.getByTestId("iface-axi_m")).toContainText("AXI4 master");
  await expect(gpu.getByTestId("group-Interfaces")).toContainText("1 logical");

  // the connection is one labelled AXI4 edge, not 29 wires
  const label = page.locator('[data-testid^="edge-label-"]', { hasText: "AXI4" });
  await expect(label).toHaveCount(1);
  await expect(label).toContainText("29 signals");
  await label.click();

  const compat = page.getByTestId("interface-compat");
  await expect(compat).toContainText("ERROR");
  await expect(page.getByTestId("compat-Protocol")).toContainText("PASS");
  await expect(page.getByTestId("compat-Roles")).toContainText("PASS");
  await expect(page.getByTestId("compat-ADDR_WIDTH")).toContainText("48");
  await expect(page.getByTestId("compat-DATA_WIDTH")).toContainText("128");
  await expect(page.getByTestId("compat-ID_WIDTH")).toContainText("8 → 6");
  await expect(page.getByTestId("compat-ID_WIDTH")).toContainText("ERROR");
  await expect(page.getByTestId("compat-Optional member AWUSER")).toContainText("WARNING");
  // every member signal is still reachable
  await expect(page.getByTestId("connections-table").locator("tbody tr")).toHaveCount(29);
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/08-interfaces.png` });

  // the interface findings are in the Issues list
  await page.getByTestId("tab-issues").click();
  await expect(page.getByTestId("issues-list")).toContainText("IF004");
  await expect(page.getByTestId("issues-list")).toContainText("Interface ID width mismatch");
});
