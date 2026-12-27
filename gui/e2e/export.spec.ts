import { expect, test, type Page } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";

// File -> Export Design...: the export wizard (what to make -> how much -> which blocks -> options) on the read-only
// soc_v1 server (E2E_DB). Each step only appears for the choice that needs it.
test.use({ baseURL: `http://127.0.0.1:${Number(process.env.E2E_PORT ?? 8799)}` });
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });
const GPU = "soc_top.u_cluster.u_accel.u_gpu";
// the real folder of an export: the page shows "Outputs go to -> <full path>" (one output run folder per window)
const outPath = (page: Page, id: string) => page.getByTestId(id).locator("code").innerText();

test("export workspace: filelist, explain, selected + full + standalone export, dossier, all validated", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("menu-file-btn").click();
  await page.getByTestId("menu-export").click();
  await expect(page.getByTestId("export-workspace")).toBeVisible();
  // default: all targets ticked (Files -> Only changed, Filelist, Design dossier)
  for (const id of ["xp-target", "xp-how", "xp-blocks", "xp-1", "xp-2", "xp-dossier"]) await expect(page.getByTestId(id)).toBeVisible();
  for (const id of ["xp-3", "xp-4"]) await expect(page.getByTestId(id)).toHaveCount(0);

  // ---- filelist: selection roots -> resolved filelist, why included, preview
  await page.getByTestId("xw-target-FILES").uncheck();
  await page.getByTestId("xw-target-DOSSIER").uncheck();
  await expect(page.getByTestId("xp-how")).toHaveCount(0);
  await expect(page.getByTestId("xp-dossier")).toHaveCount(0);
  await expect(page.getByTestId("xp-blocks")).toBeVisible();
  await page.getByTestId("x2-add-input").fill(GPU);
  await page.getByTestId("x2-add").click();
  await expect(page.getByTestId("x2-table")).toContainText("gpu_top.sv");
  await expect(page.getByTestId("x2-table")).toContainText("gpc_top.sv");
  await expect(page.getByTestId("x2-table")).not.toContainText("ddr.sv");
  await expect(page.getByTestId("x2-summary")).toContainText("top gpu_top");
  await page.getByTestId("x2-row-0").click();
  await page.getByTestId("x2-explain").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText("gpu_top");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  await page.getByTestId("x2-preview").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText(".sv");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  await page.getByTestId("x2-format").selectOption("YAML");
  await page.getByTestId("x2-preview").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText("sources");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  await shot(page, "20-export-workspace");

  // ---- files -> selected blocks: export of that block (the block list is kept across choices)
  await page.getByTestId("xw-target-FILES").check();
  await page.getByTestId("xw-target-FILELIST").uncheck();
  await page.getByTestId("x1-mode-SELECTION").check();
  await expect(page.getByTestId(`x2-root-${GPU}`)).toBeVisible();
  await page.getByTestId("x1-preview").click();
  await expect(page.getByTestId("x1-files")).toContainText("gpu_top.sv");
  expect(fs.existsSync(await outPath(page, "x1-fullpath"))).toBe(false);   // a preview writes nothing
  await page.getByTestId("x1-export").click();
  await expect(page.getByTestId("x1-result")).toContainText("validated");
  const out1 = await outPath(page, "x1-fullpath");
  expect(fs.existsSync(path.join(out1, "project.yaml"))).toBe(true);
  await page.getByTestId("x1-mode-CHANGED").check();
  await expect(page.getByTestId("x1-banner")).toContainText("Not standalone");
  await expect(page.getByTestId("xp-blocks")).toHaveCount(0);

  // ---- files -> whole design: validation table, manifest, provenance
  await page.getByTestId("x1-mode-FULL").check();
  await page.getByTestId("x4-hybrid").check();
  await expect(page.getByTestId("x4-hybrid-warning")).toContainText("not portable");
  await page.getByTestId("x4-copy").check();
  await page.getByTestId("x4-preview").click();
  await expect(page.getByTestId("x4-filelist")).toContainText(".sv");
  await page.getByTestId("x4-export").click();
  await expect(page.getByTestId("x4-step-compile")).toContainText("Passed");
  await expect(page.getByTestId("x4-step-elaborate")).toContainText("Passed");
  await expect(page.getByTestId("x4-step-files-hashes")).toContainText("Passed");
  await expect(page.getByTestId("x4-step-functional-equivalence")).toContainText("Not run");
  await page.getByTestId("x4-manifest").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText("mode: FULL");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  await page.getByTestId("x4-provenance").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText("configuration_hash");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();

  // ---- files -> selected blocks + new top: two roots -> generated wrapper, boundary review gates validation and export
  await page.getByTestId("x1-mode-STANDALONE").check();
  await page.getByTestId(`x2-root-${GPU}`).click();
  await page.getByTestId("x2-remove").click();
  for (const r of ["soc_top.u_ddr", "soc_top.u_smmu"]) {
    await page.getByTestId("x2-add-input").fill(r);
    await page.getByTestId("x2-add").click();
  }
  await page.getByTestId("x3-top").fill("ddr_smmu_export_top");
  await expect(page.getByTestId("x3-status")).toContainText("Draft");
  await expect(page.getByTestId("x3-boundary")).toContainText("Clock");
  await expect(page.getByTestId("x3-validate")).toBeDisabled();            // boundary not reviewed
  await expect(page.getByTestId("x3-export")).toBeDisabled();
  await page.getByTestId("x3-review").click();
  await expect(page.getByTestId("xw-boundary-review")).toContainText("into the blocks");
  await page.getByTestId("xw-confirm-reviewed").check();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByTestId("x3-status")).toContainText("not checked yet");
  await expect(page.getByTestId("x3-export")).toBeDisabled();              // must validate first
  await page.getByTestId("x3-validate").click();
  await expect(page.getByTestId("x3-status")).toContainText("Checked: it builds");
  expect(fs.existsSync(await outPath(page, "x3-fullpath"))).toBe(false);   // validation publishes nothing
  await shot(page, "21-export-standalone");
  await page.getByTestId("x3-export").click();
  await expect(page.getByTestId("xw-modal-text")).toContainText("COMPLETE");
  await expect(page.getByTestId("xw-modal-text")).toContainText("standalone: yes");
  const out3 = await outPath(page, "x3-fullpath");
  expect(fs.existsSync(path.join(out3, "export.lock.json"))).toBe(true);
  const sv = fs.readdirSync(path.join(out3, "rtl", "generated"));
  expect(sv.join(" ")).toContain("ddr_smmu_export_top");
  await shot(page, "22-export-done");
  await page.getByRole("button", { name: "Close", exact: true }).last().click();

  // ---- design dossier: its own choice, downloads one HTML file
  await page.getByTestId("xw-target-FILES").uncheck();
  await page.getByTestId("xw-target-DOSSIER").check();
  await expect(page.getByTestId("xp-dossier")).toBeVisible();
  await expect(page.getByTestId("xp-blocks")).toHaveCount(0);
  await page.getByTestId("xd-scope").fill(GPU);
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("xd-download").click()]);
  expect(dl.suggestedFilename()).toBe("design-dossier.html");
  await expect(page.getByTestId("xd-result")).toContainText("downloaded design-dossier.html");
});
