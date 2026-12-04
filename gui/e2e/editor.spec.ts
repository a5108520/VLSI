import { expect, test, type Page } from "@playwright/test";

// The RTL editor like VS Code: design actions on right-click (show in schematic, properties, trace, connect), completion
// from keywords AND the compiled design (Tab accepts; a module name becomes an instantiation with named connections),
// and the editor's own commands (Ctrl+Shift+Enter, ...). Nothing is saved here (the edit is reverted).

async function openAccel(page: Page) {
  await page.goto("/");
  await page.locator(".react-flow__node").first().waitFor({ timeout: 60000 });
  await page.getByTestId("act-explorer").click();
  await page.getByTestId("file-rtl/accel_top.sv").click();
  await page.locator(".monaco-editor").waitFor();
  await page.waitForFunction(() => !!(window as any).__svEditor?.getModel()?.getValue());
}

async function rightClickWord(page: Page, line: number, word: string) {
  await page.waitForFunction((ln) => ((window as any).__svEditor?.getModel()?.getLineCount() ?? 0) >= ln, line);
  const at = await page.evaluate(([ln, w]) => {
    const e = (window as any).__svEditor; e.revealLine(ln);
    const col = e.getModel().getLineContent(ln).indexOf(w) + 2;
    const v = e.getScrolledVisiblePosition({ lineNumber: ln, column: col }); const r = e.getDomNode().getBoundingClientRect();
    return { x: r.x + v.left, y: r.y + v.top + 8 };
  }, [line, word] as const);
  await page.mouse.click(at.x, at.y, { button: "right" });
}

test("RTL right-click: show in schematic, properties and trace of the elaborated object", async ({ page }) => {
  await openAccel(page);
  await rightClickWord(page, 8, "cfg_i");
  const menu = page.locator(".monaco-menu .action-label");
  for (const t of ["Show in Schematic", "Properties", "Trace Drivers", "Trace Loads", "Connect…"]) await expect(menu.filter({ hasText: t }).first()).toBeVisible();
  await page.keyboard.press("Escape");                                             // the menu item's shortcut does the same
  await page.evaluate(() => (window as any).__svEditor.focus());
  await page.keyboard.press("Alt+s");
  await expect(page.getByTestId("schematic")).toBeVisible({ timeout: 20000 });     // the RTL moved beside it (first lookup builds the index)
  await expect(page.getByTestId("schematic")).toHaveAttribute("data-scope", "soc_top.u_cluster");
  await expect(page.getByTestId("source-loc")).toContainText("rtl/accel_top.sv");
  await expect(page.getByTestId("props-endpoint")).toContainText("cfg_i");
  await rightClickWord(page, 8, "cfg_i");                                          // puts the cursor on the word
  await page.keyboard.press("Escape");
  await page.evaluate(() => (window as any).__svEditor.focus());
  await page.keyboard.press("Alt+l");                                              // Trace Loads
  await expect(page.getByTestId("trace-head")).toContainText("soc_top.u_cluster.u_accel.cfg_i");
});

test("RTL edit mode: completion from the design (Tab accepts), instantiation snippet, VS Code line commands", async ({ page }) => {
  await openAccel(page);
  await page.getByTestId("src-edit").click();
  await page.evaluate(() => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: 18, column: 1 }); e.focus(); });
  await page.keyboard.press("Control+Shift+Enter");                                // insert line above
  await page.keyboard.type("wir", { delay: 60 });
  await expect(page.locator(".suggest-widget .monaco-list-row").first()).toContainText("wire");
  await page.keyboard.press("Tab");
  await page.keyboard.type(" x;");
  await page.keyboard.press("Enter");
  await page.keyboard.type("accel_or", { delay: 60 });
  await expect(page.locator(".suggest-widget .monaco-list-row").first()).toContainText("signal of accel_top");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.keyboard.type("gpu_t", { delay: 60 });
  await expect(page.locator(".suggest-widget .monaco-list-row").first()).toContainText("gpu_top");
  await page.keyboard.press("Tab");
  const text = await page.evaluate(() => (window as any).__svEditor.getModel().getValue() as string);
  expect(text).toContain("wire x;");
  expect(text).toMatch(/accel_orphan\s*\n\s*gpu_top #\(/);
  expect(text).toMatch(/\.m_awaddr\s*\(m_awaddr\)/);                               // named connections for every port
  await page.keyboard.press("Escape");
  await page.evaluate(() => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: 2, column: 5 }); e.focus(); });
  await page.keyboard.press("Control+/");                                           // toggle line comment
  expect(await page.evaluate(() => (window as any).__svEditor.getModel().getLineContent(2))).toMatch(/^\s*\/\//);
  await page.getByTestId("src-revert").click();                                     // nothing is saved
  await expect(page.getByTestId("src-dirty")).toHaveCount(0);
});
