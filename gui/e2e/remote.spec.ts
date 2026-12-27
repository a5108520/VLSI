import { expect, test } from "@playwright/test";

// File > Connect to Server: the one-click form refuses a non-server path; URL mode: The "remote" server is the test server itself (it probes its own URL): Check shows
// its version and project, Open switches the window and shows the remote badge with the way back. A closed port fails
// with a message. (The SSH tunnel mode is covered by the unit tests with a fake ssh.)

test("connect to a server by URL, open it, go back", async ({ page, baseURL }) => {
  await page.goto("/");
  await page.getByTestId("menu-file-btn").click();
  await page.getByTestId("menu-connect").click();
  const dlg = page.getByTestId("remote-dialog");
  await expect(dlg).toBeVisible();
  // the default form: server + project.yaml path there (one click); a relative path is refused with what to give
  await expect(page.getByTestId("rm-connect")).toBeDisabled();
  await page.getByTestId("rm-host").fill("linux-srv01");
  await page.getByTestId("rm-project").fill("project.yaml");
  await page.getByTestId("rm-connect").click();
  await expect(page.getByTestId("rm-error")).toContainText("ON THE SERVER");
  await page.getByTestId("rm-mode-url").click();

  await page.getByTestId("rm-url").fill("http://127.0.0.1:9");          // nothing listens there
  await page.getByTestId("rm-check").click();
  await expect(page.getByTestId("rm-error")).toBeVisible({ timeout: 20_000 });

  await page.getByTestId("rm-url").fill(baseURL!);
  await page.getByTestId("rm-check").click();
  await expect(page.getByTestId("rm-ok")).toContainText("SoC Builder", { timeout: 20_000 });
  await page.getByTestId("rm-open").click();

  await expect(page.getByTestId("remote-banner")).toBeVisible();
  await expect(page).toHaveURL(/from=/);
  await page.getByTestId("remote-back").click();
  await expect(page.getByTestId("header")).toBeVisible();
  await expect(page.getByTestId("remote-banner")).toHaveCount(0);
});

test("cancel aborts in-flight SSH connect and resets busy state; vhdl unavailable shows warning banner", async ({ page, baseURL }) => {
  await page.goto("/");
  await page.getByTestId("menu-file-btn").click();
  await page.getByTestId("menu-connect").click();
  await expect(page.getByTestId("remote-dialog")).toBeVisible();

  // 1. Hold POST /api/remote/connect open, click Cancel, verify abort & clean busy reset
  let aborted = false;
  await page.route("**/api/remote/connect", async (route) => {
    const req = route.request();
    page.once("requestfailed", (failed) => { if (failed === req) aborted = true; });
    await new Promise((r) => setTimeout(r, 15_000));
    await route.abort().catch(() => undefined);
  });

  await page.getByTestId("rm-host").fill("linux-srv01");
  await page.getByTestId("rm-project").fill("/proj/demo/project.yaml");
  await page.getByTestId("rm-connect").click();
  await expect(page.getByTestId("rm-cancel")).toBeVisible();
  await expect(page.getByTestId("rm-connect")).toBeDisabled();
  await page.getByTestId("rm-cancel").click();

  await expect(page.getByTestId("rm-cancel")).toHaveCount(0);
  await expect(page.getByTestId("rm-connect")).toBeEnabled();
  await expect(page.getByTestId("rm-error")).toContainText("cancelled");
  expect(aborted).toBe(true);

  await page.unroute("**/api/remote/connect");

  // 2. When server reports vhdl === "unavailable", surface warning banner instead of silently navigating away
  await page.route("**/api/remote/connect", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "t-vhdl",
        host: "linux-srv01",
        user: "",
        project: "/proj/demo/project.yaml",
        url: baseURL,
        state: "open",
        vhdl: "unavailable",
      }),
    });
  });

  await page.getByTestId("rm-connect").click();
  await expect(page.getByTestId("rm-vhdl-warn")).toBeVisible();
  await expect(page.getByTestId("rm-vhdl-warn")).toContainText("VHDL (GHDL) is unavailable");
  await expect(page.getByTestId("rm-open-anyway")).toBeVisible();
});
