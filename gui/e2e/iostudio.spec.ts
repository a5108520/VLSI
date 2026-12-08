import { expect, test } from "@playwright/test";

// IO Studio: open it from an instance (Properties), generate the module's .io from the design, see that nothing is
// guessed (export refused while cells are empty), fill columns explicitly, edit a cell, mark a repeated boundary and
// propose the connectivity, validate, export (diff first, overwrite confirmed), save an IO recipe and preview it.
// Private writable copy of soc_v1 (E2E_DB12 / E2E_PROJECT12, port E2E_PORT12): the run writes io/ and recipes/io/.
const port = Number(process.env.E2E_PORT12 ?? 8788);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB12, "needs the IO Studio server (E2E_DB12)");

test("generate, edit, connectivity, validate, export and recipe for gpc_top", async ({ page, request }) => {
  await request.delete("/api/io/state?module=gpc_top");
  test.setTimeout(240000);
  await page.goto("/");
  await expect(page.getByTestId("act-overview")).toBeVisible({ timeout: 60000 });
  await page.keyboard.press("Control+p");
  await page.getByTestId("palette-input").fill("g_gpc[0].u_gpc");
  await expect(page.getByTestId("palette-item").first()).toContainText("u_gpc");
  await page.keyboard.press("Enter");
  await page.getByTestId("btn-iostudio").click();

  const io = page.getByTestId("io-studio");
  await expect(io.getByTestId("io-start")).toContainText("gpc_top");
  await expect(io.getByTestId("io-inst")).toHaveCount(4);
  await io.getByTestId("io-generate").click();
  await expect(io.getByTestId("io-grid")).toBeVisible();
  await expect(io.getByTestId("io-row-data_i[7:0]")).toBeVisible();                     // the bus range as declared
  await expect(io.getByTestId("io-cell-clk-ATTR")).toHaveText("INCLK");                 // a clock input
  await expect(io.getByTestId("io-cell-clk-CLOCK")).toHaveClass(/unresolved/);           // never guessed from a name

  // export refuses while a cell is empty: '-' is never written implicitly
  await io.getByTestId("io-tab-export").click();
  await expect(io.getByTestId("io-export-error")).toContainText("no value");

  // an explicit fill, then a cell edit
  await io.getByTestId("io-tab-table").click();
  page.once("dialog", (d) => d.accept());
  await io.getByTestId("io-fill-all-dash").click();
  await expect(io.getByTestId("io-summary")).not.toContainText("unresolved", { timeout: 60000 });
  await io.getByTestId("io-cell-en_i-WLEN").dblclick();
  await io.getByTestId("io-cell-input").fill("2");
  await io.getByTestId("io-cell-input").press("Enter");
  await expect(io.getByTestId("io-cell-en_i-WLEN")).toHaveText("2");
  await expect(io.getByTestId("io-cell-en_i-WLEN")).toHaveClass(/src-user/);

  // hierarchy: a repeated boundary + connectivity proposals (marked for review)
  await io.getByTestId("io-tab-hierarchy").click();
  await expect(io.getByTestId("io-level-row")).toHaveCount(4);                          // u_gpu, u_accel, u_cluster, soc_top
  await io.getByTestId("io-level-kind-1").selectOption("repeated");
  await io.getByTestId("io-structure-apply").click();
  await expect(io.getByTestId("io-levels")).toContainText("HINET_u_accel");             // a real repeated parent: its name
  await io.getByTestId("io-connectivity").click();
  await expect(io.getByTestId("io-note")).toContainText("proposed");
  await io.getByTestId("io-tab-table").click();
  await expect(io.getByTestId("io-cell-scan_en-HINET_u_accel")).toHaveText("scan_enable");
  await expect(io.getByTestId("io-cell-scan_en-HINET_u_accel")).toHaveClass(/proposed/);
  await expect(io.getByTestId("io-cell-en_i-WLEN")).toHaveText("2");                      // the user edit stayed

  // validate: unresolved HI* cells are errors; official checkers are unverified, never passed
  await io.getByTestId("io-tab-validate").click();
  await expect(io.getByTestId("io-valid-status")).toContainText("unverified");
  await io.getByTestId("io-tab-table").click();
  page.once("dialog", (d) => d.accept());
  await io.getByTestId("io-fill-all-dash").click();
  await expect(io.getByTestId("io-summary")).not.toContainText("unresolved", { timeout: 60000 });
  await io.getByTestId("io-accept-all").click();
  await expect(io.getByTestId("io-summary")).not.toContainText("proposed");
  await io.getByTestId("io-tab-validate").click();
  await expect(io.getByTestId("io-valid-status")).toContainText("No errors");

  // export: a new file, then an edit shows a one-line diff and needs the overwrite confirmed
  await io.getByTestId("io-tab-export").click();
  await expect(io.getByTestId("io-diff")).toContainText("(new file)");
  await io.getByTestId("io-export-write").click();
  await expect(io.getByTestId("io-export-done")).toContainText("gpc_top.io");
  expect((await request.get("/api/io/text?module=gpc_top")).status()).toBe(200);
  await io.getByTestId("io-tab-table").click();
  await io.getByTestId("io-cell-done_o-WLEN").dblclick();
  await io.getByTestId("io-cell-input").fill("4");
  await io.getByTestId("io-cell-input").press("Enter");
  await expect(io.getByTestId("io-cell-done_o-WLEN")).toHaveText("4");
  await io.getByTestId("io-tab-export").click();
  await expect(io.getByTestId("io-diff")).toContainText("+OUT");
  page.once("dialog", (d) => d.accept());
  await io.getByTestId("io-export-write").click();
  await expect(io.getByTestId("io-export-done")).toBeVisible();

  // recipe: save the decisions and preview them on the current design
  await io.getByTestId("io-tab-recipe").click();
  await io.getByTestId("io-recipe-name").fill("gpc_e2e");
  await io.getByTestId("io-recipe-save").click();
  await expect(io.getByTestId("io-recipe-msg")).toContainText("gpc_e2e.yaml");
  await io.getByTestId("io-recipe-preview").first().click();
  await expect(io.getByTestId("io-recipe-items")).toContainText("0 stale");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/iostudio.png` });

  // the guides: Rules tab link and the Guide button open the shipped Markdown
  await io.getByTestId("io-tab-rules").click();
  await io.getByTestId("io-rules-guide").click();
  await expect(page.getByTestId("help-viewer")).toContainText("writing rulesets", { ignoreCase: true });
  await expect(page.getByTestId("help-body").locator("table").first()).toBeVisible();
  await page.getByTestId("help-go-io-studio").click();
  await expect(page.getByTestId("help-body")).toContainText("Open IO Studio");
  await page.getByTestId("help-close").click();

  // reopen: the working state is kept
  await io.getByTestId("io-close").click();
  await page.getByTestId("btn-iostudio").click();
  await expect(page.getByTestId("io-grid")).toBeVisible();
  await expect(page.getByTestId("io-cell-done_o-WLEN")).toHaveText("4");
});

test("structure: a virtual repeated level, bulk fill by regex, connections, a fully virtual structure", async ({ page, request }) => {
  await request.delete("/api/io/state?module=gpc_top");
  test.setTimeout(240000);
  await page.goto("/");
  await expect(page.getByTestId("act-overview")).toBeVisible({ timeout: 60000 });
  await page.keyboard.press("Control+p");
  await page.getByTestId("palette-input").fill("g_gpc[0].u_gpc");
  await expect(page.getByTestId("palette-item").first()).toContainText("u_gpc");
  await page.keyboard.press("Enter");
  await page.getByTestId("btn-iostudio").click();
  const io = page.getByTestId("io-studio");
  await io.getByTestId("io-generate").click();
  await expect(io.getByTestId("io-grid")).toBeVisible();

  // a repeated group that is not in the RTL: inserted just outside the parent, 2 copies
  await io.getByTestId("io-tab-hierarchy").click();
  await io.getByTestId("io-level-add-1").click();
  await io.getByTestId("io-level-copies-1").fill("2:g");
  await expect(io.getByTestId("io-schematic")).toContainText("×2");
  await io.getByTestId("io-structure-apply").click();
  await expect(io.getByTestId("io-note")).toContainText("structure applied");
  await expect(io.getByTestId("io-levels")).toContainText("HINET_g0 HINET_g1");         // one HI column set per copy
  await expect(io.getByTestId("io-suffix")).toHaveCount(0);                              // one target instance: NET

  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/iostudio-structure.png` });

  // bulk: the scan ports, two instance columns, one template
  await io.getByTestId("io-tab-table").click();
  // header filter: tick several values of a column
  await io.getByTestId("io-hf-ATTR").click();
  await io.getByTestId("io-hf-menu").getByRole("button", { name: "none" }).click();
  await io.getByTestId("io-hf-val-INCLK").check();
  await io.getByTestId("io-hf-val-OUT").check();
  await expect(io.locator("[data-testid^='io-row-']")).toHaveCount(2);                   // clk, done_o
  await io.getByTestId("io-hf-menu").getByRole("button", { name: "OK" }).click();
  await io.getByTestId("io-hf-clear").click();
  await expect(io.locator("[data-testid^='io-row-']")).toHaveCount(9);
  await io.getByTestId("io-filter-rx").fill("^scan_");
  await expect(io.locator("[data-testid^='io-row-']")).toHaveCount(2);
  await io.getByTestId("io-sel-all").check();
  await io.getByTestId("io-bulk-col-HINET_g0").check();
  await io.getByTestId("io-bulk-col-HINET_g1").check();
  await io.getByTestId("io-bulk-tpl").fill("{name}_{suffix}");
  await io.getByTestId("io-bulk-apply").click();
  await expect(io.getByTestId("io-cell-scan_en-HINET_g1")).toHaveText("scan_en_g1");
  await expect(io.getByTestId("io-cell-scan_en-HINET_g1")).toHaveClass(/src-user/);

  // connections in the real design: filter what reaches the parent's port, show them
  await io.getByTestId("io-filter-rx").fill("");
  await io.getByTestId("io-filter-peer").fill("g_gpc\\[2\\]");                                // connected to that instance
  await expect(io.getByTestId("io-row-clk")).toBeVisible();
  await io.getByTestId("io-filter-peer").fill("u_cpu");
  await expect(io.locator("[data-testid^='io-row-']")).toHaveCount(0);
  await io.getByTestId("io-filter-peer-any").check();                                       // u_cpu drives cfg_bus 2 levels up
  await expect(io.getByTestId("io-row-hdr_i[15:0]")).toBeVisible();
  await io.getByTestId("io-filter-peer").fill("");
  await io.getByTestId("io-filter-link").selectOption("undriven");
  await expect(io.locator("[data-testid^='io-row-']")).toHaveCount(0);
  await io.getByTestId("io-filter-link").selectOption("parent");
  await expect(io.getByTestId("io-row-clk")).toBeVisible();
  await expect(io.getByTestId("io-row-done_o")).toHaveCount(0);
  await io.getByTestId("io-show-links").check();
  await expect(io.getByTestId("io-link-clk")).toContainText("peers");
  await expect(io.getByTestId("io-link-clk")).toContainText("top pin clk_gpu");               // traced through every level
  await io.getByTestId("io-link-clk").click();
  await expect(io.getByTestId("io-trace-hop")).toHaveCount(5);
  await io.getByTestId("io-filter-link").selectOption("open-up");
  await expect(io.getByTestId("io-row-scan_mode_i")).toBeVisible();
  await expect(io.getByTestId("io-row-clk")).toHaveCount(0);

  // signal reach: the data inputs reach the repeated group; fill the columns that needs
  await io.getByTestId("io-tab-hierarchy").click();
  await io.getByTestId("io-reach-filter-rx").fill("^data");
  await io.getByTestId("io-reach-sel-data_i[7:0]").check();
  await io.getByTestId("io-reach-level").selectOption("2");
  await io.getByTestId("io-reach-set").click();
  await expect(io.getByTestId("io-reach-fill")).toBeVisible();
  await io.getByTestId("io-reach-val-NET").fill("{name}_w");
  await io.getByTestId("io-reach-val-HINET_g0").fill("{name}_{suffix}");
  await io.getByTestId("io-reach-apply").click();
  await expect(io.getByTestId("io-reach-of-data_i[7:0]")).toContainText("inside level1");
  // the schematic shows it: a solid arrow to reach 2 and the count; a click on a boundary picks the level
  await expect(io.getByTestId("io-sch-reach-set-2")).toBeVisible();
  await expect(io.getByTestId("io-sch-count-2")).toContainText("1 signal(s)");
  await io.getByTestId("io-sch-beyond").click({ position: { x: 20, y: 8 } });
  await expect(io.getByTestId("io-reach-level")).not.toHaveValue("2");
  await io.getByTestId("io-reach-filter").selectOption("set");
  await expect(io.getByTestId("io-reach-table").locator("tbody tr")).toHaveCount(1);
  await io.getByTestId("io-reach-filter").selectOption("");
  // an unapplied structure: the reach says so and offers to apply it; the schematic does not pick
  await io.getByTestId("io-level-add-0").click();
  await expect(io.getByTestId("io-reach-dirty")).toBeVisible();
  await expect(io.getByTestId("io-reach-set")).toBeDisabled();
  await io.getByTestId("io-structure-reset").click();
  await expect(io.getByTestId("io-reach-dirty")).toHaveCount(0);
  await io.getByTestId("io-tab-table").click();
  await expect(io.getByTestId("io-cell-data_i[7:0]-UPTO")).toHaveText("2");
  await expect(io.getByTestId("io-cell-data_i[7:0]-HIUPTO_g0")).toHaveText("1");
  await expect(io.getByTestId("io-cell-data_i[7:0]-NET")).toHaveText("data_i_w");
  await expect(io.getByTestId("io-cell-data_i[7:0]-HINET_g0")).toHaveText("data_i_g0");

  // fully virtual: only the ports come from the RTL
  await io.getByTestId("io-tab-hierarchy").click();
  await io.getByTestId("io-mode-virtual").check();
  await io.getByTestId("io-names").fill("inst1 inst2");
  await io.getByTestId("io-structure-apply").click();
  await expect(io.getByTestId("io-suffix")).toHaveCount(2);
  await io.getByTestId("io-tab-table").click();
  await io.getByTestId("io-filter-link").selectOption("");
  await expect(io.getByTestId("io-cell-clk-NET_inst2")).toBeVisible();
  await expect(io.getByTestId("io-cell-clk-HINET_g1")).toBeVisible();
});
