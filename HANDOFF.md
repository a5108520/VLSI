# HANDOFF — Skill Dashboard

Read this first in a new session. Sections: 1 what this is, 2 state now, 3 how to work here, 4 source map, 5 what the program does (by topic), 6 decisions taken by the user, 7 open work, 8 known gaps. Operational details, API reference, and workflow diagrams are in `README.md`.

## 1. What this is
Engineer skill assessment dashboard (design: `Skill_Dashboard.pptx`, kept out of git). Node.js 22.5+ with built-in `node:sqlite`, zero npm dependencies, no framework. One SQLite file `skill.db` holds everything; front end is plain JS in `public/`.

- **Working folder (Windows share):** `\\172.29.153.104\rcid5\RCID5\user\baophan\99_Scripts\09_Others\Skill_Dashboard`
- **Git:** `https://github.com/a5108520/VLSI.git`, branch `Skill_Dashboard` (other branches exist: do not touch them).
- **Linux run (`csh`):** `./run_skill_dashboard.csh` (`#!/bin/csh -f`), data in `/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/SKILL_DASHBOARD/skill.db`, port `8766`. Verified live on `mlsl006.eda.renesas.com:8766` (including Teams webhook delivery via `tools/teams_agent.csh`).
- **Bootstrap Admin:** `bao.phan.uj@renesas.com` (`SKILL_ADMIN_EMAILS` in `run_skill_dashboard.csh`). Sign-in uses built-in **Email + Password (`scrypt`) with 7-day `HttpOnly` session cookies** (`SKILL_AUTH=password` default; `SKILL_AUTH=email` kept for existing API test suites only).
- **Seed data:** `data/skill.db` uses placeholder `@example.com` data (48 engineers across A/B/C, 6 skills / 20 sub-skills, 2023–2025 closed, 2026 open, 2027 planned). Switch to real data via Admin or start empty (`node src/seed.js --empty --force` / `START_EMPTY = 1`).

## 2. State now
- **Latest update (this commit):** Performance optimizations across SQLite indexes/cache, N+1 query elimination, version-keyed API cache, gzip, static ETag/304 cache, and frontend rendering/polling.
  - Previous commits:
    - `f8b59c9` Add Admin test mode, Teams event parity (3-day due soon), and Home workflow pipeline graph
    - `c1fc45b` Consolidate README with role/permission matrices and sync HANDOFF.md
    - `d564b01` Upgrade exports and profile print, use reviewer/approver notes, clarify AVG target, add My team scoped management
    - `464ae71` Add goal comparison cues on Engineers tab and default-scale level definitions across UI
    - `4af7fe7` Clarify Overview department scope and add expandable skill targets in Section card
    - `4d60652` Update HANDOFF.md to current state (v17, goal review, watcher, Teams verified)
    - `000b51e` Add Approver as watcher across all assessment workflow steps
    - `ba065ef` Add Reviewer confirmation gate for Personal goals
    - `775f692` Show receiver on assessment form submit confirmation and banner
    - `159f5ad` Expand Assessment Workflow & Scoring guide in README
    - `c611012` Stage-gate L&D plan in Personal goals and L&D actual in Self-evaluation
    - `ecb1f42` Render assessment form level definitions as a Sub-skill x Level matrix table
- **Schema version: `v18`** (`MIGRATIONS` in `src/db.js`). Older programs refuse a newer DB—back up `skill.db` before upgrading on shared `DATA_DIR`.
  - `v1`–`v12`: baseline, `skill.retired_from`, `cycle_employee`, cycle snapshots, `chosen_approver_id`, `batch_id`, `employee.extra_roles`, `level_def.subskill_id`, manager fixes, `department`, `cycle_employee.extra_roles`.
  - `v13`: goal step (`cycle.goal_due`, `assessment_status.goal_done` default `1`, `sub_assessment.goal_level`).
  - `v14`: merged `FinalJudged` into `Reviewed` → `Approved`, backfilled `cycle.goal_due` from `self_due`.
  - `v15`: unlocked `goal_done=0` for existing `Draft` rows in open cycles with no goals yet.
  - `v16`: added per-sub-skill `ld_plan` and `ld_actual` on `sub_assessment`.
  - `v17`: auto opted-out already-deactivated users (`active=0`) into `mail_optout` (Teams mirrors this in `src/teams.js`).
  - `v18`: added `plan_project.general_lead_id` for overall project **General Lead**.
- **Tests:** `tests/run.js` passes all **13 suites (984 assertions, 0 failures)**: `migrate 25`, `guest 43`, `workflow 202`, `admin 311`, `notify 45`, `empty 67`, `mail 25`, `dept 59`, `agent 25`, `teams 44`, `testmode 45`, `auth 53`, `planning 40`. (API-level tests only; front end is not click-tested automatically.)
- **Teams live status:** Verified end-to-end on `mlsl006.eda.renesas.com:8766` posting Adaptive Cards to Power Automate webhooks (`HTTP/2 202`) using `TEAMS_NO_PROXY = ".environment.api.powerplatform.com,environment.api.powerplatform.com"`.

## 3. How to work in this folder
- **Windows Node path:** `node` is not on default PATH; run `& "C:\Program Files\nodejs\node.exe" tests/run.js` (never `npm test` on a UNC path).
- **Shell:** Windows PowerShell 5.1 — never use `&&` or `||`; use `;` and `$LASTEXITCODE`.
- **Every change:** Run `node --check <file>` for touched JS files, run `tests/run.js` (never touches `data/skill.db`; uses temp DBs with `SKILL_NOW=2026-12-23T12:00:00`), update `README.md` / `HANDOFF.md` if behavior or test counts changed, then **always commit and push** to `origin Skill_Dashboard` when done.
- **Schema changes:** Append-only entry in `MIGRATIONS` in `src/db.js` + assertion in `tests/migrate.test.js`. (New tables need no migration; new columns and data fixes do.)
- **Scope note:** Parent folder contains unrelated `HDL_BOX` docs/README — always use full paths into `Skill_Dashboard`.
- **PowerShell traps:** `$home` is read-only; double-quoted strings strip quotes passed to `node -e` (pipe via stdin using single-quoted here-strings `@' ... '@ | node`); `git push` progress on stderr is normal when exit code is `0` and output shows `old..new Skill_Dashboard -> Skill_Dashboard`.
- **URL test hooks:** `?as=<email>` or `?as=guest`, `?sx=A`, `?exp=RTL,AI`, `?dx=RTL`, `?cf=Header~v1|v2`, `?hview=status|level`, `?pollms=500`, `?bell=open`, `?mdemo=1`. `SKILL_TEST_TICK=1` forces `/api/version` to tick on every call.

## 4. Source map
- `src/db.js` — schema (incl. `user_auth`, `user_session`), `v1`–`v17` migrations, DB path (`journal_mode=DELETE`), `cloneSanitizedDb()` (strips webhooks, outboxes, `mail_state`, `user_session`, `user_auth`).
- `src/auth.js` — zero-dependency `scrypt` + `HttpOnly; SameSite=Lax` session cookie auth, first-time setup, 5-try/15-min lockout, password change, Admin reset/unlock.
- `src/planning.js` — resource planning & estimation (`Capacity & Risk`, `Project Estimator` with EM/EW toggle, mentor overhead, growth picks & scenarios, quarterly `Allocations` + manager-requested self-update approval flow).
- `src/seed.js` — placeholder data loader and `--empty` initializer.
- `src/server.js` — HTTP server, read API, `visible()`, dept/section grouping, `/api/version`.
- `src/workflow.js` — 6-state workflow, goal confirmation gate, stage-gated L&D, receiver/watcher routing, change requests (single + batch), `/api/cell-info`, audit log.
- `src/admin.js` — Admin API (people, cycles, targets, skills, import, bulk change, past years, `autoOptOut`).
- `src/roles.js` — multi-role helpers (`ALL`, `rolesOf`, `hasRole`, `split`, `sqlHas`).
- `src/notify.js` — bell notifications (`To do` + `Sent / updates`, watcher updates, overdue alerts).
- `src/mail.js` — e-mail outbox, `dry-run` / `agent` modes, `skipBlocked()`, watcher CCs.
- `src/teams.js` — Teams Adaptive Cards, `teams_outbox`, `teams_webhook`, `teams_optout`, startup inactive backfill, whitespace trimming in `setHook()`.
- `src/snapshot.js` — automatic CSV snapshots in `<DATA_DIR>/snapshot/`.
- `src/portcheck.js` — port availability check for `run_skill_dashboard.csh`.
- `public/` — `index.html`, `style.css`, `app.js` (includes `levelDefs` matrix table), `workflow.js`, `admin.js`, `cell.js`, `modal.js`, `notify.js`, `colfilter.js`, `xlsx.js`.
- `tools/` — `teams_agent.csh` (verified live), `mail_agent.csh`, `mail_agent.js`, `git_backup.js`, `git_backup_agent.csh`.
- `tests/` — `run.js` + 13 suites (`migrate`, `guest`, `workflow`, `admin`, `notify`, `empty`, `mail`, `dept`, `agent`, `teams`, `testmode`, `auth`, `planning`).
- Launchers: `run_skill_dashboard.csh`, `start.sh`, `start.bat`.

## 5. What the program does, by topic

### Workflow, goals, L&D & watcher
- **6 display states** (zero extra columns needed beyond `v13` — `assessment_status.goal_done` encodes `0` = open, `2` = in review, `1` = confirmed; `FinalJudged` was removed in `v14`):
  1. **Not started** (`Draft`, `goal_done=0`) — Engineer sets **Personal goals** (1–5 per sub-skill, skill goal = weighted mean) + **L&D plan** (skill and/or sub-skill, optional), clicks **Submit goals** → Reviewer.
  2. **Goals in review** (`Draft`, `goal_done=2`) — Reviewer checks goals + L&D plan (read-only), clicks **Confirm goals** (optional feedback shown via `.gfb` banner & bell) or **Send back** (mandatory feedback → back to step 1).
  3. **Goals confirmed** (`Draft`, `goal_done=1`) — Engineer rates **Self** (1–5) + evidence notes + **L&D actual** (skill and/or sub-skill, optional), clicks **Submit** → Reviewer. Personal goals & L&D plan are locked (**Reopen goals** returns to step 1 and requires re-confirmation).
  4. **Self-eval.** (`SelfEvaluated`) — Reviewer enters **Reviewer** levels + notes (**hidden from Engineer until Approved**), clicks **Submit** → Approver (or DeptHead if Reviewer = Approver) or **Send back** (mandatory comment; optional *"Also reopen the personal goals?"*).
  5. **Reviewed** (`Reviewed`) — Approver/DeptHead reviews/adjusts **Final** levels (comment required if `|final - reviewer| >= 2` or overriding a calculated level) and clicks **Final & Approve** in one step → Engineer.
  6. **Approved** (`Approved`) — Official & locked; Self, Reviewer, Final & notes all visible to Engineer. Later edits go through **Change requests**.
- **Deadlines:** `cycle.goal_due` is **mandatory** (`<= self_due`) and covers both **Personal goals** and **Goal review**; `self_due`, `review_due`, `final_due` cover remaining stages. *Due soon* threshold is **3 days** across server, mail, Teams, and UI (`DUE_SOON_DAYS = 3`, `DAYS = 3`).
- **Admin full edit access (all modes):** `Admin` can edit, submit, confirm/send back goals, review, approve, direct-edit (including `goal_sub:` / `goal_level:` personal goals), and propose/decide change requests in **both** `SKILL_TEST_MODE=0` and `SKILL_TEST_MODE=1` (all actions audited).
- **Admin test mode (`SKILL_TEST_MODE=1` / `TEST_MODE` in `run_skill_dashboard.csh`):** Automatically runs on an isolated **`<DATA_DIR>/test_sandbox/skill.db`** copy (cloned via read-only `VACUUM INTO` in `src/db.js` / `start.sh`; snapshots & dry-run mails also stay in `test_sandbox/`, so real production data is **never modified**). `TEST_FRESH_COPY` (`SKILL_TEST_FRESH`) `= 1` re-clones on every start; `0` reuses the existing sandbox. **Zero-setup testing:** no Reviewer/Approver reassignment needed — all workflow/CR bell `To do` items and outgoing E-mail/Teams notifications are **automatically redirected strictly to `SKILL_ADMIN_EMAILS`** (separate test baseline avoids startup floods; fail-closed if empty; other users receive nothing; banners shown in Admin > E-mail / Teams). Also still allows Admin self-assignment. Displays an amber `TEST MODE · SANDBOX` pill next to the title. **Set `TEST_MODE = 0` for production.**
- **Send-back notifications:** `src/notify.js` marks send-backs as urgent `To do` items (`Sent back: Revise personal goals / self-evaluation / review`) with actor name and feedback comment (never disguised as the original step). `src/mail.js` (and `src/teams.js` via `mail.events()`) emits `Sent back (Personal goals / Self-evaluation / Review)` with actor name and feedback comment (and suppresses `"Review needed"` on Approver→Reviewer send-backs). Form `.sent`/`.gfb` banners show friendly actor name (`byName`).
- **Automated Git data backup:** `tools/git_backup.js` + `tools/git_backup_agent.csh` (started by `run_skill_dashboard.csh` when `GIT_BACKUP = 1` and `TEST_MODE != 1`) pushes a **sanitized `skill.db`** (`cloneSanitizedDb()` deletes `teams_webhook`, `mail_outbox`, `teams_outbox`, `mail_state`, `user_session`, `user_auth` and runs `VACUUM`) + complete `snapshot/` CSVs (`department`, `goal`, `ld_plan`, `ld_actual`, `reviewer_note`, `final_note`, `tables/level_def.csv`) to sibling branch **`Skill_Dashboard_Data`**. Worktree (`<DATA_DIR>/.git_backup_wt`) and logs (`<DATA_DIR>/logs/git_backup.log`) stay inside `$DATA_DIR` (zero `$HOME` disk usage). Skips commits when unchanged. `src/seed.js` now requires `--force` (and creates a `.bak` copy) for both `--empty` and plain seeding when data exists.
- **Home page Workflow pipeline:** `/api/home` returns `cycle`, `stageMeta`, `myStage`, and `pendingCR`. `#home` renders a horizontal 90°-rotated VS Code Source Control graph showing all 6 stages, send-back loops, post-approval `change-req` branch, counts, deadlines, active-stage highlight (`CURRENT`/`DONE`), signed-in engineer marker (`YOU`), and click-to-filter navigation to `#sections/flat`.
- **Performance & caching:** `src/db.js` adds 4 indexes (`ix_audit_obj`, `ix_cr_dec`, `ix_emp_active_role`, `ix_emp_email_lo`) plus `temp_store=MEMORY` and 16 MB `cache_size` (keeping `journal_mode=DELETE`). `src/server.js` and `src/notify.js` use prepared-statement caching, bulk multi-year/target/manager/note/audit queries (eliminating N+1 loops), a version-keyed in-memory API cache (cleared on writes and `/api/form/*` opens), gzip compression for JSON/static responses ≥1 KB (agents stay uncompressed), and static `ETag`/`304` caching. Frontend removes render-blocking Google Fonts, caches `/api/home` locally for instant view/expand toggles, removes the redundant `/api/sections` call on Engineers tab, memoizes goal stats, optimizes tooltip `mousemove` and `colfilter.js`, and refreshes notifications on `sd:mutated`/`sd:changed` (plus 30s visible-tab fallback).
- **Stage-gated L&D:** Enforced both in `src/workflow.js` (`writeLevels`, `canEditLdPlan`, `canEditLdActual`) and `public/workflow.js`. `L&D plan` editable in `Personal goals` (locked once submitted; legacy cycles without `goal_due` allow plan in `self`); `L&D actual` editable in `Self-evaluation`. Both locked in `Review` and `Final & Approve`. Text is not forced on every row.
- **Receiver routing:** `/api/form/<code>` returns `routing: { reviewer, approver, watcher, nextReceiver }`. Every `/submit`, `/confirm-goals`, `/approve`, and `/reject` returns `receiver` and `watcher`; dialogs and banners name the exact receiver.
- **Approver as Watcher:** Assigned `approver_id` and `backup_approver_id` (or department's `DeptHead` when Reviewer = Approver) have read visibility at every stage (`visible()` in `src/server.js`). Shown as `Watcher (Approver)` / `Watcher (Department Head)` in the form header, dialogs, and banners (deduplicated when already the active receiver). In `src/notify.js`, `isWatcher` posts `kind: 'watcher'` updates to **Sent / updates** (excluding active reviewer; `backup_approver_id` does **not** inflate `todo` badge!). Primary approvers receive overdue alerts at every stage including **Personal goals** and **Goal review**. `src/mail.js` copies `approversOf(e)` on goal confirmation, self-evaluation review, and all due/overdue mails.
- **Level definitions matrix & dialogs:** `levelDefs` in `public/app.js` always includes a **`Default scale`** (`L1`–`L5` Description & Expected evidence) matrix alongside custom `level_def` matrices (e.g. `AI_ML`). Level definitions also show on legend/cell hover and inside Cell Details, Propose Changes, Direct Edit, and Request Edit dialogs (`public/cell.js`, `public/modal.js`, `public/workflow.js`) with live row highlighting.
- **Reviewer / Approver notes:** Replaced the form's `Note / evidence` column with **`Reviewer / Approver notes`** (no engineer `self_note` box; `L&D actual` covers engineer learning/delivery; Approver sees Reviewer's comment above their textarea). DB columns kept for backwards compatibility.
- **Overview scope & expandable Section card:** `/api/home` returns `availableDepartments`, `scope`, and per-scope `skillTargets`; single non-`Default` depts resolve `Dept:<name>` targets consistently. Always-visible `.scopebar` clarifies scope; Section card `By skill` rows click to expand inline per-skill bars with individual red target lines + `↗` drill-down.
- **Engineers tab goals, provisional preview & exports:** Option A `▼`/`✓`/`▲` goal indicators + `G#` unrated markers + dashed `3ˢ`/`3ᴿ` provisional Self/Reviewer preview (both toggles ON by default; reviewer privacy preserved) + sortable `vs Goal` column & filter. `public/xlsx.js` supports multi-sheet `.xlsx`: Engineers tab exports 3-sheet workbook (`Summary`, `Sub-skills`, `L&D` across all filtered rows); Engineer drawer shows `Personal goal`, `vs Goal`, **Reviewer / Approver notes & L&D**, and exports 2-sheet Profile + History `.xlsx`, CSV, and standalone `#printProfile` PDF/Print.
- **Fill from past year:** `GET /api/form/<code>/past?from=<year>` copies empty editable fields only (`goal` stage: goal levels + skill/sub-skill `L&D plan`; `self` stage: final levels + personal target + skill/sub-skill `L&D actual`).
- **Any-cell editing & basket:** Open-cycle cell edits go through change requests (single or batch per engineer, chosen approver, revise & resend on rejection). Admin has **Edit directly (Admin)** with mandatory reason.

### Admin, My team, roles, departments & deactivation
- **Multi-role & departments:** `employee.role` (primary order: Engineer, Approver, DeptHead, Reviewer, Admin) + `employee.extra_roles`. One `department` (default `Default`) and `section` per person; one `Approver` per `(department, section)`. DeptHead reads all departments and approves only in own department when Reviewer = Approver. Admin alone has no scoring/approval rights. **No cross-department review/approval** is enforced globally in `peopleSave()` and `peopleAdd()`.
- **Unified `My team` (`#myteam/targets` & `#myteam/roles`):** Replaces `#mytargets` (kept as redirect). `Approver` manages own section (`Engineer`/`Reviewer` roles only) and `DeptHead` manages own dept (`Engineer`/`Reviewer`/`Approver` roles, section moves within dept); both can add/deactivate/reactivate and edit Name/Email/Code/Exp/assignments within scope (same-dept reviewers/approvers only, cannot deactivate self, cannot touch `Admin`/`DeptHead`).
- **Deactivation & historical integrity:** Single, bulk, and domain deactivation call `autoOptOut(id)` in `src/admin.js` (inserts into `mail_optout`, skips queued `mail_outbox` rows, calls `teams.setOptOut(id, true)`). Past closed years are **unaffected** because `cycle_employee` freezes each person when a cycle closes.
- **Bulk, Targets & Past years:** `Save all changes` (up to 200), `Bulk change...` (people + targets), CSV import (up to 500), manual past-year entry (`+ Add past year`, `Fill missing people / cells`, `Add person`), `Also apply to past years` (`applyYears`), `Rename a department`. **Targets:** `AVG *` is mandatory on *All departments*; individual skill targets are optional and fall back to scope `AVG` (`targetOf` → `3.5`), shown as watermarks in empty boxes (`Admin > Targets` and `#myteam/targets`).

### Teams, mail, snapshots & launchers
- **Teams (`SKILL_TEAMS=agent`):** `tools/teams_agent.csh` (`csh` + `curl`) posts privacy-safe Adaptive Cards to personal Power Automate webhooks configured in Admin > Teams (`teams_webhook`, whitespace stripped automatically on save, never returned by API or written to audit/CSV; optional fallback `~/.teams_webhook`). Queues the **same workflow & change-request events as E-mail** (via `mail.events`: cycle open, goal confirmation, review, approval, approved, due in 3 days, overdue, change requests waiting/approved/rejected) without exposing levels, arrows, reasons, or comments, plus optional daily digest (`SKILL_TEAMS_DIGEST=on`, OFF by default). Supports `POST /api/admin/teams/scan` (`Scan now` button).
- **Proxy handling:** `run_skill_dashboard.csh` uses `#!/bin/csh -f` (avoids broken `.cshrc` proxy env), cleans stale PID, appends `TEAMS_NO_PROXY = ".environment.api.powerplatform.com,environment.api.powerplatform.com"` to `no_proxy` / `NO_PROXY` before starting `tools/teams_agent.csh`, and logs to `~/skill_teams_agent.log`. Agent logs `(direct)` / `(proxy=...)` on startup and captures `curl` stderr into `last_error`.
- **E-mail (`SKILL_MAIL=dry-run`):** Stays in `dry-run` (`<DATA_DIR>/mail-dryrun/*.eml`) because site hosts cannot deliver SMTP via `sendmail`. `mail.js` skips inactive and opted-out users on `flush()` and `pending()`.

## 6. Decisions taken by the user
- Option A workflow: mandatory `goal_due`, 5→6 display states, merged **Final & Approve** (`FinalJudged` removed).
- Per-sub-skill `L&D plan` & `L&D actual`, **stage-gated** (`L&D plan` editable in Personal goals and locked on submit; `L&D actual` editable in Self-evaluation; text optional / not forced on every row).
- **Reviewer confirmation gate** on Personal goals (reuses `goal_due`; optional feedback on **Confirm goals**, mandatory feedback on **Send back**; visible to engineer).
- End-of-year **Reviewer / Final** ratings and notes stay **hidden** from the engineer until **Approved**.
- Show **exact receiver** in submit/confirm/approve/send-back dialogs & banners.
- Add **Approver as Watcher** on every workflow step (without inflating backup approver's `todo` badge).
- Render **Level definitions** as a **Sub-skill × Level (`L1`–`L5`) matrix table**.
- Deactivating a user automatically opts them out of both **E-mail** and **Teams** (closed years stay frozen).
- Teams is the active notification channel; mail stays in `dry-run`; daily Teams digest is OFF by default.
- **Always commit and push** to `origin/Skill_Dashboard` once verified and done.

## 7. Open work
1. **Browser visual spot-check:** Restart the Linux server (`./run_skill_dashboard.csh`) and hard-refresh (`Ctrl+F5`) to visually verify the latest additions:
   - Level definitions matrix table (single-skill + multi-skill tabs).
   - 6-state flow: `Goals in review` badge, `Confirm goals` dialog + `.gfb` banner, `L&D plan`/`L&D actual` locking, receiver dialogs, and `Watcher (Approver)` routing bar & bell updates.
   - Previously unchecked Admin/dept UI items: department switcher, `tr.dhead` group rows, Roles & assignments `Dept` column & `Save all changes`, `Bulk change...`, `Past years` tab, `Also apply to past years` selector, `Goal due` column in Cycles.
2. **Production data switch:** When ready to replace placeholder `@example.com` data, back up `skill.db`, run `node src/seed.js --empty --force`, set `SKILL_EMAIL_DOMAINS=renesas.com`, and populate Admin console in order (Level scale → Skills → Cycles → Roles & assignments → Open cycle → Targets).
3. **Not built yet:** Real SSO (email-only sign-in right now), CSV import of past-year results, dedicated server-side PDF export (use Print → Save as PDF), direct SMTP sender (`tools/mail_agent.csh` untested on a live SMTP host), e-mail digest & send-back e-mail, `department` column in `snapshot/people.csv`.
4. **Parked security note (outside this repo):** `Redmine-HTML/run_redmine_subticket_summary.csh` holds a plain-text password. Also check for any stray untracked `bao.phan.uj@renesas.com` file if ever seen.

## 8. Known gaps and caveats
- Automated tests cover APIs only (`984` assertions across 13 suites), not interactive browser clicks.
- Approving a level edit on an unapproved record stores it, but averages count `Approved` records only.
- Basket is browser-tab scoped, one engineer at a time; batch approve/reject is all-or-nothing.
- `head.dept` is seeded as `backup_approver_id` for all A/B/C engineers: receives **Sent / updates** watcher entries without inflating **To do** badge.
- Role-change checks inspect current assignments only, not past years.
- Experience for pre-`v3` closed years is estimated; skill/level names for pre-`v4` years use current values unless edited via **Also apply to past years**.
- SQLite locking over NFS/SMB can fail under concurrent writers (`database is locked`); prefer local disk for `DATA_DIR` and run one server per DB.
- Built-in **Email + Password (`SKILL_AUTH=password`)** uses per-user salted `scrypt` + 7-day `HttpOnly` session cookies; company SSO/OIDC proxy is optional future work.
