import * as fs from "node:fs";
import * as path from "node:path";
import { expect, test } from "@playwright/test";

// Error reports that are easy to use and check: finding details (what / why / how to fix, evidence, actions), waive a
// finding with a reason (waivers.yaml, no recompile), waived findings hidden from counts but listable, report export.
// Private writable copy of soc_v1 (E2E_DB9 / E2E_PROJECT9, port E2E_PORT9): a waiver writes waivers.yaml next to it.
const port = Number(process.env.E2E_PORT9 ?? 8791);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB9, "needs the problems server (E2E_DB9)");

test("finding details, waive with a reason, show waived, export the report", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("tab-issues").click();
  await expect(page.getByTestId("tab-issues")).toHaveText("Problems (5)");
  await expect(page.getByTestId("pb-sev-note")).toContainText("2");

  // details of a finding: explanation, location, actions
  await page.getByTestId("pb-filter").fill("CONN007");
  await page.locator("[data-testid^=finding-CONN007-]").first().click();
  const d = page.getByTestId("finding-detail");
  await expect(d).toContainText("Constant-connected input");
  await expect(page.getByTestId("finding-help")).toContainText("Why it matters");
  await expect(page.getByTestId("finding-help")).toContainText("How to fix");
  await expect(d).toContainText("RTL");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/problems-detail.png` });

  // waive every CONN007 in the design: a reason is required
  await page.getByTestId("finding-waive").click();
  await expect(page.getByTestId("waive-ok")).toBeDisabled();
  await page.getByTestId("waive-form").getByText("every CONN007 in the design").click();
  await page.getByTestId("waive-reason").fill("tie-offs are intended (e2e)");
  await page.getByTestId("waive-ok").click();

  // counts drop, the findings are hidden, and listable again with "waived"
  await expect(page.getByTestId("tab-issues")).toHaveText("Problems (3)");
  await expect(page.getByTestId("pb-sev-note")).toContainText("0");
  await expect(page.getByTestId("pb-show-waived")).toBeVisible();
  await expect(page.locator("[data-testid^=finding-CONN007-]")).toHaveCount(0);
  await page.getByTestId("pb-show-waived").check();
  await expect(page.locator("[data-testid^=finding-CONN007-]")).toHaveCount(2);
  await expect(page.locator(".issue.waived")).toHaveCount(2);
  await page.locator("[data-testid^=finding-CONN007-]").first().click();
  await expect(page.getByTestId("finding-waiver")).toContainText("tie-offs are intended (e2e)");
  await expect(page.getByTestId("finding-waive")).toHaveCount(0);
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/problems-waived.png` });

  // the waiver is in the file and the server applies it everywhere
  const w = await (await page.request.get("/api/waivers")).json();
  expect(w.waivers[0]).toMatchObject({ check: "CONN007", reason: "tie-offs are intended (e2e)", covers: 2 });
  expect((await (await page.request.get("/api/summary")).json()).waived).toBe(2);

  // export: the links download a self-contained report
  await expect(page.getByTestId("pb-report-html")).toHaveAttribute("href", /api\/report\?format=html/);
  const rep = await page.request.get("/api/report?format=html");
  expect(rep.status()).toBe(200);
  const html = await rep.text();
  expect(html).toContain("Summary by check");
  expect(html).toContain("tie-offs are intended (e2e)");
  const dl = page.waitForEvent("download");
  await page.getByTestId("pb-report-csv").click();
  expect((await dl).suggestedFilename()).toMatch(/^findings-soc_v1-.*\.csv$/);
});

test("waive from the list: the row's Waive… button and the right-click menu open the form; a duplicate is refused", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("tab-issues").click();
  await page.getByTestId("pb-filter").fill("CONN005");
  const row = page.locator("[data-testid^=finding-CONN005-]").first();
  await row.click({ button: "right" });
  await expect(page.getByTestId("pb-menu")).toBeVisible();
  await page.getByTestId("pb-mi-waive").click();
  await expect(page.getByTestId("waive-form")).toBeVisible();
  await page.getByTestId("finding-detail").getByText("×").click();
  await row.hover();
  await page.locator("[data-testid^=pb-row-waive-]").first().click();
  await expect(page.getByTestId("waive-form")).toBeVisible();
  await page.getByTestId("waive-reason").fill("width adapt is intended (e2e)");
  await page.getByTestId("waive-reason").press("Enter");
  await expect(page.getByTestId("pb-waived-msg")).toContainText("Waived 1 finding");
  await expect(page.getByTestId("pb-waived-msg")).toContainText("waivers.yaml");
  await expect(page.locator("[data-testid^=finding-CONN005-]")).toHaveCount(0);
  const dup = await page.request.post("/api/waivers", { data: { check: "CONN005", reason: "again" } });
  expect(dup.status()).toBe(422);
  expect((await dup.json()).detail).toContain("already waived");
});

test("waivers panel lists files with counts and adds a new waiver file to project.yaml", async ({ page }) => {
  await page.goto("/");
  const summary = await (await page.request.get("/api/summary")).json();
  const projectDir = process.env.E2E_PROJECT9 ? path.dirname(process.env.E2E_PROJECT9) : summary.project_dir;
  const extraPath = path.join(projectDir, "extra_waivers.yaml");
  fs.writeFileSync(
    extraPath,
    "waivers:\n  - check: CONN001\n    reason: extra waiver file (e2e)\n",
    "utf-8",
  );

  await page.getByTestId("tab-issues").click();
  const beforeWaived = (await (await page.request.get("/api/summary")).json()).waived;
  await page.getByTestId("pb-waivers-btn").click();
  await expect(page.getByTestId("pb-waivers-panel")).toBeVisible();
  await expect(page.getByTestId("pb-waiver-files")).toContainText("waivers.yaml");
  await expect(page.getByTestId("pb-waivers-summary")).toContainText(`${beforeWaived} covered`);

  await page.getByTestId("pb-waiver-file-input").fill("does_not_exist.yaml");
  await page.getByTestId("pb-waiver-file-add").click();
  await expect(page.getByTestId("pb-waiver-file-err")).toContainText("not found");

  await page.getByTestId("pb-waiver-file-input").fill("extra_waivers.yaml");
  await page.getByTestId("pb-waiver-file-add").click();
  await expect(page.getByTestId("pb-waived-msg")).toContainText("extra_waivers.yaml");
  await expect(page.getByTestId("pb-waiver-files")).toContainText("extra_waivers.yaml");
  await expect
    .poll(async () => (await (await page.request.get("/api/summary")).json()).waived)
    .toBeGreaterThan(beforeWaived);
});
