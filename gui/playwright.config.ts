import { defineConfig } from "@playwright/test";

// Drives the real servers + real browser. Required env:
//   E2E_PYTHON   python with socrtl installed
//   E2E_DB       compiled soc_v1 database          E2E_DB2   compiled axi_soc database
//   E2E_DB3 / E2E_PROJECT3  private writable copy for the editing test (e2e/prepare_connect_db.py)
//   E2E_PYTHONPATH (optional)  repo root when socrtl is not pip-installed
// Browser: the system Edge/Chrome via `channel` (no browser download needed).
const port = Number(process.env.E2E_PORT ?? 8799);
const port2 = Number(process.env.E2E_PORT2 ?? 8798);
const port3 = Number(process.env.E2E_PORT3 ?? 8797);
const port4 = Number(process.env.E2E_PORT4 ?? 8796);
const port5 = Number(process.env.E2E_PORT5 ?? 8795);
const port6 = Number(process.env.E2E_PORT6 ?? 8794);   // soc_v1_rs (deep fan-out demo), only when E2E_DB6 is set
const port7 = Number(process.env.E2E_PORT7 ?? 8793);   // fresh soc_v1 for the schematic-edit test, only when E2E_DB7 is set
const port8 = Number(process.env.E2E_PORT8 ?? 8792);   // fresh soc_v1 for the restructure test, only when E2E_DB8 is set
const port9 = Number(process.env.E2E_PORT9 ?? 8791);   // fresh soc_v1 for the problems / waivers test, only when E2E_DB9 is set
const port10 = Number(process.env.E2E_PORT10 ?? 8790); // fresh soc_v1 for the workspace (Explorer) test, only when E2E_DB10 is set
const port11 = Number(process.env.E2E_PORT11 ?? 8789); // fresh soc_v1 for the recipes test (it applies changes), only when E2E_DB11 is set
const port12 = Number(process.env.E2E_PORT12 ?? 8788); // fresh soc_v1 for IO Studio (it writes io/ files), only when E2E_DB12 is set
const port14 = Number(process.env.E2E_PORT14 ?? 8786); // a design whose build FAILED (unknown_module), only when E2E_DB14 is set
const port13 = Number(process.env.E2E_PORT13 ?? 8787); // the desktop app with NO project (e2e/app_server.py), only when E2E_APPSCRATCH is set
const server = (p: number, db: string | undefined, project?: string, catalog?: string) => ({
  command: `"${process.env.E2E_PYTHON}" -m socrtl.apps.cli.main serve --port ${p} --db "${db}"${project ? ` --project "${project}"` : ""}${catalog ? ` --catalog "${catalog}"` : ""}`,
  url: `http://127.0.0.1:${p}/api/health`,
  reuseExistingServer: false,
  timeout: 60_000,
  env: { PYTHONPATH: process.env.E2E_PYTHONPATH ?? "", PATH: process.env.PATH ?? "", SOCBUILDER_OUTPUT_DIR: process.env.E2E_OUTDIR ?? "" },
});
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },   // the first filelist / plan request is slow on a network share
  retries: 0,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: process.env.E2E_CHANNEL ?? "msedge",
    headless: true,
    viewport: { width: 1600, height: 950 },
    screenshot: "off",
  },
  webServer: [server(port, process.env.E2E_DB), server(port2, process.env.E2E_DB2),
    server(port3, process.env.E2E_DB3, process.env.E2E_PROJECT3),
    server(port4, process.env.E2E_DB4, process.env.E2E_PROJECT4),
    server(port5, process.env.E2E_DB5, process.env.E2E_PROJECT5, process.env.E2E_CATALOG5),
    ...(process.env.E2E_DB6 ? [server(port6, process.env.E2E_DB6, process.env.E2E_PROJECT6)] : []),
    ...(process.env.E2E_DB7 ? [server(port7, process.env.E2E_DB7, process.env.E2E_PROJECT7)] : []),
    ...(process.env.E2E_DB8 ? [server(port8, process.env.E2E_DB8, process.env.E2E_PROJECT8)] : []),
    ...(process.env.E2E_DB9 ? [server(port9, process.env.E2E_DB9, process.env.E2E_PROJECT9)] : []),
    ...(process.env.E2E_DB10 ? [server(port10, process.env.E2E_DB10, process.env.E2E_PROJECT10)] : []),
    ...(process.env.E2E_DB11 ? [server(port11, process.env.E2E_DB11, process.env.E2E_PROJECT11)] : []),
    ...(process.env.E2E_DB12 ? [server(port12, process.env.E2E_DB12, process.env.E2E_PROJECT12)] : []),
    ...(process.env.E2E_DB14 ? [server(port14, process.env.E2E_DB14, process.env.E2E_PROJECT14)] : []),
    ...(process.env.E2E_APPSCRATCH ? [{
      // e2e/app_server.py of the repo (E2E_PYTHONPATH = the repo root when the tests run from a copy of gui/)
      command: `"${process.env.E2E_PYTHON}" "${process.env.E2E_PYTHONPATH ? process.env.E2E_PYTHONPATH + "/gui/" : ""}e2e/app_server.py" ${port13} "${process.env.E2E_APPSCRATCH}"`,
      url: `http://127.0.0.1:${port13}/api/health`, reuseExistingServer: false, timeout: 60_000,
      env: { PYTHONPATH: process.env.E2E_PYTHONPATH ?? "", PATH: process.env.PATH ?? "" },
    }] : [])],
});
