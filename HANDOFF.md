# HANDOFF - Skill Dashboard

Read this first in a new session. It says what exists, how to work in this folder safely, and what is still open. Details of features and the data layout are in `README.md`.

## 1. What this is
Engineer skill assessment dashboard (design: `Skill_Dashboard.pptx`, not in git). Node.js 22.5+ with the built-in `node:sqlite`, no npm dependencies, no framework. One SQLite file `skill.db` holds everything. Front end is plain JS in `public/`.

- Working folder (Windows share): `\\172.29.153.104\rcid5\RCID5\user\baophan\99_Scripts\09_Others\Skill_Dashboard`
- Git: `https://github.com/a5108520/VLSI.git`, branch `Skill_Dashboard` (other branches exist: do not touch them)
- Linux run (csh): `./run_skill_dashboard.csh`, data in `/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/SKILL_DASHBOARD/skill.db`, port 8766. Worked once on Node 22.15.
- Admin: `bao.phan.uj@renesas.com` (set in `SKILL_ADMIN_EMAILS` in the csh launcher). Sign-in is email only and is NOT authentication.
- Data in the repo `data/skill.db` and in the Linux DATA_DIR is PLACEHOLDER example data (48 engineers, `@example.com`). Admin adds real people (Admin > Roles & assignments > Add user) and then deactivates the placeholders.

## 2. How to work with this folder (lessons learned)
- **Do not use `create_new_file` or the edit tools on the share**: they fail on the UNC path. Write files from PowerShell with `[System.IO.File]::WriteAllText(path, text, (New-Object System.Text.UTF8Encoding($false)))`.
- **Edit by exact-anchor patch scripts**: read the file region first, then replace text that must match exactly once, and write nothing if any anchor fails (see the `Rep` helper pattern in the git history). Use single-quoted here-strings for JS so `$` and backticks are not expanded.
- **Every change**: `node --check <file>` for each touched JS file, then `node tests/run.js` (NOT `npm test` on a UNC path), then commit and push, then compare `git rev-parse HEAD` with `git ls-remote origin refs/heads/Skill_Dashboard`.
- **Tests never touch `data/skill.db`**: the runner seeds a temp database, starts the server on a free port per suite and uses a fixed date (`SKILL_NOW=2026-12-23T12:00:00`). Current result: migrate 6, guest 38, workflow 40, admin 89, notify 39, all passing. They are API tests only.
- **Browser checks** are headless Edge `--dump-dom` against a COPY of the database (set `SKILL_DB`, `PORT`, `SKILL_NOW`, `SKILL_EMAIL_DOMAINS=renesas.com,example.com`; fresh `--user-data-dir` per run; `--virtual-time-budget=9000`). They only prove the DOM was built. Nothing was ever clicked, and nobody has judged the visual result from screenshots (`screenshots/` is git-ignored and outdated).
- **URL test hooks**: `?as=<email>` or `?as=guest`, `?sx=A` (expand section), `?exp=RTL,AI`, `?dx=RTL` (panel), `?cf=Header~v1|v2` (column filter), `?hview=status|level`, `?pollms=500`, `?bell=open`, `?mdemo=1`. `SKILL_TEST_TICK=1` makes every `/api/version` call look like a change.
- **Commands time out after about 2 minutes** and long output is truncated: keep scripts short, read the saved output file when told. Empty or cut-off output does not mean failure: check `git status`, `git log` and the files before assuming.
- **PowerShell traps seen here**: `$home` is read-only; variable names are case-insensitive (`$t` overwrote `$T`); `'a','b',6+3` is parsed as an array plus 3; `@(@(...),@(...))` can flatten; `Start-Job` loses outer variables; a backtick inside a JS template literal that is inside a JS string (the SQL schema in `src/db.js`) ends the string.
- **Git**: the share is owned by another SID, so `safe.directory` for the path is already set in the global config. CRLF warnings are harmless. `.gitignore` keeps `*.pptx`, `screenshots/` and `data/*.db` out of git.
- **Schema changes**: add a numbered, append-only entry to `MIGRATIONS` in `src/db.js` (new tables need no migration, new columns and data fixes do) and add a check to `tests/migrate.test.js`. Back up `skill.db` before updating the program on the shared DATA_DIR; a database newer than the program is refused.
- **Style**: arrangement, layout, features and tables follow the deck; the visual style follows Redmine-HTML (`\\172.29.153.104\rcid5\RCID5\user\baophan\99_Scripts\09_Others\Redmine-MSteam\Redmine-HTML`, e.g. `templates/summary_ticket_template.html`, `Release_Plan.html`). Fonts: Inter from Google Fonts (falls back to Segoe UI when offline).

## 3. Source map
`src/db.js` schema + migrations + DB path | `src/seed.js` placeholder data (wipes every table) | `src/server.js` HTTP + read API + `/api/version` | `src/workflow.js` workflow, change requests, audit | `src/admin.js` Admin API | `src/notify.js` notifications | `public/app.js` pages (home, section list, by skill, engineer panel) | `public/workflow.js` form, requests, audit | `public/admin.js` Admin console | `public/modal.js` dialogs and cell edit | `public/notify.js` bell | `public/colfilter.js` Excel-style filters | `tests/` suites + runner.

## 4. Current state
Done and committed up to `4ec8740`: workflow (self, review, final, approve, send back), sub-skill levels with derived skill level, change requests, audit log, Admin console (skills, cycles, people add/deactivate, targets, level scale), notification bell with comments, per-cycle snapshots (`cycle_skill`, `cycle_subskill`, `cycle_level`, `cycle_employee`), live refresh, guest mode, email-domain sign-in, versioned schema, side panel for the engineer (Detail and History tabs), modal dialogs, Excel-style column filters, navy card with sparkline and +pts vs last year.

Committed together with this file (verified by the test suites and a six-page render check, not by clicking): the **By section list as the main table** (sub-skill columns, Manager, Exp, Email, L&D, count chips, aligned Avg bars), the **Flat list** tab, removal of the By engineer / heatmap tabs, and **L&D per year in the History tab**.

## 5. Outstanding tasks (in the order the user asked)
1. **Header wraps onto two lines.** Brand, nav and controls do not fit in one row. Make it one row (smaller gaps, shorter brand text, or let the nav shrink). `public/style.css` (`.top`, `.ctl`, `.who`, `.bellbtn`) and `public/index.html`.
2. **Nav still says Tables and Heatmap.** Remove the Heatmap link (the heatmap is now the By section / Flat list view) and rename Tables if wanted. `public/index.html` nav and the `route()` highlight code in `public/app.js`.
3. **Navy card and bar chart are too big and look ugly** (the "-58.3 pts" figure, the chart height). Re-read Redmine-HTML `Overview.html` / `summary_ticket_template.html` for sizes and make them match: smaller fonts, no oversized chart. `heroTrend()`, `barChart()` and the `.hero`, `.pts`, `.bchart` rules.
4. **Cell interaction like the user's example (3 steps), on ANY cell**: (1) hover shows a tooltip (title, status, ETA/notes, "click for details"); (2) click opens a details panel (summary: score, status, assigned approver; evidence; details; a "Propose changes" button); (3) "Propose changes" shows Current vs Proposed, Evidence, Reason, an Approver dropdown (default = the assigned approver, authorised approvers only), Cancel / Submit for approval, and ends with "Pending approval, awaiting <name>". Today only approved sub-skill cells open a simple request dialog (`public/modal.js`, `data-ce`). Needs server work: a change-request type for L&D plan/actual text, storing the chosen approver on the request (new migration 5), and the Exp cell (the server already accepts `exp_years` requests for one's own record, there is no UI). Add tests in `tests/workflow.test.js`.
5. **Readable snapshots in DATA_DIR**: per-table CSV/JSON files written when data changes, so the output is easy to inspect and diff (the user asked for easy-to-maintain output with DATA_DIR).
6. **Placeholder clean-up**: a "start empty" option for the database; remove `example.com` from `SKILL_EMAIL_DOMAINS` in `run_skill_dashboard.csh` once real people are loaded.
7. **Not built from the deck**: CSV/HR import page, Excel and PDF export (Copy, CSV and Print work), email notifications, real SSO (open decision in the deck).

## 6. Known gaps and caveats
- Everything front end is unverified by clicking: toggles, sorting, tabs, dialogs, panel tabs, filter popup, bell, live refresh with two real users. Ask the user to try one full cycle: submit as engineer, review, approve, request an edit, decide it.
- Experience of closed years that existed before migration 3 is an ESTIMATE (today's value minus the years since). Real closed years are exact.
- Names of skills and level labels of years before migration 4 are today's values.
- The Section and Manager filter lists are built from today's people. Admin pages edit the current template, not a past year. The weighted-mean check with changed weights is untested.
- The "+pts vs same day last year" and sparkline are rebuilt from approval dates (`assessment_status.updated_at`); the database keeps no daily history. With placeholder data the figure is -58.3 only because every closed year is fully approved.
- SQLite file locking over NFS/SMB can fail with several writers: if "database is locked" appears, put DATA_DIR on a local disk. Run one server per database file.
- Email sign-in has no password: anyone who types an address (including Admin's) gets in. Trusted network only until SSO.
- Live refresh on NFS may lag (file attribute caching); not measured.
- `start.sh` / `run_skill_dashboard.csh` were run on Linux once by the user, not by the assistant.