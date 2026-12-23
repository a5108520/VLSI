# Skill Dashboard

Engineer skill assessment dashboard: self-evaluation, review and approved final levels, from department to section to individual. The design is in `Skill_Dashboard.pptx` (not in git).

## Requirements
- Node.js 22.5 or newer (uses the built-in `node:sqlite`). No `npm install` is needed and there are no dependencies.

## Run
1. Double-click `start.bat`, or run `node src/server.js`.
2. Open http://127.0.0.1:3000/.

On a fresh clone, `start.bat` creates `data/skill.db` with **placeholder example data** (48 engineers, 3 sections, 6 skills, 2023-2026). Admin replaces this later in the Admin console.

## Settings (environment variables)
| Variable | Default | Meaning |
|---|---|---|
| `PORT` | 3000 | HTTP port |
| `HOST` | 127.0.0.1 | Listen address. Keep the default until SSO is connected. |
| `SKILL_DB` | `data/skill.db` | Database file. Use a **local disk** path if several people write at once; SQLite locking is unreliable over SMB shares. |
| `SKILL_NOW` | now | Override today's date (ISO) to test overdue and due-soon counts. |

## Pages
`#home`, `#sections/section|skill|engineer`, `#heatmap/<section>`, `#engineer/<code>`, `#history/<code>`, `#form/<code>` (assessment form), `#requests` (change requests), `#audit` (Admin and department head), `#admin/...` (Admin only).

## Sub-skills
- Engineers and reviewers rate every **sub-skill** 1-5. The skill level is calculated as the weighted mean of its sub-skills (by share), **rounded half up**.
- Only the approver can override a calculated skill level, and approval is refused without a comment.
- After approval, edits go through a change request on a **sub-skill**; the skill level is recalculated when it is approved.
- In the tables, heatmap, engineer detail and history, click the arrow next to a skill to expand it into sub-skills. URL shortcuts: `?exp=RTL,AI` expands columns, `?hsubs=1` shows sub-skills on the home bars.
- The reseeded placeholder data has sub-skill levels for every engineer and year.
## Sign-in (email only, until SSO)
The first screen asks for your **email**, or you can continue as **guest** (summary only: home, section table and skill table; no engineer-level data, forms, requests, audit or admin). Only `@renesas.com` emails that are in the department list sign in; any other email is rejected with a message on the sign-in screen; the user can still choose **continue as guest**. The allowed domains are set with `SKILL_EMAIL_DOMAINS` (default `renesas.com`; several domains separated by spaces or commas).

**This is not authentication.** No password is checked, so anyone who knows an email can act as that person. Keep the server on `127.0.0.1` (or a trusted network) until company SSO is connected, which is an open decision in the deck. For tests you can use `?as=<email>` or `?as=guest` in the URL.
## Linux
Needs Node.js 22.5 or newer (22.5 to 22.12 also need `--experimental-sqlite`, which `start.sh` adds for you). No `npm install`.

    ./start.sh                                   # 127.0.0.1:3000
    HOST=0.0.0.0 PORT=8080 ./start.sh            # reachable from the network (see the sign-in warning)
    SKILL_DB=/var/lib/skill/skill.db ./start.sh  # database on a local disk (recommended on servers)

`start.sh` creates placeholder data on the first run if the database file does not exist. It has not been run on Linux yet.

## Shared data folder (like Redmine-HTML)
Set `SKILL_DATA_DIR` to the shared folder; the database is then `<folder>/skill.db` (`SKILL_DB` overrides it with a full file path). On the Linux host run the csh launcher, which sets `DATA_DIR` to `/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/SKILL_DASHBOARD`, binds to `0.0.0.0` and uses port 8766:

    ./run_skill_dashboard.csh

If `skill.db` does not exist there yet it is created with placeholder example data. SQLite file locking over NFS or SMB can be unreliable with several writers; if you see lock errors, point `SKILL_DATA_DIR` at a local disk and copy backups to the shared folder. This path has not been tested yet (it was written on Windows).

## Start on Linux (csh)
The launcher `run_skill_dashboard.csh` is written for csh, like `run_dashboard_server.csh` of Redmine-HTML. It sets `DATA_DIR`, binds to `0.0.0.0` and uses port 8766, then runs `start.sh`.

    cd <folder where you cloned the repo>
    node --version                                # must be 22.5 or newer
    chmod +x start.sh run_skill_dashboard.csh     # only if the executable bit was lost
    ./run_skill_dashboard.csh                     # foreground; stop with Ctrl+C

The launcher prints the link to open, for example `http://mlsl006.eda.renesas.com:8766/` (full host name from `hostname -f`, else the short name). Open it from your PC. To keep it running after you log out:

    nohup ./run_skill_dashboard.csh >& skill_dashboard.log &
    tail -f skill_dashboard.log

Stop it:

    pkill -u $USER -f src/server.js

To change the data folder or port, edit `DATA_DIR` and `PORT` at the top of `run_skill_dashboard.csh`. For a one-off run with other settings, bypass the launcher:

    setenv SKILL_DATA_DIR /tmp/skill_test
    setenv PORT 8800
    ./start.sh

If `node` is not found or is too old, load or install a newer Node.js first (for example with `module load` or nvm, whichever your site uses). This csh flow has not been run on Linux yet.
## Tests
`npm test` (or `node tests/run.js`) seeds a fresh temporary database, starts the server on a free port for each suite (guest, workflow, admin) and runs it. It never touches `data/skill.db`. Note: npm cannot start scripts from a Windows UNC path such as `\\server\share`; use `node tests/run.js` there.
## Home page
The home page follows the deck (slide 5): KPI cards, a "Final levels approved" card, the yearly trend, status and skill cards (with a sub-skills toggle) and a Section card that switches between By skill, By status and By level (?hview=status|level opens a view directly). The "+6 pts" figure of the deck is not shown.

## First admin
Until real people are loaded, list your email in `SKILL_ADMIN_EMAILS` (set in `run_skill_dashboard.csh`); it then signs in as Admin even though it is not in the employee list. A listed email that is in the list uses its real record. Because sign-in has no password, anyone who types a listed address becomes Admin: use a trusted network only.

## Adding people
Admin console, Roles & assignments: **+ Add user** (email in an allowed domain, name, role, section, experience, reviewer, approver; the approver defaults to the section manager, one manager per section) and **Deactivate / Reactivate** per person. Deactivated people cannot sign in and disappear from the dashboards, but nothing is deleted. **Deactivate placeholder people** switches off everyone at `@example.com` after a typed confirmation. A cycle cannot open while an engineer points at an inactive reviewer or approver.

## Column filters
In the section, skill and engineer tables, the heatmap, Requests and Audit, click the arrow in a column header, tick one or more values (with search and Select all) and press OK, like the filters of the Release plan page in Redmine-HTML. Totals and heatmap section rows stay; Copy and CSV export only the visible rows. `?cf=Sec.~A;Status~Approved|Reviewed` presets filters.

## Notifications (bell)
The bell in the top bar has two lists: **To do** (a self-evaluation to fill, review requests, final judgements, approval and change requests, overdue items; the badge counts these and they go away when you act) and **Sent / updates** (your change requests and their decisions, your approved final levels, a record sent back to you; "Mark all read" clears the dot). It is computed from the data on each request, refreshes every 30 s, and is hidden for guests. Approving or rejecting a change request can carry a comment, which the requester sees; the approval to-do shows the requester's reason; the engineer gets a "Review done" update (levels and notes stay hidden until approval) and, once approved, the approver's and reviewer's notes. The review request shows the engineer's self-evaluation notes, the final-judgement and approval to-dos show the reviewer's notes (and the approver's comments). Email is not sent. Tests fix the date with `SKILL_NOW`.

## Files
- `src/db.js` - schema and migration
- `src/seed.js` - placeholder data. **Running it wipes every table.**
- `src/server.js` - HTTP server and read-only API
- `src/workflow.js` - workflow, change requests, audit log
- `src/admin.js` - Admin API (skills, cycles, people, targets, level scale)
- `public/` - frontend (no framework, no CDN)

## Not done yet
SSO, notification bell and email, HR import page, Excel and PDF export (Copy, CSV and Print work). The API tests used so far were throwaway scripts and are not in the repo.