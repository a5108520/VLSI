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

test("RTL edit mode: ports of the instance being typed, hover from the design, Insert block uses the module's clock / reset", async ({ page }) => {
  await openAccel(page);
  await page.getByTestId("src-edit").click();
  await page.evaluate(() => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: 18, column: 1 }); e.focus(); });
  await page.keyboard.type("gpu_top u_g2 (", { delay: 30 });
  await page.keyboard.press("Escape");
  await page.keyboard.press("Enter");
  await page.keyboard.type(".", { delay: 60 });
  await expect(page.locator(".suggest-widget .monaco-list-row").first()).toContainText(".clk");     // the ports of gpu_top
  await page.keyboard.press("Tab");
  await page.keyboard.press("End");
  await page.keyboard.type(",");
  await page.keyboard.press("Enter");
  await page.keyboard.type(".", { delay: 60 });
  await expect(page.locator(".suggest-widget .monaco-list-row").first()).toContainText(".rst_n");   // clk is connected now
  await page.keyboard.press("Escape");
  let text = await page.evaluate(() => (window as any).__svEditor.getModel().getValue() as string);
  expect(text).toMatch(/gpu_top u_g2 \(\s*\n\s*\.clk\(clk\),/);
  // Insert block: a state machine on the module's own clock / reset
  await page.evaluate(() => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: 18, column: 1 }); });
  await page.getByTestId("src-insert").selectOption("fsm");
  text = await page.evaluate(() => (window as any).__svEditor.getModel().getValue() as string);
  expect(text).toContain("always_ff @(posedge clk or negedge rst_n)");
  expect(text).toContain("state_t state_q, state_d;");
  await page.getByTestId("src-revert").click();
  await expect(page.getByTestId("src-dirty")).toHaveCount(0);
});

test("RTL edit mode: closers inserted on Enter, live lint hints with a quick fix, compile errors of the buffer as squiggles", async ({ page }) => {
  await openAccel(page);
  await page.getByTestId("src-edit").click();
  await page.evaluate(() => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: 18, column: 1 }); e.focus(); });
  await page.keyboard.type("    always_comb begin", { delay: 20 });           // at the indent of the module body
  await page.locator(".suggest-widget.visible").waitFor({ timeout: 2000 }).catch(() => {});   // suggestions (if shown): close them first
  await page.keyboard.press("Escape");
  await expect(page.locator(".suggest-widget.visible")).toHaveCount(0);
  await page.keyboard.press("Enter");                                              // -> `end` inserted below
  await expect.poll(() => page.evaluate(() => (window as any).__svEditor.getModel().getValue() as string)).toMatch(/always_comb begin\n[ \t]*\n[ \t]*end\n/);
  await page.keyboard.type("st <= 32'd0;", { delay: 20 });                         // nonblocking in a combinational block
  await page.keyboard.press("Escape");
  const markers = () => page.evaluate(() => { const m = (window as any).__monaco; return m.editor.getModelMarkers({ owner: "socbuilder" })
    .map((x: any) => ({ code: x.code, line: x.startLineNumber, col: x.startColumn, source: x.source, message: x.message })); });
  await expect.poll(async () => (await markers()).map((x: any) => x.code), { timeout: 30000 }).toContain("L002");
  await expect(page.getByTestId("src-lint")).toContainText("hint");
  // the quick fix (Ctrl+. on the squiggle) turns it into a blocking assignment
  const l002 = (await markers()).find((x: any) => x.code === "L002");
  await page.evaluate((p) => { const e = (window as any).__svEditor; e.setPosition({ lineNumber: p.line, column: p.col }); e.focus(); }, l002);
  await page.keyboard.press("Control+.");
  await expect.poll(() => page.evaluate(() => (window as any).__svEditor.getModel().getValue() as string)).toContain("st = 32'd0;");
  // a compile error of the buffer (the design is compiled in memory with it): a squiggle on its line, nothing saved
  await page.evaluate(() => { const e = (window as any).__svEditor; const m = e.getModel();
    e.executeEdits("t", [{ range: { startLineNumber: 18, startColumn: 1, endLineNumber: 18, endColumn: 1 }, text: "    assign irq = no_such_sig;\n" }]); });
  await expect(page.getByTestId("src-lint")).toContainText("error", { timeout: 120000 });
  await expect.poll(async () => (await markers()).filter((x: any) => x.source === "compile").map((x: any) => `${x.line}:${x.message}`).join("|"),
    { timeout: 30000 }).toMatch(/18:.*no_such_sig/);
  await page.getByTestId("src-revert").click();
  await expect(page.getByTestId("src-dirty")).toHaveCount(0);
});
