import { expect, test } from "@playwright/test";

// Phase I in the browser: candidates -> preview/validate -> reviewed apply -> design reloads clean.
// Runs against a private, writable copy of soc_v1 (E2E_DB3 / E2E_PROJECT3, port E2E_PORT3).
const port = Number(process.env.E2E_PORT3 ?? 8797);
test.use({ baseURL: `http://127.0.0.1:${port}` });
const GPU = "soc_top.u_cluster.u_accel.u_gpu";
const PORT = `${GPU}.scan_mode`;

test("connect: ranked candidates, validated preview, reviewed apply, finding resolved", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-issues")).toHaveText("Issues: 5");

  // select the unconnected port through the instance panel
  await page.getByTestId(`tree-node-soc_top.u_cluster`).click();
  await page.getByTestId(`tree-toggle-soc_top.u_cluster`).click();
  await page.getByTestId(`tree-node-soc_top.u_cluster.u_accel`).click();
  await page.getByTestId(`tree-toggle-soc_top.u_cluster.u_accel`).click();
  await page.getByTestId(`tree-node-${GPU}`).click();
  await page.getByTestId("pgroup-DFT").waitFor();
  await page.getByTestId("port-scan_mode").click();
  await page.getByTestId("btn-connect").click();

  // advisory ranking: the intended source is first and every row says why
  await expect(page.getByTestId("connect-port")).toHaveText(PORT);
  await expect(page.getByTestId("connect-note")).toContainText("Advisory");
  await expect(page.getByTestId("cand-0")).toContainText("soc_top.scan_mode");
  await expect(page.getByTestId("cand-0")).toContainText("same name");
  await expect(page.getByTestId("cand-0")).toContainText("promote · 2 boundaries");
  // nothing is selected or connected until the engineer chooses
  await expect(page.getByTestId("plan-result")).toHaveCount(0);

  await page.getByTestId("cand-0").click();
  await page.getByTestId("btn-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-promotion")).toContainText("ports added");
  await expect(page.getByTestId("plan-patch")).toContainText("+    input logic scan_mode");
  await expect(page.getByTestId("plan-resolved")).toContainText("CONN001");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/09-connect-preview.png` });

  // apply needs an explicit review confirmation
  await expect(page.getByTestId("btn-apply")).toBeDisabled();
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("connect-done")).toContainText("Recompiled");
  await expect(page.getByTestId("hdr-issues")).toHaveText("Issues: 4");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/10-connect-applied.png` });
});
