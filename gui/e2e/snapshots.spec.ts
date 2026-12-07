import { expect, test } from "@playwright/test";

// Snapshots: by default only Build & Check keeps a snapshot (an applied change replaces the one working snapshot);
// the header "Auto snapshot" switch keeps every applied change; the Snapshots panel shows sizes and cleans up
// (preview, then remove + compact). Runs on the private writable soc_v1 copy of server 11 (after the recipes spec).
const port = Number(process.env.E2E_PORT11 ?? 8789);
test.use({ baseURL: `http://127.0.0.1:${port}` });
test.describe.configure({ mode: "serial" });
test.skip(!process.env.E2E_DB11, "needs the writable server (E2E_DB11)");

const addSignal = async (request: any, name: string) => {
  const p = await (await request.post("/api/edit/plan", { data: { operations: [{ operation: "add_signal", module: "soc_top", name }] } })).json();
  expect(p.status).toBe("VALIDATED");
  expect((await request.post("/api/edit/apply", { data: { plan_id: p.plan_id, confirm: true } })).status()).toBe(200);
  return (await (await request.post("/api/recompile", { data: {} })).json()) as { snapshot_id: string; kind: string; discarded: string[] };
};
const count = async (request: any) => ((await (await request.get("/api/snapshots")).json()) as any[]).length;

test("working snapshot replaced, auto snapshot keeps applied changes, cleanup removes them", async ({ page, request }) => {
  await request.post("/api/snapshots/settings", { data: { auto: false } });
  await request.post("/api/recompile", { data: { checkpoint: true } });             // start from a checkpoint
  const n0 = await count(request);

  const w1 = await addSignal(request, `snap_e2e_a_${Date.now()}`);
  expect(w1.kind).toBe("working");
  expect(await count(request)).toBe(n0 + 1);
  const w2 = await addSignal(request, `snap_e2e_b_${Date.now()}`);
  expect(w2.discarded).toEqual([w1.snapshot_id]);                                    // replaced, not accumulated
  expect(await count(request)).toBe(n0 + 1);

  await page.goto("/");
  await expect(page.getByTestId("tb-snapshot")).toHaveAttribute("data-count", String(n0 + 1));
  const sw = page.getByTestId("tb-autosnap");
  await expect(sw).not.toBeChecked();
  await sw.check();
  await expect.poll(async () => (await (await request.get("/api/snapshots/settings")).json()).auto).toBe(true);

  const a1 = await addSignal(request, `snap_e2e_c_${Date.now()}`);
  expect(a1.kind).toBe("auto");
  expect(a1.discarded).toEqual([]);
  expect(await count(request)).toBe(n0 + 2);

  await page.reload();
  await page.getByTestId("act-snapshots").click();
  const panel = page.getByTestId("snapshots-panel");
  await expect(panel).toContainText("auto");
  await expect(page.getByTestId("snap-total")).toContainText("MB");
  await expect(page.getByTestId(`snap-row-${a1.snapshot_id}`)).toContainText("MB");
  await expect(page.getByTestId("snap-auto")).toBeChecked();
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/snapshots-panel.png` });

  await page.getByTestId("snap-clean").click();
  await expect(page.getByTestId("snap-preview")).toContainText("The options pick");  // the working one (now superseded)
  await expect(page.getByTestId(`snap-pick-${w2.snapshot_id}`)).toBeChecked();      // pre-ticked by the rules
  await page.getByTestId("snap-keep-last").fill("99");
  await expect(page.getByTestId("snap-preview")).toContainText("Nothing to remove");
  await expect(page.getByTestId(`snap-pick-${w2.snapshot_id}`)).not.toBeChecked();
  await expect(page.getByTestId("snap-picked")).toContainText("none selected");
  await expect(page.getByTestId(`snap-row-${a1.snapshot_id}`).locator("input[type=checkbox]")).toBeDisabled();  // latest: no removal
  // pick by hand (multiple selection): the working snapshot and a checkpoint the rules would never pick
  const all = (await (await request.get("/api/snapshots/usage")).json()).snapshots as any[];
  const ck = all.filter((s) => s.kind === "checkpoint" && !s.protected).map((s) => s.snapshot_id);
  await page.getByTestId(`snap-pick-${w2.snapshot_id}`).check();
  for (const id of ck) await page.getByTestId(`snap-pick-${id}`).check();
  await expect(page.getByTestId("snap-picked")).toContainText(`${1 + ck.length} selected`);
  await page.getByTestId("snap-pick-none").click();
  await expect(page.getByTestId("snap-picked")).toContainText("none selected");
  await page.getByTestId("snap-pick-all").click();
  await expect(page.getByTestId("snap-picked")).toContainText(`${1 + ck.length} selected`);
  for (const id of ck) await page.getByTestId(`snap-pick-${id}`).uncheck();          // keep the checkpoints after all
  await expect(page.getByTestId("snap-picked")).toContainText("1 selected");
  await page.screenshot({ path: `${process.env.E2E_SHOTS ?? "e2e-shots"}/snapshots-clean.png` });
  page.once("dialog", (d) => d.accept());
  await page.getByTestId("snap-clean-run").click();
  await expect(page.getByTestId("toast")).toContainText("Removed", { timeout: 60000 });
  const left = (await (await request.get("/api/snapshots")).json()) as any[];
  expect(left.every((s) => s.kind === "checkpoint" || s.protected || s.snapshot_id === left[left.length - 1].snapshot_id)).toBe(true);
  expect(left.some((s) => s.snapshot_id === w2.snapshot_id)).toBe(false);
  expect((await (await request.get("/api/snapshots")).json() as any[]).filter((s) => s.kind === "checkpoint").length).toBeGreaterThan(0);

  await page.getByTestId("tb-autosnap").uncheck();
  await expect.poll(async () => (await (await request.get("/api/snapshots/settings")).json()).auto).toBe(false);
});
