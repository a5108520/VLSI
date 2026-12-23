# Skill Dashboard

Engineer skill assessment dashboard: engineers self-evaluate each sub-skill, a reviewer rates independently, the approver sets and approves the final level. One login-based place to see skill growth year by year, from department to section to individual. The design is `Skill_Dashboard.pptx` (kept out of git). No framework, no npm dependencies: Node.js plus one SQLite file.

## 1. Quick start

Requirements: Node.js 22.5 or newer (built-in `node:sqlite`). 22.5 to 22.12 also need `--experimental-sqlite`, which `start.sh` adds for you.

**Linux, csh (like `run_dashboard_server.csh` of Redmine-HTML)**

    cd <folder where you cloned the repo>
    node --version                                # must be 22.5 or newer
    ./run_skill_dashboard.csh                     # foreground; stop with Ctrl+C

The launcher sets `DATA_DIR`, binds to `0.0.0.0`, uses port 8766 and prints the link to open, for example `http://mlsl006.eda.renesas.com:8766/`. To keep it running after you log out:

    nohup ./run_skill_dashboard.csh >& skill_dashboard.log &
    tail -f skill_dashboard.log
    pkill -u $USER -f src/server.js               # stop it

**Linux, sh / bash:** `./start.sh`, for example `HOST=0.0.0.0 PORT=8080 ./start.sh`. **Windows:** `start.bat`. Then open http://127.0.0.1:3000/.

If `skill.db` does not exist yet, it is created with **placeholder example data**: 48 engineers in sections A/B/C (18/16/14), 6 skills with 20 sub-skills, cycles 2023-2025 closed, 2026 open, 2027 planned. Admin replaces it later.

If `node` is missing or too old, load or install a newer Node.js first (`module load` or nvm, whichever your site uses).

## 2. Settings

Environment variables (the csh launcher sets them at its top):

| Variable | Default | Meaning |
|---|---|---|
| `SKILL_DATA_DIR` | `<repo>/data` | Folder that holds `skill.db` (the shared `DATA_DIR`). |
| `SKILL_DB` | - | Full path of the database file; overrides `SKILL_DATA_DIR`. |
| `PORT` | 3000 (csh launcher: 8766) | HTTP port. |
| `HOST` | `127.0.0.1` (csh launcher: `0.0.0.0`) | Listen address. |
| `SKILL_EMAIL_DOMAINS` | `renesas.com` | Email domains that may sign in (space or comma separated). |
| `SKILL_ADMIN_EMAILS` | - | Emails that sign in as Admin even when not in the people list (first-admin bootstrap). |
| `SKILL_NOW` | now | Override today's date (ISO) to test overdue / due-soon. |
| `SKILL_TEST_TICK` | - | Tests only: every `/api/version` call looks like a change. |

URL options (useful for links and tests): `?as=<email>` or `?as=guest`, `?exp=RTL,AI` (expand skill columns), `?hsubs=1` (sub-skills on the home bars), `?hview=status|level`, `?cf=Header~v1|v2;Header2~v` (preset column filters), `?pollms=<ms>` (refresh interval, default 5000), `?bell=open`.

## 3. Features

### 3.1 Roles and what each can see or do
| Role | Sees | Does |
|---|---|---|
| Engineer | own record and history | fills the self-evaluation; requests edits after approval |
| Reviewer | assigned engineers | fills the reviewer level and notes |
| Approver (section manager) | own section | sets the final level, approves, decides change requests |
| Department head | all sections, audit log | approves when reviewer and approver are the same person |
| Admin | everything, Admin console, audit log | configures skills, cycles, people, targets, level scale; has no scoring rights |
| Guest | home, section table and skill table only (no emails, no engineer data) | read only |

### 3.2 Assessment workflow
Each engineer and year moves through five states: **Draft, Self-evaluated, Reviewed, Final judged, Approved**. Submit locks the previous stage. Send back returns one step and needs a comment. Approved locks the record; later edits are **change requests** (old value, new value, reason, evidence) that only the approver accepts or rejects; the requester can cancel while pending. Every action writes an audit row (who, when, before, after, version). Only the Final level of an Approved engineer is official and counted on the dashboards; a skill without one shows "-", never 0.

### 3.3 Scoring rules
- Everyone rates each **sub-skill** 1-5. The skill level is the weighted mean of its sub-skills (by share), **rounded half up**. The approver may override a calculated skill level, with a comment.
- A final that differs from the reviewer by 2 or more needs a comment. A gap (reviewer minus self) of 1 or more is flagged.
- Engineer average = mean of the skill finals. Section average = mean of its approved engineers. Department average = mean of all approved engineers (not the mean of sections). Averages show one decimal.
- Progress = approved / total engineers. Self-eval done = submitted or later; Review done = reviewed or later.
- Overdue = the deadline of the stage the engineer is in has passed and the engineer is not approved. Due soon = within 7 days.

### 3.4 Pages
| Page | Content |
|---|---|
| `#home` | KPI cards, "Final levels approved" (navy card with a trendline of cumulative approvals and the change in approved share vs the same day last year (and vs 7 days ago), rebuilt from approval dates; last year's line is dashed), average final level by year (bars), status and skill cards with a sub-skills toggle, Section card (By skill / status / level) |
| `#sections/section` `skill` `engineer` | the three table views (a section row expands inline to its engineers; clicking an engineer opens the side panel; Expand / Collapse all; `?sx=A` presets an expanded section); By skill has Section / Manager filters and a sort; skills expand into sub-skills |
| `#heatmap/<section>` and `#sections/engineer` | **one engineers list**: grouped by section (sections expand in place) or flat, with filters (section, manager, status, skill level, experience), sortable columns and skill columns expandable into sub-skills; clicking an engineer opens the side panel. The two old tabs only choose the starting view |
| engineer panel (`#engineer/<code>`, or click any engineer row) | a side panel over the heatmap or table: self, reviewer, final, gap, target, last five years, sub-skills, L&D plan and actual per skill; Esc closes it |
| history (`#history/<code>`, or the History tab of the engineer panel) | approved finals for all years, skills expandable |
| `#form/<code>` | the assessment form for the current stage |
| `#requests` | change requests: approve, reject, cancel |
| `#audit` | audit log (Admin and department head) |
| `#admin/...` | Admin console (section 3.8) |

### 3.4a The section list (main table view)
**By section** is the main view: one list of sections that expand in place into their engineers, with Manager, Exp, Email, Avg, status, one heat-coloured column per skill (expandable into sub-skills) and L&D plan / actual. Section rows carry the same columns as engineer rows, so the Avg bars line up, and show their counts (in review, draft, overdue, gaps) as chips. **Flat list** is the same data without grouping. Both share filters and sorting; clicking an engineer opens the side panel. Guests see the simple section table (approval counts and skill averages only). The History tab of the panel also shows L&D plan and actual per skill and year.

### 3.5 Tables: filters and export
Every table header has an Excel-style filter (tick several values, search, Select all) like the Release plan page of Redmine-HTML. Totals and heatmap section rows stay visible. **Copy** and **CSV** export only the visible rows; **PDF / Print** uses the browser's print.

### 3.5a Dialogs and editing from a cell
All confirmations and inputs are styled dialogs (no browser prompt boxes): Request edit, Send back, Approve, Reject, Close cycle (type the year), Deactivate placeholder people (type the text), and so on. Required fields are checked in the dialog, and an error from the server is shown inside it with your input kept. Esc or a click outside cancels. **Edit from a cell:** an approved sub-skill level in the engineers list and in the engineer panel is clickable; it opens "Request an edit" (new level, reason, optional evidence). Nothing changes until the approver accepts it. Not editable from a cell yet: skill-level cells (they are calculated from the sub-skills), the Exp cell, the L&D text and the inline engineer list of the section table (the server has no change request for L&D text or experience of others).

### 3.6 Notification bell
**To do** (drives the badge): a self-evaluation to fill, review requests, final judgements, approval and change requests, overdue items. **Sent / updates**: your change requests and their decisions (with the approver's comment), a record sent back to you, "Review done", and your approved final levels with the approver's and reviewer's notes. Review and approval to-dos show the notes of the previous stage. No email is sent.

### 3.7 Live refresh
The browser checks `/api/version` every 5 seconds while the tab is visible. The version changes whenever `skill.db` changes, so it also catches updates made by other users and by another server process on the same `DATA_DIR`. Read-only pages re-render in place (scroll position, expanded rows and filters are kept; skipped while you type or a filter popup is open). Forms and Admin pages show a "Data was updated by someone else, Refresh" notice instead, so nothing you typed is lost. The bell refreshes at the same time. Your own actions do not trigger the notice.

### 3.8 Admin console (`#admin/...`)
Overview; **Skills and sub-skills** (weights must total 100%, shares 100% per skill, changes apply from the next cycle, retiring keeps history); **Cycles and deadlines** (plan, open, close; opening creates drafts, prefills self levels from last year's finals, adds 1 year of experience, copies targets; closing makes the year read-only and cancels pending requests, after typing the year); **Roles and assignments** (reviewer, approver, backup; add user, deactivate / reactivate, deactivate placeholder people); **Targets** (per year, section and skill, default 3.5); **Level scale** (names, descriptors, colours). Every change is audited, and changes to a running cycle ask for confirmation.

### 3.9 Sign-in (email only, until SSO)
The first screen asks for a company email, or "continue as guest". Only emails of `SKILL_EMAIL_DOMAINS` that are in the people list sign in; anything else is rejected with a message. Until real people are loaded, the emails in `SKILL_ADMIN_EMAILS` sign in as Admin.

**This is not authentication.** No password is checked, so anyone who knows an email can act as that person. Use it on a trusted network only, until company SSO is connected (an open decision in the deck).

## 4. Data: where it lives and how it is structured

### 4.1 DATA_DIR layout
Everything the dashboard stores is in **one SQLite file**:

    <DATA_DIR>/skill.db            all data (people, skills, assessments, requests, audit log, read marks)
    <DATA_DIR>/skill.db-journal    exists only while a write is in progress (journal mode DELETE; WAL is not used because it is unsafe on network disks)

There are no generated HTML or JSON files (unlike Redmine-HTML): the pages read the database through the API, so nothing has to be regenerated. `DATA_DIR` is `SKILL_DATA_DIR`, or the folder of `SKILL_DB`.

### 4.2 Tables
| Table | One row per | Key columns |
|---|---|---|
| `employee` | person | code, name, email, section, manager_email, exp_years, role, reviewer_id, approver_id, backup_approver_id, active |
| `skill` | skill | code, name, weight (%), active_from, retired_from, sort_order |
| `subskill` | sub-skill | skill_id, name, share (% inside the skill), active_from, retired |
| `level_scale` | level 1-5 | name, descriptor, evidence, color |
| `cycle` | year | state (Planned / Open / Closed), self_due, review_due, final_due |
| `assessment_status` | engineer and year | status (Draft ... Approved), opened, updated_after_review, updated_at |
| `assessment` | engineer, year, skill | self_level, reviewer_level, final_level (derived from sub-skills unless overridden), notes, target_level, ld_plan, ld_actual, version |
| `sub_assessment` | engineer, year, sub-skill | self_level, reviewer_level, final_level, notes |
| `target` | year, scope, skill | scope = Department or a section letter; skill = a skill code or AVG; value |
| `change_request` | edit after approval | employee_id, year, field, old_value, new_value, reason, evidence, requester_id, decision, decided_by, decision_comment |
| `audit_log` | action | ts, actor, action, object, before, after, version |
| `schema_version` | applied migration | version, name, applied_at |
| `cycle_skill` | year and skill | name, weight as they were when the cycle opened |
| `cycle_subskill` | year and sub-skill | name, share as they were when the cycle opened |
| `cycle_level` | year and level | name, descriptor, evidence, color as they were when the cycle opened |
| `cycle_employee` | year and person | name, email, section, manager, experience, role, reviewer, approver, backup, active as recorded when the cycle closed |
| `notif_read` | engineer or person and notification | which "Sent / updates" items are read |

Relations: `employee` points to its reviewer, approver and backup (also `employee`). `assessment` and `sub_assessment` belong to `employee` and `cycle`; `sub_assessment` also belongs to `subskill`. Roles are `Engineer`, `Reviewer`, `Approver`, `DeptHead`, `Admin`. Statuses are `Draft`, `SelfEvaluated`, `Reviewed`, `FinalJudged`, `Approved`. **People are frozen per year:** when a cycle closes, `cycle_employee` records each person as they were (name, section, manager, role, reviewer, approver, backup, experience). Closed years read only from it, so later moves, deactivations and the yearly +1 experience never change history, charts or trends; the open year stays live. Changing a closed year is only possible through an approved change request. Experience of years that were closed before this feature is an estimate (today's value minus the years since). Which skills existed in which year is kept by `active_from` / `retired_from`; skill names and weights, sub-skill names and shares and level labels are **snapshotted per cycle** (`cycle_skill`, `cycle_subskill`, `cycle_level`) when a cycle opens, so an Admin edit applies from the next cycle and running or closed years keep what they were approved with; a planned cycle with no snapshot shows the current values, and the section and manager filter lists are built from today's people. The schema is versioned: `schema_version` lists the applied migrations. When the server starts, `src/db.js` creates missing tables and applies any new numbered migration (new columns, data fixes) in one transaction. A database that is newer than the program is refused with a message, so never run old code on it. Before you update the program on a shared `DATA_DIR`, copy `skill.db` as a backup.

### 4.3 Maintaining the data
- **Change the data folder:** stop the server, copy `skill.db` to the new folder, set `DATA_DIR` in `run_skill_dashboard.csh` (or `SKILL_DATA_DIR`) and start again. Nothing else refers to the old path.
- **Backup:** copy `skill.db` while no one is writing (no `skill.db-journal` file next to it), for example `cp skill.db skill_backup_<date>.db`. Restore by copying it back with the server stopped.
- **Inspect:** `node -e "const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(process.argv[1],{readOnly:true});console.log(d.prepare('SELECT status,COUNT(*) c FROM assessment_status WHERE year=2026 GROUP BY status').all())" <DATA_DIR>/skill.db`
- **Start over:** `node src/seed.js` rewrites the placeholder data and **wipes every table** of the database `SKILL_DATA_DIR` or `SKILL_DB` points to.
- **Network disks:** SQLite file locking over NFS or SMB can fail with several writers ("database is locked"). If you see it, put `DATA_DIR` on a local disk and copy backups to the shared folder. Run only one server per database file.

### 4.4 API (JSON)
Read: `/api/meta`, `/api/home`, `/api/sections`, `/api/skills`, `/api/engineers`, `/api/heatmap`, `/api/engineer/<code>`, `/api/history/<code>`, `/api/form/<code>`, `/api/change-requests`, `/api/audit`, `/api/notifications`, `/api/version`. Write (POST, JSON): `/api/form/<code>/save|submit|reject|approve`, `/api/change-requests` and `/<id>/approve|reject|cancel`, `/api/notifications/read`, `/api/admin/...`. All take `?year=` and `?as=<email>`.

## 5. Project files
    src/db.js          schema, migration, database path
    src/seed.js        placeholder data (wipes every table)
    src/server.js      HTTP server, read-only API, /api/version
    src/workflow.js    assessment workflow, change requests, audit log
    src/admin.js       Admin API
    src/notify.js      notifications
    public/            front end (index.html, style.css, app.js, workflow.js, admin.js, notify.js, colfilter.js)
    tests/             API test suites and the runner
    run_skill_dashboard.csh, start.sh, start.bat   launchers

## 6. Tests
`node tests/run.js` (or `npm test`) seeds a fresh temporary database, starts the server on a free port for each suite (guest, workflow, admin, notify) with a fixed date, and runs it. It never touches your `skill.db`. npm cannot start scripts from a Windows UNC path (`\\server\share`); use `node tests/run.js` there. The front end is checked only by rendering pages in headless Edge, not by clicking.

## 7. Not done yet
Real SSO; email notifications; CSV / HR import page; Excel and PDF file export (Copy, CSV and Print work); a "start empty" option; readable CSV / JSON snapshots written into `DATA_DIR`.