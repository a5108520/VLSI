import { expect, test } from "@playwright/test";

// The desktop app (`socbuilder app`) starts with NO project: a welcome page. A launcher given a project opens it through
// File > Open Project at once (?open=...): progress, the log file, and a failure that leaves the window usable. The
// dialog suggests the built-in demo; opening it compiles it with progress and the window switches to it.
// Server: e2e/app_server.py (E2E_APPSCRATCH), app mode, no project.

const port = Number(process.env.E2E_PORT13 ?? 8787);
const base = `http://127.0.0.1:${port}`;
const scratch = process.env.E2E_APPSCRATCH ?? "";
const sep = scratch.includes("\\") ? "\\" : "/";

test.skip(!scratch, "E2E_APPSCRATCH not set");

test("no project at start, launcher open with progress and log, built-in demo", async ({ page }) => {
  test.setTimeout(240_000);
  // a launcher given a project that does not load: the dialog opens it at once, fails, shows the log, stays usable
  const bad = [scratch, "bad", "project.yaml"].join(sep);
  await page.goto(`${base}/?open=${encodeURIComponent(bad)}`);
  await expect(page.getByTestId("welcome")).toBeVisible();
  await expect(page.getByTestId("project-dialog")).toBeVisible();
  await expect(page.getByTestId("pd-error")).toContainText("log:", { timeout: 60_000 });
  await expect(page.getByTestId("pd-log")).toContainText("FAILED");
  await expect(page.getByTestId("pd-logfile")).toContainText(["bad", "logs", "compile_"].join(sep));
  await page.getByTestId("pd-close").click();
  await expect(page).toHaveURL(`${base}/`);                              // the ?open= is dropped
  await expect(page.getByTestId("welcome")).toBeVisible();
  await expect(page.getByTestId("fatal")).toHaveCount(0);

  // File > Open project from the welcome page: the built-in demo is suggested; opening it compiles it, then the app loads it
  await page.getByTestId("wl-open").click();
  await expect(page.getByTestId("pd-demo")).toContainText("showcase_soc");
  // Cancel while it compiles: the compile is stopped, the dialog stays usable
  await page.getByTestId("pd-demo").click();
  await page.getByTestId("pd-cancel").click();
  await expect(page.getByTestId("pd-error")).toContainText("cancelled", { timeout: 60_000 });
  await expect(page.getByTestId("pd-cancel")).toHaveCount(0);
  await page.getByTestId("pd-demo").click();
  await expect(page.getByTestId("pd-open")).toHaveText("Opening…");
  await expect(page.getByTestId("pd-error")).toHaveCount(0);                                  // not the earlier failure again
  await expect(page.getByTestId("pd-log")).toContainText("showcase_soc", { timeout: 60_000 }); // live progress of the demo
  await expect(page.getByTestId("hdr-project")).toHaveText("showcase_soc", { timeout: 180_000 });
  await expect(page.getByTestId("welcome")).toHaveCount(0);
});

test("missing RTL: asked, black-boxed in project.yaml, compiled", async ({ page }) => {
  test.setTimeout(240_000);
  const proj = [scratch, "bbt", "project.yaml"].join(sep);
  await page.goto(`${base}/?open=${encodeURIComponent(proj)}`);
  // first the missing file (nothing compiled yet)
  await expect(page.getByTestId("pd-bbox")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("pd-bbox-files")).toContainText("gone.sv");
  await expect(page.getByTestId("pd-bbox-asis")).toHaveCount(0);
  await page.getByTestId("pd-bbox-yes").click();
  // then the modules that are used but defined nowhere, with where
  await expect(page.getByTestId("pd-bbox-modules")).toContainText("ip_missing    used at rtl/top.sv:3", { timeout: 120_000 });
  await expect(page.getByTestId("pd-bbox-modules")).toContainText("ip_pos");
  await page.getByTestId("pd-bbox-yes").click();
  await expect(page.getByTestId("hdr-project")).toHaveText("bbt", { timeout: 120_000 });
});

test("VHDL-93 case statements: option 1 shows the fixes, option 2 only after the designer agrees", async ({ page }) => {
  test.setTimeout(300_000);
  const proj = [scratch, "cps", "project.yaml"].join(sep);
  await page.goto(`${base}/?open=${encodeURIComponent(proj)}`);
  await expect(page.getByTestId("pd-compat")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByTestId("pd-compat-list")).toContainText("t.vhd:6");
  await expect(page.getByTestId("pd-fix-continue")).toBeDisabled();                  // nothing until a choice is made
  await page.getByTestId("pd-compat-rtl").check();                                    // option 1: the suggested changes
  await expect(page.getByTestId("pd-compat-suggestions")).toContainText("case_sel_6 := e(6 downto 0)");
  await page.getByTestId("pd-compat-rewrite").check();                                // option 2: the designer agrees
  await page.getByTestId("pd-fix-continue").click();
  await expect(page.getByTestId("hdr-project")).toHaveText("cps", { timeout: 180_000 });
  await expect(page.getByTestId("hdr-compile")).toHaveText("Compile PASS");
});
