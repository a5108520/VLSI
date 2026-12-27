import { expect, test, type Page } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";

// RTL text editing with validated save, IDE sync, snapshot switcher, pattern search + shared-template impact.
// Runs against the private writable soc_v1 copy of server 4 (it APPLIES one text edit).
const p4 = Number(process.env.E2E_PORT4 ?? 8796);
const url = `http://127.0.0.1:${p4}/`;
const project4 = process.env.E2E_PROJECT4 ?? "";
const shot = (page: Page, n: string) => page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/${n}.png` });

test.describe.configure({ mode: "serial" });
// these tests count one snapshot per applied change: that is auto snapshot ON (the default keeps one working snapshot)
test.beforeAll(async ({ request }) => { await request.post(`${url}api/snapshots/settings`, { data: { auto: true } }); });

test("pattern search: hierarchy groups, shared statement, partial selection is flagged and expanded only on request", async ({ page }) => {
  await page.goto(url);
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-pattern").click();
  await page.getByTestId("sr-query").fill("kind:port name:scan_en def:gpc_top");
  await page.getByTestId("sr-go").click();
  await expect(page.getByTestId("sr-summary")).toContainText("4 elaborated objects");
  await expect(page.getByTestId("sr-groups")).toContainText("g_gpc[*]");
  await page.locator("[data-testid=sr-group-0] .twisty").click();
  const items = page.locator("[data-testid=sr-item] input[type=checkbox]");
  await expect(items).toHaveCount(4);
  await items.nth(0).check();
  await items.nth(1).check();
  await expect(page.getByTestId("sr-templates")).toContainText("gpu_top.sv");
  await expect(page.getByTestId("sr-shared-warning")).toContainText("2 selected / 4 affected");
  await expect(page.getByTestId("sr-connect")).toBeEnabled();
  await shot(page, "40-search-shared");
  await page.getByTestId("sr-expand").click();                              // explicit, never automatic
  await expect(page.getByTestId("sr-selcount")).toHaveText("4 selected");
  await expect(page.getByTestId("sr-shared-warning")).toHaveCount(0);
  page.once("dialog", (d) => d.accept("scan_gpcs"));
  await page.getByTestId("sr-save").click();
  await expect(page.getByTestId("sr-saved")).toContainText("scan_gpcs");
});

test("RTL editor: edit as text, validated save, apply, new snapshot; older snapshot is read-only", async ({ page }) => {
  await page.goto(url);
  await expect(page.getByTestId("tb-snapshot")).toBeVisible();
  const n0 = Number(await page.getByTestId("tb-snapshot").getAttribute("data-count"));   // earlier specs may have applied edits already
  await page.getByText("u_cluster", { exact: true }).first().click();
  await page.getByTestId("btn-open-rtl").click();
  await expect(page.getByTestId("source-view")).toBeVisible();
  await page.getByTestId("src-edit").click();
  await page.locator(".monaco-editor").first().click();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("\n// reviewed in the GUI editor\n");
  await expect(page.getByTestId("src-dirty")).toBeVisible();
  await page.getByTestId("src-save").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED");
  await expect(page.getByTestId("plan-patch")).toContainText("reviewed in the GUI editor");
  await shot(page, "41-editor-review");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("tb-snapshot")).toHaveAttribute("data-count", String(n0 + 1), { timeout: 30000 });
  // a different snapshot: read-only
  const opts = await page.getByTestId("tb-snapshot").locator("option").allTextContents();
  await page.getByTestId("tb-snapshot").selectOption({ index: 0 });
  await expect(page.getByTestId("old-snapshot-banner")).toBeVisible();
  await page.getByTestId("menu-design-btn").click();
  await expect(page.getByTestId("menu-d-replace")).toBeDisabled();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Back to latest" }).click();
  await expect(page.getByTestId("old-snapshot-banner")).toHaveCount(0);
  expect(opts.length).toBe(n0 + 1);
});

test("IDE sync: a file edited outside the GUI is flagged and Build & Check picks it up", async ({ page }) => {
  test.skip(!project4, "needs E2E_PROJECT4");
  await page.goto(url);
  const f = path.join(path.dirname(project4), "rtl", "ddr.sv");
  fs.appendFileSync(f, "\n// edited in an IDE\n");
  await expect(page.getByTestId("stale-banner")).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId("stale-banner")).toContainText("ddr.sv");
  await shot(page, "42-ide-sync");
  await page.getByTestId("stale-build").click();
  await expect(page.getByTestId("stale-banner")).toHaveCount(0, { timeout: 30000 });
});

test("restructure: group two siblings into a new hierarchy level, validated and applied", async ({ page }) => {
  await page.goto(url);
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-restructure").click();
  for (const r of ["soc_top.u_ddr", "soc_top.u_noc"]) {
    await page.getByTestId("ex-add").fill(r);
    await page.getByTestId("ex-add").press("Enter");
  }
  await page.getByTestId("ex-module").fill("mem_subsys");
  await page.getByTestId("ex-inst").fill("u_mem");
  await page.getByTestId("ex-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("ex-result")).toContainText("soc_top.u_mem.u_ddr");
  await expect(page.getByTestId("ex-summary")).toContainText("port");
  await shot(page, "43-restructure");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("dlg-done")).toBeVisible({ timeout: 60000 });
  await page.getByTestId("dlg-close").click();
  await expect(page.getByText("u_mem", { exact: true }).first()).toBeVisible();
});

test("pattern search: syntax help, flip-flop preset, export every match or the selection to a file", async ({ page }) => {
  await page.goto(url);
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-pattern").click();
  await page.getByTestId("sr-help").click();
  for (const f of ["kind:", "name:", "scope:", "dir:", "state:", "width:", "def:", "driver:"]) await expect(page.getByTestId("sr-syntax")).toContainText(f);
  await page.getByTestId("sr-ex-driver").click();
  await expect(page.getByTestId("sr-query")).toHaveValue("kind:signal driver:ff");
  await page.getByTestId("sr-preset").selectOption({ label: "Flip-flops (assigned in always_ff)" });
  const count = async () => Number((await page.getByTestId("sr-summary").innerText().catch(() => "0")).split(" ")[0]);
  await expect.poll(count, { timeout: 30000 }).toBeGreaterThan(4);               // the preset's search has returned
  const total = await count();
  await page.getByTestId("sr-export").click();
  await expect(page.getByTestId("sr-export-name")).toHaveValue("flops");
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("sr-export-all-csv").click()]);
  expect(dl.suggestedFilename()).toBe("flops.csv");
  const csv = fs.readFileSync(await dl.path(), "utf8").trim().split("\n");
  expect(csv[0]).toContain("path,name,kind,direction,width,range,module,state,driver");
  expect(csv.length).toBe(total + 1);
  await expect(page.getByTestId("sr-saved")).toContainText(`Exported ${total} rows to flops.csv`);
  await page.locator("[data-testid=sr-group-0] .twisty").click();
  await page.locator("[data-testid=sr-item] input[type=checkbox]").first().check();
  await page.getByTestId("sr-export").click();
  const [dl2] = await Promise.all([page.waitForEvent("download"), page.getByTestId("sr-export-sel-txt").click()]);
  expect(fs.readFileSync(await dl2.path(), "utf8").trim().split("\n")).toHaveLength(1);
  await shot(page, "41-search-export");
});

test("bulk connect: a shared generate template is edited once, and only when every copy is selected", async ({ page }) => {
  await page.goto(url);
  const n0 = (await (await page.request.get(`${url}api/snapshots`)).json()).length;
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-pattern").click();
  await page.getByTestId("sr-query").fill("kind:port name:scan_en def:gpc_top");
  await page.getByTestId("sr-go").click();
  await expect(page.getByTestId("sr-summary")).toContainText("4 elaborated objects");
  await page.locator("[data-testid=sr-group-0] .twisty").click();
  const items = page.locator("[data-testid=sr-item] input[type=checkbox]");
  await items.nth(0).check();
  await items.nth(1).check();
  await page.getByTestId("sr-connect").click();
  await page.getByTestId("sr-bulk-source").fill("scan_mode");
  await page.getByTestId("sr-bulk-mode").selectOption("reconnect");
  await page.getByTestId("sr-bulk-preview").click();
  await expect(page.getByTestId("plan-rejected")).toContainText("2 of 4 selected", { timeout: 60000 });   // never broadened
  await page.getByTestId("sr-gcheck-0").check();
  await page.getByTestId("sr-bulk-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("sr-bulk-report")).toContainText("ONE edit changes 4 instances");
  await expect(page.getByTestId("plan-patch")).toContainText("(scan_mode)");
  await shot(page, "44-bulk-connect");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("sr-bulk-done")).toBeVisible({ timeout: 60000 });
  await page.getByTestId("dlg-close").click();
  await expect(page.getByTestId("tb-snapshot")).toHaveAttribute("data-count", String(n0 + 1), { timeout: 30000 });
});

const caretAt = (page: Page, word: string, nth = 0, dx = 1) => page.evaluate(([w, n, d]) => {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const e = (window as any).__svEditor;
  const m = e.getModel().findMatches(w, false, false, true, null, false)[n as number];
  e.setPosition({ lineNumber: m.range.startLineNumber, column: m.range.startColumn + (d as number) });
}, [word, nth, dx] as const);

test("editor navigation: go to definition, back, find references, rename (validated) and refusals", async ({ page }) => {
  await page.goto(url);
  const n0 = (await (await page.request.get(`${url}api/snapshots`)).json()).length;
  await page.getByText("u_cluster", { exact: true }).first().click();
  await page.getByTestId("btn-open-rtl").click();
  await expect(page.getByTestId("source-loc")).toContainText("rtl/soc_top.sv");
  await page.locator(".monaco-editor").first().waitFor();
  await page.waitForFunction(() => (window as any).__svEditor?.getValue().includes("module soc_top"));
  await caretAt(page, "cluster_top");                                       // module name of the instantiation
  await page.getByTestId("nav-def").click();
  await expect(page.getByTestId("source-loc")).toContainText("rtl/cluster_top.sv");
  await page.getByTestId("nav-back").click();
  await expect(page.getByTestId("source-loc")).toContainText("rtl/soc_top.sv");
  await page.waitForFunction(() => (window as any).__svEditor?.getValue().includes("module soc_top"));   // the buffer follows the file
  await caretAt(page, "cluster_top");
  await page.getByTestId("nav-rename").click();                              // a module: refused with the reason
  await expect(page.getByTestId("nav-msg")).toContainText("Cannot rename module");
  await caretAt(page, "cfg_bus");                                           // first occurrence = the declaration
  await page.getByTestId("nav-refs").click();
  await expect(page.getByTestId("refs-panel")).toContainText("signal cfg_bus");
  await expect(page.getByTestId("ref-0")).toBeVisible();
  await shot(page, "45-references");
  await page.getByTestId("nav-rename").click();
  await page.getByTestId("rename-name").fill("cfg_bus_w");
  await page.getByTestId("rename-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("plan-patch")).toContainText("cfg_bus_w");
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("tb-snapshot")).toHaveAttribute("data-count", String(n0 + 1), { timeout: 60000 });
  await expect(page.getByTestId("rename-dlg")).toHaveCount(0);
});

test("workbench: activity bar, explorer opens files as tabs, split editor, docks, snapshots", async ({ page }) => {
  await page.goto(url);
  await expect(page.getByTestId("activity-bar")).toBeVisible();
  await expect(page.getByTestId("left-dock")).toBeVisible();                 // the hierarchy is the default left panel
  await expect(page.getByTestId("inspector")).toBeVisible();
  await expect(page.getByTestId("bottom")).toBeVisible();
  await expect(page.getByTestId("schematic")).toBeVisible();
  // Explorer lists the compiled files; clicking one opens a tab
  await page.getByTestId("act-explorer").click();
  await expect(page.getByTestId("explorer")).toContainText("in the build");
  await page.getByTestId("file-rtl/gpu_top.sv").click();
  await expect(page.getByTestId("source-view")).toBeVisible();
  await expect(page.getByTestId("schematic")).toBeHidden();
  await page.getByTestId("file-rtl/cpu.sv").click();                         // a second file = a second tab
  await expect(page.locator("[data-testid=center-tabs] .etab")).toHaveCount(3);
  await shot(page, "46-workbench");
  // split editor: the same file list, a second group
  await page.getByTestId("split-toggle").click();
  await expect(page.getByTestId("group-2")).toBeVisible();
  await page.getByTestId("split-toggle").click();
  await expect(page.getByTestId("group-2")).toHaveCount(0);
  // closing a tab goes back to the schematic
  await page.getByTestId("close-rtl:rtl/cpu.sv").click();
  await page.getByTestId("close-rtl:rtl/gpu_top.sv").click();
  await expect(page.getByTestId("schematic")).toBeVisible();
  // the other panels are real
  await page.getByTestId("act-interfaces").click();
  await expect(page.getByTestId("interfaces-panel")).toBeVisible();
  if (await page.getByTestId("if-link-0").count()) {                          // a click shows the pair's check table
    await page.getByTestId("if-link-0").locator("b").first().click();
    await expect(page.getByTestId("if-detail-0").locator("tbody tr").first()).toBeVisible();
    await expect(page.getByTestId("if-select-0")).toBeVisible();
  }
  await page.getByTestId("act-snapshots").click();
  await expect(page.getByTestId("snapshots-panel")).toContainText("latest");
  await page.getByTestId("act-hierarchy").click();
  await page.getByText("u_cluster", { exact: true }).first().click();
  await page.getByTestId("rt-outline").click();
  await expect(page.getByTestId("outline-panel")).toBeVisible();
  await page.getByTestId("rt-properties").click();
  await page.getByTestId("tab-output").click();
  await expect(page.getByTestId("output-log")).toContainText("Loaded");
  await page.getByTestId("bottom-toggle").click();                           // minimise the bottom dock
  await expect(page.getByTestId("output-log")).toHaveCount(0);
  await page.getByTestId("bottom-toggle").click();
});

test("bulk disconnect and bulk parameter: partial selection of a shared template is refused with the missing copies", async ({ page }) => {
  await page.goto(url);
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-pattern").click();
  await page.getByTestId("sr-query").fill("kind:port name:scan_mode_i def:gpc_top");
  await page.getByTestId("sr-go").click();
  await expect(page.getByTestId("sr-summary")).toContainText("4 elaborated objects");
  await page.locator("[data-testid=sr-group-0] .twisty").click();
  const items = page.locator("[data-testid=sr-item] input[type=checkbox]");
  await items.nth(0).check();
  await items.nth(1).check();
  await items.nth(2).check();
  await page.getByTestId("sr-connect").click();
  await page.getByTestId("sr-bulk-op").selectOption("disconnect");
  await page.getByTestId("sr-bulk-preview-disc").click();
  await expect(page.getByTestId("plan-rejected")).toContainText("3 of 4 selected", { timeout: 60000 });
  await items.nth(3).check();
  await page.getByTestId("sr-bulk-preview-disc").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("sr-bulk-report")).toContainText("ONE edit changes 4 instances");
  await shot(page, "47-bulk-disconnect");
});

test("compare snapshots: what the edits of this session changed, section by section", async ({ page }) => {
  await page.goto(url);
  await page.getByTestId("act-diff").click();
  await expect(page.getByTestId("snapdiff")).toBeVisible();
  await page.getByTestId("sd-a").selectOption({ index: 0 });               // the first build of the session ...
  await page.getByTestId("sd-go").click();                                  // ... against the latest
  await expect(page.getByTestId("sd-result")).toBeVisible();
  await expect(page.getByTestId("sd-section-instances_added")).toContainText("u_mem");       // the restructure test
  await expect(page.getByTestId("sd-section-files_changed")).toContainText("rtl/");
  await shot(page, "54-snapshot-diff");
});

test("change set: several edits queued into ONE validated plan, applied, then reverted from the history", async ({ page }) => {
  await page.goto(url);
  const n0 = (await (await page.request.get(`${url}api/snapshots`)).json()).length;
  const before = (await (await page.request.get(`${url}api/summary`)).json()).snapshot_id;
  await page.getByTestId("menu-design-btn").click();
  await page.getByTestId("menu-d-changeset").click();
  await expect(page.getByTestId("changeset")).toBeVisible();
  await page.getByTestId("cs-kind").selectOption("add_signal");
  await page.getByTestId("cs-module").fill("soc_top");
  await page.getByTestId("cs-name").fill("dbg_cs_a");
  await page.getByTestId("cs-add").click();
  await page.getByTestId("cs-name").fill("dbg_cs_b");
  await page.getByTestId("cs-width").fill("8");
  await page.getByTestId("cs-add").click();
  await expect(page.locator("[data-testid^=cs-op-]")).toHaveCount(2);
  await page.getByTestId("cs-preview").click();
  await expect(page.getByTestId("plan-status")).toHaveText("VALIDATED", { timeout: 60000 });
  await expect(page.getByTestId("plan-patch")).toContainText("dbg_cs_b");
  await shot(page, "55-change-set");
  // the ECR this change implements: a typo is flagged before the apply
  await page.getByTestId("ecr-refs").fill("ECR12");
  await expect(page.getByTestId("ecr-problem")).toContainText("ECR0001");
  await page.getByTestId("ecr-refs").fill("ECR0777");
  await page.getByTestId("ecr-link").fill("http://masl002.eda.renesas.com/issues/304108");
  await expect(page.getByTestId("ecr-problem")).toHaveCount(0);
  await page.getByTestId("chk-reviewed").check();
  await page.getByTestId("btn-apply").click();
  await expect(page.getByTestId("cs-done")).toBeVisible({ timeout: 60000 });
  await expect(page.getByTestId("cs-done")).toContainText("ECR0777");
  await expect(page.locator("[data-testid^=cs-op-]")).toHaveCount(0);
  // undo
  await page.getByTestId("act-snapshots").click();
  const row = page.locator(".sc-row[data-testid^=hist-]").first();
  await expect(row).toContainText("dbg_cs_a");
  await expect(row).toContainText("ECR0777");
  await expect(row.locator("a.ecr-tag", { hasText: "ECR0777" })).toHaveAttribute("href", "http://masl002.eda.renesas.com/issues/304108");
  await page.getByTestId("ecr-record-start").click();
  await expect(page.getByTestId("ecr-row-ECR0777")).toBeVisible();
  await page.getByTestId("ecr-write").click();
  await expect(page.getByTestId("ecr-written")).toContainText("report.html");
  // filter by one or more ECRs: a chip toggles it in the filter, shared by the record and the review
  await page.getByTestId("rep-chip-ECR0777").click();
  await expect(page.getByTestId("rep-filter-input")).toHaveValue("ECR0777");
  await expect(page.getByTestId("ecr-row-ECR0777")).toBeVisible();
  await page.getByTestId("rep-filter-clear").click();
  // linked: an ECR of the record opens the review report for only that ECR, and back
  await page.getByTestId("ecr-review-ECR0777").click();
  await expect(page.getByTestId("review-ref")).toHaveValue("ECR0777");
  await page.getByTestId("rep-tab-record").click();
  await expect(page.getByTestId("ecr-row-ECR0777")).toBeVisible();
  // the toolbar's Equivalence button, next to Build & Check: the check in a dialog
  await page.getByTestId("tb-equiv").click();
  await expect(page.getByTestId("dlg-equiv").getByTestId("equiv-run")).toBeVisible();
  await page.getByTestId("dlg-equiv-close").click();
  await row.scrollIntoViewIfNeeded();
  await row.hover();
  page.once("dialog", (d) => d.accept());
  await row.locator("[data-testid^=revert-]").click();
  await expect(page.locator(".sc-row[data-testid^=hist-]").first()).toContainText("reverted", { timeout: 60000 });
  // the files are restored byte for byte, so the rebuild IS the snapshot from before the change (reused, not a new one)
  await expect.poll(async () => (await (await page.request.get(`${url}api/summary`)).json()).snapshot_id, { timeout: 60000 }).toBe(before);
  await expect(page.getByTestId("tb-snapshot")).toHaveAttribute("data-count", String(n0 + 1));
  await shot(page, "56-undo");
});
