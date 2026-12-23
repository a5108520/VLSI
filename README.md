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
The first screen asks for your **email**, or you can continue as **guest** (summary only: home, section table and skill table; no engineer-level data, forms, requests, audit or admin). An unknown email is rejected.

**This is not authentication.** No password is checked, so anyone who knows an email can act as that person. Keep the server on `127.0.0.1` (or a trusted network) until company SSO is connected, which is an open decision in the deck. For tests you can use `?as=<email>` or `?as=guest` in the URL.
## Files
- `src/db.js` - schema and migration
- `src/seed.js` - placeholder data. **Running it wipes every table.**
- `src/server.js` - HTTP server and read-only API
- `src/workflow.js` - workflow, change requests, audit log
- `src/admin.js` - Admin API (skills, cycles, people, targets, level scale)
- `public/` - frontend (no framework, no CDN)

## Not done yet
SSO, notification bell and email, HR import page, Excel and PDF export (Copy, CSV and Print work). The API tests used so far were throwaway scripts and are not in the repo.