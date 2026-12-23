import { expect, test, type Page } from "@playwright/test";

// Export & filelists > A filelist > Paths "With a variable": the question about files no variable contains, a new variable
// whose NAME and FOLDER are editable, and what the filelist looks like. Read-only soc_v1 server (E2E_DB): it only PREVIEWS,
// "Keep it in project.yaml" is never ticked, so the design's project.yaml is not touched.
test.use({ baseURL: `http://127.0.0.1:${Number(process.env.E2E_PORT ?? 8799)}` });
const GPU = "soc_top.u_cluster.u_accel.u_gpu";

async function openFilelist(page: Page) {
  await page.goto("/");
  await expect(page.getByTestId("hdr-project")).toHaveText("soc_v1");
  await page.getByTestId("menu-file-btn").click();
  await page.getByTestId("menu-export").click();
  await expect(page.getByTestId("export-workspace")).toBeVisible();
  await page.getByTestId("xw-target-FILELIST").check();
  await page.getByTestId("x2-add-input").fill(GPU);
  await page.getByTestId("x2-add").click();
  await expect(page.getByTestId("x2-table")).toContainText("gpu_top.sv");
}

async function filelistText(page: Page): Promise<string> {
  await page.getByTestId("x2-preview").click();
  const t = await page.getByTestId("xw-modal-text").innerText();
  await page.getByRole("button", { name: "Close", exact: true }).last().click();
  return t;
}

test("Paths: relative by default; With a variable names the files no variable contains and offers one", async ({ page }) => {
  await openFilelist(page);
  expect(await filelistText(page)).not.toContain("${");
  await page.getByTestId("x2-paths").selectOption("VARIABLE");
  await expect(page.getByTestId("x2-vars")).toBeVisible();
  await expect(page.getByTestId("x2-vars")).toContainText("no variables");           // soc_v1 declares no env: variables
  await expect(page.getByTestId("x2-vars")).toContainText("written relative");
  await expect(page.getByTestId("x2-var-new")).toBeVisible();
  expect(await filelistText(page)).not.toContain("${");                              // nothing defined yet: still relative
});

test("a new variable: its name and its folder can be edited, the filelist uses it, and nothing is saved by a preview", async ({ page }) => {
  await openFilelist(page);
  await page.getByTestId("x2-paths").selectOption("VARIABLE");
  await page.getByTestId("x2-var-new").click();
  const folder = page.getByTestId("x2-var-folder");
  await expect(folder).toBeEditable();
  const suggested = await folder.inputValue();
  expect(suggested.length).toBeGreaterThan(0);
  await expect(page.getByTestId("x2-var-save")).not.toBeChecked();                   // saving into project.yaml is opt-in

  await page.getByTestId("x2-var-name").fill("MYSRC");
  expect(await filelistText(page)).toContain("${MYSRC}/");                           // the suggested folder maps the files

  await folder.fill(suggested + "/does_not_exist");                                  // a folder that holds none of the files
  await expect(page.getByTestId("x2-vars")).toContainText("written relative");
  expect(await filelistText(page)).not.toContain("${MYSRC}");

  await folder.fill("");                                                             // an empty folder is never sent
  expect(await filelistText(page)).not.toContain("${");

  await folder.fill(suggested);
  expect(await filelistText(page)).toContain("${MYSRC}/");
  await page.getByTestId("x2-var-remove").click();
  await expect(page.getByTestId("x2-var-name")).toHaveCount(0);
  expect(await filelistText(page)).not.toContain("${");
});