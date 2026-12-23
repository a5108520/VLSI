# Handoff (last updated 2026-12-23, release 2026.12.27)

This is the only handoff file. It replaces `HANDOFF_2026-12-21.md`, whose open items are merged into "Outstanding" below. Update this file at the end of each session instead of adding a dated copy.

## State at the end of the last session
- Branch `HDL_BOX`, remote `origin` = https://github.com/a5108520/VLSI.git. Last code commit pushed: `f6569af`. The branch was in sync with origin at that point.
- Only `.rica/` is untracked. Never commit it.
- Release artifacts in `dist/` were rebuilt from `f6569af` (version 2026.12.27, reused; nobody confirmed whether that number already shipped):
  - `SoCBuilder-Setup-2026.12.27.exe`, 112.8 MB, sha256 `20c25d8e39160c1a37d782ab48e5d602f83605523f17ba772536ac1bda117759`
  - `SoCBuilder-2026.12.27-linux-x86_64.tar`, 325 MB, sha256 `33cfa21663b0ef37ca1b76de9a7d6f93f09dc9371a2fecca8b9a6206d096c68e`
  - Checked inside the Linux tar's `code.tar.gz`: new bundle `index-D47Y0PYO.js`, no stale bundle, `logic_service`, `pathmap.py`, `pathvars.py`, schema JSON, `PRAGMA user_version = 10`.
  - NOT checked: the contents of the Windows Setup. Neither package has been installed or run.
- A schema 10 database does not open in older versions. Tell testers.

## How to work on this machine
- Python: `C:\Users\a5108520\hdlbox-venv\Scripts\python.exe`. The Anaconda `python`/`py` fails to launch.
- The repo is on a UNC share (`\\172.29.153.104\rcid5\RCID5\user\baophan\99_Scripts\02_Design\HDL_BOX`). Run git commands from that folder.
- A tool call times out at 2 minutes. Run anything long (tests, builds, release) with `Start-Process` and output redirected to a log, then poll with short `Start-Sleep` checks.
- Full unit suite: about 44 minutes (last run). Run it in the background.
- GUI build (npm cannot run from UNC): `robocopy gui $env:TEMP\socbuilder-gui-build /E /XD node_modules dist e2e-shots`, then `npx tsc --noEmit` and `npm run build` there. The build writes to `%TEMP%\socrtl\apps\api\static`. Mirror it with `robocopy <that> socrtl\apps\api\static /MIR` (robocopy exit codes 0 to 7 are OK). `gui/build.sh` does the same on bash.
- Playwright uses system Edge (`channel: msedge`) and needs env vars `E2E_PYTHON`, `E2E_DB`, `E2E_PYTHONPATH` (repo root) and `E2E_PORT`. Configs used last: `playwright.logic.config.ts` (testMatch `/logic.*\.spec\.ts/`) and `playwright.fv.config.ts` (testMatch `filelist_vars.spec.ts`, port 8777), both in `%TEMP%\socbuilder-gui-build`. `%TEMP%\e2e_logic\soc.db` is a compiled `soc_v1` database. Recreate both if the temp folder was cleaned.
- Release: `python tools/release.py` (`--no-windows` skips the Windows part). The version comes from `socrtl/__init__.py`. The last run took much less than the earlier 30-minute estimate. If a run stops without an error, remove stale `.part` files in `dist/` and rerun.
- Editing: `multi_edit` is unreliable on this share (it can double indentation, and sometimes cannot find the file or text). Use a small Python script piped through PowerShell that asserts each anchor occurs exactly once and keeps CRLF, then run `py_compile`.
- Non-ASCII text piped through PowerShell turns into `?`. Use `\uXXXX` escapes in scripts and check the result.
- `git push` prints a red `NativeCommandError` from stderr progress. It is fine when the log shows `old..new HDL_BOX -> HDL_BOX` and the exit code is 0.

## Done (all committed and pushed)

### Earlier session (2026-12-21)
- Open-time load: `GET /api/project-inputs`, `inputs` in `/api/app/open`, `IPCatalog.scan_cached`.
- IO Studio and dossier add a record for every RTL port a saved state lacks (`new_in_rtl`, `new_ports`, `rtl_differences` banner).
- Partial-bit connect (`draw.py`) and bulk connect to a top output port (`bulk.py`).
- Add to Change set from every plan preview (shared `usePlan`), Change set (N) button, amber/green colours.
- RTL box in New module and New IP > Empty template (`rtl_text`).
- `POST /api/waivers/files` adds a waiver file to project.yaml `waivers:`. Virtual System wrapper apply recompiles.
- Two-row schematic toolbar: Undo, Redo, Pending (N), Validate, Review RTL diff.

### Filelist variables
- Path style `VARIABLE` maps written paths to `project.yaml` `env:` variables. Modules: `services/project_service/pathmap.py`, `services/export_service/pathvars.py`. `apps/api/app.py` has `new_variables` and `apply_variables`, and `/api/filelist` returns `paths`. CLI: `--var NAME=FOLDER` (repeatable), `--apply-vars`.
- `project.yaml` is written only with apply. A relative folder is relative to the project. An empty folder is refused.
- GUI: `ExportWorkspace.tsx` (path-style select, variable list, new variable with editable name and folder, save, remove). Last fix: the "written relative" note stays visible, declared variables are listed, and an unsaved one shows "(used for this filelist only)".
- Tests: `test_pathmap.py` (16), `test_filelist_variables.py` (12), `gui/e2e/filelist_vars.spec.ts` (2, passing).

### Logic Detail (expandable glue logic)
- Schema 10: `process_trees` (control structure of procedural blocks, conditions stored as `Expression` roots with role `"condition"`).
- `services/logic_service/`: `ir.py`, `builder.py` (`build_logic_graph`: DFF with async reset and enable, `always_comb` decomposed when exact, otherwise explicit `PROCESS`/`UNKNOWN`/`DYN_SELECT` nodes carrying a `reason`), `service.py` (cache per snapshot id, `region_table`).
- API: `GET /api/logic`, `GET /api/logic/stats`.
- GUI: `LogicView.tsx`, `logicLayout.ts` (ELK), `logicTrace.ts`, `logicGroups.ts`. Levels Abstract / Functional / Detailed, right-click Trace, group bar, inspector with go-to-RTL. A warning shows above 500 nodes and expansion stops at 1000. The Schematic stays mounted but hidden.
- The Select and Wire toolbar buttons were removed on request. Dragging pin to pin remains.
- Tests: `test_process_trees.py` (8), `test_logic_builder.py`, `test_logic_api.py` (6), vitest `logicTrace`/`logicGroups` (40 passed across 5 files), Playwright `logic.spec.ts`, `logic_trace.spec.ts`, `logic_functional.spec.ts`.
- Generator for a large realistic design: `python -m socrtl.tests.perf.gen_real OUT --gpus 4` (16 modules, 1619 instances). It compiles in about 12 s. A per-scope logic build takes 1 to 2 ms.
- CHANGELOG has entries under `## 2026.12.27`.

### Test status
- Last full unit run (before the final fixes): 1163 passed, 5 failed, 2 skipped.
  - 2 in `test_schemas` and 1 in `test_readme` were fixed and re-run (116 passed).
  - 2 in `test_linux_gui` remain. WSL `bash` returns UTF-16 output, which looks environmental; this is not confirmed.
- The full suite has NOT been re-run since those fixes.

## Outstanding

### A. Release and verification (do first)
1. Decide whether `2026.12.27` has already shipped. If yes, bump with `--set`, move the CHANGELOG entries and rebuild.
2. Install and launch the Windows Setup and the Linux tar (smoke test). Open the Windows Setup contents and confirm it has the new bundle.
3. Re-run the full unit suite in the background, without `-x`.
4. Run the rest of the Playwright suite (`gui/e2e`). It has not run since the Select/Wire removal and the toolbar changes, so existing specs may fail.
5. Run a mixed SV/VHDL design. `compilation_service/manager.py` swaps `process_trees` together with `assignments`, and that has never run on a mixed design.
6. Test the 500 and 1000 node guards in a browser. Test the Functional and Trace views on the user's own RTL shape (`done_o`, `hdr_nonzero`); the browser tests so far used `soc_v1`.
7. Compare visually with the user's mockup. Only one screenshot has been seen.
8. Delete leftover `dist/release-run*.err` and old `dist/release-run*.log` files.

### B. Logic Detail: not built
- VHDL: the GHDL adapter exports no process structure, so VHDL shows only opaque nodes. Generics, arrays of vectors and mixed-language bindings are not handled.
- Still dashed or opaque: blocking and compound assignments in clocked blocks, latches, `casez`/`casex`/`inside`, loops and calls, struct/array selects, part-signal register targets.
- Layout speed needs incremental layout (lay out only new nodes, keep positions) and layout caching. Measured on a synthetic dense graph: about 0.5 s at 200 operators, 3 to 4 s at 500, 27 to 48 s at 1000. No ELK option fixed the scaling.
- Also missing: the 3-dependency-level limit, server-side cancel and progress, viewport culling below 400 nodes.
- One unified trace at all three levels (including Abstract), expanding a single operator inside Detailed, RTL-to-schematic cross-probing.
- Functional categories are coarse (no separate address-decode, priority or control logic).
- Missing tests: parameterized modules, VHDL generics, arrays of vectors, mixed SV/VHDL hierarchy, combinational loops, multiple drivers, large logic cones.
- Docs: no Help guide or README section for Logic Detail, and no final implementation report (supported constructs, limits, measured performance).
- Performance numbers exist only for the generated 1619-instance design. Not measured: browser render time, pan/zoom FPS, designs of 100k+ instances.

### C. Filelist
- The *Files in a folder* export still writes relative paths without asking.

### D. Carried over from the 2026-12-21 handoff (status not re-checked since)
1. Waivers button in the Problems panel (GUI). The endpoint and its test exist. Plan: a Waivers button in `gui/src/components/Workbench.tsx` listing `api.waivers().files` with counts, plus an Add file field calling `POST /api/waivers/files` (add `addWaiverFile` to `gui/src/api.ts`). Grep first to see whether any of it exists.
2. Never seen rendered: toolbar layout (fine at 1600 px, wraps at 1200 px), Change set colours, Redo, Review RTL diff dialog, the RTL boxes.
3. Toolbar groups from the mockup still missing: Pan tool, Place menu, Structure menu (the old Clone / Wrap / New module / Add IP / Build buttons remain), Bus tool. Select and Wire are gone by decision.
4. Redo re-applies the same change set via `api.apply` after Undo and is only kept in memory (lost on reload). Untested.
5. No test for the New module RTL box (`create_module` body from the GUI).
6. Add to Change set is only offered where plans go through `usePlan`.

## Suggested order for the next session
1. Smoke-test the release (A1 to A3), then commit this file.
2. Start the full unit suite and the Playwright suite in the background (A3, A4) while working on D1 (Waivers GUI).
3. Then VHDL process structure and incremental layout (B).