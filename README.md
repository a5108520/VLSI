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
| `SKILL_START_EMPTY` | - | `1`: when `skill.db` does not exist yet, create an EMPTY database instead of the placeholder data (`start.sh`, `start.bat`; csh launcher: `START_EMPTY = 1`). |
| `SKILL_SNAPSHOT` | on | `0` switches the readable CSV snapshots off (see 3.11). |
| `SKILL_MAIL` | `off` (csh launcher: `dry-run`) | `off`, `dry-run` (mails are written as files, nothing is sent) or `on` (sends with `sendmail`). See 3.12. |
| `SKILL_MAIL_FROM` | `skill-dashboard@renesas.com` | Sender address of the mails. |
| `SKILL_BASE_URL` | - | Link used in mails and printed at start, e.g. `http://mlsl006.eda.renesas.com:8766`. The csh launcher builds it from the host name and port. |
| `SKILL_SENDMAIL` | `sendmail` | Command used when `SKILL_MAIL=on`. |
| csh launcher `PORT` | 8766 | A number, or `auto` (first free port from 8766 to 8799). The launcher checks the port before starting and stops with a clear message when it is taken. |
| csh launcher `DOMAIN` | `eda.renesas.com` | Appended to the host name when `hostname -f` returns only the short name, so the printed link is the full name. |

URL options (useful for links and tests): `?as=<email>` or `?as=guest`, `?exp=RTL,AI` (expand skill columns), `?hsubs=1` (sub-skills on the home bars), `?hview=status|level`, `?cf=Header~v1|v2;Header2~v` (preset column filters), `?pollms=<ms>` (refresh interval, default 5000), `?bell=open`.

## 3. Features

### 3.1 Roles and what each can see or do
| Role | Sees | Does |
|---|---|---|
| Engineer | own record and history | fills the self-evaluation; requests edits after approval |
| Reviewer | assigned engineers | fills the reviewer level and notes |
| Approver (section manager) | own section | sets the final level, approves, decides change requests |
| Department head | all sections, audit log | approves when reviewer and approver are the same person |
| Admin | everything, Admin console, audit log | configures skills, cycles, people, targets, level scale; has no scoring rights on its own (see below) |

**A person can hold several roles** (for example Engineer + Approver + Admin, or Admin + Reviewer). Rights are the union of all roles. `employee.role` is the primary role (order Engineer, Approver, DeptHead, Reviewer, Admin) and `employee.extra_roles` holds the others, comma separated. A person has ONE section. Admin ALONE cannot be a reviewer, approver or backup; Admin together with another role can. An address in `SKILL_ADMIN_EMAILS` always gets Admin on top of its own roles.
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
Every table header has an Excel-style filter (tick several values, search, Select all) like the Release plan page of Redmine-HTML. Totals and heatmap section rows stay visible. **Copy**, **CSV** and **Excel** (.xlsx, built in the browser by `public/xlsx.js`, no library) export only the visible rows; **PDF / Print** uses the browser's print.

### 3.5a Dialogs and editing from a cell
All confirmations and inputs are styled dialogs (no browser prompt boxes): Request edit, Send back, Approve, Reject, Close cycle (type the year), Deactivate placeholder people (type the text), and so on. Required fields are checked in the dialog, and an error from the server is shown inside it with your input kept. Esc or a click outside cancels. **Edit from a cell:** an approved sub-skill level in the engineers list and in the engineer panel is clickable; it opens "Request an edit" (new level, reason, optional evidence). Nothing changes until the approver accepts it. Not editable from a cell yet: skill-level cells (they are calculated from the sub-skills), the Exp cell, the L&D text and the inline engineer list of the section table (the server has no change request for L&D text or experience of others).

### 3.6 Notification bell
**To do** (drives the badge): a self-evaluation to fill, review requests, final judgements, approval and change requests, overdue items. **Sent / updates**: your change requests and their decisions (with the approver's comment), a record sent back to you, "Review done", and your approved final levels with the approver's and reviewer's notes. Review and approval to-dos show the notes of the previous stage. No email is sent.

### 3.7 Live refresh
The browser checks `/api/version` every 5 seconds while the tab is visible. The version changes whenever `skill.db` changes, so it also catches updates made by other users and by another server process on the same `DATA_DIR`. Read-only pages re-render in place (scroll position, expanded rows and filters are kept; skipped while you type or a filter popup is open). Forms and Admin pages show a "Data was updated by someone else, Refresh" notice instead, so nothing you typed is lost. The bell refreshes at the same time. Your own actions do not trigger the notice.

### 3.8 Admin console (`#admin/...`)
Overview; **Skills and sub-skills** (weights must total 100%, shares 100% per skill, changes apply from the next cycle, retiring keeps history); **Cycles and deadlines** (plan, open, close; opening creates drafts, prefills self levels from last year's finals, adds 1 year of experience, copies targets; closing makes the year read-only and cancels pending requests, after typing the year); **Roles and assignments** (reviewer, approver, backup; add user, deactivate / reactivate, deactivate placeholder people); **Targets** (per year, section and skill, default 3.5); **Level scale** (names, descriptors, colours); **E-mail** (mode, outbox, scan now, test mail, opt-out list). Every change is audited, and changes to a running cycle ask for confirmation.

### 3.9 Sign-in (email only, until SSO)
The first screen asks for a company email, or "continue as guest". Only emails of `SKILL_EMAIL_DOMAINS` that are in the people list sign in; anything else is rejected with a message. Until real people are loaded, the emails in `SKILL_ADMIN_EMAILS` sign in as Admin.

**This is not authentication.** No password is checked, so anyone who knows an email can act as that person. Use it on a trusted network only, until company SSO is connected (an open decision in the deck).

### 3.10 Editing any cell: proposals, basket, batch approval
- **Every cell can be edited, and every edit needs approval.** This covers final levels (skill or sub-skill, also empty "-" cells), Exp, and L&D plan / actual. It replaces the older "request an edit" described in 3.5a.
- **Three steps:** hover a cell for a tooltip (the pencil appears), click it for the details panel (value, status, cycle, assigned approver, level evidence), then **Propose changes**.
- **Basket:** a proposal goes into a basket bar at the bottom of the page (kept in the browser tab, one engineer at a time). Add several cells, then **Review and submit for approval**: one dialog lists every line as Current to Proposed, with one Evidence, one Reason and one Approver. It ends with "Pending approval, awaiting <name>".
- **Approver:** pick one of the people authorised for that engineer (default: the assigned approver). If one is chosen, only that person can decide the request. Who is reviewer or approver is still set per engineer in Admin > Roles & assignments.
- **Requests page:** each line can be approved or rejected, or a whole batch with **Approve all N** / **Reject all** (rejecting needs a comment). Batch approval is all or nothing.
- **Limits:** the basket is lost when the tab is closed. An approved edit of a level on a record that is not approved yet is stored, but averages and charts count finals only for approved records.
- **Fields** (API): `final_level:<SKILL>`, `final_sub:<id>`, `exp_years`, `ld_plan:<SKILL>`, `ld_actual:<SKILL>`.

### 3.11 Readable snapshots (CSV)
The database stays the only source of truth, but a copy that people can read and diff is written next to it:

    <DATA_DIR>/snapshot/people.csv, assessments.csv, sub_assessments.csv, change_requests.csv
    <DATA_DIR>/snapshot/tables/<table>.csv     one file per table
    <DATA_DIR>/snapshot/manifest.json          row counts and schema version

Files are written about 2 seconds after any change and at start-up, and only files whose content changed are rewritten. They are never read back. Admin can write them at once with `POST /api/admin/snapshot`. `SKILL_SNAPSHOT=0` switches them off.

### 3.12 E-mail notifications
- **Modes:** `SKILL_MAIL=off` (default), `dry-run` (each mail is written as a `.eml` file in `<DATA_DIR>/mail-dryrun/`, nothing is sent: read them first) and `on` (sends with the host's `sendmail`).
- **Events:** the cycle opens; a review or an approval is waiting for you; a change request is waiting for you, or was approved or rejected; your record was approved; due in 7 days and overdue (to the person who owes the action AND the engineer's manager).
- **No repeats:** every mail has a key (event + recipient) in the `mail_outbox` table, so the same mail is never sent twice, also after a restart. The first scan after switching to `on` marks existing events as skipped, so nobody gets old mail.
- **Safety:** `@example.com` addresses are never mailed in real mode; inactive and opted-out people get nothing. Admin API: `GET /api/admin/mail`, `POST /api/admin/mail/scan|test|optout` (Admin console > E-mail page: mode, recent mails with status and error, "Scan now", "Send test mail", opt-out).
- **The host must be able to send.** `sendmail` only works when the host has a mail service. On `mlsl006` it does not (`Connection refused by [127.0.0.1]`, no sendmail or postfix process). Test with `echo test | mail -s test <address>` on the host that will run the dashboard. If it does not arrive, run the dashboard on a host where it does, or get an SMTP relay host and port from IT (a direct SMTP sender is not built yet). Keep `dry-run` until a test mail arrives.

### 3.13 Admin notes
- **Roles & assignments:** name, role, section, experience, reviewer, approver and backup are all editable. A role, section or assignment change needs a reason and is audited. An approver or backup who is still assigned cannot move to a role that cannot approve, a reviewer, approver or backup who is still assigned cannot become Admin, there is one Approver per section, DeptHead and Admin get section "All", and nobody can change their own roles without confirming. Roles are tick boxes: a person may hold several (see 3.1). Taking a role away from someone who is still assigned needs confirmation, removes the assignments that no longer fit and is audited ("Changed role", "Cleared assignments"); one Approver per section also applies when Approver is an extra role; a section becomes "All" only when every role of the person is DeptHead or Admin. Closed years keep their stored snapshot.
- **Skill code can be renamed (Admin).** In Skills & sub-skills the Code box is editable. A code is 2-8 letters, digits or `_` (stored in capitals); `AVG` is reserved, and a code another skill already uses is refused (to swap two codes, rename one to a temporary code first). The rename also updates the targets and the pending change requests (`final_level:<CODE>`, `ld_plan:<CODE>`, `ld_actual:<CODE>`) in the same save and is audited; results are linked to the skill, so they follow the new code. Names, weights, shares and the retired flag can be changed as well; changes apply from the next cycle.
### 3.14 Past years, entered by hand (Admin)
Data from before the dashboard existed is entered cell by cell. Admin edits closed (past) years directly: no approval, but a reason is required and every edit is written to the audit log (action "Direct edit (closed year)").
1. **Skills & sub-skills:** set **Active from** to the first year the skill existed (for example 2023), for a new skill and for each of its sub-skills. You can lower it later, never raise it. Without this a past year has no skills.
2. **Cycles & deadlines > + Add past year:** enter the year (earlier than the first running or planned cycle). It is created as Closed and freezes today's people, skill names and level names for that year.
3. **Choose the year in the Year box**, open the Engineers list and click a cell: the panel shows **Edit directly (Admin)**. Enter the value and a reason (the reason is remembered for the next edit). Possible: sub-skill finals, L&D plan and actual, experience of that year. A skill level is calculated from its sub-skills (weighted mean, rounded half up); a skill without sub-skills can be set directly. Level 0 or blank clears a level.
4. **Targets:** Admin can set the targets of a closed year.
5. **People or skills added later:** the **Fill missing people / cells** button on a closed year adds them (also after lowering a skill's Active from).
- A person's status in a past year is Draft until a first level is entered; it then becomes Approved so it counts in averages and charts, and goes back to Draft when the last level is cleared.
- Past people who left must exist as inactive people; Admin can reach them in past years.
- Only final levels are entered (no past self or reviewer levels). Experience of a past year starts as today's value until you edit it. Open years still go through the form or change requests.
- Endpoints: `POST /api/admin/cycles/addpast`, `POST /api/admin/cycles/syncpast`, `POST /api/admin/direct-edit`. There is no CSV import (see section 7).
### 3.15 Targets set by managers
Section managers (Approver) and the department head have a **My targets** page (`#mytargets`, API `GET /api/my-targets`, `POST /api/my-targets/save`). A section manager sets the target of their own section per skill (blank = inherit the Department value); the department head sets the Department row. They write the same `target` table, so Admin sees the values in Admin > Targets. Open and planned years only; closed years and copying targets stay Admin only. Every change is audited.

### 3.16 Level definitions per skill and own targets
The 5 levels stay the same. Admin > Level scale has a second table, **Extra level definitions**: each line has a level (1-5), an optional title, a text, and a skill (a single skill such as AI_ML, or "All skills"). Admin adds, edits and deletes lines (table `level_def`, API `POST /api/admin/level-defs/save`, every change audited). The lines are shown under the assessment form (grouped: all skills, then each skill) and in the cell details panel (only the all-skill lines and the lines of that cell's skill; the current level is highlighted). Each person also enters an own **target level per skill** ("My target" column) in the self-evaluation form; this includes a section manager who also holds the Engineer role. It is the existing `assessment.target_level`. A line can also belong to one **sub-skill** (`level_def.subskill_id`, migration 8, schema 8): a sub-skill cell shows its own lines plus the lines of its skill and the all-skills lines; a skill cell shows no sub-skill lines. **Import people** (Admin > Roles & assignments > Import CSV, `POST /api/admin/people/import`): columns email, name, and optional roles (for example Reviewer+Admin), section, exp_years, reviewer, approver; comma or semicolon separated; a preview comes first, then all or nothing; emails that already exist are skipped; max 500 rows.

### 3.17 Bulk edit and adding people to past years
In the Engineers table, **Ctrl-click** selects or deselects a level cell and **Shift-click** selects the whole visible column (cells of skills that are calculated from sub-skills cannot be selected). A bar shows the count and "Set level for all". **Admin** saves at once (open or past year, reason required, all or nothing, max 200 cells, `POST /api/admin/direct-edit-bulk`; one "Bulk edit" audit line plus one line per cell). **Everyone else** adds the cells of ONE engineer to the basket for one approval. Skills without sub-skills are editable cells too, and the table keeps its scroll position after an edit. Past years stay frozen: Admin > Cycles > a closed year > **Add person** (`POST /api/admin/cycles/addperson`) adds one person who is an Engineer now to that year (or turns their stored non-Engineer row, for example a section manager, into an Engineer row) with a reason; "Fill missing people / cells" does not change existing rows.

### 3.18 Who is whose manager
An engineer's manager is simply their **assigned approver**. A section manager who is also an Engineer therefore reports to whoever approves them (normally the department head). It is kept up to date automatically when approvers or roles change, people are added or (de)activated; with no approver the manager is empty, and nobody is their own manager. Closed years keep the manager they had.

## 4. Data: where it lives and how it is structured

### 4.1 DATA_DIR layout
Everything the dashboard stores is in **one SQLite file**:

    <DATA_DIR>/skill.db            all data (people, skills, assessments, requests, audit log, read marks)
    <DATA_DIR>/skill.db-journal    exists only while a write is in progress (journal mode DELETE; WAL is not used because it is unsafe on network disks)

The pages read the database through the API, so nothing has to be regenerated. Next to it the server writes readable CSV snapshots (`<DATA_DIR>/snapshot/`, see 3.11) and, in e-mail dry-run mode, `<DATA_DIR>/mail-dryrun/*.eml` (see 3.12). Schema version: 6 (`schema_version` table). `DATA_DIR` is `SKILL_DATA_DIR`, or the folder of `SKILL_DB`.

### 4.2 Tables
| Table | One row per | Key columns |
|---|---|---|
| `employee` | person | code, name, email, section, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active |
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
- **Start over:** `node src/seed.js` rewrites the placeholder data and **wipes every table** of the database `SKILL_DATA_DIR` or `SKILL_DB` points to. `node src/seed.js --empty` keeps only the level scale and one planned cycle (see 4.3a).
- **Network disks:** SQLite file locking over NFS or SMB can fail with several writers ("database is locked"). If you see it, put `DATA_DIR` on a local disk and copy backups to the shared folder. Run only one server per database file.

### 4.3a Replacing the placeholder data with real data
The built-in data is 48 fake `@example.com` people, 6 example skills and fake results for 2023-2026. To remove it and start with your own:

1. **Stop the server and back up.** `kill <pid>`, then `cp $DATA_DIR/skill.db $DATA_DIR/skill_backup_<date>.db`.
2. **Wipe to an empty database** (in the Skill_Dashboard folder, with `SKILL_DATA_DIR` or `SKILL_DB` pointing at the database; csh: `setenv SKILL_DATA_DIR <folder>`):

        node src/seed.js --empty --force

   On Node 22.5 to 22.12 add `--experimental-sqlite` after `node`. It keeps the five level names and one planned cycle for the current year, removes every person, skill, result, request and audit entry, and first copies the database to `skill.db.bak-<time>`. Without `--force` it refuses to touch a database that holds data. `START_EMPTY = 1` in the csh launcher (or `SKILL_START_EMPTY=1`) only applies while `skill.db` does not exist yet.
3. **Sign-in domains.** In `run_skill_dashboard.csh` set `SKILL_EMAIL_DOMAINS` to `renesas.com` only, and keep your address in `SKILL_ADMIN_EMAILS` (it signs in as Admin before any person exists). Start with `nohup ./run_skill_dashboard.csh > skill_dashboard.log 2>&1 &`.
4. **Fill it in, in this order (Admin console):**
   1. Level scale: check the five level names.
   2. Skills & sub-skills: add your skills. Skill weights must total 100% and the shares of each skill's sub-skills 100%.
   3. Cycles & deadlines: set the three deadlines of the planned cycle.
   4. Roles & assignments > Add user: first the section managers (role Approver, one per section), then the department head, reviewers and engineers. Every engineer needs a reviewer and an approver; a cycle cannot open until they all have both.
   5. Open the cycle (it creates a draft for every engineer).
   6. Targets: set the department and section targets.
5. **Housekeeping.** Delete old `mail-dryrun/*.eml` files. The `snapshot/` files are rewritten by themselves.

Results of earlier years are entered by hand, see 3.14 (there is no CSV / HR import page); charts and history stay empty until you do that or a cycle is approved. Already running with the placeholder people and want to keep the setup? Admin > Roles & assignments > "Deactivate placeholder people" deactivates every `@example.com` person without deleting history.
### 4.4 API (JSON)
Read: `/api/meta`, `/api/home`, `/api/sections`, `/api/skills`, `/api/engineers`, `/api/heatmap`, `/api/engineer/<code>`, `/api/history/<code>`, `/api/form/<code>`, `/api/change-requests`, `/api/audit`, `/api/notifications`, `/api/version`. Write (POST, JSON): `/api/form/<code>/save|submit|reject|approve`, `/api/change-requests` and `/<id>/approve|reject|cancel`, `/api/notifications/read`, `/api/admin/...`. All take `?year=` and `?as=<email>`.

### 4.5 Added endpoints and tables
- **Change requests:** `GET /api/cell-info?code=&field=` (details panel), `POST /api/change-requests/batch`, `POST /api/change-requests/batch/<id>/approve|reject`. `change_request` has `chosen_approver_id` (migration 5) and `batch_id` (migration 6).
- **Admin:** `POST /api/admin/snapshot`, `GET /api/admin/mail`, `POST /api/admin/mail/scan|test|optout`; `POST /api/admin/people/save` and `people/add` take `roles` (array) or the old single `role`, plus `name`, `section`; `GET /api/meta` and `GET /api/admin/people` return `roles`.
- **Home:** `/api/home` returns `department` (all-engineers row) and `trend` for the last 12 years, each with its own `target`.
- **Past years (Admin):** `POST /api/admin/cycles/addpast|syncpast`, `POST /api/admin/direct-edit`; `cell-info` returns `directEdit` for Admin on a closed year.
- **Tables (no migration):** `mail_outbox`, `mail_state`, `mail_optout`.
## 5. Project files
    src/db.js          schema, migration, database path
    src/seed.js        placeholder data (wipes every table)
    src/server.js      HTTP server, read-only API, /api/version
    src/workflow.js    assessment workflow, change requests, audit log
    src/admin.js       Admin API
    src/notify.js      notifications
    src/snapshot.js    readable CSV snapshots
    src/mail.js        e-mail outbox and sender
    src/portcheck.js   used by the csh launcher: is the port free (or pick one)
    public/            front end (index.html, style.css, app.js, workflow.js, admin.js, notify.js, colfilter.js, modal.js, cell.js)
    tests/             API test suites and the runner
    run_skill_dashboard.csh, start.sh, start.bat   launchers

## 6. Tests
`node tests/run.js` (or `npm test`) seeds a fresh temporary database, starts the server on a free port for each suite (guest, workflow, admin, notify, empty, mail; plus the migration test) with a fixed date, and runs it. It never touches your `skill.db`. npm cannot start scripts from a Windows UNC path (`\\server\share`); use `node tests/run.js` there. The front end is checked only by rendering pages in headless Edge, not by clicking.

## 7. Not done yet
Real SSO; CSV import of past-year results (past years are entered cell by cell, see 3.14; people can be imported from a CSV file, see 3.16); a separate PDF file download (use Print > Save as PDF); sending e-mail from a host without a mail service (needs an SMTP relay, see 3.12); a "write snapshot now" button (dropped: snapshots are not needed); a mail when a record is sent back.