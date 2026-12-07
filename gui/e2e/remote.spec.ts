import { expect, test } from "@playwright/test";

// File > Connect to Server, URL mode. The "remote" server is the test server itself (it probes its own URL): Check shows
// its version and project, Open switches the window and shows the remote badge with the way back. A closed port fails
// with a message. (The SSH tunnel mode is covered by the unit tests with a fake ssh.)

test("connect to a server by URL, open it, go back", async ({ page, baseURL }) => {
  await page.goto("/");
  await page.getByTestId("menu-file-btn").click();
  await page.getByTestId("menu-connect").click();
  const dlg = page.getByTestId("remote-dialog");
  await expect(dlg).toBeVisible();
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
