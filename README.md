# Skill Dashboard

Engineer skill assessment and resource planning dashboard for tracking skill growth year by year across departments, sections, and individuals. Engineers set personal goals and self-evaluate each sub-skill, reviewers rate independently, and approvers finalize and approve levels in one step; managers also use approved levels and quarterly allocations for **Resource Planning & Estimation** (capacity/risk, project staffing & duration estimator, and quarterly allocations). Zero npm dependencies: built with Node.js (22.5+) and a single SQLite file via built-in `node:sqlite`. Design reference: `Skill_Dashboard.pptx` (kept out of git).

## 1. Quick Start

**Requirements:** Node.js **22.5 or newer** (22.5–22.12 also require `--experimental-sqlite`, which `start.sh` adds automatically).

**Linux (`csh`) — recommended site launcher:**

```csh
cd <repo>
node --version                # must be 22.5+
./run_skill_dashboard.csh     # foreground; stop with Ctrl+C
```

The launcher binds to `0.0.0.0` on port `8766`, sets `DATA_DIR`, starts the Teams agent in the background, and prints the URL (e.g. `http://mlsl006.eda.renesas.com:8766/`). To keep it running after logout:

```csh
nohup ./run_skill_dashboard.csh >& skill_dashboard.log &
tail -f skill_dashboard.log
pkill -u $USER -f src/server.js    # stop dashboard
```

**Linux (`sh` / `bash`):** `./start.sh` (e.g. `HOST=0.0.0.0 PORT=8080 ./start.sh`).  
**Windows:** `start.bat`, then open `http://127.0.0.1:3000/`.

If `skill.db` does not exist yet, it is seeded with **placeholder data**: 48 `@example.com` engineers across sections A/B/C (18/16/14), 6 skills with 20 sub-skills, cycles 2023–2025 closed, 2026 open, and 2027 planned. See [9.4 Replacing Placeholder Data](#94-replacing-placeholder-data) before production use.

## 2. Configuration

### Environment variables and `run_skill_dashboard.csh` settings

| Variable | Default (`csh` launcher) | Purpose |
|---|---|---|
| `SKILL_DATA_DIR` | `<repo>/data` (set via `DATA_DIR`) | Directory holding `skill.db`, `snapshot/`, and `mail-dryrun/`. |
| `SKILL_DB` | — | Full path to SQLite file; overrides `SKILL_DATA_DIR`. |
| `PORT` | `3000` (`8766`) | HTTP port. In `run_skill_dashboard.csh`, `PORT = auto` picks the first free port in `8766–8799`. |
| `HOST` | `127.0.0.1` (`0.0.0.0`) | Bind address. |
| `DOMAIN` *(csh)* | `eda.renesas.com` | Appended when `hostname -f` returns only a short hostname. Set `""` to disable. |
| `SKILL_EMAIL_DOMAINS` | `renesas.com` (`renesas.com example.com`) | Allowed sign-in email domains (space or comma separated). |
| `SKILL_AUTH` | `password` | Auth mode: `password` (`scrypt` + `HttpOnly` session cookie, `?as=` rejected) or `email` (legacy `?as=` stub for automated tests only). |
| `SKILL_SESSION_DAYS` | `7` | Session cookie lifetime in days (1–90) when `SKILL_AUTH=password`. |
| `SKILL_ADMIN_EMAILS` | — | Emails granted Admin role even when not yet in the people list (bootstrap). |
| `SKILL_START_EMPTY` (`START_EMPTY`) | off (`0`) | When `1` and `skill.db` does not exist, initialize an empty DB instead of placeholder data. |
| `SKILL_SNAPSHOT` | on | `0` disables automatic CSV snapshot exports. |
| `SKILL_BASE_URL` | — (built from FQDN + port) | Base link included in notifications and startup output. |
| `SKILL_MAIL` | `off` (`dry-run`) | E-mail mode: `off`, `dry-run`, `on` (uses `sendmail`), or `agent` (queues for `tools/mail_agent.*`). |
| `SKILL_MAIL_FROM` | `skill-dashboard@renesas.com` | Sender address for e-mails. |
| `SKILL_SENDMAIL` | `sendmail` | Command used when `SKILL_MAIL=on` or by `tools/mail_agent.js`. |
| `SKILL_MAIL_TOKEN` / `SKILL_MAIL_TOKEN_FILE` | — (`~/.skill_mail_token`) | Shared Bearer token for mail and Teams agents. Auto-created (`chmod 600`) by `run_skill_dashboard.csh`. |
| `SKILL_TEAMS` | `off` (`agent`) | `agent` queues Adaptive Cards for `tools/teams_agent.csh`. |
| `SKILL_TEAMS_DIGEST` | `off` | `on` enables the daily working-day digest (off by default; the bell shows the same items). |
| `SKILL_TEAMS_DIGEST_AT` | `08:30` | Local time for the daily Teams digest when enabled. |
| `SKILL_TEAMS_SCAN_EVERY` | `50` | Seconds between server scans for new Teams cards while the agent polls. |
| `TEAMS_AGENT` *(csh)* | `1` | `1` auto-starts `tools/teams_agent.csh` with the dashboard and stops it on exit. Set `0` to run manually. |
| `GIT_BACKUP` *(csh)* | `1` | `1` auto-starts `tools/git_backup_agent.csh` (auto-disabled when `TEST_MODE = 1`) to push **sanitized `skill.db` + `snapshot/` CSVs** to sibling branch `Skill_Dashboard_Data` (worktree & logs stay inside `$DATA_DIR`, never `$HOME`). See Section 9.3 for one-time GitHub credential setup. |
| `GIT_BACKUP_BRANCH` (`SKILL_GIT_BACKUP_BRANCH`) | `Skill_Dashboard_Data` | Target branch for automated Git data backups. |
| `GIT_BACKUP_HOURS` (`SKILL_GIT_BACKUP_HOURS`) | `24` | Backup interval in hours (`24` = daily, `168` = weekly). Skips committing when data has not changed. |
| `TEAMS_NO_PROXY` *(csh)* | `.environment.api.powerplatform.com,environment.api.powerplatform.com` | Appended to `no_proxy` / `NO_PROXY` for the Teams agent so corporate proxies do not block Power Automate. Set `""` to route through the proxy. |
| `SKILL_NOW` *(test)* | current time | Override current ISO date to test overdue / due-soon logic. |
| `SKILL_TEST_MODE` (`TEST_MODE` *(csh)*) | `0` (`1` in launcher during testing) | When `1`, automatically uses an isolated copy in **`<DATA_DIR>/test_sandbox/skill.db`** (real `skill.db`, snapshots, and dry-run mails are **never modified**; controlled by `TEST_FRESH_COPY` / `SKILL_TEST_FRESH=1` to re-clone on each start), and enables **zero-setup testing**: no Reviewer/Approver reassignment needed — all workflow/CR bell `To do` items and outgoing E-mail/Teams notifications are **automatically redirected strictly to `SKILL_ADMIN_EMAILS`** (separate baseline avoids startup floods; fail-closed if empty; other users receive nothing). Shows an amber **TEST MODE · SANDBOX** badge next to the title. *(Admin can edit/submit/confirm/approve all workflow stages in all modes.)* **Set `TEST_MODE = 0` for production.** |
| `SKILL_TEST_FRESH` (`TEST_FRESH_COPY` *(csh)*) | `1` | When `SKILL_TEST_MODE=1`, `1` clones a fresh `test_sandbox/skill.db` from real `skill.db` on each start (`VACUUM INTO`, read-only on source); `0` reuses the existing sandbox DB. |
| `SKILL_TEST_TICK` *(test)* | — | Forces `/api/version` to report a change on every call. |
| `SKILL_TEAMS_ALLOW_EXAMPLE` *(test)* | — | `1` allows `@example.com` recipients to receive Teams cards. |

### URL query options

`?as=<email>` *(legacy/test `SKILL_AUTH=email` only)* or `?as=guest` · `?exp=RTL,AI` (expand skill columns) · `?hsubs=1` (sub-skills on home bars) · `?hview=status|level` · `?cf=Header~v1|v2;Header2~v` (preset column filters) · `?pollms=<ms>` (refresh interval, default `5000`) · `?bell=open`.

## 3. Roles, Permissions & Visibility

### 3.1 What Each Role Can View / See

| Role | Pages / tabs accessible | Visible people & scope | Unapproved ratings & notes | Emails, managers & audit log |
|---|---|---|---|---|
| **Guest** | `#home`, `#sections/section`, `#sections/skill` | Aggregate section/department counts & averages only | Hidden (`Approved` averages only) | No emails, managers, engineer details, or audit log |
| **Engineer** | `#home`, `#sections/*`, `#engineer/<self>`, `#form/<self>`, `#requests`, `#planning/allocations` *(My Allocation)* | **Own record and history** only | **Cannot see Reviewer/Final levels or Reviewer/Approver notes** on own unapproved cycle *(enforced in form, Engineers tab provisional preview, detail drawer, cell details & exports)* | Own info only; no audit log |
| **Reviewer** | `#home`, `#sections/*`, `#engineer/*`, `#form/*`, `#requests`, `#planning/*` | **Assigned engineers** (`reviewer_id = me`) | Sees Self + Reviewer levels & notes | Sees assigned engineers' emails/managers; no audit log |
| **Approver** *(section manager)* | Same as above + **`#myteam`** (`Targets` & `Roles & assignments`) + `#planning/*` | **Own section & department** + engineers where assigned as `approver_id` or `backup_approver_id` (read-only watcher at every stage) | Sees Self + Reviewer + Final levels & notes | Sees emails/managers in scope; no audit log |
| **DeptHead** | Same as above + **`#myteam`** + **`#audit`** + `#planning/*` | **All departments** (read-only outside own department) | Sees Self + Reviewer + Final levels & notes | Sees all emails/managers + **Audit log** |
| **Admin** | Everything + **`#audit`** + **`#planning/*`** + **`#admin/*`** | **All departments & people** | Sees everything | Sees all emails/managers + **Audit log** *(Admin alone has no scoring/approval rights)* |

### 3.2 What Each Role Can Edit & Approve

| Action | Engineer | Reviewer | Approver *(Section Mgr)* | DeptHead | Admin |
|---|---|---|---|---|---|
| Set **Personal goals** & **L&D plan** | Own record (`Draft`, `goal_done=0`) | — | — | — | **Yes (any record & direct edit)** |
| **Goal review** (Confirm / Send back) | — | Assigned engineers | — | — | **Yes (any record)** |
| **Reopen goals** (before self-eval submit) | Own record | — | — | — | **Yes (any record)** |
| Submit **Self-evaluation** & **L&D actual** | Own record (`goal_done=1`) | — | — | — | **Yes (any record)** |
| Submit **Review** & **Reviewer notes** | — | Assigned engineers | — | — | **Yes (any record)** |
| **Final & Approve** + **Approver notes** | — | — | Assigned / backup engineers | Own dept when `reviewer = approver` | **Yes (any record)** |
| **Send back** (from Self-eval / Review) | — | Assigned (`SelfEvaluated`) | Assigned (`Reviewed`) | Escalated (`Reviewed`) | **Yes (any record)** |
| Propose **Change request** (level / L&D) | Own record (open cycle) | Assigned engineers (open cycle) | Own assigned role only | Own assigned role only | **Yes (or Direct edit)** |
| Propose **Change request** (own Experience) | Own record (open cycle) | — | — | — | **Yes (or Direct edit)** |
| Approve / Reject **Change request** | — | — | Assigned / backup *(never requester)* | Own dept when `reviewer = approver` | **Yes** |
| **Edit directly (Admin)** *(no approval; reason required)* | — | — | — | — | **Open & closed years (incl. goals)** |
| Set **Targets** (`#myteam/targets` / `#admin/targets`) | — | — | Own section (open/planned) | Own department (open/planned) | All scopes + closed years + bulk + copy |
| Manage **Resource plans & allocations** (`#planning/*`) | Submit requested self-update | Read-only | Own section | Own department | All scopes |
| Configure **Planning multipliers** (`#admin/planning`) | — | — | — | — | **Yes (L1–L5 mult & mentoring)** |

### 3.3 Team & People Management (`#myteam/roles` vs `#admin/people`)

| Capability | Approver *(Section Mgr)* | DeptHead | Admin |
|---|---|---|---|
| **People in scope** | Active & inactive in **own section & department** *(no `Admin` or `DeptHead` accounts)* | Active & inactive in **own department** *(no `Admin` accounts or other `DeptHead`s)* | Everyone |
| **Editable roles** | `Engineer`, `Reviewer` only *(locked roles preserved)* | `Engineer`, `Reviewer`, `Approver` *(cannot grant/revoke `DeptHead` or `Admin`)* | All 5 roles |
| **Edit Name / Email / Code / Exp** | Yes *(within scope)* | Yes *(within scope)* | Yes |
| **Edit Reviewer / Approver / Backup** | Yes *(same department only)* | Yes *(same department only)* | Yes *(same department only)* |
| **Add user / Deactivate / Reactivate** | Yes *(within own section; cannot deactivate self)* | Yes *(within own dept; cannot deactivate self)* | Yes *(cannot deactivate domain self)* |
| **Move Section** | No *(locked to own section)* | Yes *(within own department)* | Yes *(any section)* |
| **Move / Rename Department** | No | No | Yes |
| **CSV import / Bulk change / Past years** | No | No | Yes |
| **Reset / Unlock password** | No | No | Yes (**Reset PW** in Admin > Roles & assignments) |

### 3.4 Key Permission Rules

- **No cross-department review/approval:** Reviewer, approver, and backup approver **must belong to the same department** as the engineer. Enforced globally across `My team` and `Admin` (`peopleSave` & `peopleAdd`).
- **Multiple roles per person:** Rights are the union of all roles. `employee.role` holds the primary role (precedence: `Engineer`, `Approver`, `DeptHead`, `Reviewer`, `Admin`); `employee.extra_roles` holds additional roles. Admin *alone* cannot review, approve, or act as backup; Admin combined with another role can. Addresses in `SKILL_ADMIN_EMAILS` always receive Admin on top of their assigned roles.
- **Conflict of interest & escalation:** Nobody may review or approve their own record. If an engineer's Reviewer and Approver are the same person, final approval automatically escalates to the **DeptHead** of that engineer's department. A **backup approver** shares full approval rights with the primary approver.
- **Departments, sections & managers:** Every person belongs to one `department` (default `Default`) and one `section`. Section names are unique per department. `DeptHead` and `Admin` use section `All` when they hold no other role. Each `(department, section)` has one `Approver`. An engineer's `manager_email` mirrors their assigned approver (never self). Hidden from Guests.
- **Deactivation & historical integrity:** Deactivating an employee (single, bulk, or by domain) automatically opts them out of **both E-mail (`mail_optout`) and Teams (`teams_optout`)** and marks already-queued messages as `skipped`. Past **closed** years are unaffected because `cycle_employee` freezes each person's snapshot when a cycle closes.

## 4. Assessment Workflow & Scoring

Each active engineer moves through **6 display states** per cycle (internal DB values in parentheses; hover any status pill to see who the record is waiting on).

### 4.1 Workflow Diagram & States

```text
  [Admin: Open cycle (goal_due <= self_due, self_due, review_due, final_due)]
                                     |
                                     v
                        Not started (Draft, goal_done=0)
                   Engineer sets Personal goals + L&D plan
                          |                        ^
                    Submit goals              Send back (comment)
                     (-> Reviewer)            or Reopen goals
                          v                        |
                      Goals in review (Draft, goal_done=2)
               Reviewer checks goals + L&D plan (read-only)
                          |
                    Confirm goals
                 (optional feedback -> Engineer)
                          v
                      Goals confirmed (Draft, goal_done=1)
                 Engineer rates Self + evidence + L&D actual
                          |                        ^
                  Submit self-eval          Send back (comment;
                     (-> Reviewer)          optional reopen goals)
                          v                        |
                      Self-eval. (SelfEvaluated) --+
                Reviewer rates Reviewer + notes (hidden from engineer)
                          |                        ^
                    Submit review           Send back (comment)
                 (-> Approver / DeptHead)          |
                          v                        |
                       Reviewed (Reviewed) --------+
             Approver sets Final levels & approves (one step)
                          |
                   Final & Approve
                     (-> Engineer)
                          v
                      Approved (Approved)  --> Official & locked
                          |
         +----------------+----------------+
         |                                 |
  Post-approval edits                Admin: Close cycle
  (Change requests -> Approver       (freezes cycle_employee,
   decision, or Admin direct edit)    cancels pending requests)
```

### 4.2 Step-by-Step Stages & Field Editability

| Step | Actor | Action | Resulting status |
|---|---|---|---|
| **0. Open cycle** | Admin | Set mandatory `goal_due` (≤ `self_due`), `self_due`, `review_due`, and `final_due`, then **Open**. Creates `Draft` records (`goal_done=0`) and copies targets. | **Not started** (`Draft`, `goal_done=0`) |
| **1. Personal goals** *(mandatory)* | Engineer | Set a goal level (1–5) for every sub-skill (skill goal = weighted mean) and fill in **L&D plan** (skill and/or sub-skill, optional), then click **Submit goals** (sent to Reviewer). | **Goals in review** (`Draft`, `goal_done=2`) |
| **2. Goal review** | Reviewer | Check Personal goals and **L&D plan** (read-only). Click **Confirm goals** (optional feedback shown to the engineer) to unlock Self-evaluation, or **Send back** (mandatory feedback) for revision. | **Goals confirmed** (`Draft`, `goal_done=1`) |
| **3. Self-evaluation** | Engineer | Rate each sub-skill 1–5 and update **L&D actual** (learning completed), then **Submit** (locks stage, sent to Reviewer). **L&D plan** stays locked; **Reopen goals** returns to Step 1 and requires re-confirmation. | **Self-evaluated** (`SelfEvaluated`) |
| **4. Review** | Reviewer | Enter reviewer levels and optional **Reviewer notes** per skill, then **Submit** (sent to Approver / DeptHead). Ratings and notes remain hidden from the engineer until **Approved**. | **Reviewed** (`Reviewed`) |
| **5. Final & Approve** | Approver *(or own DeptHead if reviewer = approver)* | Review/adjust final sub-skill levels (sees Reviewer's comment above the Approver note box; comment required if `\|final - reviewer\| >= 2` or overriding a calculated skill level) and click **Final & Approve** to lock the record and release levels to the engineer in one step. | **Approved** (`Approved`) |

**Field editability by stage** *(open cycle with mandatory `goal_due`; Admin can always direct-edit cells outside the form with a reason)*:

| Stage | Actor | Personal goal | L&D plan | Self | L&D actual | Reviewer + note | Final + note |
|---|---|---|---|---|---|---|---|
| **Personal goals** | Engineer | **Editable** | **Editable** | Locked | Locked | Hidden | Hidden |
| **Goal review** | Reviewer | Read-only | Read-only | Locked | Locked | Hidden | Hidden |
| **Self-evaluation** | Engineer | Locked *(Reopen goals)* | Locked *(Reopen goals)* | **Editable** | **Editable** | Hidden | Hidden |
| **Review** | Reviewer | Read-only | Read-only | Read-only | Read-only | **Editable** | — |
| **Final & Approve** | Approver / DeptHead | Read-only | Read-only | Read-only | Read-only | Read-only | Default = Reviewer, **Editable** |
| **Approved** | All | Locked | Locked *(change request)* | Locked | Locked *(change request)* | Visible to all | Visible, Locked *(change request)* |

*(The form's notes column is **Reviewer / Approver notes** — engineers do not have a separate `self_note` box; **L&D actual** covers learning/delivery notes.)*

### 4.3 Visibility, Send-Back, Escalation & Deadlines

- **Goal confirmation feedback vs. Review visibility:** Reviewer feedback from **Goal review** (on both **Confirm goals** and **Send back**) is visible to the engineer in the form banner and bell. End-of-year **Reviewer** ratings/notes and draft **Final** levels stay hidden from the engineer in both the form and the engineer side panel until the record reaches **Approved**, allowing independent review and team calibration before official release.
- **Reopen goals & Send back:**
  - While in **Goals in review** or **Goals confirmed** (before submitting self-evaluation), the engineer (or Admin) can click **Reopen goals** to edit Personal goals and **L&D plan** again—returning to Step 1 and requiring Reviewer confirmation again.
  - At **Goal review**, the Reviewer can click **Send back** with mandatory feedback to return goals to the engineer.
  - From **Self-evaluated** onward, the current stage owner (Reviewer or Approver) can click **Send back** to return the record one step; a **comment is required**. When a Reviewer sends a record back to the engineer, they can also tick *"Also reopen the personal goals?"* to unlock goals and **L&D plan**.
  - Send-backs display a banner on the form and trigger an in-app bell notification (`Sent back by <actor>: <comment>`).
- **Receiver & Approver-as-Watcher visibility:** Every submit, goal confirmation, approve, and send-back dialog and banner names the exact receiver (Reviewer, Engineer, Approver + backup, or escalated DeptHead). The **Approver** (plus backup approver, or **DeptHead** when Reviewer = Approver) is automatically attached as a **Watcher** on every step:
  - Has read access at every stage (including cross-section/cross-department assignments).
  - Shown as `Watcher (Approver)` in the form routing bar and in submit/confirm/send-back dialogs & banners (deduplicated when the Approver is already the active receiver).
  - Receives **in-app bell `Sent / updates`** entries (`kind: 'watcher'`) silently without inflating the **To do** action badge. **MS Teams & E-mail are action-only** — Approvers / DeptHeads are **not** copied as watchers on intermediate steps (`Goal submitted`, `Self-eval submitted`, `Send-back (Goal/Self/Review)`, or non-final `Due soon`/`Overdue`).
- **Conflict of interest & escalation:** Nobody may review or approve their own record. Admin *alone* has no review/approval rights (Admin combined with another role does). If an engineer's Reviewer and Approver are the same person, approval automatically escalates to the **DeptHead** of that engineer's department. A **backup approver** shares full approval rights with the primary approver.
- **Deadlines & cycle close:** Each stage has its own deadline (`goal_due` ≤ `self_due` covers both Personal goals and Goal review, plus `review_due` and `final_due`). *Overdue* = the deadline of the engineer's current stage has passed while not approved; *Due soon* = within 3 days. Both appear in tables, the bell, e-mail, Teams, and the optional Teams digest. Closing a cycle (Admin > Cycles > **Close**, confirmed by typing the year) freezes every record as read-only (`cycle_employee`), blocks edits, and cancels pending change requests.
- **Audit trail:** Every state transition (`Submitted goals`, `Confirmed goals`, `Reopened goals`, `Submitted self level`, `Submitted review level`, `Approved final level`, `Sent back`) and change request action is logged in `audit_log` with actor, timestamp, before/after summary, and version.

### 4.4 Scoring, Fill from Past Year & Level Definitions

- **Scoring rules:** Sub-skills are rated **1–5** (5 = highest). A skill level is the weighted mean of its sub-skills (by share), **rounded half up** (`floor((2*sum + total) / (2*total))`). Approvers may override a calculated skill level with a mandatory comment. A `|final - reviewer| >= 2` difference also requires a comment. A `reviewer - self >= 1` gap is flagged.
- **Averages:** Engineer average = mean of skill finals. Section and department averages = mean of **Approved** engineers only (1 decimal; missing values show `-`, never `0`).
- **L&D plan & actual:** Available **per skill** (`assessment.ld_plan` / `ld_actual`) and **per sub-skill** (`sub_assessment.ld_plan` / `ld_actual`). Stage-gated by workflow step: **L&D plan** in **Personal goals** (locked on submit), **L&D actual** in **Self-evaluation** (both locked during Review and Final & Approve). Stage-gated only—text is not forced on every row.
- **Fill from past year:** While editing `#form/<code>`, choose an earlier approved year and click **Fill** to copy values into **empty editable fields only** (`GET /api/form/<code>/past?from=<year>`): during **Personal goals**, fills goal levels and skill/sub-skill **L&D plan**; during **Self-evaluation**, fills final levels, personal target, and skill/sub-skill **L&D actual**. Notes are not copied, and nothing is saved until you click **Save draft**.
- **Level definitions:** The **`Default scale`** (`L1`–`L5` Description & Expected evidence from `level_scale`) always renders beneath the assessment form alongside any custom `level_def` matrices configured in **Admin > Level scale** (e.g. `AI_ML`, scoped to all skills, one skill, or one sub-skill) as collapsible **Sub-skill × Level (`L1`–`L5`) matrix tables** with color-coded badges, sticky sub-skill column, and multi-skill filter pills. Level definitions also appear on legend/cell hover and inside the **Cell Details**, **Propose Changes**, **Direct Edit**, and **Request an Edit** dialogs (with live row highlight as you pick a level).

## 5. UI, Inline Editing & Change Requests

### Pages

| Route | View |
|---|---|
| `#home` | Always-visible **Overview scope bar** (single-dept pill / role scope, or multi-dept switcher via `GET /api/home?department=`; single non-`Default` dept consistently resolves `Dept:<name>` targets). Clickable KPI cards, aligned horizontal **Workflow pipeline** flow diagram (6 stages with non-distorting node markers, send-back loops, post-approval `change-req` branch, compact `? Rules` tooltip, active-stage & `YOU` markers; click through to `#sections/flat` filtered by stage), **Skill maturity (`Stacked L1–L5 | Target vs Final`)**, **Skill Profile Radar (`Bars | Radar` with sub-skill focus pills)**, **Assessments by status** donut, **Cycle completion pace** sparkline, **Section card** (`By skill | By status | By level | Radar`, with expandable inline per-skill target bars and `↗` drill-down), and **Resource Planning Row 3** (via `GET /api/planning/home`: clickable 4-quarter **Quarterly resource forecast** stacked FTE bar chart + **Capacity & load** with `By skill` Supply vs. Demand EM / `By section` load toggle for managers, compact **My resource allocation** card for engineers, hidden for guests). |
| `#sections/section` · `skill` · `flat` | **By section** expands departments → sections → engineers in place; Guests see summary counts and averages only. Engineers tab shows **vs Personal goal** cues (Option A: `▼` below, `✓` met, `▲` above, muted `G#` when unrated), **provisional Self/Reviewer preview** (`3ˢ`/`3ᴿ` dashed cells, ON by default via toolbar toggles; hidden from engineers on own unapproved cycle), and a sortable **`vs Goal` summary column & filter**. |
| `#heatmap/<section>` · `#sections/engineer` | Engineers list (filtered entry views). |
| `#engineer/<code>` | Side panel with Self/Reviewer/Final (level definitions on hover), gap, **Personal goal & `vs Goal`** for skills and sub-skills, 5-year trend, **Reviewer / Approver notes & L&D** (including sub-skill L&D), History tab, and **Engineer Profile exports** (**Excel** 2-sheet Profile + History, **CSV**, and standalone **PDF / Print** dossier). `Esc` closes. |
| `#form/<code>` | Stage-aware assessment form (goals, goal review, self-eval, review, Final & Approve, Fill from past year, `Reviewer / Approver notes`, `Default scale` + custom level definition matrices). |
| `#requests` | Change requests: approve/reject per line or per batch, cancel pending, revise & resend rejected batches. |
| `#audit` | Audit log (Admin and DeptHead). |
| `#myteam/targets` · `#myteam/roles` | Unified **My team** (`Approver`: own section; `DeptHead`: own department) with **Targets** and scoped **Roles & assignments** (add/deactivate/edit email/code/roles/assignments within scope; no cross-dept review). Legacy `#mytargets` redirects here. |
| `#planning/capacity` · `estimator` · `allocations` | **Resource Planning & Estimation**: Capacity & Risk (quarterly Est. EM/EW, readiness, expandable per-engineer rows, Talent Finder), Project Estimator (EM/EW, General Lead, Saved plans `Table`/`Roadmap` timeline & parent rollups, inline Consolidated Team, concurrent engineer load & conflict flags), and quarterly Allocations + self-update approvals (see [Section 6](#6-resource-planning--estimation)). |
| `#admin/...` | Admin console (see [Section 7](#7-admin-console-targets--past-years)). |

With two or more departments, sections display as `Department/Section` and table views gain a Department filter.

### Tables, exports, inline editing & live updates

- **Tables & exports:** Excel-style column filters (search, tick values, Select all; group/total rows stay visible; strips goal markers cleanly), sortable columns, expandable skill → sub-skill headers, **Copy / CSV / Excel** (`public/xlsx.js`, zero-dependency styled OOXML multi-sheet `.xlsx` with navy title banners, subtitles, borders, zebra striping, semantic status coloring, `autoFilter`, frozen headers, and auto-fit widths), and **landscape Print / Save as PDF**. On the **Engineers tab**, `Excel` exports **all filtered engineers** (even when sections/sub-skills are collapsed) into a **3-sheet workbook** (`Summary`, `Sub-skills`, `L&D`) with clean numeric cells; `CSV` and `Copy` export the `Summary` sheet. Ctrl-click selects individual level cells; Shift-click selects the visible column (`Set level for all`, max 200 cells, non-calculated cells only).
- **Proposals & basket:** Any cell (final level, Exp, L&D plan/actual, including empty `-` cells) in an open cycle can be edited through approval. Click a cell → **Propose changes** → adds to the bottom basket (one engineer per batch) → **Review and submit for approval** with one Reason, Evidence, and chosen Approver (defaults to assigned approver). Approvers decide per line or **Approve all / Reject all** per batch (reject requires a comment). Rejected requests can be revised and resent. Admin sees **Edit directly (Admin)** (immediate save, reason required, audited). Note: an approved edit to a level on an unapproved record is stored, but averages count only `Approved` records.
- **Bell & live refresh:** Notification bell separates **To do** (drives badge count; own-department only for DeptHead when reviewer = approver) from **Sent / updates**. Clients poll `/api/version` every 5 seconds; read-only views refresh in place, while forms and Admin screens display an update notice instead of overwriting edits.
- **Theme switcher & unified visual design:** The header **Theme** dropdown switches instantly between **`Teal → Violet`** (default Canva-inspired style with a sleek Aqua→Cobalt→Indigo header, clean flat canvas, soft pastel KPI icons, airy uppercase table headers, pastel status pills with dot indicators, side-by-side semantic progress bars, pill-shaped Roadmap bars, and Talent Depth Pictograms in **Capacity & Risk**), **`Navy → Aqua`**, **`Dark`** (flat, low-shadow contrast across every card, Section row, workflow node, modal, and Planning panel), and **`Classic`** (original soft-neumorphic surface palette), saved per browser in `localStorage`. All 4 themes now share the unified 2-row **Home** grid, aligned visual **Workflow pipeline** flow diagram, **Section `Radar` view**, **Stacked L1–L5** maturity chart, **Skill Profile Radar** (with sub-skill focus pills), and side-by-side semantic progress bars.
- **Sign-in (Email + Password, `SKILL_AUTH=password`):** Uses per-user salted `scrypt` password hashes and random 256-bit `HttpOnly; SameSite=Lax` session cookies stored in SQLite (`user_session`, `user_auth`; `Secure` added automatically over `https://`). First-time users (and bootstrap Admins) set their own password (min 8 chars) on initial sign-in; users can change passwords via **Password** in the header (revokes other browsers). Failed logins lock the account for 15 minutes after 5 attempts. Admin can issue a temporary password (forces change on next sign-in) or clear a password in **Admin > Roles & assignments** (**Reset PW**). `?as=<email>` spoofing is rejected (`401`). `cloneSanitizedDb()` strips `user_session` and `user_auth` before pushing backups to `Skill_Dashboard_Data`. Guest read-only mode remains available via **continue as guest**. *(Set `SKILL_AUTH=email` only for legacy/automated tests.)*

## 6. Resource Planning & Estimation

Built on top of approved skill levels (falling back to each engineer's latest approved year when the current cycle is not yet approved) and lightweight quarterly `%` allocations (`1 EM = 4 EW` at L3 baseline). Accessible via the **Planning** nav item (`#planning/*`).

### 6.1 Access, Scope & Productivity Multipliers

| Role | Capacity & Risk / Project Estimator | Allocations (`#planning/allocations`) | Edit multipliers (`#admin/planning`) |
|---|---|---|---|
| **Guest** | Blocked (`403`) | Blocked (`403`) | — |
| **Engineer** | Blocked (`403`) | **My Allocation** — view own `%` & submit manager-requested self-updates | — |
| **Reviewer** | Read-only (assigned & own section/dept) | Read-only (own scope) | — |
| **Approver** *(section manager)* | View dept; create/edit/delete **own-section plans only** *(cannot edit/delete dept-wide `section='All'` plans)* | Manage **own section** + approve self-updates | — |
| **DeptHead** | View all; create/edit/delete **own-department plans** | Manage **own department** + approve self-updates | — |
| **Admin** | Full access across all departments & sections | Full access across all scopes | **Yes** (with live preview & reset) |

**Default L1–L5 productivity multipliers** *(stored in `plan_multiplier`, configurable in **Admin > Planning**)*:

| Level | Productivity multiplier (`mult`) | Mentor load (`mentor_need`, EM/mo) | Mentor capacity (`mentor_cap`, juniors) |
|---|---|---|---|
| **L1** | `0.35x` | `0.25` | `0` |
| **L2** | `0.65x` | `0.15` | `0` |
| **L3** *(baseline)* | `1.00x` | `0.00` | `0` |
| **L4** *(lead)* | `1.25x` | `0.00` | `2` |
| **L5** *(expert)* | `1.40x` | `0.00` | `3` |

### 6.2 Capacity & Risk (`#planning/capacity`)

Shows skill-weighted capacity, free resource, bus-factor risks, and readiness per **section × skill** and per **skill × engineer**.

- **Controls:** Quarter stepper (`◀` / `▶` / **`+ Quarter`** to jump to any quarter), Department/Section filters, **`Approved` / `+ Unapproved`** data-source toggle *(default: **Approved**; `+ Unapproved` overlays non-approved current-year `Draft Final → Reviewed → Self` ratings with amber `Draft`/`Reviewed`/`Self` badges & provisional banner while keeping engineers' own unapproved Reviewer/Final ratings masked)*, **`Actual + Plan` / `Actual + Active` / `Actual only`** occupancy-source toggle *(`?planMode=active_draft|active|none`, default: **Actual + Plan**)*, **`Est. EM` / `Est. EW` / `Eff. HC`** display unit toggle, **`Total + Free` / `Free only`** toggle, **`Detailed` / `Compact`** matrix density toggle, **Excel** export, and link to **Multipliers (Admin)**.
- **Skill bottleneck summary strip:** Ranked clickable chips above the matrix highlighting `0 ready`, `1 ready`, `Busy`, and `No L4+ lead` skills before scanning the full grid.
- **Formulas (per skill cell):**
  - `Eff. HC = Σ(multiplier)` (monthly pace in `EM/mo`); `Free eff. HC = Σ(multiplier × free %)` (unallocated engineers count as `100%` free). `free %` automatically combines human-filled **Actual** allocations (`plan_allocation`) with overlapping **Saved Plans** (`plan_project` + `plan_roster`) across all spanned quarters — deduplicating sibling scenarios and human Actual overrides (hover the **Free resource** KPI for the **Actual** vs. **Saved Plan** FTE breakdown).
  - `Est. EM = Eff. HC × 3` (quarterly 3-month capacity; `Est. EW = Est. EM × 4`).
  - `Mentor overhead`: if juniors (`L1–L2`) exceed L4–L5 `mentor_cap`, subtract full `mentor_need`; otherwise subtract half (`× 0.5`).
  - `Net EM = max(0, Est. EM − Mentor overhead EM)`.
  - `Ready (L3+) EM`: counts **only L3–L5** engineers so junior-only groups do not look falsely ready to lead delivery.
  - `Planned demand EM` (on the `Total` row tooltips & KPI): pro-rated demand from non-archived `plan_project` plans for that quarter.
- **Team-level Est. EM (Scope column):** Uses each engineer's *average* multiplier across active rated skills (`× 3` months) so section and department totals do **not** double-count engineers across multiple skills.
- **Readiness pills:**
  - *Skill cell:* **Ready** (L4+ lead & 2+ L3+ ready) · **L3 only** (2+ L3s, no L4+ lead) · **1 ready** (bus-factor watch) · **Busy** (no free ready capacity) · **0 ready** (critical gap).
  - *Team / section row:* **Ready** (≥50% skills ready, ≥1 lead, free capacity > 0) · **Watch** · **Busy** · **Gap**.
  - *Sub-skill bus-factor watch:* Lists active sub-skills with fewer than 2 engineers at L3+, grouped by skill.
- **Per-engineer drill-down & Talent Finder:**
  - Click any section cell (▸ / ▾) or **`Expand engineers`** to expand inline engineer rows showing readiness (`Lead` / `Ready` / `Junior` / `Unrated`), free `%` (with **Actual** vs. **Plan** breakdown and prefixed tooltip lines when occupied by saved plans), `~free EM/qtr`, and each skill's **Est. EM/EW/HC** + level/growth pill (`L4 Lead`, `L3 Ready`, `L2→L3`, `L1 Jr`) with mentor & goal hover tooltips.
  - Click any matrix cell or skill column header (`<th>`) to open **Talent Finder** (summary strip with `Est.`, `Free`, `Net`, `Ready (L3+)`, `L·R·J`, plus per-engineer `Level`, `Mult`, `Goal`, `Free` with `Actual` / `Plan` sub-line when applicable, `Est. (free / tot)`, `Mentor`, and `Role fit`).
- **Excel export:** 2-sheet styled workbook (`Capacity Matrix` with team & per-skill Est./Net/Ready EM & readiness, plus `Engineers` with `Readiness`, `Avg Mult`, `Est EM/qtr`, `Free Est EM/qtr`, `Actual Alloc %`, `Saved Plan %`, `Allocated %`, `Free %`, and per-skill `Lv / Est EM / Free Est EM`).

### 6.3 Project Estimator (`#planning/estimator`)

Models project staffing, lead coverage, mentoring overhead, growth picks, and delivery duration across saved scenarios.

- **Key formulas (hover any skill bar for the 5-step math):**
  - `Required pace (EM/mo) = Effort ÷ Target months`.
  - `Raw pace (EM/mo) = Σ(multiplier × alloc %)`.
  - `Mentor overhead (EM/mo)`: full `mentor_need` if juniors > L4–L5 `mentor_cap`; half otherwise.
  - `Net pace (EM/mo) = max(0, Raw pace − Mentor overhead)`.
  - `Est. finish (months) = Effort ÷ Net pace` per skill; the project's overall finish is set by its **slowest (bottleneck) skill**.
  - **General Lead:** Suggested overall project owner ranked by effort-weighted skill level, L3+ breadth, L4/L5 count, experience, and free `%` (persisted on `plan_project.general_lead_id`).
  - **Growth picks:** L1–L2 engineers assigned to a skill where their Personal Goal is higher than their current level.
- **Saved plans (`Table` | `Roadmap` toggle), Project → Sub-project mapping & inline Consolidated Assigned Team:**
  - Each plan has a **Project** (`name`, e.g. `RCAR-X5H`) and an optional **Sub-project / task** (`subproject`, e.g. `SYNTHESIS`, `RTL`, `UPF`). Legacy names like `RCAR-X5H SYNTHESIS` get a 1-click **Split → Project + Sub-project** chip in the Estimator and auto-group cleanly under their parent project in both **Table** and **Roadmap** views.
  - **Start timing (`M1/M2/M3` + `B/M/E` staggering) & quarter-crossing pro-rating:** Choose the exact calendar start month within the start quarter **plus** **`B` (Beginning, days 1–10, `+0` mo)**, **`M` (Middle, days 11–20, `+1/3` mo)**, or **`E` (End, days 21–31, `+2/3` mo)** (e.g., `2027-Q1 · Feb/M`). Example: a 3-month **6 EM** task starting `Feb/M` ends `May/M` (`1.67 mo` in Q1 + `1.33 mo` in Q2) — **Planned Demand & Supply vs. Demand EM** pro-rate by exact overlap (`6 × 1.67/3 = 3.33 EM` in Q1, `2.67 EM` in Q2), **Allocations & Capacity & Risk** show each engineer's active `%` in every overlapping quarter, and **Project Estimator overbooking** checks exact `Mon/B|M|E` intervals.
  - **Best / Typical / Worst auto-estimate & quick-select:** Click **`Compare Best / Typical / Worst`** in Team Picker (`POST /api/planning/projects/suggest-plans`) to generate 3 side-by-side staffing options: **Best** (senior-led, fastest delivery, minimal mentoring), **Typical** (balanced lead + executor mix with optional growth pick, recommended), and **Worst** (constrained senior bandwidth, junior-heavy schedule-risk baseline). Quick-select any card to apply its team and General Lead, or click **`Select + set X.Xm target`** to adopt its estimated finish duration too.
  - **Public vs. Private visibility (changeable before or after saving):** **Public** plans (default) are shared with your team and occupy resources across Capacity & Risk, Allocations, Roadmap load, and overbooking checks. **Private** plans act as a personal sandbox visible only to the creator and Admin — they do **not** occupy capacity, appear in Allocations, or trigger overbooking/conflicts. Toggle visibility in the Estimator form or directly in the Saved plans **Table** / **Roadmap** view (switching `Public → Private` offers an optional flush of matching rows from the Allocations tab).
  - **Cross-project overbooking detection & Sync to Allocations:** The Estimator toolbar controls which other overlapping public saved plans count against free `%`, Overbooked warnings, and `Auto-suggest` / `Best-Typical-Worst`: **`Active + Draft`** (default), **`Active only`** (ignores rough drafts), or **`Ignore other plans`** (clean-slate / top-priority what-if estimation checking human-confirmed **Actual** allocations only — never modifies or deletes saved plans). Sibling scenarios of the same project/sub-project and plans already committed to **Actual** are never double-counted. Saved plans also **auto-sync live** (across all spanned quarters) into **Capacity & Risk** and **Allocations** with a dashed **Plan** label (`Plan · Active` / `Plan · Draft`). Click **`Sync to Allocations`** inside any saved plan's expanded team to explicitly commit its roster as human-confirmed **Actual** allocations (replacing the **Plan** label with **Actual** without double-counting).
  - **Project lifecycle & resource flush (`Draft` / `Active` / `Closed` / `Archived`):** **`Closed`** = completed project kept for history; **`Archived`** = cancelled/superseded scenario. Change status inline in **Saved plans**, click **`Close`** / **`Reopen`**, or click **`Close all`** on a parent project rollup row. Closing or archiving immediately zeroes cross-plan load, Auto-suggest reservations, and Planned demand, and optionally flushes matching rows from the **Allocations** tab while preserving `plan_roster` history (`Active + Draft` / `All` toggle filters closed projects).
  - Always-visible **Saved plans** card above the 3-panel Estimator (`+ Sub`, `Open`, `Clone`, `Excel`, `Delete`) with a **`Table` | `Roadmap`** toggle (`#planning/roadmap` opens this view directly).
  - **Plan Owner (Planner) visibility:** Every saved plan resolves `created_by` to the estimator's display name (`createdByName`) and shows it as a **rounded pill inside each Roadmap bar** (rollup bars show the owner name or `N owners`), an **Owner** column + **`All owners` / `My plans` / specific planner** filter in Saved plans, an `Owner · Updated` header inside the Estimator form, Allocations **`Plan`** chip tooltips, and Excel/PDF exports — distinct from the technical **General Lead**.
  - **Roadmap view:** Multi-quarter Gantt timeline with pan (`◀` / `▶` / **`Fit`**), span (`4Q` / `6Q` / `8Q`), status filter (`Active + Draft`, `Active only`, `All`), collapsible indigo **parent project rollup bars** (total EM, unique HC, worst risk, `+ Sub`), risk-colored child bars with rounded owner pills and striped slip overrun segments (`+Xm` past target), dashed **`Today`** marker, footer **Quarterly Load** (`FTE / HC` + conflicts), collapsible **Resource Load by Engineer** matrix (auto-opened on `>100%` conflicts), and **Roadmap Excel / PDF** exports.
  - Clicking any saved plan row (Table or Roadmap) toggles an **inline expandable row** showing its **Consolidated Assigned Team** (`Plan FTE`, `Raw pace`, overbooking badge, unique member list, Skills & Alloc %, Existing / Free %, Projected bar, Pace Contrib, Roles).
  - For the currently edited plan (or an **Unsaved** draft row at the top), the table and timeline update live with `Remove` buttons; for other saved plans, it shows a read-only preview with **`Edit in Estimator`**.
- **Team picker:** Full uncapped candidate list with search (name/code/section), **`Assigned only`** toggle, **`+ Add person manually...`** bar (cross-section), **1-click checkboxes/rows** (adds at `50%`, or `25%` if only `25%` free; click again to remove), and **`Auto-suggest balanced team`**.
- **Exports:** Styled multi-sheet **Excel** (`Summary` + Metric Definitions, `Team Summary`, `Skill Coverage`, `Assigned Team`, and `All Scenarios` when > 1 plan exists) and standalone **PDF / Print Project Brief**, plus **Roadmap Excel / PDF**.
- **`Approved` / `+ Unapproved` toggle:** Available in **Capacity & Risk**, **Project Estimator** (incl. Roadmap), and **Allocations** (updates **Supply vs. Demand**); defaults to **Approved only**.

### 6.4 Allocations & Self-Update Workflow (`#planning/allocations`)

Lightweight quarterly `%` tracking (no timesheets). Unallocated engineers default to `100%` free across Resource Planning.

- **Auto-synced Saved Plans vs. Actual allocations:**
  - Toolbar **`Actual + Plan` / `Actual + Active` / `Actual only`** toggle *(`?planMode=active_draft|active|none`, default: **Actual + Plan**)* controls whether overlapping saved Project Estimator plans appear alongside human-filled **Actual** allocations (`plan_allocation`).
  - **Distinct labels & stacked occupancy bar:** Solid blue **`Actual`** pills (human-filled, editable) vs. dashed purple **`Plan · Active`** and dashed amber **`Plan · Draft`** pills (auto-synced live across all quarters a plan spans; clicking a **Plan** chip jumps directly to that plan in **Project Estimator**). The `Total` column renders a stacked progress bar (solid blue **Actual** + striped purple/red **Plan**) with the `Actual` vs. `Plan` percentage breakdown.
  - **Deduplication & edit safety:** Sibling scenarios count once (`Active` > `Draft`, latest updated). Entering a human **Actual** row for the same project replaces its Saved Plan estimate with zero double-counting. **To commit a `Plan` to `Actual` in any quarter (e.g. Q2):** switch to that quarter, click **Edit**, and add the matching project name (autocomplete suggests it). The **Sync to Allocations** button in Project Estimator commits the **start quarter** in one click. The **Edit** modal edits **Actual** rows only and displays auto-synced saved plans in a read-only banner. Engineer **My Allocation** self-view displays **Actual** + **`Plan · Active`** + **`Plan · Draft`** (all `Public` plans that reserve capacity) so each engineer's occupied `%` matches manager views; **`Private`** plans stay hidden everywhere.
- **Assigned-quarter pills & deep-linking (`#planning/allocations/<period>`):** Above **My Allocation** (and on manager views when you have personal assignments), clickable **Assigned quarters** pills summarize every quarter where you have `Actual` or `Public` (`Active` / `Draft`) saved-plan entries (highlighting future quarters as `Upcoming`) so engineers never miss future-quarter assignments. Deep-links like `#planning/allocations/2027-Q1` open straight to that quarter.
- **Public Active project assignment notifications:** `Public Draft` plans appear on **My Allocation** as dashed amber **`Plan · Draft`** (reserving capacity quietly while planners iterate). Assigning an engineer to a **`Public` + `Active`** project (or promoting a `Draft` to `Active`, switching `Private → Public`, or changing that engineer's `%`/schedule) notifies them via **in-app Bell (`Updates`, non-badge)**, **Microsoft Teams Adaptive Card**, and **E-mail** with project/sub-project, `%`, start `Mon/B|M|E`, duration, skills, Plan Owner, and a direct `#planning/allocations/<period>` link. **`Private`** plans never appear or notify; unrelated notes edits keep already-read bell items read. Respects `teams_optout` / `mail_optout` and `SKILL_TEST_MODE`.
- **Direct editing:** Managers pick quick presets (`0%`, `25%`, `50%`, `75%`, `100%`) per project with autocomplete from known projects (totals up to `150%` allowed; `> 100%` flags overbooked).
- **Bulk tools:** **Copy from previous quarter** (fills only engineers without entries in the target quarter), **Preview engineer form** (read-only preview of what engineers see), and **Import CSV...** modal with format rules & template download.
- **CSV import format:** Header `email,project,pct[,period]` (comma or semicolon separated, max 500 rows, `pct` `0–100`, total ≤ `150%` per person, `period` defaults to active quarter; replaces that engineer's entries for that quarter; previewed before apply; scoped to managed engineers only).
- **Supply vs. Demand chart:** Per skill, compares `Effective Supply (EM/qtr) = Σ(multiplier) × 3` against pro-rated **Active + Draft** public plan demand (`effortEm × overlapMonths / targetMonths`, using `B/M/E` thirds across quarter boundaries — e.g. `Feb/M` 3m = `1.67m` in Q1 + `1.33m` in Q2) with utilization `%` highlighting.
- **Self-update approval flow:** Managers click **Request update** (per person or whole team) → engineer receives a bell `To do` request → fills projects, `%` presets, and optional note → submits → manager reviews in **Pending self-update approvals** (**Approve**, **Edit & Approve**, or **Return** with comment shown in the engineer's bell).
- **Excel export:** 2-sheet styled workbook (`Allocations <period>` with `Source` (`Actual` vs. `Saved Plan (Active)` / `Saved Plan (Draft)`), `Actual %`, `Saved Plan %`, `Total %`, and `Free %` columns, + `Supply vs Demand`).

## 7. Admin Console, Targets & Past Years

| Tab | Capabilities |
|---|---|
| **Overview** | High-level cycle and setup summary. |
| **Skills & sub-skills** | Weights must total 100%, sub-skill shares 100% per skill. Supports `Active from`, retiring (preserves history), and renaming skill codes (2–8 chars `[A-Z0-9_]`, `AVG` reserved; updates targets and pending requests). |
| **Cycles & deadlines** | Plan, open (prefills experience +1 and copies targets; `goal_due` mandatory), and close cycles; **+ Add past year**, **Fill missing people / cells**, and **Add person** for historical years. |
| **Roles & assignments** | Edit name, email, code, roles, department, section, experience, reviewer, approver, backup (**same department only — no cross-dept review**). Role/dept/section/assignment edits require a reason. Includes **Save all changes** (up to 200 rows, transactional), **Bulk change...** (`POST /api/admin/people/bulk-change`), **Import CSV** (preview first, up to 500 rows, comma/semicolon), password status badges (`Locked`, `Temp PW`, `No PW`) with **Reset PW** (issue temporary password or clear for re-setup, plus unlock), and single/bulk/domain deactivation (`Deactivate placeholder people`), which auto opts users out of E-mail and Teams and revokes active sessions. Scoped management for `Approver` / `DeptHead` lives in `#myteam/roles`. |
| **Targets** | **`AVG *` (mandatory on *All departments*)** sets the overall target (1–5; default `3.5`). **Individual skill targets are optional** — blank cells inherit from the parent row or fall back to **`AVG`**, shown as grey watermarks inside empty boxes. Lookup precedence: exact section (`A` in `Default`, `Dept/A` elsewhere) → `Dept:<name>` → `Department` → scope `AVG` → `3.5`. Includes **Bulk change...** (`POST /api/admin/targets/bulk`). Open/planned edits are also exposed in `#myteam/targets`. |
| **Level scale** | Edit level 1–5 names, descriptors, evidence, colors, and extra `level_def` rows (all skills, one skill, or one sub-skill). |
| **Planning** | Configure L1–L5 skill productivity multipliers, mentoring load (`EM/mo`), and mentor capacity (`juniors`) used across Resource Planning, with a live calculation preview and one-click reset to defaults. |
| **Past years** | Enter pre-dashboard years cell by cell (no CSV import of results): set skill `Active from` → **+ Add past year** → **Edit directly (Admin)** in the Engineers list (level `0`/blank clears) → set targets. A person is `Approved` in a past year while at least one level exists. Also edit stored `cycle_employee` records and **Rename a department** (targets follow; refuses duplicate Approvers). |
| **E-mail** | View mode, token status, agent heartbeat, recent messages, **Scan now**, **Send test mail**, and per-person opt-out. |
| **Teams** | Manage per-person Power Automate webhook URLs, **Scan now**, **Send test**, recent card queue/errors, and per-person opt-out. |

**Apply to past years (`applyYears`):** Admin saves on People, Skills, Level scale, and Targets include an **Also apply to past years** selector (none, specific years, or all closed years; reason required; audited as *"Applied to past years"*). Roles, experience, `Active from`, and `level_def` are not copied across years.

## 8. Notifications: Microsoft Teams & E-mail

### 8.1 Microsoft Teams (active channel — `SKILL_TEAMS=agent`)

Because no host is allowed to send SMTP mail, Teams is the active notification channel. The server queues Adaptive Cards in `teams_outbox`; `tools/teams_agent.csh` (`csh` + `curl`) polls with the shared Bearer token and posts each card to the recipient's personal Power Automate webhook. Verified live against Power Automate webhooks.

- **What is sent:**
  1. Immediate privacy-safe Adaptive Cards for the **same action-only workflow & change-request events as E-mail** *(no Approver / DeptHead watcher spam on intermediate steps; full watcher history stays silent in the dashboard Bell **Updates** tab)*:
     | Event | Sent to (Teams & E-mail) |
     |---|---|
     | **Cycle opened** | Engineers + their Reviewers & Approvers *(once per cycle)* |
     | **Goal confirmation needed** (`GoalsReview`) | **Reviewer only** |
     | **Review needed** (`SelfEvaluated`) | **Reviewer only** |
     | **Sent back** (Goal / Self / Review) | **Active owner only** (Engineer for Goal/Self; Reviewer for Review) — includes actor name & feedback comment |
     | **Approval needed** (`Reviewed`) | **Approver** *(or DeptHead when Reviewer = Approver)* |
     | **Final levels approved** | **Engineer only** |
     | **Due soon (≤ 3 days)** | **Current stage owner only** *(DeptHead gets it only when Final Approval is due soon)* |
     | **Overdue (past due)** | **Current stage owner + direct section manager** *(no extra Approver/DeptHead watcher CC)* |
     | **Change request waiting** | **Chosen approver** *(or engineer's Approver / DeptHead)* |
     | **Change request approved / rejected** | **Requester only** |
     | **Project assignment (`Public` + `Active`)** | **Assigned engineer(s) only** — triggered on promotion/assignment or `%`/schedule change (`Public Draft` shows on My Allocation without notifying; `Private` neither shows nor notifies); links to `#planning/allocations/<period>` |
  2. Optional **daily working-day digest** (`SKILL_TEAMS_DIGEST=on`, from `SKILL_TEAMS_DIGEST_AT`, default `08:30`; **off by default**).
  - Cards contain titles, short summaries/counts, and a dashboard link only—never levels, old/new values, reasons, or comments. The first scan marks pre-existing events as `skipped` to avoid floods.
- **Webhooks & opt-out:** Set per person in **Admin > Teams** (all whitespace is stripped automatically on save). Links are stored in `teams_webhook`, never returned by API, never audited, and excluded from CSV snapshots; fallback file `~/.teams_webhook` (`email=URL`, `chmod 600`) is optional. `teams_optout` is separate from `mail_optout`; deactivating a user automatically opts them out and skips queued cards.
- **Launcher & proxy handling:**
  - `run_skill_dashboard.csh` starts with `#!/bin/csh -f` to avoid broken interactive `.cshrc` proxy settings.
  - Before launching `tools/teams_agent.csh` (log: `~/skill_teams_agent.log`), it stops any stale PID and appends `TEAMS_NO_PROXY` (`.environment.api.powerplatform.com,environment.api.powerplatform.com`) to `no_proxy` / `NO_PROXY` so corporate proxies do not reject Power Automate calls with `HTTP 403`. Set `TEAMS_NO_PROXY = ""` to route through the proxy instead.
  - `tools/teams_agent.csh` logs its active proxy mode (`(direct)` or `(proxy=...)`) on startup and captures `curl` stderr into `last_error`. Failed posts retry up to 5 times.
  - Manual / remote host usage (set `TEAMS_AGENT = 0` in the launcher): `csh -f tools/teams_agent.csh [-dry] [-once]` (optional `SKILL_URL`, `SKILL_MAIL_TOKEN_FILE`, `SKILL_TEAMS_WEBHOOK_FILE`). Run only **one** copy.

### 8.2 E-mail (`SKILL_MAIL`)

E-mail stays in `dry-run` (`<DATA_DIR>/mail-dryrun/*.eml`) because local site hosts cannot deliver mail via `sendmail`.

- **Modes:** `off`, `dry-run`, `on` (`sendmail`), or `agent` (`tools/mail_agent.csh` or `tools/mail_agent.js` using `~/.skill_mail_token`, checking every 60s; options `-dry`, `-once`).
- **Events & safety:** Same **action-only** recipient rules as Teams (table above — no Approver/DeptHead watcher CCs on intermediate steps; no digest). Every mail is deduplicated in `mail_outbox`. `@example.com`, inactive users, and `mail_optout` users are skipped automatically (and queued rows for inactive/opted-out users are skipped on flush/poll).

## 9. Data Storage, Schema & Maintenance

### 9.1 `DATA_DIR` layout

```text
<DATA_DIR>/skill.db            SQLite database (journal_mode=DELETE; WAL avoided for network shares)
<DATA_DIR>/skill.db-journal    Present only during writes
<DATA_DIR>/snapshot/           Readable CSV copies (people.csv, assessments.csv, sub_assessments.csv,
                               change_requests.csv, tables/<table>.csv, manifest.json) written ~2s after edits
<DATA_DIR>/mail-dryrun/*.eml   E-mail files when SKILL_MAIL=dry-run
```

CSV snapshots are write-only (never read back). `SKILL_SNAPSHOT=0` disables them.

### 9.2 Tables

| Table | Purpose / key columns |
|---|---|
| `employee` | `code`, `name`, `email`, `department`, `section`, `manager_email`, `exp_years`, `role`, `extra_roles`, `reviewer_id`, `approver_id`, `backup_approver_id`, `active` |
| `skill` / `subskill` | `code`, `name`, `weight` (%), `active_from`, `retired_from`, `sort_order`; sub-skill `skill_id`, `name`, `share` (%), `active_from`, `retired` |
| `level_scale` / `level_def` | Levels 1–5 (`name`, `descriptor`, `evidence`, `color`) and optional extra definitions per skill/sub-skill |
| `cycle` | `year`, `state` (`Planned`/`Open`/`Closed`), `goal_due`, `self_due`, `review_due`, `final_due` |
| `assessment_status` | `employee_id`, `year`, `status` (`Draft`, `SelfEvaluated`, `Reviewed`, `Approved`), `goal_done` (`0`=open, `2`=in review, `1`=confirmed), `opened`, `updated_after_review`, `updated_at` |
| `assessment` | Per engineer/year/skill: `self_level`, `reviewer_level`, `final_level`, `notes`, `target_level`, `ld_plan`, `ld_actual`, `version` |
| `sub_assessment` | Per engineer/year/sub-skill: `goal_level`, `self_level`, `reviewer_level`, `final_level`, `notes`, `ld_plan`, `ld_actual` |
| `target` | `year`, `scope` (`Department`, `Dept:<name>`, or section), `skill` (code or `AVG`), `value` |
| `change_request` | `employee_id`, `year`, `field`, `old_value`, `new_value`, `reason`, `evidence`, `requester_id`, `decision`, `decided_by`, `decision_comment`, `chosen_approver_id`, `batch_id` |
| `cycle_employee` | Frozen snapshot per closed year (`department`, `section`, `role`, `extra_roles`, `manager_email`, `exp_years`, reviewer/approver/backup, `active`) |
| `cycle_skill` / `cycle_subskill` / `cycle_level` | Per-cycle snapshots of names, weights, shares, and level text |
| `audit_log` / `notif_read` | Action history (`ts`, `actor`, `action`, `object`, `before`, `after`, `version`) and notification read marks |
| `mail_outbox` / `mail_state` / `mail_optout` | E-mail queue, state keys, and opt-out list |
| `teams_outbox` / `teams_webhook` / `teams_optout` | Teams Adaptive Card queue, secret webhook URLs, and opt-out list |
| `user_auth` / `user_session` | Salted `scrypt` password hashes, `must_change`, lockout counters; SHA-256 hashed 7-day `HttpOnly` session tokens (stripped from Git backups) |
| `plan_multiplier` / `plan_project` / `plan_demand` / `plan_roster` / `plan_allocation` / `plan_alloc_request` | Resource planning multipliers, saved project/scenario plans, skill demands, team assignments, quarterly `%` allocations, and self-update approval requests (kept in Git backups) |
| `schema_version` | Applied numbered migrations |

**Schema version: v22.** Startup creates missing tables and runs new migrations inside one transaction (`src/db.js`). Opening a database newer than the running code is refused with an error—always back up `skill.db` before upgrading.

- `v1–v12`: Baseline tables, `skill.retired_from`, `cycle_employee`, per-cycle snapshots, `change_request.chosen_approver_id` / `batch_id`, `employee.extra_roles`, `level_def.subskill_id`, manager data fixes, `department` columns, `cycle_employee.extra_roles`.
- `v13`: Goal step columns (`cycle.goal_due`, `assessment_status.goal_done`, `sub_assessment.goal_level`).
- `v14`: Merged `FinalJudged` into `Reviewed` → `Approved` and backfilled `cycle.goal_due` from `self_due` where missing.
- `v15`: Unlocked personal goals (`goal_done=0`) for existing `Draft` records in open cycles that had no goals yet.
- `v16`: Added per-sub-skill `ld_plan` and `ld_actual` columns on `sub_assessment`.
- `v17`: Auto opted-out already-deactivated users (`active=0`) into `mail_optout` (Teams mirrors this in `src/teams.js`).
- `v18`: Added `plan_project.general_lead_id` for proposing/saving the overall project **General Lead**.
- `v19`: Added `plan_project.subproject` for mapping **Project → Sub-project** hierarchies (e.g., `RCAR-X5H` → `SYNTHESIS`).
- `v20`: Added **`Closed`** status to `plan_project.status` (`Draft` / `Active` / `Closed` / `Archived`) for keeping completed project history while flushing resources.
- `v21`: Added `plan_project.start_month` (`1–3` within the start quarter, default `1`) and `plan_project.visibility` (`'public'` / `'private'`, default `'public'`) for month-level staggering and non-occupying private sandbox plans.
- `v22`: Added `plan_project.start_part` (`'B'` / `'M'` / `'E'` — Beginning / Middle / End of start month, default `'B'`) for finer start-timing precision.

### 9.3 Operations & maintenance

- **Change `DATA_DIR`:** Stop the server, copy `skill.db`, update `DATA_DIR` (or `SKILL_DATA_DIR`), restart.
- **Automated Git data backup (`GIT_BACKUP = 1`):** `tools/git_backup_agent.csh` runs `tools/git_backup.js --once` every `GIT_BACKUP_HOURS` (default `24`h = daily; `168` = weekly) and pushes a **sanitized `skill.db`** (`teams_webhook`, `mail_outbox`, `teams_outbox`, `mail_state`, `user_session`, `user_auth` deleted + `VACUUM`ed) plus complete `snapshot/` CSVs to sibling branch **`Skill_Dashboard_Data`** (using `<DATA_DIR>/.git_backup_wt` and `<DATA_DIR>/logs/git_backup.log` — zero `$HOME` disk usage). Auto-disabled in `TEST_MODE = 1`; skips committing when no data changed. **Restore:** stop the server, copy `skill.db` from any commit on `Skill_Dashboard_Data` to `<DATA_DIR>/skill.db`, restart, re-paste personal Teams webhook URLs in **Admin > Teams**, and have users re-set their password on next sign-in.
- **GitHub authentication for unattended backups (one-time Linux setup):** The background backup runs non-interactively (`GIT_TERMINAL_PROMPT=0`, `< /dev/null`) and logs auth errors to `<DATA_DIR>/logs/git_backup.log` instead of prompting on the server terminal. Configure credentials once on the Linux host (or set `set GIT_BACKUP = 0` in `run_skill_dashboard.csh` to disable automated backups):
  - **Option A — HTTPS + Fine-grained PAT (recommended behind corporate firewalls):** GitHub requires a **Personal Access Token (PAT)** instead of your account password over HTTPS (`GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens` → select this repo → **Contents: Read and write**). Store it once (`~/.git-credentials` is only ~100 bytes):
    ```csh
    git config --global credential.helper store
    cd <path-to-Skill_Dashboard>
    git fetch origin          # Username: your GitHub username; Password: PAT (input does not echo)
    chmod 600 ~/.git-credentials
    ```
    Verify with `csh tools/git_backup_agent.csh -once` (or `-dry` to check without committing/pushing).
  - **Option B — SSH key (no token expiry, if SSH port 22 is open):** Run `ssh-keygen -t ed25519`, add `~/.ssh/id_ed25519.pub` under `GitHub → Settings → SSH and GPG keys`, then run `git remote set-url origin git@github.com:<owner>/<repo>.git`.
- **Anti-wipe guard:** Both `node src/seed.js` and `node src/seed.js --empty` refuse to overwrite a database that already holds data unless `--force` is passed (and write a `.bak-<timestamp>` copy first).
- **Backup / restore (manual):** Copy `skill.db` when no `skill.db-journal` is present (`cp skill.db skill_backup_<date>.db`). Restore with the server stopped.
- **Quick inspect:** `node -e "const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(process.argv[1],{readOnly:true});console.log(d.prepare('SELECT status,COUNT(*) c FROM assessment_status WHERE year=2026 GROUP BY status').all())" <DATA_DIR>/skill.db`
- **Network shares:** SQLite locking over NFS/SMB can return `database is locked` under concurrent writers; keep `DATA_DIR` on a local disk when possible and run only **one** server instance per DB.

### 9.4 Replacing placeholder data

1. Stop the server and back up `skill.db`.
2. Reset to an empty DB (creates `skill.db.bak-<time>` first; keeps level scale + one planned cycle for the current year; refuses without `--force` if data exists):
   ```sh
   node src/seed.js --empty --force
   ```
   *(Add `--experimental-sqlite` on Node 22.5–22.12. Running `node src/seed.js` without `--empty` wipes all tables and reloads placeholder data.)*
3. Set `SKILL_EMAIL_DOMAINS` to `renesas.com` and keep your address in `SKILL_ADMIN_EMAILS`, then start the server.
4. Populate in **Admin console**: Level scale → Skills & sub-skills → Cycles & deadlines → Roles & assignments (Approvers first, then DeptHeads/Reviewers/Engineers) → Open cycle → Targets.
5. Delete old `mail-dryrun/*.eml` files (snapshots regenerate automatically).

## 10. HTTP API Summary

All UI routes accept `?year=` (and `?as=<email>` only when `SKILL_AUTH=email`).

- **Auth (`POST`):** `/api/auth/check`, `/api/auth/setup`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/change-password`.

- **Read (`GET`):** `/api/meta`, `/api/home`, `/api/sections`, `/api/skills`, `/api/engineers`, `/api/heatmap`, `/api/engineer/<code>`, `/api/history/<code>`, `/api/form/<code>`, `/api/form/<code>/past?from=<year>`, `/api/cell-info?code=&field=`, `/api/change-requests`, `/api/audit`, `/api/notifications`, `/api/my-targets`, `/api/my-team`, `/api/version`.
- **Write (`POST`):** `/api/form/<code>/save|submit|confirm-goals|reject|approve|reopen-goals`, `/api/change-requests`, `/api/change-requests/batch`, `/api/change-requests/<id>/approve|reject|cancel`, `/api/change-requests/batch/<id>/approve|reject`, `/api/notifications/read`, `/api/my-targets/save`, `/api/my-team/save|save-bulk|add|active`.
- **Planning (`GET` / `POST`):** `/api/planning/capacity` *(`?planMode=active_draft|active|none`)*, `multipliers`, `projects`, `projects/save|clone|delete|suggest|suggest-plans|apply-allocations|status|visibility`, `allocations` *(`?planMode=active_draft|active|none`)*, `allocations/save|copy-prev|import|request-update|submit-self|decide`.
- **Admin:** `/api/admin/people` (`GET`), `people/save|save-bulk|bulk-change|add|active|import|deactivate-domain|reset-password`, `cycles/save|plan|open|close|addpast|syncpast|addperson`, `direct-edit`, `direct-edit-bulk`, `past-people` (`GET`, `save`), `departments/rename`, `targets/bulk`, `level-defs/save`, `snapshot`, `mail` (`GET`), `mail/scan|test|optout`, `teams` (`GET`), `teams/scan|hook|test|optout`, plus skills, targets, and level-scale endpoints.
- **Agents (`Authorization: Bearer <token>`):**
  - Mail: `GET /api/mail/next` (headers `X-Mail-Id`, `X-Mail-To`; `204` if empty), `GET /api/mail/pending`, `POST /api/mail/result`.
  - Teams: `GET /api/teams/next` (headers `X-Teams-Id`, `X-Teams-To`, `X-Teams-Hook`; `204` if empty), `POST /api/teams/result`.

## 11. Project Structure, Tests & Known Limitations

### Files

```text
src/
  db.js        SQLite schema, v1-v22 migrations, DB path, cloneSanitizedDb()
  auth.js      Password (scrypt) + HttpOnly session cookie auth & lockout
  planning.js  Resource capacity, project estimator (EM/EW), allocations & approvals
  seed.js      Placeholder data loader and --empty initializer
  server.js    HTTP server, read API, dept/section grouping, /api/version
  workflow.js  5-state workflow, change requests, audit log
  admin.js     Admin API (people, cycles, targets, skills, import, bulk, auto opt-out)
  roles.js     Multi-role helpers
  notify.js    In-app notification builder
  snapshot.js  Automatic CSV snapshot writer
  mail.js      E-mail outbox, sender, and mail agent endpoints
  teams.js     Teams Adaptive Cards, outbox, webhooks, and Teams agent endpoints
  portcheck.js Port availability helper for run_skill_dashboard.csh
public/        index.html, style.css, app.js, workflow.js, admin.js, planning.js, notify.js,
               colfilter.js, modal.js, cell.js, xlsx.js (styled multi-sheet .xlsx writer)
tools/         teams_agent.csh, mail_agent.csh, mail_agent.js, git_backup.js, git_backup_agent.csh
tests/         run.js + 13 suites (migrate, guest, workflow, admin, notify,
               empty, mail, dept, agent, teams, testmode, auth, planning)
Launchers      run_skill_dashboard.csh, start.sh, start.bat
```

### Tests

```sh
node tests/run.js        # or: npm test (use `node tests/run.js` on Windows UNC paths)
```

Runs each suite against a fresh temporary SQLite DB on a free port with a fixed date (never touches your `skill.db`). Last verified run: **all 13 suites passed (1062 assertions)** — `migrate 29`, `guest 43`, `workflow 206`, `admin 325`, `notify 45`, `empty 67`, `mail 29`, `dept 59`, `agent 25`, `teams 46`, `testmode 45`, `auth 53`, `planning 90`.

Front-end views are not click-tested automatically; multi-department behavior is covered at API level by the `dept` suite.

### Known limitations

- Company SSO / OIDC reverse-proxy integration is not yet wired (uses built-in Email + Password + `HttpOnly` session cookies).
- No CSV import for past-year assessment results (enter manually via **Edit directly (Admin)**).
- No dedicated server-side PDF export (use browser Print → Save as PDF).
- No direct SMTP sender; `tools/mail_agent.csh` is untested against a live SMTP host.
- E-mail sends one message per event (no daily digest).
