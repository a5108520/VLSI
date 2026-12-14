import { expect, test } from "@playwright/test";

// A design whose build FAILED (an unknown module): the empty-design banner's "Show the errors" opens Problems with the
// compile errors (it used to open an empty list: Problems showed only design checks, which a failed build does not have).
const port14 = Number(process.env.E2E_PORT14 ?? 8786);
test.skip(!process.env.E2E_DB14, "needs E2E_DB14 / E2E_PROJECT14 (a failed build, e2e/prepare_connect_db.py <dir> unknown_module)");

test("failed build: Show the errors lists the compile errors and opens the RTL at one", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${port14}/`);
  await expect(page.getByTestId("empty-design-banner")).toBeVisible();
  await page.getByTestId("empty-show-errors").click();
  const row = page.locator('[data-testid^="finding-COMPILE-"]').first();
  await expect(row).toBeVisible();
  await expect(row).toContainText("rtl/top.sv");
  await expect(page.getByTestId("tab-issues")).toHaveClass(/on/);
  await expect(page.getByTestId("pb-row-waive-0")).toBeDisabled();       // a compile error is fixed, not waived
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/problems-compile-errors.png` });
  await row.click();                                                    // opens the RTL at the error
  await expect(page.getByTestId("source-loc")).toContainText("rtl/top.sv:");
});
