import { expect, test } from "@playwright/test";

// Recipes: an applied change is saved as a recipe (Recipes panel, from History), the design goes back to the original
// (revert = a new delivery), and the recipe is replayed: dry run, then run (apply) with per-step status. A step can be
// loaded into the Change set, and a Change set can be saved as a recipe.
// Private writable copy of soc_v1 (E2E_DB11 / E2E_PROJECT11, port E2E_PORT11): the run writes files.
const port = Number(process.env.E2E_PORT11 ?? 8789);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB11, "needs the recipes server (E2E_DB11)");

const GPU = "soc_top.u_cluster.u_accel.u_gpu.scan_mode";
const openInputs = async (request: any) =>
  ((await (await request.get("/api/findings")).json()) as any[]).filter((f) => f.check_id === "CONN001").map((f) => f.endpoint_path);

test("save an applied change as a recipe, go back to the original design, replay it", async ({ page, request }) => {
  // an applied change (the engineer's restructuring)
  const plan = await (await request.post("/api/edit/plan", { data: { operations: [
    { operation: "connect", source: "soc_top.scan_mode", destination: GPU, strategy: "PROMOTE_THROUGH_PORTS" }] } })).json();
  expect(plan.status).toBe("VALIDATED");
  expect((await request.post("/api/edit/apply", { data: { plan_id: plan.plan_id, confirm: true } })).status()).toBe(200);
  await request.post("/api/recompile", { data: {} });

  await page.goto("/");
  await page.getByTestId("act-recipes").click();
  await expect(page.getByTestId("rc-empty")).toBeVisible();
  await page.getByTestId("rc-new").click();
  await page.getByTestId(`rc-pick-${plan.plan_id}`).locator("input").check();
  await page.getByTestId("rc-name").fill("hook_scan");
  await page.getByTestId("rc-desc").fill("scan_mode to the GPU (e2e)");
  await page.getByTestId("rc-save-ok").click();
  await expect(page.getByTestId("rc-hook_scan")).toContainText("1 step");
  await expect(page.getByTestId("rc-step-1")).toContainText(`connect ${GPU}`);

  // a new delivery of the original design: undo the change (files restored) and rebuild
  expect((await request.post("/api/edit/revert", { data: { plan_id: plan.plan_id, confirm: true } })).status()).toBe(200);
  await request.post("/api/recompile", { data: {} });
  expect(await openInputs(request)).toContain(GPU);

  await page.getByTestId("rc-dry").click();
  await expect(page.getByTestId("rc-status-1")).toHaveText("VALIDATED", { timeout: 120000 });
  await expect(page.getByTestId("rc-result")).toContainText("Dry run");
  expect(await openInputs(request)).toContain(GPU);                                  // nothing written
  page.once("dialog", (d) => d.accept());
  await page.getByTestId("rc-run").click();
  await expect(page.getByTestId("rc-status-1")).toHaveText("APPLIED", { timeout: 180000 });
  await expect(page.getByTestId("rc-result")).toContainText("1 step applied");
  expect(await openInputs(request)).not.toContain(GPU);                              // replayed and rebuilt
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/recipes-run.png` });

  // the run is recorded (comments) at the end of the recipe file; a review report marks the step's files "by SoC Builder"
  await expect(page.getByTestId("rc-result")).toContainText("recorded at the end of");
  await page.getByTestId("rc-review").click();
  await expect(page.getByTestId("review-title")).toHaveValue("recipe hook_scan");
  await page.getByTestId("review-create").click();
  await expect(page.getByTestId("review-result")).toContainText("by SoC Builder", { timeout: 120000 });
  await expect(page.getByTestId("review-result")).toContainText("rtl/soc_top.sv");
  const href = await page.getByTestId("review-open").getAttribute("href");
  const report = await page.context().newPage();
  await report.goto(`/${href}`);
  await expect(report.locator("h1")).toHaveText("recipe hook_scan");
  await expect(report.locator("body")).toContainText('recipe hook_scan, step 1 "connect');
  await report.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/review-report.png`, fullPage: false });
  await report.close();
  await page.getByTestId("rc-review").click();                                        // closed again


  // a step into the Change set, and a Change set saved as a recipe
  await page.getByTestId("rc-load-1").click();
  await expect(page.getByTestId("cs-list")).toContainText(`connect ${GPU}`);
  await page.getByTestId("cs-save-recipe").click();
  await expect(page.getByTestId("rc-queue-modal")).toBeVisible();
  await page.getByTestId("rc-queue-name").fill("from_cs");
  await page.getByTestId("rc-queue-save").click();
  await expect(page.getByTestId("cs-recipe-saved")).toContainText("from_cs");
  const list = await (await request.get("/api/recipes")).json();
  expect(list.recipes.map((r: any) => r.name).sort()).toEqual(["from_cs", "hook_scan"]);

  // History > Check equivalence: the recipe added scan_mode ports on the way to the GPU = an interface change, never "equivalent"
  await page.getByTestId("act-snapshots").click();
  await page.getByTestId("equiv-start").click();
  await page.getByTestId("equiv-run").click();
  await expect(page.getByTestId("equiv-result")).toContainText("interface changed", { timeout: 180000 });
  await expect(page.getByTestId("equiv-accel_top")).toContainText("INTERFACE CHANGED");
  await expect(page.getByTestId("equiv-accel_top")).toContainText("scan_mode");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/equiv.png` });
});

test("open a recipe file from another folder, dry run it, copy it in; auto-apply setting", async ({ page, request }) => {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "team-recipes-"));
  const file = path.join(dir, "team_scan.yaml").split(path.sep).join("/");
  fs.writeFileSync(file, "# shared by the team\nname: team_scan\ndescription: from a team folder\nsteps:\n  - title: scan\n    operations:\n"
    + `      - {operation: connect, source: soc_top.scan_mode, destination: ${GPU}, strategy: PROMOTE_THROUGH_PORTS}\n`);

  await page.goto("/");
  await page.getByTestId("act-recipes").click();
  await page.getByTestId("rc-open-file").click();
  await expect(page.getByTestId("rc-browse")).toContainText("recipes");             // starts in the project folder
  await page.getByTestId("rc-path").fill(dir);                                       // a folder: browse it
  await page.getByTestId("rc-path-open").click();
  await page.getByTestId("rc-file-team_scan.yaml").click();
  await expect(page.getByTestId("rc-ext")).toContainText(file);
  await expect(page.getByTestId("rc-ext-info")).toContainText("copy it into this project");
  await page.getByTestId("rc-dry").click();
  await expect(page.getByTestId("rc-status-1")).toHaveText(/ALREADY_DONE|REJECTED|VALIDATED/, { timeout: 120000 });
  await page.getByTestId("rc-import").click();
  await expect(page.getByTestId("rc-team_scan")).toBeVisible();
  expect(fs.readFileSync(file, "utf-8")).toContain("# shared by the team");

  // auto-apply: stored in the project's recipe file
  await page.getByTestId("rc-auto").check();
  await expect(page.getByTestId("rc-team_scan")).toContainText("auto-apply");
  // the checkbox shows the new value at once; wait until the recipe file has it
  await expect.poll(async () => ((await (await request.get("/api/recipes")).json()).recipes.find((r: any) => r.name === "team_scan") ?? {}).auto_apply,
    { timeout: 30000 }).toBe(true);
  fs.rmSync(dir, { recursive: true, force: true });
});
