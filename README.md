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
| `SKILL_MAIL` | `off` (csh launcher: `dry-run`) | `off`, `dry-run` (mails are written as files, nothing is sent) `on` (sends with `sendmail`) or `agent` (the server only queues, a script on another host sends: see 3.12). |
| `SKILL_MAIL_FROM` | `skill-dashboard@renesas.com` | Sender address of the mails. |
| `SKILL_BASE_URL` | - | Link used in mails and printed at start, e.g. `http://mlsl006.eda.renesas.com:8766`. The csh launcher builds it from the host name and port. |
| `SKILL_SENDMAIL` | `sendmail` | Command used when `SKILL_MAIL=on` (and by `tools/mail_agent.js`). |
| `SKILL_MAIL_TOKEN` / `SKILL_MAIL_TOKEN_FILE` | - | Secret of the mail agent and of the Teams agent, the same value on the dashboard host and on the agent host. The csh launcher creates `~/.skill_mail_token`. See 3.12 and 3.14. |
| `SKILL_TEAMS` | `off` (csh launcher: `agent`) | `agent`: the server queues Teams cards for `tools/teams_agent.csh` (3.14). |
| `SKILL_TEAMS_DIGEST` | `off` | `on` switches the daily digest on (one message per person on working days, only when something is open). Off by default: the bell shows the same items. |
| `SKILL_TEAMS_DIGEST_AT` | `08:30` | Time of the daily digest on working days (only with `SKILL_TEAMS_DIGEST=on`). |
| `SKILL_TEAMS_SCAN_EVERY` | `50` | Seconds between two scans for new cards while the agent polls. |
| `SKILL_TEAMS_ALLOW_EXAMPLE` | - | Tests only: `1` lets `@example.com` people receive cards. |
| csh launcher `PORT` | 8766 | A number, or `auto` (first free port from 8766 to 8799). The launcher checks the port before starting and stops with a clear message when it is taken. |
| csh launcher `DOMAIN` | `eda.renesas.com` | Appended to the host name when `hostname -f` returns only the short name, so the printed link is the full name. |

URL options (useful for links and tests): `?as=<email>` or `?as=guest`, `?exp=RTL,AI` (expand skill columns), `?hsubs=1` (sub-skills on the home bars), `?hview=status|level`, `?cf=Header~v1|v2;Header2~v` (preset column filters), `?pollms=<ms>` (refresh interval, default 5000), `?bell=open`.


## 3. Features

### 3.1 Roles, departments and sections
| Role | Sees | Does |
|---|---|---|
| Engineer | own record and history | fills the self-evaluation; proposes edits |
| Reviewer | assigned engineers | fills the reviewer level and notes |
| Approver (section manager) | own section of own department | sets the final level, approves, decides change requests, sets the section target |
| Department head (DeptHead) | every department (read only outside their own), audit log | approves in their OWN department when reviewer and approver are the same person; sets the department target |
| Admin | everything, Admin console, audit log | configures skills, cycles, people, targets, level scale; has no scoring rights on its own |
| Guest | home, section table and skill table only (no emails, no engineer data) | read only |

- **Several roles per person** (for example Engineer + Approver + Admin). Rights are the union of the roles. `employee.role` is the primary role (order Engineer, Approver, DeptHead, Reviewer, Admin), `employee.extra_roles` holds the others. Admin ALONE cannot be a reviewer, approver or backup; Admin with another role can. An address in `SKILL_ADMIN_EMAILS` always gets Admin on top of its own roles.
- **One department and one section inside it** per person (`employee.department`, default `Default`). A section name is unique only inside its department, so two departments may both have a section "A". DeptHead and Admin have section "All".
- **One Approver per (department, section).** Reviewer and approver are set per engineer (`reviewer_id`, `approver_id`, `backup_approver_id`); assigning across departments is allowed and is Admin's judgement (a DeptHead named as approver or backup can then approve there).
- **Who is whose manager:** an engineer's `manager_email` is their assigned approver (kept up to date when approvers or roles change, people are added or (de)activated; none = empty; nobody is their own manager). The manager shown for a SECTION (home card, section table, list) is the section's Approver, else the most common manager among its engineers. Closed years keep what they had; a closed year now keeps all roles (`cycle_employee.extra_roles`, migration 12; older years were filled from the current roles, an estimate you can correct in Admin > Past years). Guests see no managers.

### 3.2 Assessment workflow and scoring
Each engineer and year moves through **Not started (stored as Draft), Goals set (only in cycles with a goal date), Self-evaluated, Reviewed, Final judged, Approved**. The flow, step by step:

| Step | Who | What happens | Moves to |
|---|---|---|---|
| 0. Open the cycle | Admin | Admin > Cycles: plan the year, set the deadlines (Goal due is optional), then **Open**. Every active engineer gets a record in Draft and the cycle's targets are copied. | Not started |
| 1. Personal goals (optional) | Engineer | Only when the cycle has a Goal due date. Set a goal level for every sub-skill (the skill goal is the weighted mean), then **Submit goals**. The self-evaluation stays locked until then. The engineer can **Reopen goals** until the self-evaluation is submitted. | Goals set |
| 2. Self-evaluation | Engineer | Rate each sub-skill 1-5, add notes and L&D plan / actual, then **Submit**. Submitting locks the stage. | Self-evaluated |
| 3. Review | Reviewer | Enter reviewer levels and notes for each sub-skill, then **Submit**. The engineer does not see them before approval. | Reviewed |
| 4. Final judgement | Approver (the DeptHead of the department when reviewer and approver are the same person) | Set the final level of each sub-skill. A final that differs from the reviewer level by 2 or more needs a comment. Submit. | Final judged |
| 5. Approval | Approver | **Approve** makes the final levels official. The record is locked; later edits go through change requests (3.5). | Approved |

- **Send back:** from Self-evaluated onwards the person who owns the current step can send the record back one step; a comment is required. When a reviewer sends a record back to the engineer, the goals can be reopened as well.
- **Who cannot act:** nobody reviews or approves their own record, and Admin alone cannot review or approve (Admin together with another role can).
- **Deadlines:** each stage has its own deadline. Overdue = the deadline of the stage the engineer is in has passed; due soon = within 7 days. Both show in the lists, in the bell (3.6) and in the Teams digest (3.14).
- **Close the cycle:** Admin > Cycles > Close (the year is typed to confirm) makes every record of the year read-only and cancels pending change requests.
- **Audit:** every step writes an audit row (who, when, before, after, version). Only the final levels of an Approved engineer are official and counted; a skill without one shows "-", never 0.

- Everyone rates each **sub-skill** 1-5. The skill level is the weighted mean of its sub-skills (by share), **rounded half up**; the approver may override it with a comment. A final that differs from the reviewer by 2 or more needs a comment; a gap (reviewer minus self) of 1 or more is flagged.
- Engineer average = mean of the skill finals. Section average = mean of its approved engineers. Department average = mean of all approved engineers (not the mean of sections). One decimal.
- **Personal goals first (optional per cycle):** when a cycle has a **Goal due** date (Admin > Cycles), each engineer first sets a personal goal for every sub-skill (the skill goal is the weighted mean) and submits it; the self-evaluation stays locked until then. Goal due is on or before the self-evaluation deadline, and a missed goal deadline counts as overdue. **Fill from past year** works in this step (last year's goal, else last year's final level); opening such a cycle no longer prefills the self levels. The engineer can **Reopen goals** until the self-evaluation is submitted; after that the reviewer's **Send back** can reopen them. Reviewer and approver see the goals in the form. Cycles without a Goal due keep the old flow. Audit: "Submitted goals", "Reopened goals". **Status labels:** the old "Draft" is shown as **Not started** (nothing submitted yet, or the goals are open), and **Goals set** appears between it and Self-eval. when the goals are submitted and the self-evaluation is still to do; hover a status pill to see who the record is waiting for. Home charts, the status filter and the lists use the same labels; the database values are unchanged. **Goals set** is shown only when goals were really submitted; an engineer who has not saved any goal shows Not started. When a goal date is added to a cycle that is already running, every engineer still in Draft goes back into the goal step (audited as "Goal step added to a running cycle"); engineers past Draft are not touched.
- Progress = approved / total. Overdue = the deadline of the stage the engineer is in has passed and the engineer is not approved. Due soon = within 7 days.
- The form (`#form/<code>`) also has L&D plan / actual boxes per skill and a "Personal goal" column (`assessment.target_level`, a person's own goal level, not the section target, also for a section manager who is an Engineer). **Level definitions** (Admin > Level scale; for all skills, one skill or one sub-skill) show under the form and in the cell panel. **Fill from past year:** while you can edit the form, pick one of the engineer's earlier approved years and click Fill; the final levels (skills and sub-skills), target and L&D plan / actual of that year are copied into EMPTY fields only, nothing is saved until you click Save draft, and you can change everything first. Notes are not copied (`GET /api/form/<code>/past?from=<year>`).

### 3.3 Pages
| Page | Content |
|---|---|
| `#home` | KPI cards (clickable: open the flat list filtered), "Final levels approved" card with a trendline (cumulative approvals, change vs the same day last year and 7 days ago, rebuilt from approval dates), average final level by year (Target and Final bars, last 12 years, each year's own target), status and skill cards (sub-skills toggle), Section card (By skill / status / level). The Section card groups the sections under **department rows with that department's totals**. With two or more departments a **Department switcher** (All, each department) redraws the KPIs, charts and skill bars for one department (`GET /api/home?department=`). |
| `#sections/section` `skill` `flat` | the table views; **By section** is the main one: department rows, each expanding into its sections, which expand in place into their engineers. Guests see the simple section table (approval counts and skill averages). |
| `#heatmap/<section>` and `#sections/engineer` | the same engineers list (starting view only) |
| engineer panel (`#engineer/<code>`) | side panel: self, reviewer, final, gap, target, last five years, sub-skills, L&D per skill; Esc closes it. History tab: approved finals for all years, L&D per year (year dropdown) |
| `#form/<code>` | the assessment form for the current stage |
| `#requests` | change requests: approve, reject, cancel, revise |
| `#audit` | audit log (Admin and department head) |
| `#mytargets` | Team targets (Approver: own section, DeptHead: own department; the bell asks them to set it when nothing is set) |
| `#admin/...` | Admin console (3.8) |

**Department rows and labels.** A department row always shows its stats: engineers, approved, avg / target, overdue, gaps. With ONE department (everybody in `Default`) the screens look as before plus that row. With two or more departments sections are labelled `Department/Section`, the Engineers list and the skill table get a **Department filter**, and `/api/sections`, `/api/heatmap` and `/api/home` return `department` and the plain section `name`. The hash route keeps `Department/Section` in one piece.

### 3.4 Tables: filters, export, dialogs
Every table header has an Excel-style filter (tick values, search, Select all); totals and group rows stay visible. The engineers list has filters for department (when there are two or more), section, manager, status, skill level and experience, sortable columns, and skill columns that expand into sub-skills (the click keeps scroll position). Sub-skill headers are light blue with the parent code above the name. **Copy**, **CSV**, **Excel** (`public/xlsx.js`, built in the browser, no library) export the visible rows; **PDF / Print** uses the browser's print. All confirmations and inputs are styled dialogs (required fields checked in the dialog; Esc or a click outside cancels).

### 3.5 Editing any cell: proposals, basket, approval
- **Every cell can be edited and every edit needs approval:** final levels (skill or sub-skill, also empty "-" cells), Exp and L&D plan / actual, in any state of an open cycle. Skills that have sub-skills are calculated (edit a sub-skill instead). The L&D cell of the engineers list shows the skill with the largest gap to target, else the first skill that has L&D text, else the first skill, so it can always be clicked.
- **Three steps:** hover (tooltip, pencil), click (details panel: value, status, cycle, assigned approver, level evidence and definitions, pending request), **Propose changes** (only the proposed value).
- **Basket:** proposals go to a basket bar at the bottom (browser tab only, one engineer at a time). **Review and submit for approval** lists every line as Current to Proposed with one Evidence, one Reason and one Approver (a person authorised for that engineer; default the assigned approver; if chosen, only that person can decide).
- **Requests page:** approve or reject per line, or **Approve all N / Reject all** per batch (all or nothing; rejecting needs a comment). A rejected request can be **revised and resent** (lines return to the basket). Cancel only while Pending.
- **Admin** sees **Edit directly (Admin)** in the panel: saved at once, reason required, audited ("Direct edit (open year)" / "(closed year)").
- Limits: an approved edit of a level on a record that is not Approved is stored, but averages count finals only for Approved records.

### 3.6 Notification bell and live refresh
**To do** (drives the badge): a self-evaluation to fill, review requests, final judgements, approvals and change requests, overdue items. **Sent / updates**: your change requests and decisions (with comments), a record sent back, "Review done", approved final levels with the notes. For a DeptHead only the engineers of their own department (when reviewer = approver) appear. The browser checks `/api/version` every 5 seconds; read-only pages redraw in place (scroll, expanded rows, filters kept), forms and Admin pages show a "Data was updated by someone else, Refresh" notice.

### 3.7 Sign-in (email only, until SSO)
The first screen asks for a company email or "continue as guest". Only emails of `SKILL_EMAIL_DOMAINS` that are in the people list sign in; until real people exist the emails in `SKILL_ADMIN_EMAILS` sign in as Admin. **This is not authentication:** no password is checked. Trusted network only, until company SSO is connected.
### 3.8 Admin console (`#admin/...`)
Overview; **Skills and sub-skills** (weights total 100%, shares 100% per skill; changes apply from the next cycle, retiring keeps history; the **code can be renamed**: 2-8 letters, digits or `_`, `AVG` reserved, duplicates refused, and the rename also updates targets and pending requests); **Cycles and deadlines** (plan, open, close: opening creates drafts, prefills self levels from last year's finals, adds 1 year of experience and copies targets; closing makes the year read-only and cancels pending requests, after typing the year); **Roles and assignments** (3.9); **Targets** (3.13); **Level scale** (names, descriptors, colours, plus extra level definitions per skill or sub-skill, table `level_def`); **E-mail** (3.12). Every change is audited and changes to a running cycle ask for confirmation. **Past years** (3.10) is the tab for the people records of closed years and for renaming a department. **Admin has all rights:** risky changes ask for confirmation instead of being blocked, a cell of an OPEN year can be edited directly, a planned year stays blocked.

### 3.9 Roles and assignments (people, departments, bulk edit, import)
- **Columns:** name, email, code, roles (tick boxes), **Dept**, section, experience, reviewer, approver, backup approver. Name, email, code, roles, department, section and assignments are all editable. A role, department, section or assignment change needs a reason and is audited; a name or experience change does not.
- **Rules:** an approver or backup still assigned cannot move to a role that cannot approve; a reviewer, approver or backup still assigned cannot become Admin; one Approver per (department, section), also when Approver is an extra role; nobody changes their own roles without confirming; a section becomes "All" only when every role of the person is DeptHead or Admin. Taking a role from someone who is still assigned needs confirmation, removes the assignments that no longer fit and is audited ("Changed role", "Cleared assignments"). Closed years keep their stored snapshot.
- **Also apply to past years:** the box next to Save lets you write the saved change (name, email, department, section, reviewer, approver, backup) into the people records of the closed years you choose, with a reason (`applyYears`). Role and experience stay per year.**Save all changes** saves every edited row of the visible list at once with ONE reason (`POST /api/admin/people/save-bulk`, max 200 people, one transaction, all or nothing, the error names the person; a 409 about a second manager, an approver still assigned or your own roles offers a retry with force; audit line "Bulk edit of people"). Changing your OWN email this way does not keep you signed in: sign in again.
- **Add user:** email, name, roles, department (default `Default`), section, experience, reviewer, approver (blank = the section's manager). **Deactivate / Reactivate** keeps history; "Deactivate placeholder people" deactivates every `@example.com` person.
- **Import CSV** (preview first, then all or nothing, max 500 rows, comma or semicolon): columns `email`, `name`, optional `roles` (for example `Reviewer+Admin`), `department` (or `dept`), `section`, `exp_years`, `reviewer`, `approver`. Emails that already exist are skipped.
- **Bulk change (Roles & assignments > Bulk change...):** change ONE field for many people at once. Who: department, section, role (current active people). What: department, section, add or remove a role, reviewer / approver / backup (set, or replace From with To), add years of experience, deactivate or reactivate. Where: the current data and, with "past years" (all, none or a list), the same rows of those closed years. A preview lists every person (before to after) and any error; nothing is saved until you confirm with one reason, and one error cancels everything (`POST /api/admin/people/bulk-change`, `apply:false` = preview). The same rules as a single Save apply (one Approver per department and section, and so on). Targets: **Bulk change...** on the Targets page sets one skill (or all) on all rows, department rows, section rows or one department (`POST /api/admin/targets/bulk`). To rename a department together with its targets use **Rename a department** on the Past years tab. in the Engineers table Ctrl-click selects a level cell, Shift-click the whole visible column (cells calculated from sub-skills cannot be selected); a bar offers "Set level for all". Admin saves at once (open or past year, reason required, max 200 cells, `POST /api/admin/direct-edit-bulk`, one "Bulk edit" audit line plus one per cell); everyone else adds the cells of ONE engineer to the basket.

### 3.10 Past years, entered by hand (Admin)
Data from before the dashboard existed is entered cell by cell (no CSV import of results). Admin edits closed years directly: no approval, a reason is required, audit action "Direct edit (closed year)".
1. **Skills & sub-skills:** set **Active from** to the first year the skill existed (for a skill and each sub-skill). It can be lowered later, raised only with confirmation. Without it a past year has no skills.
2. **Cycles & deadlines > + Add past year:** the year (earlier than the first running or planned cycle). It is created Closed and freezes today's people (with department), skill names and level names.
3. Choose the year in the Year box, open the Engineers list and click a cell: **Edit directly (Admin)**. Possible: sub-skill finals, skills without sub-skills, L&D plan / actual, experience of that year. Level 0 or blank clears a level.
4. **Targets:** Admin can set the targets of a closed year.
5. **Fill missing people / cells** adds people or skills created later; it never rewrites existing rows (past years are frozen on purpose). **Add person** puts one person who is an Engineer now into a closed year (or turns a stored non-Engineer row into an Engineer row), with a reason.
- A person's status in a past year is Draft until a first level is entered, then Approved (counts in averages), and back to Draft when the last level is cleared. People who left must exist as inactive people. Only final levels are entered. Experience of a past year starts as today's value until you edit it.
- **Anything you change in the Admin page can also be applied to past years** (none, one, several or all closed years, always with a reason, audited as "Applied to past years"): people (3.9), skill names, weights and sub-skill names and shares (Skills & sub-skills), level names, descriptors, evidence and colours (Level scale), and targets (Targets). Pick the years in the **Also apply to past years** box next to Save (Ctrl-click for several, "All past years" for every closed year). Not copied: role and experience (they are specific to a year; use Edit directly), "Active from", and level definition lines (`level_def` is not stored per year).
- **Past years tab** (Admin > Past years): choose a closed year and edit the people records it stores (name, department, section, role, manager, reviewer, approver, backup) one person at a time, with a reason. **Rename a department** there: choose the old name, the new name and where it applies (current people and all past years, current only, current and the selected year, all past years only, the selected year only). Targets of the department follow the new name. It is refused when a section would get two Approvers.
- Endpoints: `POST /api/admin/cycles/addpast|syncpast|addperson`, `POST /api/admin/direct-edit`, `GET /api/admin/past-people?py=<year>`, `POST /api/admin/past-people/save`, `POST /api/admin/departments/rename`; the save endpoints of people, skills, scale and targets take `applyYears` (`'all'`, a year or a list) and `reason`.

### 3.11 Readable snapshots (CSV)
The database stays the only source of truth; a readable copy is written next to it:

    <DATA_DIR>/snapshot/people.csv, assessments.csv, sub_assessments.csv, change_requests.csv
    <DATA_DIR>/snapshot/tables/<table>.csv     one file per table
    <DATA_DIR>/snapshot/manifest.json          row counts and schema version

Written about 2 seconds after any change and at start-up, only files whose content changed; never read back. `POST /api/admin/snapshot` writes them at once (no Admin button: dropped, not needed). `SKILL_SNAPSHOT=0` switches them off. `people.csv` has no department column.

### 3.12 E-mail notifications
- **Status: no host may send e-mail, so mail stays in `dry-run` and Teams (3.14) is used.** `sendmail` on `hcmetxc003` only queues locally ("Deferred: Connection refused by [127.0.0.1]"), and `tools/mail_agent.csh` reports "sent" when sendmail exits 0, which does NOT prove delivery. The mail agent below is kept for the day a real mail server is available.
- **Modes:** `SKILL_MAIL=off` (default), `dry-run` (each mail is written as a `.eml` file in `<DATA_DIR>/mail-dryrun/`, nothing is sent: read them first), `on` (sends with the host's `sendmail`).
- **Events:** the cycle opens; a review or an approval is waiting for you; a change request is waiting for you or was approved or rejected; your record was approved; due in 7 days and overdue (to the person who owes the action AND the engineer's manager). Approval mails go to the approver and backup, or, when reviewer = approver, to the DeptHead of the engineer's own department. No mail is sent when a record is sent back.
- **No repeats:** every mail has a key (event + recipient) in `mail_outbox`; recipients are de-duplicated. The first scan after switching to `on` marks existing events as skipped.
- **Safety:** `@example.com` is never mailed in real mode; inactive and opted-out people get nothing. Admin console > E-mail: mode, recent mails with status and error, Scan now, Send test mail, opt-out. API: `GET /api/admin/mail`, `POST /api/admin/mail/scan|test|optout`.
- **The dashboard host must not send (IT rule): use the agent mode.** `SKILL_MAIL=agent`: the server scans and queues mails as before but never sends. A small agent runs on a host where `sendmail` works, fetches the queued mails and reports each outcome; both calls need the secret token (`Authorization: Bearer`, because sign-in is email only). A failed mail is retried and marked failed after 5 attempts; a mail reported twice is ignored. While the agent does not run, mails just stay queued. The first scan after switching to `agent` marks existing events as skipped, like `on`. **Setup, two commands:** (1) on the dashboard host run `run_skill_dashboard.csh`: it sets agent mode, creates `~/.skill_mail_token` (chmod 600) if it is missing and prints the token; (2) on the host that can send run `csh tools/mail_agent.csh`: it needs only csh, curl and sendmail, asks for the token once (pasted, then kept in `~/.skill_mail_token`), then checks every 60 seconds and sends. Stop it with Ctrl+C; to keep it running after logout use `nohup csh tools/mail_agent.csh >& ~/skill_mail_agent.log &` (stop: `pkill -f mail_agent.csh`). Options: `-dry` (shows what would be sent, sends nothing) and `-once`. `SKILL_URL` (default `http://mlsl006.eda.renesas.com:8766`), `SKILL_MAIL_TOKEN_FILE` and `SKILL_SENDMAIL` are optional. Run only one copy. Endpoints: `GET /api/mail/next` (one mail as plain text, headers `X-Mail-Id` and `X-Mail-To`, 204 when nothing is queued), `GET /api/mail/pending` (JSON list), `POST /api/mail/result`. `tools/mail_agent.js` is a Node version of the same agent for a host that has Node. Admin > E-mail shows the mode, whether the token is set and when the agent was last seen. One mail per event, no digest.

### 3.13 Targets
Per year, per scope and per skill (or `AVG`); default 3.5. **Scopes:** `Department` (everybody, and the Default department), `Dept:<name>` (one department), then one scope per section (plain name in the Default department, `Dept/Section` in another). The value used is the first that is set: the exact scope, then `Dept:<name>`, then `Department`. **My targets** (`#mytargets`, `GET /api/my-targets`, `POST /api/my-targets/save`): an Approver sets the target of their own section (blank = inherit), a DeptHead the target of their own department; open and planned years only. Closed years and copying targets stay Admin only. Same `target` table, so Admin sees the values in Admin > Targets. Every change is audited. Admin can copy a change of the open year into chosen closed years (Also apply to past years).
### 3.14 Teams notifications
- **Why Teams:** no host may send e-mail (3.12), so the notifications go to Microsoft Teams instead. The dashboard server does not post anything itself: with `SKILL_TEAMS=agent` it builds the messages (Adaptive Cards) and queues them in the table `teams_outbox`. `tools/teams_agent.csh` runs on a host that can reach Teams, fetches the cards one by one and posts each to the personal webhook of the recipient. The agent needs only csh and curl.
- **What is sent:** (1) an optional **daily digest** (OFF by default, `SKILL_TEAMS_DIGEST=on` switches it on) per person on working days, from `SKILL_TEAMS_DIGEST_AT` (default 08:30), only when that person has something open (the same items as the bell: goals, self-evaluation, review, final judgement, approval, change requests, overdue, targets); (2) one short message when a change request of the person was **approved or rejected** and when the person's levels were **approved**. A card holds titles, counts and a link only: no levels, no old or new values, no reasons or comments. The first scan marks existing events as skipped, so nobody gets a flood.
- **Webhooks:** Admin > **Teams** lists the people. Paste the Teams (Workflows) webhook link of a person and Save; Remove deletes it; Send test queues a test message. A link works like a password: it is stored in the database, never shown again (only "set" / "not set"), never written to the audit log or the CSV snapshots, and handed only to the agent that sends the secret token. People without a link are skipped (status skipped) and get nothing. The **Messages** column has Opt out / Opt in per person (table `teams_optout`, separate from the e-mail opt-out, audited "Teams opt-out"); messages already queued for an opted-out person are skipped.
- **Where the agent runs:** on any host that can reach Teams over https. `run_skill_dashboard.csh` starts it on the dashboard host itself, in the background (log `~/skill_teams_agent.log`), and stops it when the dashboard stops (Ctrl+C or kill); a leftover agent of an earlier start is stopped first, so only one copy runs. Set `TEAMS_AGENT = 0` in the launcher to run it yourself. Test reachability from the host with `curl -sS -m 10 -o /dev/null -w '%{http_code}\n' https://login.microsoftonline.com` (000 = blocked or a proxy is needed; 302 = reachable).
- **Start:** just run `./run_skill_dashboard.csh`: it sets `SKILL_TEAMS agent`, creates `~/.skill_mail_token` if it is missing and starts the agent. By hand (another host, or `TEAMS_AGENT = 0`): `csh tools/teams_agent.csh` asks for the token once, then checks every 60 seconds; Ctrl+C stops it; `nohup csh tools/teams_agent.csh >& ~/skill_teams_agent.log &` keeps it running after logout (stop: `pkill -f teams_agent.csh`). Options: `-dry` (shows what would be posted, posts nothing) and `-once`. Run only one copy. Optional: `SKILL_URL` (default `http://mlsl006.eda.renesas.com:8766`), `SKILL_MAIL_TOKEN_FILE`, and the fallback file `~/.teams_webhook` (lines `email=URL`, chmod 600) for a link not set in Admin.
- **Safety:** `@example.com` people and opted-out people get nothing; a failed post is retried and marked failed after 5 attempts; a card reported twice is ignored. Endpoints (token required, not the email sign-in): `GET /api/teams/next` (one card as JSON, headers `X-Teams-Id`, `X-Teams-To`, `X-Teams-Hook`; 204 when nothing is queued), `POST /api/teams/result`. Admin API: `GET /api/admin/teams`, `POST /api/admin/teams/hook|test|optout`.
- **Not verified on a real host:** the posting itself (`tools/teams_agent.csh` and the Adaptive Card are untested against real Teams webhooks), and whether a webhook shows the card the way the Redmine reports do.

## 4. Data: where it lives and how it is structured

### 4.1 DATA_DIR layout
Everything the dashboard stores is in **one SQLite file**:

    <DATA_DIR>/skill.db            all data (people, skills, assessments, requests, audit log, read marks)
    <DATA_DIR>/skill.db-journal    exists only while a write is in progress (journal mode DELETE; WAL is not used because it is unsafe on network disks)

The pages read the database through the API, so nothing has to be regenerated. Next to it the server writes readable CSV snapshots (`<DATA_DIR>/snapshot/`, see 3.11) and, in e-mail dry-run mode, `<DATA_DIR>/mail-dryrun/*.eml` (see 3.12). `DATA_DIR` is `SKILL_DATA_DIR`, or the folder of `SKILL_DB`.

### 4.2 Tables
| Table | One row per | Key columns |
|---|---|---|
| `employee` | person | code, name, email, **department**, section, manager_email, exp_years, role, extra_roles, reviewer_id, approver_id, backup_approver_id, active |
| `skill` | skill | code, name, weight (%), active_from, retired_from, sort_order |
| `subskill` | sub-skill | skill_id, name, share (% inside the skill), active_from, retired |
| `level_scale` | level 1-5 | name, descriptor, evidence, color |
| `level_def` | extra level definition | skill_id (empty = all skills), subskill_id, level, title, body |
| `cycle` | year | state (Planned / Open / Closed), self_due, review_due, final_due |
| `assessment_status` | engineer and year | status (Draft ... Approved), opened, updated_after_review, updated_at |
| `assessment` | engineer, year, skill | self_level, reviewer_level, final_level (derived from sub-skills unless overridden), notes, target_level, ld_plan, ld_actual, version |
| `sub_assessment` | engineer, year, sub-skill | self_level, reviewer_level, final_level, notes |
| `target` | year, scope, skill | scope = `Department`, `Dept:<name>` or a section (`A` in Default, `Dept/A` elsewhere); skill = a skill code or AVG; value |
| `change_request` | edit after approval | employee_id, year, field, old_value, new_value, reason, evidence, requester_id, decision, decided_by, decision_comment, chosen_approver_id, batch_id |
| `audit_log` | action | ts, actor, action, object, before, after, version |
| `schema_version` | applied migration | version, name, applied_at |
| `cycle_skill` / `cycle_subskill` / `cycle_level` | year and skill / sub-skill / level | name, weight or share, level texts as they were when the cycle opened |
| `cycle_employee` | year and person | name, email, section, **department**, manager, experience, role, reviewer, approver, backup, active as recorded when the cycle closed |
| `notif_read` | person and notification | which "Sent / updates" items are read |
| `mail_outbox`, `mail_state`, `mail_optout` | mail / state / opt-out | see 3.12 |

Relations: `employee` points to its reviewer, approver and backup (also `employee`). `assessment` and `sub_assessment` belong to `employee` and `cycle`; `sub_assessment` also belongs to `subskill`. Roles are `Engineer`, `Reviewer`, `Approver`, `DeptHead`, `Admin`. Statuses are `Draft`, `SelfEvaluated`, `Reviewed`, `FinalJudged`, `Approved`.

**People are frozen per year.** When a cycle closes, `cycle_employee` records each person as they were (name, section, department, manager, role, reviewer, approver, backup, experience). Closed years read only from it, so later moves, deactivations and the yearly +1 experience never change history, charts or trends; the open year stays live. Experience of years closed before this feature is an estimate (today's value minus the years since). Which skills existed in which year is kept by `active_from` / `retired_from`; skill names and weights, sub-skill names and shares and level labels are **snapshotted per cycle** when it opens, so an Admin edit applies from the next cycle. The section, department and manager filter lists are built from today's people.

**Schema version 13** (`schema_version`). When the server starts, `src/db.js` creates missing tables and applies any new numbered migration in one transaction: 5 `change_request.chosen_approver_id`, 6 `change_request.batch_id`, 7 `employee.extra_roles`, 8 `level_def.subskill_id`, 9 and 10 manager data fixes, 11 `department` on `employee` and `cycle_employee` (default `Default`), 12 `cycle_employee.extra_roles` (closed years keep all roles), 13 the goal step (`cycle.goal_due`, `assessment_status.goal_done`, `sub_assessment.goal_level`). A database newer than the program is refused with a message, so never run old code on it. **Before you update the program on a shared `DATA_DIR`, copy `skill.db` as a backup**, and try a new version on a copy first.

### 4.3 Maintaining the data
- **Change the data folder:** stop the server, copy `skill.db` to the new folder, set `DATA_DIR` in `run_skill_dashboard.csh` (or `SKILL_DATA_DIR`) and start again.
- **Backup:** copy `skill.db` while no one is writing (no `skill.db-journal` next to it), for example `cp skill.db skill_backup_<date>.db`. Restore by copying it back with the server stopped.
- **Inspect:** `node -e "const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(process.argv[1],{readOnly:true});console.log(d.prepare('SELECT status,COUNT(*) c FROM assessment_status WHERE year=2026 GROUP BY status').all())" <DATA_DIR>/skill.db`
- **Start over:** `node src/seed.js` rewrites the placeholder data and **wipes every table** of the database `SKILL_DATA_DIR` or `SKILL_DB` points to. `node src/seed.js --empty` keeps only the level scale and one planned cycle (see 4.4).
- **Network disks:** SQLite file locking over NFS or SMB can fail with several writers ("database is locked"). Put `DATA_DIR` on a local disk and copy backups to the shared folder. Run only one server per database file.

### 4.4 Replacing the placeholder data with real data
The built-in data is 48 fake `@example.com` people (all in the `Default` department), 6 example skills and fake results for 2023-2026. To remove it and start with your own:

1. **Stop the server and back up:** `kill <pid>`, then `cp $DATA_DIR/skill.db $DATA_DIR/skill_backup_<date>.db`.
2. **Wipe to an empty database** (in the Skill_Dashboard folder, with `SKILL_DATA_DIR` or `SKILL_DB` pointing at the database; csh: `setenv SKILL_DATA_DIR <folder>`):

        node src/seed.js --empty --force

   On Node 22.5 to 22.12 add `--experimental-sqlite` after `node`. It keeps the five level names and one planned cycle for the current year, removes every person, skill, result, request and audit entry, and first copies the database to `skill.db.bak-<time>`. Without `--force` it refuses to touch a database that holds data. `START_EMPTY = 1` in the csh launcher (or `SKILL_START_EMPTY=1`) only applies while `skill.db` does not exist yet.
3. **Sign-in domains:** in `run_skill_dashboard.csh` set `SKILL_EMAIL_DOMAINS` to `renesas.com` only and keep your address in `SKILL_ADMIN_EMAILS`. Start with `nohup ./run_skill_dashboard.csh > skill_dashboard.log 2>&1 &`.
4. **Fill it in, in this order (Admin console):** level scale; skills and sub-skills (weights total 100%, shares 100%); cycles and deadlines of the planned cycle; Roles & assignments > Add user or Import CSV: first the section managers (role Approver, one per department and section), then the department head(s), reviewers and engineers, with their **department** (blank = `Default`); every engineer needs a reviewer and an approver, or the cycle cannot open; open the cycle; set the targets.
5. **Housekeeping:** delete old `mail-dryrun/*.eml` files. The `snapshot/` files are rewritten by themselves.

Results of earlier years are entered by hand (3.10). To keep the setup but drop the placeholders: Roles & assignments > "Deactivate placeholder people".

### 4.5 API (JSON)
All take `?year=` and `?as=<email>`.
- **Read:** `/api/meta` (also `departments`, `sections`, `managers`, `levelDefs`), `/api/home` (`?department=`; sections with `department` and `name`; `departments` totals), `/api/sections` (sections and `departments`), `/api/skills` and `/api/engineers` (`?section=`, `?department=`, `?manager=`), `/api/heatmap`, `/api/engineer/<code>`, `/api/history/<code>`, `/api/form/<code>`, `/api/cell-info?code=&field=`, `/api/change-requests`, `/api/audit`, `/api/notifications`, `/api/my-targets`, `/api/version`.
- **Write (POST, JSON):** `/api/form/<code>/save|submit|reject|approve`, `/api/change-requests` and `/batch`, `/<id>/approve|reject|cancel`, `/batch/<id>/approve|reject`, `/api/notifications/read`, `/api/my-targets/save`.
- **Admin:** `/api/admin/people` (GET), `people/save`, `people/save-bulk`, `people/add`, `people/active`, `people/import`, `people/deactivate-domain`, `cycles/save|plan|open|close|addpast|syncpast|addperson`, `direct-edit`, `direct-edit-bulk`, `past-people` (GET, `save`), `departments/rename`, `level-defs/save`, `snapshot`, `mail`, `mail/scan|test|optout`, and the skills, targets and level-scale endpoints.

## 5. Project files
    src/db.js          schema, migrations, database path
    src/seed.js        placeholder data (wipes every table), --empty
    src/server.js      HTTP server, read API, department / section grouping, /api/version
    src/workflow.js    assessment workflow, change requests, audit log
    src/admin.js       Admin API (people, cycles, targets, skills, import, bulk)
    src/roles.js       multi-role helpers
    src/notify.js      notifications
    src/snapshot.js    readable CSV snapshots
    src/mail.js        e-mail outbox and sender (and the mail agent endpoints)
    src/teams.js       Teams cards, outbox, webhook links
    tools/             mail_agent.csh / mail_agent.js (e-mail), teams_agent.csh (Teams): run on the host that can send
    src/portcheck.js   used by the csh launcher: is the port free (or pick one)
    public/            front end (index.html, style.css, app.js, workflow.js, admin.js, notify.js, colfilter.js, modal.js, cell.js, xlsx.js)
    tests/             API test suites and the runner
    run_skill_dashboard.csh, start.sh, start.bat   launchers

## 6. Tests
`node tests/run.js` (or `npm test`) seeds a fresh temporary database, starts the server on a free port for each suite (guest, workflow, admin, notify, empty, mail, dept, agent, teams, plus the migration test) with a fixed date, and runs it. It never touches your `skill.db`. Last result: migrate 16, guest 38, workflow 158, admin 307, notify 39, empty 67, mail 21, dept 32, agent 25, teams 28, all passing. npm cannot start scripts from a Windows UNC path (`\\server\share`); use `node tests/run.js` there. The front end is checked only by rendering pages in headless Edge, not by clicking; the department views are covered at API level by the `dept` suite, which creates a second department `D2` through the bulk-change API (the seed has one department); their screens are not.

## 7. Not done yet
Real SSO; CSV import of past-year results (they are entered cell by cell, 3.10); a separate PDF download (use Print > Save as PDF); a direct SMTP sender (mail is sent by the agent through sendmail, 3.12; `tools/mail_agent.csh` is untested on a real host); one digest mail per person (the agent sends one mail per event); a mail when a record is sent back; a department column in `people.csv`.