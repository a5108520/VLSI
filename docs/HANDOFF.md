# Handoff (last updated 2027-01-02, release 2026.12.35)

This is the only handoff file. It replaces `HANDOFF_2026-12-21.md`, whose open items are merged into "Outstanding" below. Update this file at the end of each session instead of adding a dated copy.

## Start here (end of session, 2026-12-29)
This section is current. Where older sections below disagree (for example "uncommitted" edits, "not implemented", calendar-date versions), this one wins.

**RICA, after that review:** the high and medium items below are fixed (tests in `test_ecr.py`). Before it: full unit suite on `9873de1` 1335 passed, 2 skipped; Edge `ecr.spec.ts` passed. Since then `a1d471d..9873de1` added Part 4 gaps, register import, strict check and Part 5 A/B/C; not yet looked at by eye. Not built: `blocks.parent` in draft tables, table numbers in cross-document links.

### NEW SESSION: start here (RICA, 2027-01-02)
This section wins over everything below.

**Wave 2 done by RICA (2027-01-02, not committed; Gemini will not do it). This replaces "In progress (Gemini)" below.**
- `/api/findings/summary` and `/api/findings/page` (`services/findings_page.py`); GUI loads counts and pages; hierarchy tree draws only rows in view above 150; `/api/stale` poll pauses when hidden, 15 s above 2000 instances. GUI rebuilt. `persistence/` untouched.
- Passed: 24 unit tests (findings page / routes, level load, wave2 api, text edit), `test_readme.py` 135, vitest 55, Edge `problems` + `acceptance` 12 (run after the last GUI change), `engineer` 7 of 8, a temporary 400-instance tree test.
- `engineer.spec.ts` quick open fails: `CommandPalette` searches the server by substring, so `ugpu` finds no `u_gpu` (from reading the code; not run on an older commit). Not fixed.
- Not done: full unit suite, browser test of bulk waive over more than one page and of the poll backoff, timing on a large design.

**State:** branch `HDL_BOX`, code pushed at `29deb94`. Nothing since `2026.12.35` is in an installer (next: `2026.12.36`, not requested). Untracked, never commit: `.appdata/`, `.rica/`, `spec_studio_*`.
**Tests on `29deb94`:** full unit suite 1337 passed, 2 skipped (42 min). Edge `gui/e2e/ecr.spec.ts` passed.

**Built since `c47b070`:** ECR Studio (`spec ecr-new` / `ecr-export`, GUI screen, tick list on apply, ECR history in spec / dossier, overlaps, Git commits); clone / delete; link, include, copy across specs and ECRs; code and diff blocks; register import and bit fields; strict check; richer drawings, waveforms, state machines, `bits`; rich tables; editor undo / recovery / screenshot paste; faster Import from design; all Gemini review items through `a1d471d..9873de1`.

**In progress (Gemini):** "Option A": Gemini does Wave 2 (findings API pagination, hierarchy virtualization, stale-poll backoff; section E below), without touching `persistence/`, then hands off. The user was given that message; check `git log` / `git status` whether it has started, and do not edit its files meanwhile.
**Next for RICA, after Wave 2 is committed:** review it, rebuild the GUI, run tests; then Wave 3A: compact entity classes (`tools/proto_compact.py` into production; 43% less for the five largest kinds only, so measure the whole load on a `gen_big` design).

**Waiting on the user:** trial of the new GUI (not looked at by eye: drawings, waveforms, table grid, undo, screenshot paste, light theme in Spec Studio); 2-3 real ECRs before delta diagrams, Promote / Update from ECRs and `ecr check`.

**Open:** preview of a non-draft spec loads the whole design; CDC / interrupt sections; tabbed side-by-side screen; DOCX / PDF; `blocks.parent` in draft tables; links across documents show titles, not numbers.

**Practical:** tool calls die at 2 minutes: run tests with `Start-Process` and wait at most 100 s, then poll. Full run: send output to `%TEMP%` and do not edit code while it runs. A network share drop can fail many tests (`WinError 53`): rerun those files. After writing code by a Python script, check regex backslashes. GUI build: copy `gui` to `%TEMP%\socbuilder-gui-build`, `npm run build`, `robocopy /MIR` the output to `socrtl\apps\api\static`. ECR browser test: `playwright.ecr.config.ts` in that folder (written by hand, not in the repo) with `E2E_DB` / `E2E_PROJECT` on a compiled copy of `socrtl/tests/regression_designs/soc_v1`, and a fresh `E2E_PORT`.

### Review of commits `a1d471d..9873de1` (Gemini, 2027-01-02)
- **Status:** Reviewed all 14 commits (`a1d471d` .. `9873de1`, rebuilt GUI). Part 5 Batches A/B/C, CSV/IP-XACT/SystemRDL register import + bitfield SVGs, strict spec check, ECR overlaps, Git commit listing, and bundled ECR review pages are implemented cleanly (no source files edited by Gemini).
- **High priority fixes before pilot:**
  1. **`Ctrl+S` capture listener order** (`gui/src/components/SpecPanel.tsx` L45-L49 vs `gui/src/components/EcrPanel.tsx` L40-L44): `SpecPanel` binds `window` capture first, so `Ctrl+S` inside ECR Studio also fires Spec's Save; skip in `SpecPanel` when `document.activeElement?.closest("[data-testid=ecr-panel]")` matches.
  2. **`{merge}` table bugs:** `tableAt()` in `gui/src/components/SpecToolbar.tsx` (L29-L39) fails to reopen captioned `{merge}` tables because `{merge}` sits between `Table:` and `| ... |`; `Split` button (L297) clears focused cell text instead of clearing adjacent `>`/`^` markers when on an origin cell; `socrtl/services/spec_table.py` (L46-L56) lets `^` on row `i == head` span from `<thead>` into `<tbody>` (and L-shaped merges emit extra shifted cells).
  3. **`fsm()` crash** (`socrtl/services/spec_figures.py` L67): `next(iter(moves))[0]` raises unhandled `StopIteration` when a ```` ```fsm ```` block has `state` lines without `->` transitions yet.
  4. **Export `git log --all` storm** (`socrtl/services/spec_export.py` L365-L374 + `socrtl/services/ecr_service.py` L140, L231-L236): `_review_pages()` calls `render_ecr()` per listed ECR, running N sequential `git log --all` (20s timeout each) over SMB; batch into one query or pass cached commits.
- **Medium / polish items:**
  - `socrtl/services/spec_regmap.py`: handle SystemRDL ascending `[lsb:msb]` (L91 via `max`/`min`), skip fenced code blocks in `registers()` (L121-L135), handle blank/`^` continuation rows for multi-field registers (L133); run `bitfields()` on expanded `registers.md` (`socrtl/services/spec_export.py` L287-L288) so `{{include: ...}}` register tables get bitfield SVGs too.
  - `socrtl/services/spec_service.py` `_strict()` (L286-L296): match 4+ backtick fences (L292) and include generated section IDs (`sec-interfaces`, `sec-history`, `sec-ecr`) and included anchors to avoid false-positive dead-reference warnings.
  - `socrtl/services/spec_drawing_layout.py`: add bottom padding gap between nested parent/group frames (L202-L207), prevent `top` wire turns/labels from colliding with parent/group frame titles (L220-L224), and add `<title>` hover notes on parent frames.
  - `socrtl/services/spec_figures.py`: per-color arrowheads on colored FSM transitions and timing arrows (L100-L103, L226), and clamp/extend `timing()` `viewBox` when an `arrow` cycle exceeds `cycles` (L223).
  - `gui/src/components/SpecToolbar.tsx` (L100-L116): add dependency array to `keydown`/`paste` `useEffect`; `gui/src/components/useDraftHistory.ts` (L19): clear `recover` and stale `localStorage` entry when `saved` updates.
  - `socrtl/services/ecr_service.py`: build the `Applied in RTL: diff` link on the Scope cell directly instead of `table.replace("Applied in RTL", ..., 1)` (L114-L115), resolve spec/module aliases in `overlaps()` (L214), and include `_SAVE_JS` (SVG/PNG/copy CSV) on exported ECR review pages (L142-L154).
- **Handoff & verification:** Please update `docs/HANDOFF.md` and `docs/SPEC_STUDIO_REQUIREMENTS.md` with test results for `a1d471d..9873de1` + these fixes; after one visual pass on `rgx` / `ECR0001`, ready to package for the 2-3 real ECR pilot.

### Diagram, waveform, FSM & editor additions + `a143c64` cleanups (2027-01-02)
Full details added as **Part 5** of **`docs/SPEC_ECR_STUDIO_PROPOSAL.md`** (read-only; no source files edited by Gemini).
- **`a143c64` cleanups:** 4-backtick code fences in `spec_export.markdown()`, reuse `ecrs` + include unfiled `applied` ECRs in `_only_ecrs`, reserve `"ecr"` in `new_spec()`/`copy_in()`, `needs_root=False` + Windows case-insensitive check in `GET /api/spec/ecr/external`, skip fenced blocks in `spec_reuse.expand()`, `Code:` / `Listing` caption numbering, and `try/finally` reset for `SPEC_DIR`.
- **Diagrams, waveforms & FSMs:** dashed/dotted/colored wires & shapes, `both` arrows, `group` containers, parent/child nested blocks (`in <parent>` + draft `blocks.parent`), block & wire notes (`note` callouts + `①`/`②` wire badges with notes legend + `connections.note`), `\n` multi-line labels + legend, `same` rank + `top`/`bottom` wire ports in ` ```drawing `; causal `arrow`, high-Z `z`, `gap` breaks, `span` brackets, `mark` lines, numbered `note`, and divided/inverted clocks in ` ```timing `; state colors/dashed borders/outputs, `[red dashed]` transitions, and reset entry arrow in ` ```fsm `; plus ` ```bits ` register bitfield SVG diagram.
- **Shared editor convenience:** 30-step Undo/Redo (`Ctrl+Z`/`Ctrl+Y`), `Ctrl+S` save, `localStorage` crash recovery, `Ctrl+V` clipboard screenshot paste, `Note:`/`Warning:`/`Important:` callouts, and `.svg`/`.png` diagram export buttons (hidden in print).
- **Rich tables & typography (§5.6–5.7):** plain-text table merge/split (`>`/`^`), separator alignment (`:---:`), `{bg:...}` shading, `\\` multi-line cells, multi-row headers, full grid controls + Excel/TSV paste + `copy CSV`; `Heading...` dropdown (`H2–H4`), semantic `Small`/`Normal`/`Large` sizes + doc scale, `~~strike~~`, inline code, numbered list, `~sub~`/`^sup^`, `!sig!` active-low overbar, and `---` divider.
- **Recommended rollout (§5.8):** ship Part 5 in 3 batches — **A** (§5.1 cleanups + everyday editor/formatting), **B** (diagrams/waveforms/FSM/`bits` + SVG/PNG export), **C** (rich tables).

### Live-trial feedback & additions for RICA (2027-01-01, post-`3564194`)
Full details added as **Part 4** of **`docs/SPEC_ECR_STUDIO_PROPOSAL.md`** (no source files edited by Gemini).
- **Immediate fixes:** 3-way case-sensitivity (`spec/rgx` vs `RGX` across NTFS, `SpecPanel.tsx`, `ecr_service.records_of()`, and `new_spec`/`copy_in`); remove sticky `localStorage` prefill in `useEcrInput()` (`Ecr.tsx`) and keep manual links on toggle; fix `/api/spec/signals` `422` for `ecr/<ID>` timing editor; fix `design_dossier` `Path(tmp)` bug dropping ECR history (`spec_export.py`); fix sticky `Docs` preview header overlap, dark-input/white-modal CSS clash, collateral `Status` dropdown (auto `n/a` when `Impacted = no`), `dirty` check before `New ECR`, and Redmine prefix hint.
- **New requested additions:** 2-way clickable ECR ↔ Spec chips + searchable `IPs` picker; **Delete Spec** & **Delete ECR** buttons (with folder confirmation + `changes/` warning, never deleting history); **ECR `Browse...`** + list search/filter + quick-edit diagram buttons; **universal cross-document reuse & cloning** (Spec ↔ Spec, ECR ↔ ECR, Spec ↔ ECR via `Insert from Spec / ECR...` with Link `[@spec:...#...]`, Live Include `{{include: ...}}`, Copy snapshot, plus `Clone Spec`/`Clone ECR`); **`Code / Diff` toolbar button** for `tcl`/`perl`/`sv`/`vhdl`/`sdc`/`upf`/etc. with Before/After diff generator and offline syntax highlighting; **scope-filtered export** (matching block/sub-blocks including uncompiled drafts + RTL-closure change sets, defaulting Appendix B filter chips to in-scope ECRs).

### Earlier session (RICA, 2026-12-31)
**State:** branch `HDL_BOX`. Spec Studio requirements 39 to 47 and the fixes below are in the commit titled "Spec Studio: browse, diagrams, address map, ...". Not in any installer (next release would be `2026.12.36`, not requested).

**Last tests:** full unit suite 1305 passed, 2 skipped, 2 failed: both timing limits in `test_huge_perf.py` on a busy machine; that file alone 5 passed. Edge Spec tests 9 passed, `conn_apply.spec.ts` 2 passed, vitest 55 passed.

**From Gemini's review (below), done:** outer-link direction dropdown, in-place state mutation, "not written" marker for tables, `utf-8-sig` in `spec_export.py`, AXI4-Stream address-width check, GUI buttons for SystemVerilog / VHDL shells, and file-only Spec routes no longer load the design (lazy model; `test_file_routes_do_not_load_the_design`).

**Added after that (`89c1cd7`):** bus detection now finds bare names (`paddr`, `awaddr`), so that item below is done. ECR Studio, small version, approved by the user: `spec ecr-new` / `spec ecr-export` (`services/ecr_service.py`, `test_ecr.py`); command line only, no GUI, diagrams or spec sync. `test_ecr.py` + `test_readme.py` 137 passed, `test_spec.py -k interfaces` 5 passed; full suite not run.

**Later (`89c1cd7`), this overrides the list below:** `spec_shells.py` reads `project.yaml` as `utf-8-sig`; the `sections:` removal now covers blank and comment lines; the routes that only read spec files (sections, lists, preview-section, external) no longer take the write lock. The data-width multiple-of-8 check is kept on purpose. Full unit suite (with the bare-name and ECR changes, before these three) 1311 passed, 2 skipped, 1 failed: a timing limit, `test_huge_perf.py` alone 5 passed. After them `test_spec.py` + `test_spec_api.py` 36 passed.

**Latest (the commit after `89c1cd7`):** Gemini's five follow-up points fixed; Import from design 37.8 s -> 1.5 s on a 36,897-instance `gen_big` design (`_facts` / `rtl_buses` now use the cached index, so the "scan linearly" item below is done); ECR records show in the change report (By ECR) and as "ECR history" in the spec of each name in `ips`. Full unit suite 1316 passed, 2 skipped, 1 failed: `test_workbench_api.py::test_snapshot_compare_reports_what_an_edit_changed`, passed when rerun alone, cause not found (that run took 18 h wall time). Not checked by eye. Next from Gemini: ECR screen; delta diagrams and spec sync need the user's go-ahead.

**ECR step 1 (uncommitted at the time of writing):** ECR screen (Spec Studio > ECRs: `EcrPanel.tsx`, `/api/spec/ecr*`), ECR tick list on every apply form (`EcrPick` in `Ecr.tsx`), dossier fallback ECR table, draft preview without the write lock, Gemini's small fixes to `347ce3c`. Edge `gui/e2e/ecr.spec.ts` passed (own config, soc_v1 copy in `%TEMP%`). Agreed with the user: delta diagrams and spec sync wait for 2-3 real ECRs.

**From Gemini's review, not done:**
- Spec routes still hold the global write lock; `GET /api/spec/preview`, registers and other design routes still load the full model.
- `_facts()` / `rtl_buses()` scan linearly instead of using `QueryService` indexes.
- Regex surgery: `sections:` removal in `spec_service.py`, IO table splice in `spec_export.py`.
- Bus detection needs a `prefix_` (bare `awaddr` / `paddr` not found).
- Deliberately not changed: unlisted pins of planned blocks are allowed (pins come from connections); re-registering the Esc handler is harmless.
- UX: tabbed themed workspace, side-by-side preview, Ctrl+S, dialogs instead of `window.prompt`.
- ECR Studio: only the small command-line version is built (approved). The rest of `docs/SPEC_ECR_STUDIO_PROPOSAL.md` (GUI, delta overlay, spec sync) is not agreed: ask first.

**Waiting on the user:** try a real AXI module and a real register block; say whether the screens and wording are clear; ECR Studio yes or no.

**Lightly tested:** Use this IP, Copy pins from IO Studio, Add from IP catalog (not clicked), address map on a design with registers, VHDL split in the GUI, interface finding beyond APB; diagrams, legend and context diagram not reviewed by eye. Other features not checked on VHDL.

**Run from source (no reinstall):** set `PYTHONPATH` to the repo and run `C:\Users\a5108520\hdlbox-venv\Scripts\python.exe -m socrtl.apps.cli.main app <project.yaml> --rebuild`.

### Feedback & Proposal for RICA: Spec Studio Review + ECR Studio (2026-12-31)
Full handoff proposal: **`docs/SPEC_ECR_STUDIO_PROPOSAL.md`** (read-only review; Gemini made no code edits and left RICA's uncommitted Spec Studio working-tree files untouched).
- **Priority 1 fixes before building further:** 10 concrete Spec Studio bugs (dead `outer_links` direction select & in-place `Object.assign` mutation in `SpecTables.tsx`, `written()` ignoring table rows & un-arrayed `keydown` effect in `SpecPanel.tsx`, missing `utf-8-sig` in `spec_export.py` / `spec_shells.py`, `AXI4-Stream` `addr` check in `spec_interfaces.py`, non-RTL pin validation in `spec_draft.py`, bus regex in `spec_context.py`, fragile regex YAML/HTML surgery) **plus** decoupling `spec_routes.py` from full `model_of()` and global write `lock` (so Spec Studio respects level-by-level loading on large designs) and replacing linear scans with `QueryService` indexes.
- **Priority 2 Spec Studio upgrades:** close Draft ↔ RTL loop (bind/promote + GUI `spec shells` button), bitfield registers + SystemRDL/IP-XACT/CSV, clock/reset/power/CDC & IRQ sections, themed tabbed workspace with side-by-side preview, click-to-navigate SVGs, `spec check --strict`, DOCX/PDF export.
- **ECR Studio design direction:** sibling `spec/ecr/<ECR-ID>/` (standardized, VCS-friendly, replaces `.xlsx`, no 3DS rebuild, no duplicate global dashboard). Uses a **Base + Delta Overlay** shared architecture/diagram model (`base: spec:<ip> | rtl:<inst> | none`) so engineers can inherit & modify from specs/RTL or sketch freely from scratch, render unified delta + side-by-side SVGs, and sync bidirectionally — push **Promote ECR → Spec**, IP-owner batch pull **`Update Spec from ECRs`** (`synced_ecrs` + `origin_ecr` + rollback), and 3-state governance (`real` / `planned` / `needs_review` with `Update from RTL`). Parallel-safe attribution via **context-ranked multi-select ECR picker on Apply** (no global sticky auto-fill), parallel overlap detection, `ecr check`, and automatic reflection into Target Spec HTML, Change Report (`review_service`), and Design Dossier.

### Spec Studio
Requirements, status and design: `docs/SPEC_STUDIO_REQUIREMENTS.md` (the only list; keep it current).

**Latest (2026-12-29, after release 2026.12.35; in source only, not in any installer):** Spec Studio draft tables, bus interfaces, RTL blocks and suggestions, section editor, Help > Spec Studio; spec section and export create/skip in the app; Connectivity tab editing (split bit ranges, bulk connect across levels, pin suggestions). Commits `8dd5e1c` .. `06a79de`. Related unit tests 209 passed and Edge `conn_edit.spec.ts` passed; full suite not run. Not tested: applying a split or a picked pin suggestion.
Note: editor tools truncated `README.md` on this share; edit by script and check `git diff --numstat`.

### Next session: remaining tasks (2026-12-29)
The request list with status is `docs/SPEC_STUDIO_REQUIREMENTS.md`; numbers below refer to it. Code is pushed at `338afc6` or later on `origin/HDL_BOX`.

**Waiting on the user:** try on a real AXI module (RTL interface detection, split, bulk connect across levels); readability of the bulk connect row, block diagrams and the spec editor. Toolbar editor vs Word-like editor was not answered.

**Verify first (built, not tested):** apply a split and a picked pin suggestion; block colour and the subsection placement picker in a browser; export Create / Skip and value suggestions have no browser test; interfaces on an AXI (not only APB) RTL block; full unit suite not run since this work.

**Checked since (RICA):**
- Apply of a split and of a picked pin passed in Edge (`gui/e2e/conn_apply.spec.ts`, needs `E2E_DB7` / `E2E_PROJECT7` writable copy; committed in `6b01b7a`).
- `rtl_buses` found every standard signal on the AXI3 / AXI4 / AXI4-Lite / AHB / APB modules of `showcase_soc` (function only, not the Spec Studio screen).
- Full unit suite: 1286 passed, 4 failed, 2 skipped (47 min). The 4 also fail when rerun alone, cause not investigated: `test_compile_inputs.py` (unchanged compiler runs reused), two `test_text_edit.py` IDE sync tests, `test_wave2_api.py` read-only open (`--db` not found in the coloured help text; noted earlier as older).
- Fixed after that run: the two IDE sync failures. `/api/stale` answered "nothing changed" without checking while only the light view was loaded (since `2daf735`); it now checks the file records (`light.py`, `app.py`). `test_text_edit.py` + `test_level_load.py` 10 passed; committed in `6b01b7a`.
- The other two failures were in the tests and are fixed: `showcase_soc` now has 32 SystemVerilog files (was 31), and the `--db` help check now strips colour codes. That test plus `test_wave2_api.py`: 11 passed; full suite not rerun.
- Later: full unit suite on `6b01b7a` 1290 passed, 2 skipped. Edge `spec_extras.spec.ts` 2 passed (export Create / Skip, block and connection-end suggestions, block colour changes the drawing and is kept on reopen, subsection placement); colour appearance not reviewed visually.
- Import from design (requirement 28) done: `spec_import.py`, `/api/spec/import`, button, `spec new IP --import`, guide and README; Edge `spec_extras.spec.ts` 3 passed. Not tried on a large or generate-heavy design. This replaces item 1 of "To build" below.
- **Later the same work (requirements 39 to 47):** spec list and Browse, table diagrams and workflow, symbols, timing colours, address map, interface finding, outer blocks, VHDL split and shells. Not yet tried by the user on a real AXI module or register block. Not in an installer.
- **Spec Studio open items built:** requirements 6, 7, 8 (pins only), 13, 18, 19, 20, 26, 30, 31, 33, 38. Status per item is in `docs/SPEC_STUDIO_REQUIREMENTS.md`; this replaces the "To build" list below. Left out as never agreed: SoC page with address map, numbered / nested lists, block quotes, `.md` import.

**To build, suggested order** (RICA's proposal, not confirmed by the user):
1. Import from design: copy an instance's ports, sub-blocks and connections into a draft (28).
2. Connectivity: filter Net suggestions to valid drivers; suggestions in the schematic Connect dialog and Change set form (38); same editing in Port map (33).
3. IP catalog blocks, with the IP's own spec kept beside `ip.yaml` (6, 31); map a scratch block to RTL / IP later (7); IO Studio data for blocks (8).
4. Suggest registers from RTL, editable (30).
5. Timing editor picking top / sub-block signals (19); FSM editor (20).
6. Diagram colour legend (18); more protocols and custom signal prefixes (13); SoC page with address map.
7. Proposed, not agreed: numbered / nested lists, block quotes and `.md` import in the section text.

**Rules from the user:** `spec_studio_prompt/` is reference only; keep the folder and export design; generated RTL goes to `out/`; every control has hover text, and each feature is in Help and `README.md`; keep the requirements file current.

**Practical:** run from source with `PYTHONPATH` = repo and `python -m socrtl.apps.cli.main app project.yaml --rebuild` on a local copy of `showcase_soc` (`u_proto` has AXI3 / AXI4 / AXI4-Lite / AHB / APB pairs). Commands over 2 minutes time out: use `Start-Process` with full paths and `--rootdir` (the background shell cannot start in the UNC folder). Edge tests: copy `gui` to `%TEMP%\socbuilder-gui-build`, database `%TEMP%\e2e_rica\1.db`, move `p1\spec` aside before `spec.spec.ts`, use fresh `E2E_PORT*` values. Never commit `.appdata/`, `.rica/` or the mockup files.

Release: nothing since `2026.12.35` is in an installer; the next is `2026.12.36` (not requested yet).

**State:** branch `HDL_BOX`, release code pushed at `e260a80`. Untracked and never committed: `.rica/`, `spec_studio_mockup.html`, `spec_studio_example.html`. Gemini shares this folder: check `git log` and `git status` before editing.

**Versions:** `YYYY.MM.NN` = year, month, release number (NOT the day). `tools/release.py` checks this form. Next: 2026.12.36.

**Release:** `dist/SoCBuilder-Setup-2026.12.35.exe` (Windows, sha256 `8088e5099fcfbbb89baa18b8a4053d455d8b87f115c22d44e9b00ec975673926`), not installed by RICA. The newest Linux build is still `2026.12.31` (none of the Spec Studio work since). `release.py --no-linux` keeps the Linux tar; each build prunes the older Windows Setup.

**Done this session (in 2026.12.35)**
- Spec Studio panel: section list on the left with written marks, open existing spec from a list, Cancel, Esc.
- Spec: one "Design description" chapter (old `function` / `operation` / `blocks` files are still shown); per module text, block diagram and RTL logic together; `fsm` / `timing` figures (`spec_figures.py`); I/O table with IO Studio columns; leaf blocks show ports, registers and signals.
- Diagrams: `spec_logic.py`, `spec_wires.py` (dot = joined, hop = crossing, one track per net).
- `export dossier` and the GUI button use the spec layout (`design_dossier`); virtual / wrapper scopes keep the old one.
- `socbuilder spec edit IP` (`spec_editor.py`, no design needed); add / remove sections per spec (`sections:` in spec.yaml, text files kept).
- GUI: Spec Studio on right-click and Properties, preview, Insert FSM / timing, sections; New module RTL box is Monaco (`RtlEditor.tsx`), reserved words refused; reset value shown on the register.

**Tests:** full suite not run. `test_spec.py` + `test_spec_api.py` 13 passed; Edge `spec.spec.ts` passed on 2026.12.35, `schematic_edit.spec.ts` passed on 2026.12.34. Panel and drawings were not reviewed visually by RICA.

**Waiting on the user**
- Feedback on 2026.12.35: diagram readability, Spec Studio panel, the module editor.
- The user wants everything easy to use and "virualized" (read as visual; to confirm). Proposed first step, not yet agreed: table editing (registers, verification points); later visual text and diagram editing.
- Linux compile with 2026.12.31: did it finish, database size, memory, time to first screen.
- Repeated snapshots on unchanged open: need the `compiling:` line from `<project>/logs/socbuilder.log`.
- Slow flatten validation on the GPU: run `tools/why_full_validation.py` again after a rebuild.
- The GPU design cannot be shared: test on `showcase_soc` or copies; keep test designs few.

**Spec Studio: not done**
- SoC-level page; gate level (simplified first; real cells need netlist and libraries).
- Export / preview of an existing design without loading it (save facts and diagrams in `spec/IP/`).
- Drag-and-drop diagram editor; FSM extraction from RTL; automatic ECR history; AI-drafted text (needs an approved model).
- Monaco in the New IP RTL box; live compile errors in the module editor; section reordering in the UI.

**Browser tests on this machine:** copy `gui` to `%TEMP%\socbuilder-gui-build`; set `E2E_PYTHON`, `E2E_PYTHONPATH`, `E2E_DB` to `E2E_DB5`, `E2E_DB7` + `E2E_PROJECT7` in the SAME command that starts Playwright (the shell keeps nothing). Long commands: `Start-Process` and poll.

## State at the end of the last session
- Branch `HDL_BOX`, remote `origin` = https://github.com/a5108520/VLSI.git. Latest release code commit: `9217342` (pushed to `origin/HDL_BOX`).
- **Commits pushed to `origin/HDL_BOX` since `13002c6` (`2026.12.29`):**
  - `0f3dd30` — Update `docs/HANDOFF.md` with `2026.12.29` release artifacts and verification.
  - `1021d31` — Wave 4: VHDL `process_trees`, lazy logic indexing, streaming `.fecache`, CLI `edit` parity, Logic Detail LRU layout cache, `RemoteDialog` polish, and E2E verification.
  - `aa12840` — Wave 5: fast scoped validation (84x speedup), `COMB001`, `checks:` config, IO bulk-fill, Search/PathFinder/UI polish.
  - `5c7ef59` — Wave 6: huge-design performance overhaul (86x connectivity, 14x graph, fast schematic/logic layout, GZip, paginated tables).
  - `9217342` — Release `2026.12.30`: 84x scoped validation, 86x connectivity, fast big-schematic layout, VHDL `process_trees`, Waves 4–6 (`socrtl/__init__.py`, `pyproject.toml`, `CHANGELOG.md`).
- **Uncommitted local edits on `HDL_BOX` (Wave 1 large-design perf, 2026-12-28 — code-audited, awaiting `pytest`, `git commit`, and `git push origin HDL_BOX`):**
  - 11 modified files: `socrtl/frontends/slang/adapter.py`, `socrtl/services/interface_service/inference.py`, `socrtl/services/check_service/base.py`, `socrtl/services/check_service/checks.py`, `socrtl/model/normalizer/normalizer.py`, `socrtl/model/connectivity/builder.py`, `socrtl/services/query_service/service.py`, `socrtl/services/query_service/schematic.py`, `socrtl/services/search_service/__init__.py`, `socrtl/services/validation_service/scoped.py`, `socrtl/apps/api/app.py`.
  - Not yet tested/committed because shell commands cannot launch from the UNC CWD in the last session. See **Outstanding > E** below.
- Untracked: `.rica/`, `spec_studio_mockup.html`, `spec_studio_example.html` (never commit `.rica/` or `dist/`).
- Release `2026.12.30` built from `9217342` and verified in `dist/`:
  - `SoCBuilder-Setup-2026.12.30.exe`, **143.2 MB** (`143,239,828` bytes), sha256 `c4110514701253a4e928c8557909c7ddd2846a37b84e2b82d2710fe1ea4d2b7a` (`.sha256` verified; staged with `libghdl 6.1.0`, clean `build/`).
  - `SoCBuilder-2026.12.30-linux-x86_64.tar`, **372.6 MB / 355 MiB** (`372,592,640` bytes), sha256 `7e85be74c98e88a97cb078713a9ae97cb952d498c0092df9843c08a4b725bdf7` (`.sha256` verified; runtime `35193a55389a`, code `56208f63cb4b`, Qt 6.9.3, 93 libraries from 73 packages, 6 fonts).
    - Verified inside tar: `runtime.tar` has `yowasp-yosys` in `requirements.txt` and `wheels/yowasp_yosys-0.72.0.0.post1310-py3-none-any.whl`, `wheels/wasmtime-47.0.1-py3-none-manylinux1_x86_64.whl`; `code.tar.gz` has only the 10 fresh GUI assets (`index-Bbx4e2Cp.js` / `index-DaRIvohd.css`, `SourceView-BcFpQKX9.js`, `elk.bundled-DkX8Jqo9.js`) + `index.html` (11 files total, zero stale bundles).
  - Neither `2026.12.30` installer package has been installed/smoke-tested on a target machine yet.
- A schema 10 database does not open in older versions. Tell testers.

## Next feature: Spec Studio (agreed in discussion, not implemented)
- Goal: help engineers write specs for existing and new designs; diagrams should look hand-made (SoC / IP block diagram style).
- Start at IP level. Editable source in `spec/<ip>/` (one file per section). Exports go to `out/out_<what>_<date_time>/spec/`.
- Sections come from a versioned template (`text`, `generated`, `table`) with stable IDs; removed sections keep their content.
- Export through the dossier renderer: **Spec** (to read) or **Dossier** (spec plus change details, findings, hierarchy, filelist). `render_dossier` currently hard-codes its sections and takes a compiled model.
- ECRs: revision history in the spec; affected blocks marked `needs review`; a proposed ECR stays in its own document as `planned` until the RTL matches. Engineers need a way to assign an ECR to edits made outside SoC Builder.
- GUI: show the full default output folder and its source; allow a per-export override; never overwrite silently.
- Design for no-RTL use from step 1: blocks and ports are `planned` or `real`; `generated` sections can be filled by hand; create and export without a compiled design.
- Order: (1) spec for existing designs, (2) draft without RTL, (3) module shells and spec-vs-RTL comparison, (4) planned blocks in a diagram editor. Later: human-style auto diagrams, SoC page, logic / gate views, AI-drafted text (needs an approved model).
- Concept pictures, drawn by hand: `spec_studio_mockup.html` (four levels), `spec_studio_example.html` (IP-level spec).
- Step 1 design: `docs/SPEC_STUDIO_REQUIREMENTS.md` (draft, not yet reviewed with designers). No code yet.
- Defaults accepted for step 1: HTML only; registers as a hand-filled table; edit Markdown files first, GUI panel after.
- Still open: are the sections right for designers / RTL / DV, and which IP is the pilot.
- Done: dossier sections are now providers (`SECTION_PROVIDERS`, `DOSSIER_SECTIONS` in `dossier.py`). Dossier HTML for `soc_v1` (CLI, no schematic) is identical before and after apart from timestamps; `test_dossier.py` 7 passed. The full suite and the GUI export with a schematic were not run.
- Done: template loader and `socbuilder spec new` (`socrtl/services/spec_service.py`, `socrtl/apps/cli/spec.py`, README row). The spec is an implementation spec: function, operation, per-sub-block detailed design, registers, errors, verification points. `test_readme.py` and `test_dossier.py`: 135 passed. 
- Done: `socbuilder spec export` (`socrtl/services/spec_export.py`, `spec` added to output `KINDS`, README row) and `socrtl/tests/unit/test_spec.py`. `test_spec.py` + `test_output_runs.py` 5 passed; `test_readme.py` / `test_dossier.py` passed in the run before the test fix. Full suite not run.
- Not yet in `spec export`: block diagram, ECR history filled automatically, the Spec / Dossier mode choice.
- Done: `spec check` / `spec refresh`. `test_spec.py`, `test_readme.py`, `test_dossier.py`, `test_output_runs.py`: 144 passed. Full suite not run.
- Warning: `README.md` was found truncated (645 lines lost) after an editor-tool edit; restored from git plus the four `spec` rows. After editing a large file, check `git diff --numstat`.
- **Next step:** block diagram in `spec export`.

- GUI (Spec panel, **File > Specification...**): `gui/src/components/SpecPanel.tsx`, `socrtl/apps/api/spec_routes.py`; bundle rebuilt. `tsc --noEmit` passed; spec, API, README and dossier tests 143 passed. The panel has not been tried in a browser; vitest / Playwright and the full suite were not run.
- Possible next: panel text editing, human-style diagram. Done: spec and dossier restyled like a semiconductor reference manual (`_DOC_CSS`, `_MANUAL_CSS`); `test_spec.py`, `test_spec_api.py`, `test_dossier.py` 12 passed.

- Done: section text editing in the Spec panel (`GET /api/spec/sections`, `POST /api/spec/section`; refuses a file changed on disk). `tsc` and build passed; `test_spec_api.py`, `test_spec.py`, `test_readme.py` 136 passed. Not tried in a browser.
- Next: designer trial on one real block, then decide: diagram style or panel improvements.
## Who is doing what (read before editing: RICA and Gemini share this folder)
- **RICA has claimed level-by-level loading** (overlaps Wave 3 "lazy per-table load" and "lazy resolved edges" in section E: **Gemini, please do not start those**). Stage 1: block index written at compile, a loader for one level, used by hierarchy and schematic. Files: `socrtl/model/persistence/`, `socrtl/services/query_service/`, the hierarchy / schematic routes in `socrtl/apps/api/app.py`. Done so far: `query_service/level.py` (`level_model`: the data one schematic level needs) and `test_level_load.py` (same schematic as the full model at every showcase scope; expanded children not covered). The tool does not use it yet. Per-block rows are now written at save (`persistence/blocks.py`, table `snapshot_blocks`; 114 store / snapshot / compile / schematic tests passed). `blocks.load_level` reads one level from them; the schematic it gives equals the full load at every showcase scope (normal and detail, no expanded children, no waivers). Head counts for the first screen are saved too (`load_head_info`); 4 tests pass. Done: light view (`query_service/light.py`) serves summary / hierarchy / findings / graph / stale for the latest snapshot until something loads the design (fallback for older builds, waiver files, compile errors, expanded blocks, chosen older snapshots). 40k instances: under 1 s server time vs 44 s full load; save with blocks 56 s, 316 MB. Related tests: 278 passed, 2 cache failures then fixed (25 rerun: 24 passed); `test_readonly_open_does_not_upgrade...` also fails at `100cc0f` (help text), not from this work. Not tried in a browser.
- Measured: full load on a 130k-instance GPU 330 s / 205 GB. Prototype (`tools/proto_level_load.py`, not used by the tool), 40k instances: full load 52 s, top level only 0.01 s of row reads, matching the full load for instances / endpoints / edges.
- Gemini's Wave 1 (`100cc0f`) is committed and pushed: related tests 288 passed (not the full suite), so the "uncommitted" text above is out of date.
- Also pushed: `b367e6a` (scoped validation reports why it compiles the full chip; `tools/why_full_validation.py`, `tools/time_design_load.py`), `3931f39` (spec / dossier documentation layout).
- Open: the user's slow flatten on the GPU (waiting for the output of `why_full_validation.py`).

- 2026-12-28: release `2026.12.31` (Linux only) built and pushed (`e63f6f3`); not installed on a target yet. `gui/e2e/spec.spec.ts` (first screen + Spec panel on soc_v1, Edge): 1 passed against the source tree. Per-block save: 40k instances 11.5 s -> 44 s; peak memory stayed below the model-load peak (not a real compile measurement).

- Per-block save now groups one kind of data at a time (after release `2026.12.31`, not in it). 40k instances, one run: `save_blocks` 20.0 s -> 12.6 s, its own peak Python memory 132 -> 78 MB, same row count and stored bytes. So the block save is a small part of compile memory. RICA's view on section E: compact entity classes (Wave 3) is the most valuable item for the 205 GB load; prototype and measure first.

- Spec Studio (after release 2026.12.31): own block diagram (`spec_diagram.py`), draft specs with no RTL (`spec_draft.py`, CLI `spec new --draft` and the panel), table font fix. Spec / API / README / dossier tests 144 passed. Still to do: RTL logic diagrams, ECR history, (module shells from a draft are done: ``spec shells``, ``spec_shells.py``; ``test_spec.py`` + ``test_readme.py`` 138 passed), diagram editor, compact entity classes (measured 43% less for the five largest kinds, `tools/proto_compact.py`).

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

### Done on 2026-12-26 (release 2026.12.28)
- **Instance connectivity trace**: added `QueryService.instance_connectivity()` and `GET /api/instance/connectivity?path=<inst>&mode=resolved|direct` plus GUI *Connectivity* tab (`InstanceConnectivityView` in `Workbench.tsx`: peer filter chips, sortable port/net/from/to table, Resolved/Direct toggle, unconnected toggle, trace/jump actions, CSV export), wired into Schematic context menu, Properties, Connectivity dock panel, and Command Palette. Verified by `test_instance_connectivity.py` (**2/2**) and `gui/e2e/connectivity.spec.ts` (**1/1**).
- **Big-design search & hierarchy performance**:
  - `search_service`: memoized `where(region_id)` and `group_of(inst)`, `bisect`-accelerated `drivers()` with per-region caching and lazy evaluation, indexed candidate pruning for literal `name:` / `def:` / `scope:`, and skipping full hit dicts past `limit` (exact `total`, `truncated`, `groups`, `templates`).
  - Added server-side `GET /api/hierarchy/search` and updated `HierarchyTree.tsx` to debounce and query the server instead of downloading `depth=64`.
  - Pre-indexed per-instance active finding counts (`inst_issues`) in `waiver_view` (`app.py`) for O(1) `/api/instance`, and indexed `_edges_by_binding` in `QueryService.get_port_binding`.
  - Verified by `test_search_perf.py` (on 2-GPU `gen_real`, **2/2**), `test_search.py` (**7/7**), `test_patterns.py` (**6/6**).
- **Linux equivalence check (`yowasp-yosys`)**: added `yowasp-yosys>=0.71` to `server_deploy.REQUIREMENTS` (pulls `yowasp-yosys` + `wasmtime` `manylinux1_x86_64`), added stale-pack detection in `tools/build_linux.py` (`expected_requirements()` / `runtime_requirements()`), updated `equiv_service.py` message, and added unit test in `test_linux_gui.py` (**13/13**).
- **Problems Waivers panel (D1)**: added *Waivers (N)* button and collapsible drawer in `Workbench.tsx`, `addWaiverFile` in `api.ts`, `files?`/`added?` in `types.ts`, `wcache.clear()` under lock in `app.py` (`test_waivers_report.py` **9/9**), and E2E test in `problems.spec.ts` (**3/3**).
- **Build & test fixes**: cleaned leftover `dist/release-run*` logs and stale repo `build/` directory (A8); `tools/build_windows.py` wipes `ROOT / "build"` before `pip wheel`; `test_linux_gui.py` uses `_working_bash()`; added mixed SV/VHDL `process_trees` + `/api/logic` test in `test_mixed_soc.py` (**11/11**).
- **GUI & tests**: rebuilt GUI bundle (`index-BDC_yRfl.js` / `index-BL1z69Ay.css`), `tsc --noEmit` (0 errors), `vitest` (**40/40**), `test_readme.py` + `test_schemas.py` (**passed**). Playwright verified: `acceptance` (9/9), `connectivity` (1/1), `dialogs` (6/6), `filelist_vars` (2/2), `logic` (2/2), `logic_trace` (2/2), `logic_functional` (3/3), `pins` (6/6), `problems` (3/3), `schematic_edit` (7/7), `workflows` (10/11; pre-existing strict-mode selector on `workflows.spec.ts:341` `locator('[data-testid^=hist-]').first().locator('[data-testid^=revert-]')`).

### Done on 2026-12-27 (Waves 1–3 + Priority 3 + Release 2026.12.29 — committed and pushed)
- **Wave 1 (`cb7fde7`)**:
  - Backend scale/correctness: read-only `SnapshotStore` mode (`read_only=True`, `ensure_writable()`), `logic_service` cache/index pruning & `region_table`, `QueryService` trace/path options (`stop_at_ff`, `ignore_clk_rst`, `src_bits`, `dst_bits`, `TraceNode.port_direction`), `waiver_service` CRUD/prune (`remove_waiver`, `update_waiver`, `prune_stale`, `file`/`file_index`), `SnapshotDiff` 5-tuple findings + `instance_parameters_changed`, `can_reapply` + change-set trace, cancellable `equiv_service.check`, `export_service` `path_style`/`new_variables`/`apply_variables`, and `CONN001`/`CONN005` SV blackbox `INOUT` guard.
  - Leaf GUI UX upgrades across `HierarchyTree`, `ConnectivityPanel`, `SetsPanel`, `SourceView`, `Welcome`, `LogicView`, `TraceSchematic`, `EquivBox`, and `Schematic` (Alt-gated drag-to-move).
  - Verified: `py_compile` (21/21), `tsc --noEmit` (0 errors), `vitest` (5 files, **40/40**), targeted `pytest` (32 files: **335 passed, 2 skipped, 0 failed**; re-run `test_blackbox.py` + `test_checks.py`: **30/30**).
- **Wave 2 (`47ded6c`)**:
  - Backend API & CLI (`app.py`, `main.py`, `export.py`, `README.md`, `test_wave2_api.py`): read-only `SnapshotStore` opens + HTTP 409 `StoreError` handler, `logic_service` cache pruning on snapshot clean/switch, waiver CRUD/prune/file-remove endpoints, `DELETE /api/bulk_selections/{name}`, `GET /api/trace` (`stop_at_ff`, `ignore_clk_rst`, `bits`) & `GET /api/path` (`src_bits`, `dst_bits`), expanded `GET /api/snapshots/diff` (`instance_parameters_changed`, `endpoints_changed`, `edges_added`/`removed`, `totals`/`truncated`, 5-tuple findings), `can_reapply` redo after pruned snapshot, async non-blocking equivalence (`POST /api/equiv/start`, `GET /api/equiv/progress`, `POST /api/equiv/cancel`), `path_style`/variables forwarding on export + `VariableForm.text` fix, and CLI `StoreError` handling + `app --db`.
  - GUI integration & rebuilt bundle (`App.tsx`, `api.ts`, `types.ts`, `Workbench.tsx`, `Properties.tsx`, `BottomPanel.tsx`, `TraceSchematic.tsx`, `SearchDialog.tsx`, `ExportWorkspace.tsx`, `ChangeSet.tsx`, `theme.css`, `restructure.spec.ts`, `socrtl/apps/api/static` -> `index-Dt1bdvTM.js` / `index-CTCYrzc_.css`): wired all Wave 1 props, scope back/forward history, multi-step redo, trace highlight clear (`Esc`/button/close), dirty RTL tab badges, draggable split-editor divider, debounced `CommandPalette` quick-open search, `InstanceConnectivityView` bit ranges & clk/rst/DFT filters, `ProblemsView` waiver CRUD/prune/`until`/target file, `SnapshotDiffView` filter/CSV/clickable rows, inline `Trace` controls (`Dir`/`Mode`/`Depth`/`Bits`/`stop at FF`/`ignore clk/rst`/CSV), `ExportWorkspace` `FILES` path style + `Write filelist`, and `TraceSchematic` `fitView` for normal traces (`<=80` nodes) + compact `.trace-controls` layout so instance headers remain clickable.
  - Verified: `py_compile` (passed), targeted `pytest` (**165 passed, 0 failed** across 7 files including 10 new tests in `test_wave2_api.py`, plus `test_export.py`), `tsc --noEmit` (0 errors), `vitest` (5 files, **40/40 passed**), Playwright E2E across 12 specs (**47/47 passed, 0 failed**: `acceptance` 9/9, `connectivity` 1/1, `dialogs` 6/6, `filelist_vars` 2/2, `logic` 2/2, `logic_functional` 3/3, `logic_trace` 2/2, `pins` 6/6, `problems` 3/3, `restructure` 5/5, `schematic_edit` 7/7, `trace_expand` 1/1).
- **Wave 3 (local HEAD)**:
  - **IP & Waivers on-app disk browser (`browse-ui`)**: added `GET /api/fs/browse` (`local_only`, `mode=dir|file`, `exts`, `~` expansion, shallow `ip.yaml`/`project.yaml`/catalog hints) and `idempotent` option on `POST /api/waivers/files` (`app.py`); new reusable `PathBrowser.tsx` modal wired into `IpPanel.tsx` (`+ Catalog...`, `NewIpWizard` catalog/RTL file browse) and `Workbench.tsx` (`ProblemsView`/Waivers `Browse file...` / `Attach file...` and `FindingDetail` target file browse); rebuilt GUI bundle (`index-CSxUbv0z.js` / `index-BRT7b54w.css`). Added `test_browse_ip_waivers.py` + `gui/src/pathBrowser.test.ts` (`tsc --noEmit` 0 errors, `vitest` 6 files **43/43**).
  - **SV restructuring expressions & slices (`flatten-fixer`)**: added SV expression tokenizer + constant/slice folding + split-slice bus ports in `boundary.py`, wired `parent_binds`/`pin_rewrites` across `restructure.py` and `restructure2.py`, fixed `plan_flatten_instance` and `plan_move_instance_out` for concatenations (input/output/inout), outer expressions, 2-pass constant slice folding + proxy net fallback, multi-dim & indexed part-selects, pure-constant pass-through, implicit `.sig` connections, and resolved `localparam`s, and wired `expr_ports` + `inout` verification in `verify.py`. Added `test_restructure_flatten_expr.py` (9) + `test_restructure_sv_patterns.py` (7).
  - **Big-design validation, workspace, diff & search perf (`perf-validator`)**: added in-memory `CompilationManager(None).compile_project(..., persist=False)` path so `validate_plan(store=None)` skips throwaway SQLite serialization/compression and `record_inputs()` I/O (`0.565s -> 0.000s` on 5k-inst model); directory-linked clean subdirectories (symlinks / Windows NTFS junctions, including `+incdir+.` subtrees and clean IP dirs) + `_WorkspaceProject.rel()` lexical path preservation + `_remap_export_paths()` in `workspace.py`/`manager.py` (**32x faster** vs `copy2`, **8.1x faster** vs hardlink `copytree` on 1,000 files); single-pass `diff_snapshots()` (**1.39x faster**, `0.166s` on 5k insts / 20k eps); O(A log P) prefix-max-end `drivers()` (**262x faster** on 2k procs / 4k assigns) and zero-disk-read `template_members()` in `search_service`. Added `test_validation_perf.py` (7).
  - **Wave 3 verified**: combined cross-check `pytest` across 9 files (`test_restructure_flatten_expr`, `test_restructure_sv_patterns`, `test_restructure`, `test_restructure2`, `test_move_out`, `test_browse_ip_waivers`, `test_waivers_report`, `test_wave2_api`, `test_validation_perf`) -> **71 passed, 0 failed**; plus validation/compile/search/review/add_ip suite -> **62 passed, 0 failed**; `vitest` **43/43 passed**.
- **Priority 3 (`7bb08b0`) & Release `2026.12.29` (`13002c6`)**:
  - **CLI parity (`socrtl/apps/cli/main.py`)**: added `connectivity <instance>` (`--direction all|in|out|inout`, `--mode resolved|direct`, `--limit`, `--csv <path>`, `--json`), `logic <target>` (instance or endpoint driving cones & process trees, `--max-ops`, `--only`, `--skip`, `--json`), `blackbox` (`list`, `add <module>... [--missing-file]`, `remove <module>...`, supporting both managed and hand-written `project.yaml` blocks), and `waivers` (`waivers` listing, `add-file <path> [--idempotent]`, `remove-file <path>`, `remove <index>`, `prune [--dry-run]`).
  - **Desktop `SOCBUILDER_DB` support (`socrtl/apps/desktop.py`)**: added `project_db(project)` honoring `$SOCBUILDER_DB` and updated `run_app()` to use it directly (both `--no-window` and window mode, keeping browser/Qt profiles in `app_home()` and skipping running-server handoff when `$SOCBUILDER_DB` is set).
  - **Playwright selector fix (`gui/e2e/workflows.spec.ts`)**: narrowed `[data-testid^=hist-]` (which matched outer `hist-list` container holding 6 revert buttons) to `.sc-row[data-testid^=hist-]` on lines 319 and 342.
  - **Documentation updates (`README.md`, `docs/SOC_BUILDER.md`, `socrtl/guides/*.md`)**: documented Waves 1–3 and Priority 3 features, fixed stale claims, preserved `tar -xvf` wording.
  - **Priority 3 verified**: `py_compile` passed; `pytest` across `test_cli_parity.py` (6), `test_cli.py`, `test_cli_query.py`, `test_desktop_app.py`, `test_readme.py` (122) -> **168 passed, 0 failed**; plus `test_linux_gui.py` -> **13 passed, 0 failed** (total **181 passed, 0 failed**).

- **Wave 4 (committed on `HDL_BOX`)**:
  - **VHDL `process_trees` + lazy Logic Detail indexing + SV `casez`/`casex` + streaming `.fecache` + CLI `edit` parity (`logic-vhdl-scale`)**:
    - Lazy per-instance `bisect` prefix-slicing (`_InstScope`) in `socrtl/services/logic_service/builder.py` and lazy `region_table` in `service.py` (no upfront full-chip scan).
    - VHDL `process_trees` export in `socrtl/frontends/ghdl/adapter.py`: synthesizable clocked `process(...)` (rising/falling edge, async/sync reset, enable) and combinational `if`/`elsif`/`case` (including multi-choice `when`) emit real operators, with opaque `Op.PROCESS` fallback for unsupported constructs.
    - SV `casez` / `casex` / non-range `case ... inside` decomposed into `Op.MUX` + `Op.WEQ` (`==?`) chains in `logic_service/builder.py`.
    - Element-wise streaming gzip I/O in `socrtl/services/compilation_service/inputs.py` (`cache_put` / `cache_get`).
    - CLI `edit` parity in `socrtl/apps/cli/edit.py` + `README.md`: `create-module`, `clone-instance`, `set-top`, `wrap-top`, and `add-ip --leave-open`.
    - Verified: `py_compile` passed; `pytest` across `test_logic_vhdl_scale.py` (6 new), `test_process_trees.py`, `test_logic_builder.py`, `test_logic_api.py`, `test_mixed_soc.py`, `test_readme.py` -> **170 passed, 0 failed**.
  - **GUI polish, Logic Detail LRU layout cache, `RemoteDialog` Cancel/VHDL warning, `TEST_CHECKLIST.md`, and remaining E2E verification (`e2e-and-polish`)**:
    - Added bounded 24-entry LRU geometry cache (`layoutLogic`, `logicLayoutKey`, `clearLogicLayoutCache`, `logicLayoutCacheStats`) in `gui/src/logicLayout.ts` keyed by graph structure signature + layout options, returning defensive copies on hit without re-running ELK; added `gui/src/logicLayout.test.ts` (3 tests).
    - Wired `AbortSignal` support in `gui/src/api.ts` (`post`, `remoteConnect`, `remoteCheck`) and `AbortController` cancellation in `gui/src/components/RemoteDialog.tsx` (`rm-cancel` aborts in-flight SSH connect / URL check, closes active tunnel, resets busy state cleanly; `vhdl === "unavailable"` warning banner `rm-vhdl-warn` verified in browser).
    - Added user test checklist at `docs/TEST_CHECKLIST.md` formatted for both IDE Markdown Preview (`- ☐`, `> **Important:**`) and GitHub.
    - Rebuilt GUI bundle (`index-CqoNDc5S.js` / `index-BRT7b54w.css`, mirrored to `socrtl/apps/api/static`): `tsc --noEmit` (0 errors), `vitest` (7 files, **46/46 passed**).
    - Updated 3 E2E specs for intentional Wave 1–3 UI changes (`export.spec.ts` multi-target checkboxes, `recipes.spec.ts` inline `rc-queue-modal` form, `workflows.spec.ts` hover `.sc-row` to reveal `.sc-act` Revert button) and added Cancel + VHDL warning test to `remote.spec.ts`.
    - Verified Playwright across all **15 remaining specs (37/37 passed, 0 failed)**: `app` (3/3), `connect` (1/1), `editor` (4/4), `export` (1/1), `fanout` (1/1), `interfaces` (1/1), `iostudio` (3/3), `ip` (2/2), `logic` (2/2), `problems_compile` (1/1), `recipes` (2/2), `remote` (2/2), `snapshots` (1/1), `workflows` (11/11), `workspace` (2/2).

- **Wave 5 + `fast-validate` (committed on `HDL_BOX`)**:
  - **Fast Planning & Scoped Validation (`fast-validate`)**:
    - Replaced eager full-chip dict builds in `PlanContext` (`context.py`, `restructure2.py`) with O(log N) bisect-backed `_SortedIdMapping` views + targeted helpers (`conns_of`, `children_of`, `scope_taken`, `hier_refs_into`, fast `editable`) -> **20x faster** on 50k insts / 500k exprs (`683.6ms -> 34.15ms`).
    - Added `for_validation=True` light compile mode (`requests.py`, `slang/adapter.py`, `ghdl/adapter.py`, `manager.py`, `pipeline.py`) skipping unused `process_trees`/`def_syntax`/`references` during validation (**2.06x faster** on `gen_real --gpus 2`, identical `snapshot_id`/findings). Confirmed `pyslang` holds the GIL during `getSemanticDiagnostics()`.
    - Added sound automatic local-scope validation (`socrtl/services/validation_service/scoped.py`, `validate_plan(..., scope="auto"|"full")`, `ValidationResult.validation_scope` & `validation_seconds`, `POST /api/edit/plan` `validation_scope` param, synced `transformation.schema.json`) with exact port-interface child stubs and automatic fallback to full-chip on any external/stubbing error -> **84.5x faster** on 2,011-instance PowerVR-style SoC (`8.972s -> 0.106s` for `flatten_instance`). Verified by `test_fast_validate.py` (**6/6**) + restructure/validation suite (**64/64**, total **70/70**).
  - **Backend Review Improvements (`wave5-backend`)**:
    - Added sound **`COMB001`** (`category="combinational"`, `Severity.ERROR`) combinational-loop check in `check_service/checks.py` + `explain.py` using iterative Tarjan SCC + bit-slice-aware `(ep, rng)` DFS over purely combinational edges (excluding `always_ff`/plain `always`/`always_latch`/bidirectional ports and disjoint bus slices).
    - Added optional per-check config in `project.yaml` (`checks: { disable: [...], severity: { ... } }`) in `project.schema.json`, `project_service/models.py`, `loader.py`, and `check_service/runner.py` (100% backwards-compatible when absent).
    - Added single-request **`POST /api/io/bulk-fill`** alongside existing `DELETE /api/io/state?module=<module>` in `app.py`.
    - Added **`loads:`** / **`drivers:`** numeric range predicates (and negations) + `paths_truncated` + uncapped **`POST /api/search/group-paths`** in `search_service/__init__.py` and `app.py`.
    - Added `mode="resolved"|"direct"`, `max_depth`, and `max_paths` (Yen's K-shortest simple paths) on `QueryService.get_connection_path` / `get_connection_paths` / `find_paths` and `GET /api/path` + `GET /api/paths`.
    - Updated `equiv_service.py` `stub_for` to safely flatten fixed-size integral unpacked array ports for Yosys `read_slang` blackboxing (verified both `EQUIVALENT` refactor proof and `NOT PROVEN` bug catch), while keeping clean refusal for unsupported interface/ref ports.
    - Verified by `test_wave5_backend.py` (**9/9**) + `test_checks`, `test_search`, `test_schemas`, `test_project_service`, `test_readme`, `test_wave2_api`, `test_query_service`, `test_iostudio`, `test_equiv` (**278/278 passed, 0 failed**).
  - **GUI Workbench, Triage, ECO UX & Fast-Validate Polish (`wave5-gui`, plus `IoStudio.tsx` draft-race fix)**:
    - Responsive `.menubar` breakpoints (`<=1500px`/`1360px`/`1280px`), editor tab strip middle-click close / right-click context menu / overflow dropdown, consistent `readOnly={viewingOld}` across IP/History/Connect/ChangeSet/Search.
    - `ProblemsView` structured Check ID / Category / Scope filters, Bulk waive filtered, and filtered CSV export; `PathFinder` mode/depth/K-paths controls, autocomplete, Open in Trace schematic, and CSV export; `SearchDialog` rich metadata, uncapped group-all fetch, query history, and `SetsPanel` Open/CSV/Delete.
    - `ChangeSet` Move down (`↓`), `IpAddDialog` parent-scope signal autocomplete, `IoStudio` wired Start Over (`DELETE /api/io/state`), single-request All empty -> `-` (`POST /api/io/bulk-fill`), `HeaderFilter` outside-click dismiss, and `HierarchyTab` `resetNext` race fix on fast edits; `ConnectPanel` `Fast local scope` badge + `Run full-chip validation` (`btn-validate-full`) button.
    - Rebuilt GUI bundle (`index-DH8COo0E.js` / `index-eZSKbdwS.css`, mirrored to `socrtl/apps/api/static`): `tsc --noEmit` (0 errors), `vitest` (7 files, **46/46 passed**), Playwright targeted smoke check across 6 specs (**33/33 passed, 0 failed**: `acceptance` 9/9, `iostudio` 3/3, `ip` 2/2, `problems` 3/3, `restructure` 5/5, `workflows` 11/11).
    - Updated `docs/TEST_CHECKLIST.md` for `2026.12.30`.

- **Wave 6: Huge-Design Performance Overhaul (backend + frontend, committed on `HDL_BOX`)**:
  - **Backend (`service.py`, `schematic.py`, `graph.py`, `store.py`, `app.py`, `test_huge_perf.py`)**:
    - `instance_connectivity`: added `max_peers_per_port=200` (`0`=unlimited), `max_rows=2000` (`0`=unlimited), `ignore_clk_rst=False`, `truncated_ports` / `rows_truncated` / `skipped_clk_rst`, eliminated per-pop `_next_edges` & O(fanout) pass-through list allocations, added 64-entry thread-safe LRU cache -> **86.3x faster** on 5,000-load clk/rst net (`198.5ms -> 2.3ms`, `ignore_clk_rst=True` `0.1ms`, LRU hit `0.005ms`) and **22.4x faster** on `gen_real --gpus 2` (`329.8ms -> 14.7ms`).
    - `SnapshotStore.load()` / `save()` (schema v10 unchanged): single-SQL `_load_packed`, parallel GIL-free `zlib.decompress`, `pydantic_core.from_json` + specialized fast `model_construct` flat-entity loader, `DesignModel.model_construct(...)`, pipelined `save()`, and safe SQLite pragmas (`cache_size=-65536`, `temp_store=MEMORY`, read-only `query_only=ON`, local-fixed-disk-only `mmap_size=256MB` guarded against UNC/SMB via `GetDriveTypeW`) -> warm `load()` **1.27x faster** (`421.3ms -> 331.9ms`, 100% field/type equality verified), `save()` **1.18x faster** (`1134.2ms -> 957.8ms`).
    - `QueryService.__init__`, `Graph`, & `scope_graph`: lazy full-chip indexes (`_ep`, `_ep_by_id`, `_ep_by_inst`, `_summary`, `_conn`, `_expr`) + lazy sibling sort (**5.5x faster** `QueryService.__init__`: `19.4ms -> 3.5ms`); optimized `Graph.__post_init__` with GC pause & local bindings (**13.9x faster** on `real_g2`: `259.2ms -> 18.7ms`); eliminated O(E²) `kinds` scan, O(N²) `seen` rebuild, and full-chip `kids_of`/`port_order` scans in `schematic.py` (**2.5x** cold grouped, **4.9x** warm wide detail `179.4ms -> 36.4ms`).
    - API `GZipMiddleware(minimum_size=1024)` (>60% payload reduction on `/api/instance/connectivity`, `/api/findings`, `/api/graph`) + bounded 64-entry-per-snapshot `/api/graph` JSON response cache evicted on snapshot prune/clear (<1ms server hit).
    - Verified: `py_compile` (6/6) + `pytest` across 11 suites -> **282/282 passed, 0 failed**.
  - **Frontend (`layout.ts`, `logicLayout.ts`, `layout.test.ts`, `Schematic.tsx`, `Workbench.tsx`, `api.ts`, `types.ts`, `theme.css`, rebuilt `socrtl/apps/api/static/` -> `index-Bbx4e2Cp.js` / `index-DaRIvohd.css`)**:
    - 32-entry bounded ELK LRU geometry cache (`layoutGraph` & `layoutDetail`), stale ELK Web Worker cancellation (`cancelElkLayout` / `AbortSignal`), adaptive fast ELK tuning (`41..150` nodes / `121..500` edges), and pure-JS instant topological layered layout (`fastLayeredLayout` above `150` nodes or `500` edges; `fastLogicGeometry` above `400` nodes in `logicLayout.ts`) with `Fast layout · Xms` chip + `Full ELK layout` override button (`forceElk`).
    - Wired `instance_connectivity` caps & truncation banner (`Hide Clk/Rst` / `Load all rows`), paginated 200-row tables with `Show +500/+200` & `Show all` in Connectivity, Problems, and Snapshot Diff, and `onlyRenderVisibleElements` for `>600` elements in `Schematic.tsx`.
    - Verified: `tsc --noEmit` (0 errors), `vitest` (8 files, **53/53 passed**, 300-node/1000-edge & 450-node logic benchmarks in 63ms total), Playwright 3-spec smoke check (**13/13 passed**: `acceptance` 9/9, `connectivity` 1/1, `problems` 3/3).

### Test status
- Last full unit run (before the 2026-12-23 and 2026-12-26 fixes): 1163 passed, 5 failed, 2 skipped.
  - 2 in `test_schemas` and 1 in `test_readme` were fixed and re-run (116 passed).
  - 2 in `test_linux_gui` are now fixed (**12/12 passed**).
  - `test_mixed_soc.py` (**11/11 passed**) and `test_waivers_report.py` (**9/9 passed**).
- The full unit suite (~44 min) has NOT been re-run since those fixes.

## Outstanding

### A. Release and verification (do first)
1. Install and launch the `2026.12.30` Windows Setup (`dist/SoCBuilder-Setup-2026.12.30.exe`) and Linux tar (`dist/SoCBuilder-2026.12.30-linux-x86_64.tar`) on target machines (smoke test). `tools/release.py` now auto-prunes old `dist/` builds after a new build succeeds (`6328fca`). See `docs/TEST_CHECKLIST.md`.
2. Re-run the full unit suite in the background, without `-x` (~44 min).
3. Remaining Playwright spec not yet re-run: `engineer.spec.ts` (all 25 other specs in `gui/e2e/` passed in Waves 2 & 4).
4. Test the 500 and 1000 node guards in a browser. Test the Functional and Trace views on the user's own RTL shape (`done_o`, `hdr_nonzero`); the browser tests so far used `soc_v1`.
5. Compare visually with the user's mockup. Only one screenshot has been seen.

### B. Logic Detail: remaining gaps
- VHDL: `process_trees` now covers synthesizable clocked/combinational `process(...)` blocks, but generics, arrays of vectors, and mixed-language bindings are not fully handled yet.
- Still dashed or opaque: blocking and compound assignments (`+=`) in clocked blocks, latches, range `case ... inside`, loops and calls, struct/array selects, part-signal register targets.
- Layout speed: bounded LRU layout caching, `elk-fast` (>150 nodes), and `fastLogicGeometry` (>400 nodes) are now in place, leaving incremental layout (lay out only newly expanded nodes, keep existing positions) as the remaining layout enhancement for large expansions. (Prior unoptimized ELK timings on a synthetic dense graph: about 0.5 s at 200 operators, 3 to 4 s at 500, 27 to 48 s at 1000.)
- Also missing: the 3-dependency-level limit, server-side cancel and progress, viewport culling below 400 nodes.
- One unified trace at all three levels (including Abstract), expanding a single operator inside Detailed, RTL-to-schematic cross-probing.
- Functional categories are coarse (no separate address-decode, priority or control logic).
- Missing tests: parameterized modules, VHDL generics, arrays of vectors, combinational loops, multiple drivers, large logic cones.
- Performance numbers exist only for the generated 1619-instance design. Not measured: browser render time, pan/zoom FPS, designs of 100k+ instances.

### C. Carried over from the 2026-12-21 handoff (status not re-checked since)
1. Never seen rendered: toolbar layout (fine at 1600 px, wraps at 1200 px), Change set colours, Redo, Review RTL diff dialog, the RTL boxes, and the new Waivers panel in Problems.
2. Toolbar groups from the mockup still missing: Pan tool, Place menu, Structure menu (the old Clone / Wrap / New module / Add IP / Build buttons remain), Bus tool. Select and Wire are gone by decision.
3. Redo re-applies the same change set via `api.apply` after Undo and is only kept in memory (lost on reload). Untested.
4. No test for the New module RTL box (`create_module` body from the GUI).
5. Add to Change set is only offered where plans go through `usePlan`.

### D. Optional future enhancements (scale, remote & ECO)
- Lazy per-table `SnapshotStore.load()` for CLI commands on multi-GB DBs (detailed in **E > Wave 3** below).
- VHDL interactive blackboxing (`manager.py` / `desktop.py` missing-entity workflow matching SystemVerilog).
- Remote SSH interactive server-before-compile startup + dedicated LSF/farm launch command field in `RemoteDialog.tsx`.
- Direct "Add to Change set" before running preview/validation across all edit dialogs (`ConnectPanel`, `Dialogs`, `IpPanel`, `SearchDialog`, `SourceView`).

### E. Large-design performance — remaining waves (2026-12-28)

#### Pending commit & test — Wave 1 (implemented locally, uncommitted)
Code-audited across all 11 files (caught and fixed parameterized `width == 1` check in `inference.py` and `s is not None` guard in `CONN004`/`CONN009`):
- `socrtl/frontends/slang/adapter.py`: per-definition `_seen_refs` cache (initialized in `export_model()`, cleared in `finally`) for O(1) dedup in `_refs_from_node` / `_refs_from_expr`.
- `socrtl/services/interface_service/inference.py`: pre-sorted `_SORTED_MEMBERS` cache + per-`(definition_id, frozenset(claimed))` `_infer_template` cache, keeping per-instance `ep.width == 1` and `width_parameters`.
- `socrtl/services/check_service/base.py`: restricted `CheckContext.operands` collection/sorting to implicit `CAST` expressions (`cast_ids`); replaced `setdefault` in tight loops with `get` / `if lst is None`.
- `socrtl/services/check_service/checks.py`: `s is not None and s.in_edges < 2` fast-skip in `CONN004`/`CONN009`, `kind == "CAST"` / `implicit` / `owner_id` pre-check in `CONN012`, and `proc_max_ends` prefix-max early-exit in `COMB001` `_is_always_comb`.
- `socrtl/model/normalizer/normalizer.py` & `socrtl/model/connectivity/builder.py`: switched 12 high-cardinality entity construction sites to `model_construct(...)` with all fields explicitly populated in exact normalized types; avoided throwaway allocations on duplicate keys.
- `socrtl/services/query_service/service.py`: added read-only accessors (`inst_by_path`, `children_map`, `ep_by_id_map`, `ep_by_inst_map`); `_sorted_children` replaces lists atomically under `_idx_lock`.
- `socrtl/services/query_service/schematic.py`: decoupled structural `_Index` from `check_findings` (keyed by `snapshot_id`, capped at 2, reuses `QueryService` maps), cached `_FindingOverlay` separately with strong tuple refs, added `prune_schematic_index(keep)`, and added optional `active_findings` / `query_service` kwargs to `scope_graph(...)`.
- `socrtl/services/search_service/__init__.py`: wrapped `_Ctx.__init__` and lazy index builders in `gc_pause.paused()`, replaced `setdefault` in tight loops, and converted `conn`, `regions`, `isyn`, `summary` to lazy `@property` accessors.
- `socrtl/services/validation_service/scoped.py`: scoped `ep_by_path`, `params_by_def`, `ports_by_def`, and `dsyntax_by_def` to `sub_inst_ids` / `sub_def_ids` instead of scanning the full chip.
- `socrtl/apps/api/app.py`: wired `prune_schematic_index(keep)` into `prune_search()`, updated `GET /api/graph` to pass `q.model` with `active_findings=wv["applied"].active` and `query_service=q` (keying `gkey` on `id(act_findings)`), parallelized `os.stat` in `_stale_scan` (`ThreadPoolExecutor(max_workers=8)` for `>200` files), and added a 10 s backoff in `GET /api/stale` for `>500` files.

Verify, commit, and push from a Linux terminal or mapped Windows drive:
```bash
pytest socrtl/tests/unit/
git add socrtl/frontends/slang/adapter.py socrtl/services/interface_service/inference.py socrtl/services/check_service/base.py socrtl/services/check_service/checks.py socrtl/model/normalizer/normalizer.py socrtl/model/connectivity/builder.py socrtl/services/query_service/service.py socrtl/services/query_service/schematic.py socrtl/services/search_service/__init__.py socrtl/services/validation_service/scoped.py socrtl/apps/api/app.py
git commit -m "perf: Wave 1 large-design optimizations (compile, checks, indexing, stale scan)"
git push origin HDL_BOX
```

#### Wave 2 — Findings API pagination & GUI responsiveness (next up)
Deferred due to session quota (Claude 5.5 returned `429 Third-party quota reached`; Gemini kept above reserve):
- **Backend (`socrtl/apps/api/app.py`):**
  - In `waiver_view()`, cache `by_check` (`[{check_id, title, severity, active, waived}]`) and pre-sorted `(finding, waiver)` rows + serialized dicts (including compile error rows when `status != OK`).
  - Keep `GET /api/findings` 100% backward-compatible.
  - Add `GET /api/findings/summary` returning `{total, active, waived, issues, by_check, inst_issues}` (using active severities + compile errors).
  - Add `GET /api/findings/page` (`offset`, `limit` 1..2000 default 200, `severity`, `instance`, `check`, `q` using `socrtl.services.pattern.compile_pattern(q, "substring")`, `waived`, `snapshot`) returning `{total, filtered, active_total, waived_total, offset, limit, items}`.
- **Frontend (`gui/src/api.ts`, `gui/src/App.tsx`, `gui/src/components/Workbench.tsx`, `gui/src/components/HierarchyTree.tsx`):**
  - Add `FindingsSummary`, `FindingsPage`, `findingsSummary()`, and `findingsPage(opts)` in `api.ts`.
  - Switch `App.tsx` startup/reload/snapshot-switch from full `api.findings()` download + JS `issuesByPath` rollup to `api.findingsSummary()`.
  - Update `onIssues(path)` in `App.tsx` to fetch the first active finding via `api.findingsPage({ instance: path, waived: false, limit: 1 })`.
  - Update `OverviewView` to consume `findingsSummary.by_check` (with optional `findings` fallback), and `ProblemsView` to fetch paginated rows via `api.findingsPage(...)` (debounced filter ~150 ms, Load more / page controls, request sequence guard, preserve all `data-testid`s and waiver drawer actions).
  - Add fixed-row-height scroll virtualization inside `.tree-body` in `HierarchyTree.tsx` when `visibleNodes.length > 150` (overscan 20 rows, top/bottom spacers, preserve keyboard nav/scroll/context menus/`data-testid`s).
  - Back off `/api/stale` polling in `App.tsx`: pause while `document.hidden`, re-poll on `visibilitychange`, and use `15000` ms when `(summary?.counts?.instances ?? 0) > 2000` (keep `4000` ms for small designs).
- **Verify:** Rebuild GUI bundle (`robocopy` to `%TEMP%\socbuilder-gui-build`, `npx tsc --noEmit`, `npm run build`, mirror back to `socrtl/apps/api/static`), run `vitest`, and run Playwright (`problems.spec.ts`, `acceptance.spec.ts`).

#### Wave 3 — Deep architectural scale (100k+ instances; benchmark on `gen_big.py` / `gen_real.py`)
- **Lazy per-table `SnapshotStore.load()` (`snapshot_chunks` / `load_tables()`):** load core hierarchy/definitions/ports/endpoints/hierarchical edges/summaries/findings/interfaces on open; defer `expressions`, `expression_operands`, `process_trees`, `resolved_edges`, `instance_syntax`, and `references` until Logic Detail, RTL navigation, or edit planning needs them.
- **Hot entity classes (`socrtl/model/schema/entities.py`):** replace Pydantic `BaseModel` with `@dataclass(slots=True, frozen=True)` or `msgspec.Struct` for the 6 highest-cardinality tables (`Endpoint`, `ConnectivityEdge`, `Expression`, `ExpressionOperand`, `PortConnection`, `EndpointConnectivitySummary`) — expected 3–5x RAM reduction and 5–10x faster load/save/normalize.
- **Lazy `resolved_edges` (`normalizer.py` / `graph.py`):** stop eagerly materializing chip-wide `resolved_edges` via `build_resolved_edges()`; resolve on demand via `Graph.downstream()` / `upstream()` (or cap high-fanout nets).
- **Edit/recompile loop:** add optional batch-apply / deferred full recompile, or keep a persistent in-memory Slang `SyntaxTree` cache keyed by `(path, mtime, size)` inside the server process so unchanged SV files skip re-parsing on recompile.

#### Immediate operational tips (no code changes)
- Keep `SOCBUILDER_DB` on a local SSD/NVMe (never SMB/NFS), and run on a Linux host close to RTL storage (`bs -os RHEL8 -M 64000 socbuilder -gui` or **File > Connect to Server**).
- Disable noisy informational checks in `project.yaml` while iterating (`checks: {disable: [CONN007, CONN002]}`).
- Blackbox heavy leaf/IP subtrees via `blackbox:` in `project.yaml` during top-level integration.
- Batch multiple edits into one Change Set before previewing/applying, and keep **Auto snapshot** off.

## Suggested order for the next session
1. Run `pytest socrtl/tests/unit/` and commit/push the 11 Wave 1 edits (**E > Wave 1**).
2. Implement **Wave 2** (findings API pagination, `HierarchyTree` virtualization, `/api/stale` backoff — **E > Wave 2**), rebuild the GUI bundle, and run `vitest` + Playwright (`problems.spec.ts`, `acceptance.spec.ts`).
3. Install and smoke-test `2026.12.30` on target machines using `docs/TEST_CHECKLIST.md` (A1) and run `engineer.spec.ts` (A3).
4. Benchmark `gen_big.py` / `gen_real.py` before tackling **Wave 3** architectural changes (**E > Wave 3**), Logic Detail gaps (B), and remaining optional items (D).