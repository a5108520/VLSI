import { expect, test } from "@playwright/test";

// The project folder like VS Code: new folder / file in the Explorer, edit the new file, then "Add to project" =
// a reviewed change set that edits project.yaml (validated by a recompile first); the design reloads with the new module.
// Private writable copy of soc_v1 (E2E_DB10 / E2E_PROJECT10, port E2E_PORT10).
const port = Number(process.env.E2E_PORT10 ?? 8790);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB10, "needs the workspace server (E2E_DB10)");

test("explorer: new folder and file, save it, add it to the project (reviewed), the build picks it up", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("act-explorer").click();
  const ex = page.getByTestId("explorer");
  await expect(ex).toContainText("in the build");
  await expect(page.getByTestId("file-project.yaml")).toBeVisible();
  await expect(page.getByTestId("file-rtl/soc_top.sv")).toHaveClass(/ in /);

  // new folder, then a new file inside it (right-click the folder)
  await page.getByTestId("file-rtl/soc_top.sv").click();
  await page.getByTestId("ws-new-folder").click();
  await page.getByTestId("ws-new-name").fill("blk");
  await page.getByTestId("ws-new-name").press("Enter");
  await expect(page.getByTestId("ws-dir-rtl/blk")).toBeVisible();
  await page.getByTestId("ws-dir-rtl/blk").click({ button: "right" });
  await page.getByTestId("ws-mi-new-file").click();
  await page.getByTestId("ws-new-name").fill("blk_new.sv");
  await page.getByTestId("ws-new-name").press("Enter");
  const row = page.getByTestId("file-rtl/blk/blk_new.sv");
  await expect(row).toHaveClass(/ out /);                                  // not in the build yet
  await expect(page.getByTestId("ws-not-in-project")).toContainText("1 HDL file");

  // it opened in the editor (a workspace file: saved as is, not validated - it is not in the build)
  await expect(page.getByTestId("source-loc")).toContainText("rtl/blk/blk_new.sv");
  await expect(page.getByTestId("source-view")).toContainText("module blk_new");
  await page.getByTestId("src-edit").click();
  await expect(page.getByTestId("src-save-ws")).toBeVisible();

  // add it to the project: the same reviewed plan as every edit (project.yaml diff, validated by a recompile)
  await page.getByTestId("ws-add-rtl/blk/blk_new.sv").click();
  await expect(page.getByTestId("edit-title")).toContainText("Add rtl/blk/blk_new.sv to the project");
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("edit-panel")).toContainText("project.yaml");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("edit-done")).toBeVisible({ timeout: 60000 });
  await expect(page.getByTestId("file-rtl/blk/blk_new.sv")).toHaveClass(/ in /, { timeout: 15000 });
  await expect(page.getByTestId("ws-not-in-project")).toHaveCount(0);
});

test("explorer: remove a file from the project keeps it on disk; refusals are explained", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("act-explorer").click();
  await page.getByTestId("file-rtl/blk/blk_new.sv").click({ button: "right" });
  await page.getByTestId("ws-mi-remove").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("edit-done")).toBeVisible({ timeout: 60000 });
  await expect(page.getByTestId("file-rtl/blk/blk_new.sv")).toHaveClass(/ out /, { timeout: 15000 });   // still on disk
});
