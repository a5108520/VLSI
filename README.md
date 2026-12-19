# R-Car Development Hub

The Hub gives one web dashboard for the R-Car SoC design work. It collects data from:

- Redmine tickets;
- bug and IP release tickets;
- SVN BOM files;
- the DFT spec;
- 3DEXPERIENCE (3DS) requirement specifications;
- IP development manifests (IP Central Shelf);
- Jira.

It shows the results as static HTML pages, with a small server that makes the pages interactive.

- **Contents of this file:** the first part is the reference: architecture, quick start, sheets, options, files, pages and the IP dev maturity schema guide. The second part, [Feature details](#feature-details), has one section per feature, in the order the features were added.
- **Later notes win:** some later sections replace earlier ones. Each such section says what it replaces.

---

## 1. Architecture

| Part | File | Role |
|---|---|---|
| Generator | `run_python_redmine_summarize_subtickets.py` | Reads `Configuration.xlsx`, Redmine, SVN, Jira and 3DS. Writes `Summary.html`, `output/*.html` and the `.json` data into `--data_dir`. Writes back to Redmine where this README says so (DFT ticket, 3DS ticket journals, Create / Update rows). Run it from cron / `bs`. |
| Server | `redmine_dashboard_server.py` | Serves the data folder. Adds the API used by the pages: editing tickets, approvals, BOM commit, My Tasks and notifications. Injects the notification bell into every page. |
| Templates | `templates/*.html`, `templates/partials/` | Jinja templates of the generated pages (`summary_ticket_template.html`, `summary_detailed_template.html`, `summary_bug_detailed_template.html`, `ip_dev_template.html`). |
| IP dev library | `ip_dev.py` | IP Central Shelf logic. Covers: manifest parsing, maturity schema, checks, approvals, the version monitor (`ip_dev_watch.json`). |
| Jira client | `jira_client.py` | Small Jira REST client for `--jira_sum` and the server. |
| Fixed pages | `My_Task.html`, `My_Work.html`, `Overview.html`, `Release_Plan.html`, `Chip_Explorer.html`, `Dashboard_Preview.html` | Hand-written pages. The generator copies them into the data folder. |
| Helpers | `read_redmine_info.py`, `IP_Dev_Progress_Filter/run_python_ip_dev_progress_filter.py` | `read_redmine_info.py` prints a ticket summary by hierarchy. The filter splits / filters an IP dev progress workbook (`--file`, `--filter_field`, `--filter_value`, `--filter_by_hier`, `--ref_sheet`). |

```
Configuration.xlsx --> generator (cron) --> DATA_DIR/Summary.html, output/*.html, *.json
                                                    ^
browser <-- redmine_dashboard_server.py --dir DATA_DIR  (API: edit, approve, notify ...)
```

## 2. Quick start

1. Requirements:
   - Python 3.9 with `python-redmine`, `pandas`, `openpyxl`, `jinja2`, `requests` and `pyyaml`;
   - the `svn` command for SVN features such as `--ip_manifest_history`.
2. Edit `run_redmine_subticket_summary.csh`:
   - set `DATA_DIR` and the sheets / options you need (section 4);
   - keep logins out of the script: use `--3ds_cred_file` and `--jira_cred_file` with `chmod 600` files in your home directory.
3. Run it. It writes `DATA_DIR/Summary.html` and `DATA_DIR/output/`.
4. Start the server with `run_dashboard_server.csh`:
   - The script runs `redmine_dashboard_server.py --dir DATA_DIR --per_user --host 0.0.0.0 --port 8765`.
   - With `--per_user`, each person logs in with their own Redmine account. Edits are made as that person.
   - Without `--per_user`, the server uses one fixed account: `--username` / `--password`.
5. Open `http://<host>:8765/`. The bell at the top right shows your notifications on every page.

## 3. Configuration.xlsx sheets

Each option below names a sheet. Several options take several sheets separated by `;`.

| Option | Sheet kind | Main columns |
|---|---|---|
| `--sheet` | Normal Redmine sheet | `Action`, `ID`, `ProjectName`, `Tracker`, `Subject`, `Status`, `Priority`, `Assignee`, `Watcher`, `Start Date`, `Due Date`, `Description`, `Comment`, `Checklist`, `ParentID`, `LinktoID` |
| `--sheet_w_classification` | Any tickets, classified by hierarchy / function team ("Classified Report") | Same as `--sheet` |
| `--bug_sum` | Bug analysis | Same as `--sheet`. Custom field columns: `--bug_fields`. |
| `--ip_release_sum` | IP release tickets, classified with the BOM and `--master_mod_list_url` | Same as `--sheet` |
| `--bom_sum` | BOM chain check, one row per project | `Name`, `IP SVN`, `SOC SVN`; optional `Project BOM`, `IP SVN Root`, `SOC SVN Root`, `SEC SVN`, `SEC Folders`, **`DFT Ticket`**, **`DFT Sum`** |
| `--ip_dev_sum` | IP development (IP Central Shelf) | `Name`, `Manifest`; optional `History`, `approver` (in the manifest) |
| `--3ds_sum` | 3DS requirement specifications | `Name`, `Action`, `Object_ID`, `HTML_File_Name`; optional `Security_Context`, **`Ticket`** |
| `--jira_sum` | Jira queries | `JQL`, or `ProjectName` / `Status` / `Priority` / `Tracker` / `Assignee` / `Subject`; optional `Name`, `Action` |
| `--notify_sheet` | Teams notification rules | `Name`, `Type`, `Target`, `Report`; optional `Sheet`, `Hierarchy`, `Assignee`, `Days`, `Max`, `Action`, `Frequency`, `Time`, `Min`, `Only on change` |

**`Action` values of a normal sheet:**

| Action | Effect |
|---|---|
| `None` | The row is skipped. |
| `Create` | Creates the ticket from the columns. |
| `Update` | Updates ticket `ID` from the columns. |
| `Summarize` | Summarizes the subtickets of `ID`. |
| `Monitor` | Shows ticket `ID` (or the tickets matched by the `Subject` / `Assignee` regex) on the dashboard. |
| `MonitorPrj` | Monitors a project. |
| `Get` | Writes the ticket to the output Excel file. |
| `Get with children` | Same as `Get`, plus the ticket's children. |

`Get` and `Get with children` use `--excel_output_status_file` and `--status_sheet`. With `--get_related_tickets yes`, they also write the related tickets.

## 4. Command-line options (generator)

The help text in the script (`--help`) is the full reference. Below, each option is shown with its default.

**General**

| Option | Default | Meaning |
|---|---|---|
| `--base_redmine_url` | `http://masl002.eda.renesas.com` | Redmine address. |
| `--username` / `--password` | | Redmine login of the script. |
| `--excel_config` | | Configuration workbook (`Configuration.xlsx`). |
| `--sheet` | | Normal Redmine sheet(s). |
| `--sheet_w_classification` | | Sheet(s) of any tickets, classified like the bug sheets. |
| `--tickets` | | Process only these ticket numbers (e.g. `23008,12345`). |
| `--get_related_tickets` | `no` | `yes`: `Get` rows also write the related tickets. |
| `--excel_output_status_file` | | Excel file filled by `Get` rows (project status collection, e.g. `X5Hv2_IP_dev_progress.xlsx`). |
| `--status_sheet` | | Sheet of that file to fill (e.g. `DBG_GPU_SEC`). |
| `--data_dir` | current folder | Output folder. Start the server with the same `--dir`. |
| `--workers` | `8` | Parallel Redmine requests (`1` = off). |
| `--embed_details` | `no` | `yes`: embed descriptions and journals in the HTML (slow, works offline). `no`: the server loads them on click. |

**Bugs and classification**

| Option | Default | Meaning |
|---|---|---|
| `--bug_sum` | | Bug analysis sheet. |
| `--bug_fields` | `default` | Custom field columns: `default`, `all`, or a list of names / ids. |
| `--master_mod_list_url` | | Master module list (`.xlsx` / `.xlsm`, or the older text file). Used for the hierarchy classification. |
| `--master_mod_list_sheets` | `ModuleList;CommonList` | Sheets of that list to scan. |
| `--master_mod_list_team_column` | `Function Team` | Function team column. |
| `--master_mod_list_group_column` | `Synthesis group` | Synthesis group column. A module with an empty "1st Hierarchy instance" gets the hierarchy of the other modules of its group. |
| `--master_mod_list_alias_columns` | `instance;redmine gen;ut;ct` | Columns holding other names of an IP. A last-choice classification from the subject uses them. |
| `--master_mod_list_alias_exclude` | | Words of column titles that are not used as aliases (e.g. `pic,leader`). |
| `--subject_ignore` | | Words that never classify a ticket from its subject. |
| `--subject_ip_regex` | | Regex (repeatable). Its first group is an IP name in the subject; it is tried before the automatic search (e.g. `^\[?(\w+?)_BOM`). |
| `--clock_spec` | | Clock spec workbook, used by the Clock tab of `Chip_Explorer.html`. |

**IP release and BOM**

| Option | Default | Meaning |
|---|---|---|
| `--ip_release_sum` | | IP release ticket sheet. |
| `--bom_search_depth` | `3` | Sub-folder depth searched when the BOM path of a release ticket cannot be read. |
| `--bom_sum` | | BOM check sheet. Writes `BOM_Summary.html`. |
| `--bom_only` | `no` | `yes`: stop after the BOM page. |
| `--bom_quality` | `yes` | Check that every IP BOM file exists and that its revision is not older than the last change in SVN. |
| `--bom_release` | `yes` | An IP BOM newer than the last official IP release ticket is an error. |
| `--bom_release_never` | `error` | `info`: a BOM never covered by any release ticket gets an amber tag only, and is not counted as an error. |
| `--bom_diff` | `log` | Compare the IP BOMs of official releases: `no` / `bom` / `log`. |
| `--bom_diff_max` | `400` | Maximum new comparisons per run. |

**DFT spec** (settings per project: columns `DFT Ticket` and `DFT Sum` of the `--bom_sum` sheet)

| Option | Default | Meaning |
|---|---|---|
| `--dft_sum` | `auto` | Default of the `DFT Sum` column: `yes` / `no` / `auto` (`auto` = on for a project with a DFT Ticket). |
| `--dft_ticket_write` | `yes` | `dry`: write only the previews `output/DFT_Summary_<ticket>.textile.txt`. |
| `--dft_ticket` | | **Deprecated.** Used only while no row of the sheet has a `DFT Ticket`. |

**IP development (IP Central Shelf)**

| Option | Default | Meaning |
|---|---|---|
| `--ip_dev_sum` | | IP dev sheet(s). Writes one page per sheet: `output/IPDEV_<sheet>.html`. |
| `--ip_maturity_schema` | built-in | Custom `maturity_schema.yaml`. |
| `--ip_manifest_depth` | `4` | Folder depth searched for `*manifest*.yaml`. |
| `--ip_manifest_history` | `0` | One manifest file in SVN for all versions: read its last N revisions. The sheet column `History` overrides this per row. |

**3DS**

| Option | Default | Meaning |
|---|---|---|
| `--3ds_sum` | | 3DS sheet. |
| `--3ds_server` | `3ds.eapp.renesas.com` | Host of 3DPassport / 3DSpace (port 443). |
| `--3ds_security_context` | `VPLMCreator.BU-0000009.Renesas` | SecurityContext header. A row can name its own in the `Security_Context` column. |
| `--3ds_cred_file` / `--3ds_cred` | | 3DS login. Prefer the file (`chmod 600`); the environment variable `DS3_CRED` also works. |
| `--3ds_verify` | `yes` | Certificate check: `yes`, the path of a PEM file, or `no` (first test only). |
| `--3ds_dump` | `no` | `yes`: log the key names of the first 3DS answers. |
| `--3ds_reopen` | `yes` | When a requirement's content changes: add a note to its tickets, and set closed ones to Feedback. |
| `--3ds_ticket_write` | `yes` | `Ticket` column: add each run's changes to that ticket's journal. `dry`: write only the previews. |

**Jira**

| Option | Default | Meaning |
|---|---|---|
| `--jira_url` | | Jira address. |
| `--jira_sum` | | Jira query sheet(s). |
| `--jira_user` / `--jira_password` / `--jira_token` | | Jira login. |
| `--jira_cred` / `--jira_cred_file` | | One login per Jira site (`<url>=<user>:<password>` or `<url>=token:<token>`). |
| `--jira_hier` | `auto` | Classify Jira tickets by hierarchy. |
| `--jira_limit` | `2000` | Maximum issues read per query row. |
| `--jira_info` | `no` | `yes`: write every field / project / issue type / status / priority usable in a filter to `jira_info.txt`, then stop. |

**Teams notifications**

| Option | Default | Meaning |
|---|---|---|
| `--notify` | `no` | `no` / `test` (print only) / `yes` (send). |
| `--notify_sheet` | `Notify` | Rules sheet. |
| `--notify_only` | | Send only the named rule(s). |
| `--notify_force` | `no` | `yes`: send now, ignoring Frequency / Time / Min / Only on change. |
| `--notify_proxy` | `auto` | `auto` / `no` / a proxy URL. |
| `--teams_webhook_file` | `~/.teams_webhook` | `name=URL` lines; `chmod 600` the file. |
| `--dashboard_url` | `http://mlsl006.eda.renesas.com:8765/` | Address used by the "Open the dashboard" buttons. |

## 5. Command-line options (server)

| Option | Default | Meaning |
|---|---|---|
| `--dir` | `.` | Data folder (the generator's `--data_dir`). |
| `--host` / `--port` | `127.0.0.1` / `8765` | `0.0.0.0` makes the server reachable by others. |
| `--per_user` | off | Each user logs in with their own Redmine account. |
| `--base_redmine_url`, `--username`, `--password` | | Redmine address, and the fixed account used without `--per_user`. |
| `--jira_url` (repeatable), `--jira_cred`, `--jira_cred_file`, `--jira_user`, `--jira_token` | | Jira editing. |
| `--ip_release_project` / `--ip_release_tracker` | | Defaults of the form "Create an IP release ticket" (BOM page). |
| `--ds3_ticket_project` / `--ds3_ticket_tracker` | the IP release values | Defaults of the form "Create a ticket" (3DS change page). |

## 6. Data files

Most files live in the data folder; they are runtime data and are not in git.

| File | Content |
|---|---|
| `review_state.json` | Review column (New / Updated / Reviewed). |
| `my_tasks.json` | My Tasks entries. |
| `notify_state.json` | Notification-center state (seen items per user). |
| `notify_last_*.json` | Last Teams message per rule, used by "only on change". |
| `bom_history.json`, `bom_diff_cache.json` | BOM history and the cache of comparisons. |
| `ip_dev_watch.json`, `ip_dev_svn_cache.json` | IP dev manifest monitor and the SVN revision cache. |
| `ds3_*.json` | 3DS snapshots, change history and pending ticket notes. |
| `manual_classification.json`, `master_ip_list.json` | Hand-chosen hierarchies and the IP list. |
| `redmine_*_data.json` | Cached Redmine lists (users, projects, trackers, statuses ...). |

Plain-text settings files:

| File | Content |
|---|---|
| `hier_leaders.txt` | Hierarchy leaders: assignees and watchers of IP release tickets. |
| `ip_dev_leaders.txt` | Default approvers of IP dev versions (when the manifest sets no `approver`). |
| `bom_edit_allowed.txt` | Who may edit and commit BOM files from the dashboard. |
| `bom_path_map.txt` | BOM files kept in another repository. |

**Never commit** credential files: `3ds_credentials.txt`, `jira_credentials.txt`, `~/.teams_webhook`, or any file holding a password.

## 7. Pages

| Page | Content |
|---|---|
| `Summary.html` | Main page: one group per sheet; notification bell; live IP dev status. |
| `output/Tickets.html` | All tickets. |
| `output/<sheet>.html` | Detailed page of each sheet: hierarchy / flat view, filters, side panel editing. |
| `BOM_Summary.html` | BOM check, release state, SOCTAG, charts, BOM edit and commit. |
| `output/DFT_Summary.html` | DFT spec, all projects (`#proj=` filter). |
| `output/<HTML_File_Name>.html`, 3DS change page | 3DS specifications, change history and tickets. |
| `output/IPDEV_<sheet>.html` | IP Central Shelf: overview, catalog, version panel, approvals, manifest monitor. |
| `My_Task.html`, `My_Work.html` | Personal task list and work view. |
| `Overview.html`, `Release_Plan.html` | Charts over time, and the release plan. |
| `Chip_Explorer.html` | Chip hierarchy and clock explorer. |

---

## 8. IP dev: how to write the maturity schema

The maturity schema is one YAML file with the rules that turn a manifest into **Maturity** and **Quality**. The IP governance team owns it. Without `--ip_maturity_schema`, the built-in rules of the deck apply. A ready-to-copy file with the same values is [examples/ip_dev/maturity_schema.yaml](examples/ip_dev/maturity_schema.yaml).

### 8.1 What each value means

| Value | Rule | Uses the schema? |
|---|---|---|
| **Progress** | Average % of all checks. A missing built-in check counts as 0. | no |
| **Maturity** | Highest level whose rules are **all** met. Empty ("—") when no level is met. | yes |
| **Target level** | Highest level whose `design_status` and `docs` are met, i.e. what the team declares it is aiming for. The lowest level when none is met. | yes |
| **Quality** | `DEVELOPING`: any check is under 50% (failed or not run), whatever the minimums. `QUALIFIED`: every check and coverage value meets the `checks_min` / `coverage_min` of the **target level**. `IN REVIEW`: anything else. | yes |
| **Status** | DRAFT → PENDING → PUBLIC / REJECTED. Set by people on the APPROVALS tab, not by the schema. Only QUALIFIED or IN REVIEW versions can be requested. | no |

**How manifest values become %** (for `checks:` and `coverage:`):

| Value in the yaml | % |
|---|---|
| `passed`, `pass`, `ok`, `done`, `clean`, `true` | 100 |
| `in review`, `waived` | 50 |
| `failed`, `ng`, `error`, `false` | 20 |
| a number (`85`, `85%`) | that number (0..100) |
| `NY`, empty, missing, anything else | 0 |

`{score: 85, url: ...}` also works, and adds a link to the report.

### 8.2 Step by step

1. **Copy** [examples/ip_dev/maturity_schema.yaml](examples/ip_dev/maturity_schema.yaml).
2. **Choose the levels.** List them under `maturity:` from the lowest to the highest. The names are free (`alpha` / `beta` / `ga`, or `l1` .. `l4`); the badges, filters and charts use them. Colours: `ga` navy, `beta` blue, `alpha` teal, any other name violet.
3. **Fill in the five rules of each level.** A rule you leave out is always met:

   | Key | Compared with (manifest or `ip_results.yaml`) | How |
   |---|---|---|
   | `design_status` | `design_status: {spec, interface, compat}` | Each key must have the same word as the manifest; case is ignored. `open`, `any` or empty = no requirement. `compat: true` = the manifest must say `compat: true`; `compat: false` = no requirement. |
   | `checks_min` | `checks:` | Minimum % per check. `default` applies to every check not named; without `default` their minimum is 0. Check names are lower case with symbols removed (`RTL-Lint` → `rtllint`). |
   | `coverage_min` | `coverage:` | Minimum % per coverage kind. Only the kinds listed are checked; a missing coverage value counts as 0. `functional` = `func`, `traceability` = `trace`. |
   | `docs` | `release_notes:` and `collaterals:` | Each name must be present. `release_notes` = the manifest has a `release_notes:` section. Any other name = a collateral with that key **and** a `path` (e.g. `integration_guide`, `dft_spec`, `upf`). |
   | `blocking_bugs` | `issues:` | `any`, or the maximum number of open blocking issues (`0` = none). The count is `issues.blocking`, or the open `items` with `blocking: true`. |

4. **Keep the minimums rising** from level to level. Each level is judged on its own, so a version that met the `ga` rules but not the `beta` rules would show `ga`.
5. **Commit it to SVN** and give its address to the generator:

   ```
   --ip_maturity_schema "http://masl002.eda.renesas.com/svn/common/ip_governance/trunk/maturity_schema.yaml"
   --ip_maturity_schema "svn://host/ip_governance/maturity_schema.yaml@57"     # @REV pins a revision
   --ip_maturity_schema "/path/to/maturity_schema.yaml"                        # local file
   ```

   The address is read like a manifest. In SVN, every run uses the same rules, and each rule change is a commit with a log message.
6. **Check the result:**
   - The run log prints `### IP dev: maturity schema <address> (levels alpha, beta, ga) ###`.
   - A file that cannot be read, is not valid YAML or has no `maturity:` section gives a `WARNING`. The run then goes on with the built-in schema.
   - Open an IP's version panel. "Design status (declared) & maturity" shows each rule of each level with ✓ / ✗. The check chips show the minimums of the target level.

One schema applies to every `--ip_dev_sum` sheet of the run.

### 8.3 Worked example

The schema is the default one. The manifest is [examples/ip_dev/DMA/5.1.2](examples/ip_dev/DMA/5.1.2) with these results:

```yaml
design_status: {spec: frozen, interface: frozen, compat: true}
collaterals: {integration_guide: {required: true, path: docs/dma_ig.pdf, ...}, ...}
release_notes: {...}
checks: {rtl: passed, io: passed, bbox: passed, vcs: passed, xrun: passed, drc: in review, cdc: in review}
coverage: {code: 90, func: 85, trace: 95}
issues: {open: 2, blocking: 0}
```

| | Result | Why |
|---|---|---|
| Progress | **86%** | (5 × 100 + 50 + 50) / 7 |
| Target level | **ga** | `ga`'s design_status (incl. `compat: true`) and docs are all declared |
| Maturity | **—** (none) | alpha needs DRC and CDC ≥ 70; both are 50 |
| Quality | **IN REVIEW** | no check under 50, but under `ga`'s minimums: DRC 50 / CDC 50 < 100, code 90 < 95, func 85 < 95, trace 95 < 100 |
| Can be requested? | yes | IN REVIEW is allowed; the approver must add a note to approve |

With `drc: passed` and `cdc: passed`, Maturity becomes **beta**: beta's coverage needs 85 / 80 / 90, and blocking is 0. Quality stays IN REVIEW, because the coverage is still under `ga`'s minimums.

### 8.4 Recipes

```yaml
# a) Accept "in review" (50%) for DRC and CDC at alpha
  alpha: {checks_min: {default: 100, drc: 50, cdc: 50}, ...}

# b) DFT spec needed from beta on (a collateral with the key dft_spec and a path)
  beta:  {docs: [release_notes, integration_guide, dft_spec], ...}

# c) Up to 2 blocking bugs allowed at alpha
  alpha: {blocking_bugs: 2, ...}

# d) No coverage requirement at alpha: leave coverage_min out
  alpha: {design_status: {spec: frozen, interface: open}, checks_min: {default: 100}, docs: [release_notes]}

# e) Four levels with your own names
maturity:
  l1: {design_status: {spec: frozen},                    checks_min: {default: 50},  docs: [release_notes]}
  l2: {design_status: {spec: frozen, interface: frozen}, checks_min: {default: 100, drc: 70, cdc: 70}, coverage_min: {code: 70}}
  l3: {design_status: {spec: frozen, interface: frozen}, checks_min: {default: 100}, coverage_min: {code: 90, func: 85}, blocking_bugs: 0}
  l4: {design_status: {spec: frozen, interface: frozen, compat: true}, checks_min: {default: 100},
       coverage_min: {code: 95, func: 95, trace: 100}, docs: [release_notes, integration_guide], blocking_bugs: 0}

# f) A minimum for an extra check "lint" (only for manifests that list it, see the pitfalls)
  beta:  {checks_min: {default: 100, cdc: 90, lint: 100}, ...}
```

In recipe (e), `l1` has no `coverage_min` or `blocking_bugs`, so those rules are always met at `l1`.

### 8.5 Pitfalls

- **A schema cannot add a check.** The checks are always RTL, IO, BBOX, VCS, XRUN, DRC and CDC, plus the extra checks that a manifest itself lists under `checks:`. A minimum for `lint` applies only to manifests that list `lint`; IPs without it are not held back. To require a new check from everybody, the IP teams must add it to their manifests (or `ip_results.yaml`).
- **Under 50% is always DEVELOPING.** A check that a manifest lists as `NY` or `failed` makes the version DEVELOPING, even if its minimum is 0. Leave a check out of the manifest until it has a result. This works for extra checks only; a missing built-in check counts as 0.
- **Extra checks count in Progress.** Adding `lint: passed` raises the average, and `lint: NY` lowers it.
- **design_status words must match.** `frozen` ≠ `freeze`. Only `open`, `any` or empty mean "no requirement".
- **docs need a `path`.** A collateral listed without a path does not count as present.
- **`quality:` and `resolve:` are for information only.** The rules in 8.1 are fixed in `ip_dev.py`.
- **A schema change applies at the next run**, to every version, old ones included. A PUBLIC version stays PUBLIC; its quality and maturity are judged again.

---

<a id="feature-details"></a>
# Feature details


## Bug analysis dashboard (--bug_sum)

Use --bug_sum "<sheet>[; <sheet>]" to process Configuration.xlsx sheet(s) dedicated to bug tickets. A bug sheet is processed like a normal sheet (same Action/Monitor/MonitorPrj rows and filters) but the output is bug oriented

- In Summary.html the bug sheet shows ONE row per hierarchy (no per-ticket rows): Progress bar, Total, Open, Close, OverDueDate. Click a number to open the tickets of that hierarchy
- The hierarchy is classified from the custom field "Hierarchy Name of SHURA" / "Hierarchy Name of X5Hv2" / "Hierarchical name" and is shown in UPPERCASE. E.g. u7800hrcarx5h_gpc0_gpc_other -> GPC (the hierarchy must exist in the master module list, see "Hierarchy and function team classification" below)
- Hierarchies containing underscores are recognised by name: PER_MP_IF, PER_STORAGE. To add a new one, append it to BUG_MULTI_TOKEN_HIERS in run_python_redmine_summarize_subtickets.py
- Default columns, in this order: Hierarchy Name of SHURA, Hierarchy Name of X5Hv2, Approved by, Bug_After_CN Approved By, Bug Conclusion Item, Bug_after_CN Fix Type, ECO Release type, ECO Cmd Applied, ECO Cmd Path, IP release required, Effect to the other products
- "Columns" button: tick any other custom field of the tickets (search box; Default / Select all / Core only). The choice is remembered by the browser for each page
- --bug_fields "default" | "all" | "default,Trace tag,183" : custom fields shown initially (field names or IDs)
- A row with only ProjectName + Tracker is supported (e.g. [X5Lv2]_R-CarX5Lv2 + Bug after_CN). A row with a Subject regexp and Action=Monitor matches the ticket subject

## Interactive dashboard (edit tickets from the pages)

The HTML pages are static, so editing needs the helper server redmine_dashboard_server.py. It works on ALL detail pages (normal sheets and bug sheets)

### Start

- 1) Run run_redmine_subticket_summary.csh first (it generates Summary.html and the output folder; pages generated by an older version have no edit controls)
- 2) In the same folder run ./run_dashboard_server.csh. It prints the address (IP and host name) and keeps running; stop it with Ctrl+C
- 3) Open the printed address in the browser of your PC, e.g. http://<ip address>:8765/ . Do not open Summary.html from disk: the edit controls only appear when the page is served by the server
- 4) The browser asks for YOUR Redmine user name / password (--per_user mode): every edit is made as you. Passwords are never written into the HTML. Use it on the trusted intranet only (HTTP basic authentication is not encrypted)

> **Note:** you do not need to restart the server after re-running the summary script; just reload the page

### Server options (python3 redmine_dashboard_server.py ...)

- --per_user : each browser user logs in with their own Redmine account (used by run_dashboard_server.csh together with --host 0.0.0.0)
- --username <ds number> [--password ***] : fixed account instead of --per_user; with the default --host 127.0.0.1 only the machine running the server can use it
- --host 0.0.0.0 | 127.0.0.1 ; --port 8765 ; --base_redmine_url ; --dir <folder holding Summary.html>

### Using it

- Click a row (not the ID link or the checkbox): a side panel opens with "Edit ticket", the Description and the Journals. They are shown as Redmine renders them (markdown/Textile, links, tables, images). Esc or x closes the panel
- Edit ticket: Status, Priority, Assignee, Due date, Note (journal) and Custom fields (suggestions are Redmine's allowed values when readable, otherwise the values seen on the page). Only the changed fields are sent. Click "Save to Redmine"; edited cells turn yellow
- Bulk edit: tick the checkboxes before the ticket IDs (or "Select visible" for the current table page; choose "Show [All] entries" to cover every ticket), click "Bulk edit (N)", fill ONLY the fields to change and confirm
- Redmine rules still apply (workflow transitions, required fields): refused changes are listed with Redmine's reason. Custom fields that a ticket does not have are ignored by Redmine
- Edits are visible immediately on the page; the HTML files themselves are refreshed by the next run of run_redmine_subticket_summary.csh

## Performance options

- Every ticket is requested from Redmine only once per run, and children / related tickets are prefetched in parallel: --workers 8 (default; 1 = off)
- Bug pages load Description + Journals when you click a row (needs the server). --embed_details yes embeds them in the HTML of ALL sheets (normal, bug and IP release) instead: slow, but works offline without the server

## Troubleshooting

- "localhost refused to connect": the server runs on another machine than your browser (localhost = your own PC). Use the IP address / host name printed by the server and start it with --host 0.0.0.0
- "server IP address could not be found": your PC cannot resolve the short host name. Use the IP address printed by the server, or the full host name
- No checkboxes / "Edit ticket" section: the page was opened from disk, or generated before this feature. Re-run the summary script and open the page through the server
- No tickets found for a filter: check ProjectName / Tracker / Status / Priority cells of the row (leave empty or - to take all); for Subject use a regexp
- Requirements: the summary script needs Python 3.9+; redmine_dashboard_server.py works on older Python 3 (BeautifulSoup is needed to show the rendered formatting, otherwise plain text is shown)

## IP release dashboard (--ip_release_sum)

Use `--ip_release_sum "<sheet>[; <sheet>]"` together with `--master_mod_list_url <url>`. The sheet is processed like a normal sheet (same filter rows), the output is like a bug sheet: one row per hierarchy in Summary.html, ticket tables with a column selector, sticky columns, click-a-row panel and editing.

- The ticket description table (`|IP Name | VIO |`, `|IP Release Number | 1.0|`, ...) is converted into columns of the ticket table. A first column "IP Modules" lists the IP modules found. BOM file name/path, designer e-mail and IP TOP RTL name are hidden by default (Columns button)
- Hierarchy classification: the `BOM File Path` row of the ticket (an http URL of the BOM file in SVN) is read; every `*MASTER_RTL*/<name>.v|.sv` path gives an IP module name (commented lines ignored)
- Each module name found in the master module list (header row starts with `!NAME`, tab separated) gets the hierarchy of its `HIER_INS` column, shown in UPPERCASE. Names that are not in the list (sub-modules, other files) are ignored. A hierarchy `-` is ignored
- A ticket with several hierarchies appears under each of them; totals in Summary.html count it once
- If the BOM file cannot be read or has no known module, the module names of the `IP TOP RTL name` row are used; if nothing matches, the ticket is listed under UNKNOWN
- `--master_mod_list_url` and the BOM files are read over http(s) with `--username` / `--password` (a local file path is also accepted for the master list)

## Hierarchy view / flat view, copy and export

- **3DS: the whole picture of a specification:** 3DS_Changes.html now lists EVERY item of the specifications (requirements, comments, chapters), not only the changed ones; an item with no recorded change shows a green **UNCHANGED** in the Change column. The cards (items in total, requirements, comments, chapters, unchanged) and a new donut **Items by type** show the totals. In Summary.html every 3DS line has Progress (requirements whose tickets are all closed), Total, Open / Close / OverDueDate (its tickets), Requirements, Comments, Chapters, Changes (and those of the last 7 days) and Status (with / without ticket, changes not noted); the counters open the 3DS page filtered to the specification. The 3DS group has the same Export bar (Copy / CSV / Excel / PDF). **Only a requirement needs a ticket**; comments and chapters show n/a in the Ticket / ECR# / Status columns and are not counted as "without ticket". **One change page per sub-group:** rows of the 3DS sheet with the same **Name** (ignoring case) are one sub-group and share ONE page `output/3DS_Changes_<Name>.html` (own cards, charts, list of requirements with a ticket, trend and table; the Specification filter separates the specifications of the page); a row without a Name has its own page `3DS_Changes_<html file name>.html`. The lines of the Summary open the page of their sub-group.
- **Export of the Summary views (for management):** the "View:" row of every group in Summary.html has an **Export** bar: **Copy** (tab separated, paste into Excel / Teams / mail), **CSV**, **Excel** (.xls) and **PDF / Print** (opens the print dialog, choose "Save as PDF"). It exports the view that is shown (By hierarchy, By function team, By assignee or Flat list) with the numbers as displayed (progress, total, open, close, overdue, rejected, No SOCTAG, Bad SOCTAG, To review as text such as `3 new; 1 updated`). With sub-groups (Name column) a first column **Group** is added. Rows hidden by a filter are left out. Files are named `<sheet>_<view>_<date>`. No server and no CDN needed (partial `templates/partials/summary_export.html`).
- Bug and IP release groups in Summary.html have a "View" switch: **By hierarchy** (default, one row per hierarchy) or **Flat list** (one row per ticket with its hierarchy, status, assignee and due date; a ticket with several hierarchies appears once). "Open flat table" opens the full ticket table of the whole sheet (all columns, filters, editing, export)
- Every ticket table has **Copy** (tab separated, paste into Excel) and **Export CSV** buttons. They take what is visible: the columns currently shown (Columns button) and all rows that pass the search box and dropdown filters, including rows on other pages of the table
- Copy needs no server. On plain http pages the browser has no clipboard API, so the page falls back to the older copy method automatically

## Review column (New / Updated / Reviewed)

Every ticket table has a **Review** column (on bug / IP release tables it sits right after Subject and stays visible when scrolling).

- **New**: you never marked the ticket as reviewed. **Updated**: you marked it, but it was changed in Redmine since then (its "updated on" time is different from the one you reviewed). **Reviewed**: nothing changed since you marked it
- Marking needs the helper server (the pages themselves are static): click the check button in the Review cell, the "Mark reviewed" button in the ticket side panel, or "Mark visible as reviewed" in the toolbar (marks every ticket shown after the search box / dropdown filters, on all table pages). The cross button undoes it
- Filter the column with its dropdown (e.g. show only New and Updated), and use Copy / Export CSV as usual
- The marks are kept per user in `review_state.json` next to the scripts (do not delete it). Each person who logs in has their own marks
- Without the server the column still shows the status as it was when the page was generated (marks of the `--username` that ran the script), but it cannot be changed
- In Summary.html the hierarchy table has a "To review" column (new / updated counts as of the last generation) and the flat list has a Review column
- Any change counts as Updated, including your own edits made from the dashboard and notes added by others: mark the ticket reviewed again

## Jira (--jira_sum)

Use `--jira_url <https://your-jira>` and `--jira_sum "<sheet>[; <sheet>]"`. Every row of the sheet is one query and becomes one entry of the Summary (open / close / overdue counts, linked to a ticket table), like a Monitor row of the Redmine sheets.

- Sheet columns (names are not case sensitive): **JQL** (a full query; wins when filled) or **ProjectName**, **Status**, **Priority**, **Tracker** (= Jira issue type), **Assignee**, which the script turns into a JQL (`a; b` = in (a, b); `[Exclude]` = not in; `currentUser()` and `EMPTY` allowed). **Subject** is a regexp applied to the Jira summary. Optional **Name** (title of the entry) and **Action** (`None` skips the row). A row without JQL and without any of those filters is skipped, so a whole Jira is never read by accident
- **Several Jira sites:** add a column **JiraUrl** to the sheet (for example `https://onefieldjira.renesas.com`); a row without it uses `--jira_url`. Each row is read from its own site (one login per site; the same `--jira_user` / `--jira_password` is tried everywhere, and a `--jira_token` is only valid on the site that created it). Tickets keep the link and the helper-server calls of their own site, so start the helper server with one `--jira_url` per site (the first is the default; a shared `--jira_token` belongs to the first). Do not mix two sites that reuse the same project key in one run: a key identifies a ticket in the dashboard
- Login: `--jira_token` alone = personal access token (Server / Data Center, Bearer). `--jira_user <e-mail> --jira_token <API token>` = Jira Cloud. Without a token, `--jira_user` / `--jira_password` or, by default, your `--username` / `--password` (basic login) are used. Server / Cloud is detected automatically (REST `serverInfo`)
- The ticket table has the same columns as the Redmine tables (ID = Jira key linking to the Jira issue, Tracker = issue type, Subject = summary, Start Date = created date, % Done derived from the status category: to do 0, in progress 50, done 100), the Review column (New / Updated / Reviewed, based on the Jira "updated" time), search, filters, Copy and Export CSV
- Details (description, comments, change history, rendered like in Jira) and editing need the helper server started with `--jira_url` (same value). Editing a single issue: status change (the transitions offered are the ones Jira allows from the current status), priority, assignee (`me`, user name on Server / account id on Cloud, `-` to unassign), due date and a comment. Bulk edit (tick rows): priority, assignee, due date and comment (no status change)
- With a shared `--jira_token` on the server every Jira edit is made as the token owner; without it each person's own login is used
- `--embed_details yes` also embeds the Jira description, comments and history in the pages (one extra request per issue, run in parallel with `--workers`), so they show without the server; with `no` they load on click. Custom field columns are not available for Jira
- To find out which Jira you have: open `<jira url>/rest/api/2/serverInfo` in the browser; `"deploymentType":"Cloud"` = Cloud, `"Server"` = Server / Data Center

## Watchers (Redmine editing)

In the Edit ticket section there is a **Watchers** block. For a single ticket it lists the current watchers: click the cross on a name to remove that watcher (click the arrow to undo), or type a user name / e-mail (suggestions appear) and press **+ Add**. When several tickets are ticked for Bulk edit, use **+ Add** and **- Remove** to add or remove a user on every selected ticket. Nothing is sent until you press Save. Redmine's permissions apply: you need the right to add / delete watchers on the ticket (a refused change is shown with the ticket number). The user list comes from `redmine_user_data.json` / `redmine_email_data.json`.

## Review notes

Every review mark can carry a note. The Review badge shows a small pencil when a note exists.

- **Hover** the badge: a tooltip shows the status, when you reviewed it and the note.
- **Click** the badge: a small box opens. With the helper server you can type or edit the note and press **Mark reviewed** (or **Mark reviewed (this version)** for an Updated ticket), **Save note** or **Undo review**. Without the server the box is read-only
- "Mark visible as reviewed" asks for one optional note that is stored on all of those tickets. The quick check button keeps the existing note
- Notes are kept per user in `review_state.json`, next to the mark. They are also embedded in the pages when the script runs, so the tooltip and the read-only box work without the server (as of the last run)

## Attachments

- **Upload (needs the helper server):** in Edit ticket (Redmine and Jira, single or bulk edit) choose files under "Attach files" and press Save. The page sends each file once to the server, which attaches it to every selected ticket using your login. Redmine: a separate upload per ticket, added in the same update as your other changes. Jira: attached to each issue after the other changes. You can attach files without changing anything else
- Limits: 25 MB per file on the server; Redmine and Jira have their own maximum size and permission "add attachments" (a refusal is shown with the ticket number)
- **List:** the side panel shows an "Attachments" list (name, size, who, date) whose links open the file in Redmine / Jira (you must be logged in there). It appears when the details are loaded from the server (also for Jira pages generated with `--embed_details yes`)
- Not included: deleting attachments

## Manual classification (hierarchy chosen by hand)

For bug and IP release tickets whose hierarchy could not be found automatically (UNKNOWN), or is wrong, you can set it yourself in the dashboard (needs the helper server).

- **One ticket:** click its **Hierarchy** cell (a dotted underline shows it is clickable). **Several tickets:** tick their rows (filter the Hierarchy column on UNKNOWN, then "Select visible"), then press **Set hierarchy of ticked rows**
- A box lists the existing hierarchies as checkboxes. Tick one or more, or type a new name and press **+ Add** (letters, digits and underscore; written in UPPERCASE). **Apply** saves it. **Use automatic** removes the manual choice
- The choice is stored in `manual_classification.json` (shared by everybody, next to the scripts; keep it). The cell changes immediately and shows a pencil; the ticket moves in Summary.html (and a new hierarchy gets its own row) the next time the script runs
- A manual choice always wins over the automatic classification, also when the automatic one is later fixed (BOM, master module list); use "Use automatic" to go back
- Only for hierarchy sheets (`--bug_sum`, `--ip_release_sum`). Jira sheets have no hierarchy sections

## Jira with hierarchy (same as IP release)

When `--master_mod_list_url` is given, the tickets of the `--jira_sum` sheets are classified by hierarchy exactly like the IP release tickets (use `--jira_hier no` to keep the old "one line per query row" view, `--jira_hier yes` to force it):

- Summary.html shows one row per hierarchy (progress, total, open, close, overdue, to review), with the By hierarchy / Flat list switch, the hierarchy ticket tables, review notes, manual classification, Copy / Export CSV and editing, as for the IP release sheets. All rows (queries) of a Jira sheet are merged: a ticket found by two queries appears once
- Hierarchy of a ticket: the table in its Jira description (`|IP Name | ... |`, also Jira wiki `||key|value|` rows and `[label|url]` links) -> `BOM File Path` -> the BOM file -> module names found in the master module list -> HIER_INS. If the description has no usable BOM table, any master-list module name (such as `u7800hvcon00top0`) found in the summary, the description or the fields is used. Otherwise UNKNOWN: classify it by hand in the dashboard
- Columns: the description table (as for IP release) plus **every filled Jira field** (custom fields too, with their Jira names, for example "Device Version") selectable with the Columns button; all are hidden by default
- The log prints one line per ticket (`--> Jira #ABC-123: [...] <- [...] | BOM ... | why`) to explain a hierarchy

## Master module list as an Excel file (.xlsx / .xlsm)

`--master_mod_list_url` can point to an Excel file (SVN URL read with your login, a Redmine repository viewer link, or a local path). The older text file (`!NAME` header, `HIER_INS` column) still works.

- Sheets scanned: `ModuleList` and `CommonList` (change with `--master_mod_list_sheets "A;B"`; names are matched ignoring case, spaces and `_`)
- In each sheet the title row is found automatically (it does not have to be row 1). IP name = column **Module Name**, hierarchy = column **1st Hierarchy instance** (shown in UPPER case)
- A row with `x` in column **x:deleted** is skipped; rows without a hierarchy are skipped. If a module is in both sheets, ModuleList wins
- The log prints one line per sheet: number of modules, deleted rows skipped, rows without hierarchy
- All other columns of the row are kept in memory for later use (not shown in the dashboard yet)

## Function team view (Excel master module list)

When the Excel master module list has a function team column, the IP release and Jira hierarchy sheets get a third view in Summary.html: **By hierarchy | By function team | Flat list**.

- Column: `Function Team` by default; if the title differs, the first title containing "function" and "team" is used, or set it with `--master_mod_list_team_column "<title>"`. The log shows which column was used (`function team column = "..."`) and, if none is found, the titles that exist
- Team of a ticket = the teams of all its IP modules (a ticket with modules of two teams is listed under both; a cell with several teams separated by `;` `,` or a new line counts for each). Tickets without a known team go to UNKNOWN
- Same table as the hierarchy view (progress, total, open, close, overdue, to review), each number links to the ticket table of that team (filter, edit, review, Copy / Export CSV work as everywhere)
- The ticket tables get a **Function Team** column right after IP Modules

## One login per Jira site (`--jira_cred`)

Each Jira site has its own accounts, passwords and tokens. Give the login of every site with a repeatable option (script and helper server):

```
--jira_cred "https://jira.global.renesas.com=first.last@renesas.com:<password>"
--jira_cred "https://onefieldjira.renesas.com=a5108520:<other password>"
--jira_cred "https://other.jira.com=token:<personal access token>"
```

- Format: `<jira url>=<user>:<password>` or `<jira url>=token:<token>`. Only the first `:` separates user and password, so a password may contain `:`, `*`, `!` ... (quote the whole value in the .csh)
- To keep passwords out of the .csh use `--jira_cred_file jira_credentials.txt`: one such value per line, `#` = comment, e.g. `chmod 600 jira_credentials.txt`
- A site without `--jira_cred` still uses `--jira_user` / `--jira_password` / `--jira_token` (or `--username` / `--password`)
- Helper server: a site with `--jira_cred` is edited as that account for everybody; sites without it use each person's browser login
- The log shows the login used per site: `Jira login OK on <site> as <name> (user ... + password (--jira_cred); ...)`

## More editable fields (Redmine and Jira)

In the side panel, **Edit ticket** has a new section **More fields**. It is loaded when you open it (one request per ticket), so it always shows the current values and the choices Redmine / Jira allow. Restart `redmine_dashboard_server.py` to use it. Only fields you change are sent; the server does not accept anything your own login may not do.

**Redmine (single ticket):** Subject, Description, Tracker, % Done, Start date, Estimated hours, Target version, Category, Parent ticket (id; empty = none), and on every page without a custom-field table (all sheets except `--bug_sum` / IP release / Jira) all custom fields of the ticket (a field with a fixed list is a drop-down, a multi-value field takes comma separated values). The Note field has a **Private note** box.
**Redmine (bulk edit):** Tracker, % Done, Start date, Estimated hours (plus the existing status, priority, assignee, due date, custom fields, watchers, note).

**Jira (single issue):** Summary, Description, Labels, Components, Fix / Affected versions and every other custom field that Jira's edit screen offers for that issue (text, number, date, drop-down, multi-select, labels; cascading selects and user pickers are not offered). A field marked * is required by Jira.
**Jira (bulk edit):** the same fields except Summary / Description (read from the first ticked issue; an issue without such a field reports an error and the others are still changed), and **Status change**: type the name of the transition or of the new status (for example `Done`); each issue that allows it is moved, the others report "no transition ... is possible".

After a save the table cells (Subject, Tracker, % Done, Start Date, ...) are updated at once and the panel re-reads the description; the pages themselves are regenerated by the next run of the script.

## My Tasks page (My_Task.html)

A personal task list inside the dashboard, modelled on the Activity Log of the GPC workbook. Open it from the **My Tasks** button in the header of Summary.html, or directly at `http://<host>:8765/My_Task.html` (the dashboard server must be running; the page cannot work as a file). **Dashboard** in its top bar goes back.

- **Task types:** Bug, SCR, Requirement, Action. The ID is generated per type, like the workbook: BUG-001, SCR-001, REQ-001, ACT-001 (a separate sequence per type, never reused). The type cannot be changed after creation
- **Fields (same as the Activity Log):** IP ID, IP Name, Function Team, Function leader, Receptionist, Title, Description, Owner, Raised Date, Due Date, Status, Priority, Severity, Source, Reference, Decision / Action, Notes, Last Updated (automatic). Allowed values of Status / Priority / Severity / Source are the ones of the workbook's Setup & Guide
- **Add / edit / remove:** `+ Add task`, `Edit`, `Remove` on each row. Click a title to show its description, decision, notes and the other fields
- **IP info from the master module list:** the summary script writes `master_ip_list.json` (every IP of the master list with its team, leader, receptionist and other columns) whenever `--master_mod_list_url` is given, so run it once after the master list changes. In the form, type the IP ID like in the workbook: exact module names separated by commas, `*` for any text, `?` for one character, or `re:` + a regular expression. The IP name, function team, function leader and receptionist are filled from the matching modules (and can still be edited). The IP ID box suggests module names
- **Linked Redmine / Jira tickets:** a Redmine number (`#348250` or an `/issues/348250` link) or a Jira key (`OTLINT-21569`) in Reference, Title or Description becomes a link with the live status (hover: subject, assignee, due date, last update). `Refresh linked tickets` reads them again. Jira keys use the first `--jira_url` of the dashboard server
- **Filters and views:** chips per type with counts, search, status, function team, "Hide closed / resolved / cancelled", "Overdue only", sortable columns, tiles (total, open, overdue, critical open, blocked), `Export CSV` of what is shown (same columns as the Activity Log)
- **Storage:** `my_tasks.json` next to the server (one list per logged-in user: with `--per_user` everybody has their own list; in fixed-account mode everybody shares the one list). Back this file up if the tasks matter

## Hierarchy and function team classification (bug, IP release, Jira)

Order of the rules (the first one that applies is the ONLY source; a hierarchy chosen by hand in the dashboard always wins):

1. **Bug sheets, custom field "Hierarchy Name of SHURA" / "Hierarchy Name of X5Hv2" / "Hierarchical name"**: if the field has a value, the hierarchy comes from it alone. The result must be a `1st Hierarchy instance` of the master module list: the master list decides first (the value is a synthesis group or module name, also when written with another chip id such as `u7808h` / `u7800h` or without `_grp`); otherwise the name found in the value is mapped to a known hierarchy (`gpc0` -> `GPC`: trailing digits are dropped, or another word of the value is a hierarchy). A value that does not map gives UNKNOWN with a note (the info mark in the Hierarchy cell). Without a master list the name is used as it is
2. **Field present but empty (bug sheets)**: the ticket stays UNKNOWN, but the other rules only PROPOSE a hierarchy: it is shown in the Hierarchy column as `UNKNOWN -> RT (proposed)` (hover: why). The subject is never used as the decision when the field exists
3. **Custom field "Module/IP name"** (field id 11): names known to the master list give hierarchy and function team
4. **IP release sheets / Jira**: description table -> BOM file -> module names -> master list (see "BOM search" below)
5. **Subject (last choice)**: instance / UT / CT / Redmine Gen names of the master list found in the subject. Only when the ticket has no hierarchy field. **A hierarchy named in the subject narrows an IP that belongs to several hierarchies**: `[FBA]` (a common IP in many hierarchies) with `[WAVE6]` gives WAVE6 only, and the function team follows. Only hierarchies of those IPs in the master list are used. A note (hover on the info mark) says why. Words to ignore: `--subject_ignore "csd,dv"`

Function team: from the module names of the Module/IP name field, else the BOM, else the subject.
Master list alias columns used for the subject search: `--master_mod_list_alias_columns` (default `instance;redmine gen;ut;ct`); leave columns out with `--master_mod_list_alias_exclude "pic,leader"` (default none).

## BOM search for IP release tickets

- The BOM file URL comes from the description table (`BOM File Path`, a Redmine repository link is converted to the raw SVN file). If the path is invalid or the file moved, the BOM file NAME is searched in the nearest readable parent folder and its sub-folders (`--bom_search_depth`, default 3, 0 = off). The log shows the file found
- Names are read from the `MASTER_RTL` lines (`.v` / `.sv`), then any `.v` / `.sv` name, then the row `IP TOP RTL name`; if still nothing: the BOM file name itself (exact, or ignoring `0` and `_`, at most 3 modules) and `IP release of <name>` matched in the master list columns Module Category / Module function
- BOM files are read in parallel and cached for the run

## Fold by default, saved views

- Groups of Summary / My Task / Release plan start folded; click a group to open it
- **Progress while folded (Summary.html):** every group header contains a horizontal stacked bar as thick as the bars of the hierarchy rows (pure CSS, no external library: green = closed, amber = open, red = overdue; the full width is all tickets of the group; "72% closed" written inside). The header is a grid (title | bar | pills), so all bars start at the same place and have the same width. Then come the pills Open / Closed / Overdue; hover the bar for the numbers. The left edge of the header shows the health: green = everything closed, lime = at least half closed, amber = in progress, red = something overdue, grey = no tickets. The bar is hidden on narrow screens (under 760 px)
- **Saved views** (every table page): the `View` bar saves the column filters, search, sort and page length under a name. `Default` opens a view automatically, `Delete view`, `Copy link` (`#view=...`). Scope: **this page** or **all pages**. Precedence at load: link, then the default of this page, then the default of all pages. Stored per user in `saved_views.json` (browser localStorage as fallback)

## Editing like real Redmine and Jira (side panel)

- **Journals:** Edit / Quote / Delete of your own notes (also private notes); the journal shows names instead of ids (Assignee: Alice -> Bob; Status, Priority, Tracker, Target version, Project, Category, Parent task)
- **Redmine:** relations (add / remove), sub-tasks, spent time (add / delete), delete attachments, watchers. **Jira:** comments (edit / delete), links, sub-tasks, work log, attachments
- **Saved really means saved (Redmine):** Redmine answers "OK" to a save even when it silently drops a field that is read-only for your role in the workflow of the ticket's status (or an assignee who is not allowed). After every save the server reads the ticket again and compares the fields you changed (assignee, status, priority, tracker, target version, category, parent, dates, subject, % done, estimated time) with what Redmine now has. A field that did not change is reported in red ("Redmine accepted the save but did NOT change: Assignee ...") and the table cell is not marked as changed. Custom fields are not compared
- **Edit-conflict warning:** if somebody changed the ticket after you opened the panel, saving a single-ticket edit shows who and what changed and offers "save anyway" or reload. Journal edits answer 409 if the note changed. Not checked: bulk edits, Jira comment edits, deletes
- **Jira read-only fallback and "Log in to Jira":** a Jira site that refuses your login is shown read-only with a banner instead of failing every action. By default the dashboard tries your Redmine user name and password on Jira, which usually fails (different password, or SSO). The banner then has a small form: type your Jira user name and password, or choose **Personal access token** (Jira profile > Personal Access Tokens; the only way on a Jira with "Basic Authentication has been disabled", such as onefieldjira) and press Log in to Jira. Jira must accept it; the server keeps it in memory for you and that site only (never on disk, never in the log), so you type it again after a server restart. Your own Jira login wins over a shared `--jira_cred`
- **Jira login of the script (generator):** a site that disabled Basic authentication needs a token: `--jira_cred "https://onefieldjira.renesas.com=token:<personal access token>"`
- One login per person: `run_dashboard_server.csh` no longer passes `--jira_cred_file`, so each person's own browser login is used for Jira. Passwords exist only in the server's memory, never on disk
- Embedded details keep their rendered formatting (they no longer turn into plain text after a second)
- Review badge (New / Updated / Reviewed) is correct for rows that are not on the current table page; the panel header keeps its X / Review / Open in Redmine buttons

## Sharing the dashboard, data and storage

- The generator writes into `DATA_DIR` (`--data_dir`, set in both .csh files); only the person who runs `run_dashboard_server.csh` needs write access there. Other users only open the server address and log in with their own Redmine account; their edits are written by the server
- State files in DATA_DIR: `review_state.json`, `manual_classification.json`, `my_tasks.json` (tasks and release plans, one list per user), `saved_views.json`, `milestones.json`. Copy old copies from the script folder once if missing there
- Files are written under one lock (temp file + replace), so two people saving at the same time do not corrupt them

## Release plan, Overview and My Work pages

- **Release_Plan.html:** one entry = one IP + one milestone (owner, start, ETA, actual, status, progress, exit criteria, linked tickets); hierarchy / function team / flat views, charts, timeline, CSV export. **My Task** has `+ Release` to create an entry for an IP
- **Milestones are free text:** `DF1`, `DF2`, `CF` plus any name added with **+ New milestone...** (form, and the "+ Milestones for IPs" dialog). Max 40 characters. Names are shared by everybody (`milestones.json`) and can NOT be removed. `df3` and `DF3` are one milestone. Colours, counts, ETA fields and the Overview cards follow the list
- **Overview.html** and **My_Work.html** show the release progress and the tabs (Overview, Tasks, Release plan)

## BOM check (--bom_sum)

`--bom_sum "<sheet>"` checks the chain **IP BOM -> hierarchy BOM -> project BOM** for a project. Needs `--master_mod_list_url`. Options: `--bom_quality yes|no` (check every file listed in the IP BOMs, default yes, slow), `--bom_only yes|no` (yes = stop after the BOM page, default no = continue with the normal run).

**Configuration.xlsx sheet** (columns): `Name`, `IP SVN` (folder of the IP BOMs, e.g. `.../trunk_IP/VNET/IP_BOM`), `SOC SVN` (folder of the hierarchy and project BOMs). Optional: `Project BOM` (file name, default `<name>.bom`), `IP SVN Root` / `SOC SVN Root` (repository root that the paths inside the BOMs are relative to; default: the folder URL cut before `/VNET`, else up to `trunk_IP` / `trunk`). One row per project.

- **IP BOM** `<module>.csh` is read from IP SVN when the master list column "trunk or trunk_IP" says `trunk_IP`, else from SOC SVN (not found there: searched by file name). Every IP of the master list counts (rows with `x` in `x:deleted` are skipped)
- **Paths in a BOM** (`VNET/MASTER_RTL_IP/x.v -r 40027`, `-r` missing or HEAD = newest) are resolved from the root. An IP BOM is a csh file: `set a = b`, `set a=b` and `setenv A b` are valid lines (they define a variable that later paths can use as `$a` or `${a}`), other csh commands (echo, if / endif, foreach / end, source, cd ...) are ignored, and a path that still contains an undefined variable is left out of the check. None of these are reported as missing files
- **Revisions** come from SVN over http (WebDAV, no svn client): a file's last changed revision
- **Checks:** (1) IP BOM released; (2) hierarchy BOM `<hier>.bom` (lines `ip  revision  HIER`) lists every IP with revision >= the IP BOM file's revision (HEAD is accepted); extra / wrong-hierarchy entries are flagged; (3) project BOM (lines `hier.bom  revision|HEAD`) lists every hierarchy BOM with revision >= its SVN revision; (4) IP BOM quality: each listed file exists and its listed revision is not older than its last change in SVN; (5) a file listed in several IP BOMs with different revisions
- **Summary.html:** one row per project, subject `BOM_Quality_Check (BOM check of N IPs)`, Open = IPs with a problem, Close = IPs fully OK; the link opens `output/BOM_Summary.html`

**output/BOM_Summary.html** (dashboard style, charts by amCharts 5 from cdn.amcharts.com; without access the tables still work):

- Charts: donut with the status of all IPs (OK / No IP BOM / Not in hier BOM / Older than IP BOM / File problems / Revision mismatch), stacked columns per hierarchy, % of checks passed per hierarchy. Clicking a slice or column filters the IPs table (chip + Clear)
- Tables: Project BOM <-> hierarchy BOMs, Hierarchy BOM <-> IP BOMs, IPs, IP BOM files with a problem, common files with different revisions. Every BOM and file is a link. The IPs table and the file problems table have a **Function team** column next to Hierarchy (when the master list has a function team column; also in the IP panel) and a Receptionist column. Status badges are green / amber / red. The tables work like the Redmine dashboard tables (DataTables): Show 10 / 25 / 50 / All entries, a search box per table, sortable headers, paging, and a **multi-select filter per column** (a button under the header opens a checkbox list with the number of rows per value, a search box, Select all / Clear; several values can be ticked; the list follows the filters of the other columns). The top search box and **Clear all filters** act on all tables; without access to cdn.datatables.net the page falls back to plain filter rows
- **Side panels:** click a number in the hierarchy table (IPs, IP BOM released, No IP BOM, Missing in hier BOM, Older than IP BOM) to list those IPs with links; click an IP (or any row of the IPs table) for its details: BOM links, revisions, problems, files with problems, IP release tickets
- **IP release tickets** are those of the `--ip_release_sum` sheets of the same run (matched by their "IP Modules"); never Jira. Run `--bom_sum` together with `--ip_release_sum`
- **Recommended BOM files:** the "Recommended BOM" column of each hierarchy and a link at the project BOM table open a panel with the changes (ADD / UPDATE / REMOVE / WAIT / CHECK), the file text, **Copy** and **Download**. Hierarchy BOM: every released IP with revision >= its IP BOM revision (existing order kept). Project BOM: every hierarchy BOM at its SVN revision; a hierarchy BOM that itself needs changes is written as HEAD (commit it first, then put its new revision). The files contain `#` comment lines

## Performance and no downtime while the script generates

- **The dashboard keeps working during a run.** The script builds the new pages in `output.new/` and only at the end replaces `output/` (two renames, a few milliseconds) and `Summary.html` (temp file + replace). `master_ip_list.json` and the BOM page are written the same way. The old pages are deleted after the swap. If a run stops, the next run removes the leftover `output.new/`
- **Smaller pages:** the extra columns of the ticket tables use one CSS class instead of an inline style on every cell, and long values no longer repeat their text in a title. Big pages shrink noticeably (a page with 500 tickets and about 100 columns saved several MB)
- **Helper server:** pages are sent gzip-compressed (HTML shrinks about 10 times), with ETag / 304: a page that did not change is not sent again. A background thread compresses all pages once after the start and after every new generation, so nobody waits for the first load. A page that is replaced while it is read answers "being regenerated, reload in a few seconds"
- **Biggest remaining cost:** `--embed_details yes` puts the description and journals of every ticket into every page (and each ticket is repeated in the all / open / close / overdue pages of its hierarchy). With the dashboard server running, `--embed_details no` loads them when a row is clicked and makes the pages much smaller and faster

## Teams notifications (--notify)

After the pages are published, the script can post messages to Microsoft Teams channels (Workflows webhook, no mail server needed).

**1. Webhook (once per channel).** In Teams: channel ... > Workflows > template "Post to a channel when a webhook request is received" > copy the URL. Put it in a file in YOUR home directory (not on the shared disk) and protect it:

```
echo 'dashboard=<the whole URL>' >> ~/.teams_webhook
chmod 600 ~/.teams_webhook
```

One `name=URL` per line (`#` = comment). Change the file with `--teams_webhook_file`. The URL is a password: it is never printed or written to the pages.

**2. Sheet `Notify` in Configuration.xlsx** (change the name with `--notify_sheet`), one row per message:

| Column | Meaning |
|---|---|
| `Name` | label of the rule (shown in the log; used by `--notify_only`) |
| `Type` | `teams` (the only type for now) |
| `Webhook` | the Teams Workflows webhook URL of this row (each row can post to another channel). Alternative: leave it empty and put the name of a line of the webhook file in `Target` (the URL then stays out of the Excel file). Anyone who can read the Excel file can post to the channel with that URL |
| `Target` | optional: a label, or the name of a line of the webhook file, e.g. `dashboard` |
| `Report` | `digest` (open tickets that are overdue or due soon, per assignee) or `bom` (result of the `--bom_sum` check) |
| `Sheet` | optional: only tickets of these Configuration sheets (`;` separated) |
| `Hierarchy` | optional: only tickets (digest) or IPs (bom) of this hierarchy; **several values separated by `;` or `,`** (any of them), e.g. `GPC; HSCN`. For tickets it only applies to the bug / IP release / Jira hierarchy sheets |
| `Team` | optional: only tickets (digest) or IPs (bom) of this function team (part of the team name, any case, e.g. `PERI` matches PERI_TIMER); **several teams separated by `;` or `,`** (any of them), e.g. `GPU; PERI_TIMER`. Needs the Excel master module list with a function team column; for tickets it only applies to the bug / IP release / Jira hierarchy sheets |
| `Assignee` | optional: part of the assignee name; **several names separated by `;` or `,`** (any of them), e.g. `Phan; Khurana` |
| `Days` | optional (digest): "due soon" window, default 7 |
| `Max` | optional: the most tickets (digest, default 5) or IPs with a problem (bom, default 0 = only the bars) listed **under each category** (person / team / hierarchy / sheet). Every category that has tickets or IPs is always shown, with its counts. A Teams card may not exceed about 28 KB: when the card would be too big the script shortens the lists first (the card says so), and only then the number of categories |
| `Group by` | optional: how the card is summed. Empty = by what the row filters on: `Assignee` filled -> by assignee; else `Team` filled -> by function team; else `Hierarchy` filled or nothing filled -> by hierarchy. Values: `hierarchy`, `team`, `assignee`, `sheet` (digest); `hierarchy`, `team`, `receptionist` (bom). A ticket with several hierarchies / teams is listed under each; tickets of sheets without a hierarchy / team go to "(no hierarchy)" / "(no team)" |
| `Frequency` | how often this row sends (see "How often" below). Empty = at every run of the script |
| `Time` | optional time of the day, 24-hour clock (`13:00` = 1 PM; `1:00 PM` and `9am` are accepted too; the time value Excel makes of a typed 13:00 is understood): do not send before this time (for a script that runs several times a day). It is the clock of the host that runs the script. A value that is not understood blocks the row (the log says so) instead of sending at any time |
| `Min` | optional number: do not send when the card has fewer items (digest: overdue + due soon tickets; bom: IPs with a problem), e.g. `Min = 1` = no "nothing to report" messages |
| `Only on change` | optional `yes`: do not send when the content is the same as in the last message of this row (same tickets / same IPs with a problem) |
| `Action` | `none` = skip the row |

**How often (Frequency).** The script sends when it RUNS, so a row can send at most as often as you run the script. For each row it remembers when it last sent (file `notify_state.json` in the data folder; the row `Name` is the key, so keep the names unique) and sends only when the Frequency says so:

| Frequency | Sends |
|---|---|
| empty, `every run` | at every run |
| `daily` | once per calendar day |
| `weekdays` | once per day, Monday to Friday |
| `weekly` | when the last message is a week old |
| `mon`, `mon;thu`, `mon-fri`, `weekly mon` | once on each of these days |
| `monthly`, `monthly:15` | once per month, on or after the 1st / the 15th |
| `every 3 days`, `every 12 hours`, `every 2 weeks` | when that time has passed since the last message |

`Time` (e.g. `08:30`) holds a row back until that time of the day; with `daily` the first run after 08:30 sends. `Min` and `Only on change` skip a message that would be empty or unchanged. `--notify_force yes` ignores all of this for one manual send; `--notify test` shows for every row whether it would be sent or skipped and why, and never changes the state file. A message is counted as sent only when Teams answers with a success code.

**3. Run.** `--notify test` prints every card and sends nothing; `--notify yes` sends. `--notify_only "Name1,Name2"` limits it to some rows. `--dashboard_url` is the address behind the "Open the dashboard" / "Open the BOM page" buttons (default `http://mlsl006.eda.renesas.com:8765/`: use the full host name that the other users can open). Example: `--notify test --notify_only "Team digest"`. The card has a title, three number tiles (open / overdue / due soon in red, amber, green), then each person with a line per ticket (link, subject, "Nd late" in red or "in Nd" in amber). **Proxy:** `--notify_proxy auto` (default) uses the `http_proxy` / `https_proxy` of the environment; if a batch job has a proxy variable that does not work (log: `ProxyError`) use `--notify_proxy no` (direct, like a curl from the shell) or `--notify_proxy http://<host>:<port>`. The webhook file is only read for rows without a `Webhook` URL.

Notes: tickets come from all sheets of the run (Redmine and Jira). A digest lists open tickets only; tickets without a due date are not listed. If a message fails the log shows the HTTP status, never the URL.

## All tickets page (output/Tickets.html)

The group rows of Summary.html cannot be searched by ticket ID or assignee (bug / IP release / Jira sheets only list hierarchies). **Tickets.html** lists EVERY ticket of every sheet of the run (Redmine and Jira) in one place. Open it with the buttons **By assignee** and **All tickets (flat)** next to the filter chips of Summary.html. The data is embedded in the page (no server needed; refreshed by each run).

- **Views** (buttons at the top, `#flat`, `#assignee`, `#sheet`, `#hier`, `#team` in the address): **All tickets** = one flat table (Show 10 / 25 / 50 / 100 / All entries, sortable headers, paging); **By assignee / By group / By hierarchy / By function team** = a card per value with the same header as the groups of Summary.html: bar closed / open / overdue, % closed, pills Open / Closed / Overdue, sorted by overdue first. Click a card to see its tickets (overdue first, then open by due date, then closed)
- **Search box:** every word must be found in the ID, subject, assignee, status, project, priority, tracker, group, hierarchy or function team
- **Chips:** All / Open / Overdue / Closed. **Assigned to me:** type a part of your name once (as shown in Redmine / Jira); it is remembered by the browser
- **Multi-select filters** (Assignee, Status, Due, Group, Hierarchy, Function team, Priority, Tracker, Project): tick several values, with the number of tickets per value, a search box and Select all / Clear; each list follows the other filters. They work in every view. Due = Overdue / Due this week / Later / No due date / Closed. **Clear filters** resets everything
- Hierarchy and function team exist only for the tickets of the bug, IP release and Jira hierarchy sheets (others show `-`). A ticket found by several sheets is listed once and belongs to each of them
- **Style:** Tickets.html has the look of the other pages: back button, header card with number tiles (tickets shown / open / overdue / closed), the filter card, and in the flat table a filter row under the header with a multi-select button per column (the same filters as the bar above; they stay in sync)
- **By assignee inside every group** (bug, IP release and Jira hierarchy sheets): the view buttons of a group are now **By hierarchy | By function team | By assignee | Flat list**. By assignee is the same table as the other views (progress, Total / Open / Close / OverDueDate, To review), one row per assignee; each number opens the tickets of that person in that group (with editing, review and export as everywhere)
- **Filtered links:** the address can carry filters, e.g. `Tickets.html#assignee&sheet=<group>&chip=overdue` (parameters: `sheet=`, `hier=`, `team=`, `assignee=`, `status=`, `project=`, `chip=open|overdue|closed`); the Teams digest uses it for its "All overdue tickets" button

## Teams card design

- **Look:** a title with an icon and the date, a one-sentence status banner (a coloured bar and bold coloured text, green / amber / red: "211 tickets overdue - please update or re-plan", "Only 1% of the IPs pass every BOM check"), number tiles (the number and a thick line under it are green = fine, amber = watch, red = act), then the details, then buttons (the first one is the main one). Backgrounds are neutral and only the text is coloured, so it reads well in the light and the dark Teams theme; the hierarchy bars are rows of coloured blocks
- **BOM check:** tiles (IPs fully OK / with a problem / checked), "What is wrong" with a coloured dot and a count per kind of problem, and one coloured bar per hierarchy (green = OK, red = problem, worst first, at most `Max` hierarchies; default 10), plus buttons to the BOM page and the dashboard
- **Digest:** a blue title (the blue of the dashboard), the status banner, tiles (open / overdue / due soon), one stacked bar for all the tickets of the row (green closed, amber open, red overdue, with "% closed", like the group headers of the dashboard), then per category (person / team / hierarchy / sheet) a grey header "name | N overdue | M due soon", the same stacked bar for the whole category and one row per ticket (red or orange dot, link, subject, "Nd late" / "in Nd"); buttons to the dashboard and to all overdue tickets (Tickets.html)
- `--dashboard_url` default is `http://mlsl006.eda.renesas.com:8765/` (the buttons open Summary.html and output/BOM_Summary.html there)

## Dashboard theme (all pages)

All pages share one look (preview with sample data: `Dashboard_Preview.html`): a soft light page, raised rounded cards, pill buttons and tabs, navy table headers, inset progress tracks. The whole theme is ONE file, `templates/partials/theme.css`, loaded last so it overrides the older look of each page:

- **Summary.html, the group detail pages and the bug detail pages:** included in their templates (`<style id="dash-theme">{% include 'partials/theme.css' %}</style>` at the end of the head)
- **output/BOM_Summary.html and output/Tickets.html:** added by the script when it writes them
- **My_Work.html, My_Task.html, Release_Plan.html, Overview.html:** added by the script when it copies them to the data folder (`--data_dir`); the files next to the script stay as they are
- **To change a colour or a radius:** edit `theme.css` and run the script again. **To go back to the old look:** empty `theme.css` (or remove the three include lines)

**Overview cards at the top of Summary.html** (real data of the run): a navy card with the open tickets and a gauge of the % closed, the tickets by status (donut), the closed / total of the biggest hierarchies, and the overdue tickets of the 8 busiest assignees (link to Tickets.html for all of them). They use all tickets of all sheets of the run; hierarchies exist only for the bug / IP release / Jira hierarchy sheets. The weekly and monthly charts of the preview need a history of closed tickets, which the script does not keep yet, so they are not in the page.

## Overview charts and the history file

- **Weekly and monthly charts** (Summary.html, overview): tickets closed and created per week (12 weeks) and per month (12 months). They are computed at every run from the **created and closed dates of the tickets themselves** (Redmine `created_on` / `closed_on`, Jira `created` / `resolutiondate`), so they are correct from the first run and need no stored history. Only tickets of the sheets of the run are counted; a ticket that leaves the sheets leaves the past weeks too
- **Trend line** (navy card): the open tickets per day. It comes from `history.json` in the data folder: one tiny entry per day `{d, t, o, v}` (date, total, open, overdue), added at the first run of each day (a later run the same day replaces it), the last 800 days kept. About 70 bytes a day, 50 KB at most: it is read and written whole in milliseconds and never grows beyond that. The line appears after the second day
- **Why this does not slow the dashboard down:** nothing per ticket is stored over time, only these daily totals; the page receives the last 60 points and 12 weeks / 12 months as numbers (a few hundred bytes), not the history. To restart the trend delete `history.json`

## History of clean BOM revisions (bom_history.json)

At every `--bom_sum` run the script records, for each **IP BOM, hierarchy BOM and project BOM**, its SVN revision and whether that revision was **clean** (no error), so users and leaders can see which revisions were clean.

- **Clean means:** IP BOM = all its files exist and are not older than SVN, and no shared file has different revisions (needs `--bom_quality yes`; without it IP BOMs are not recorded); hierarchy BOM = it lists every IP of the hierarchy with a revision >= its IP BOM, nothing extra or wrong; project BOM = every hierarchy BOM is listed with a revision >= its own
- **Where to see it (BOM page):** the hierarchy table has a **Last clean revision** column (`r40278 (current)` = the revision in SVN now is clean; `r40100 (until 2026-11-10)` = the last clean one is older; `never` = no clean revision seen yet), the project BOM table has the same for each hierarchy BOM plus a link **Clean revisions of x5l_v2.bom** in its heading, and the IPs table has **Last clean IP BOM**. Click any of them: a panel lists every recorded revision, newest first, with CLEAN / errors, the first and the last day it was seen, and the errors (count and the reason)
- **Only changes of verdict are recorded:** a new line is added only when a BOM goes **clean -> dirty or dirty -> clean**, with the revision where it happened, e.g. `r1 clean -> r2 dirty -> r10 clean`. While the verdict stays the same (clean -> clean, dirty -> dirty) the latest line is updated instead (the newest revision seen, the last day, the error count and reason), so a period shows as `r2 - r9 dirty`
- **Opening a revision:** every revision in the history panel (and the "last clean revision" at its top) is a link that opens that revision of the BOM file in SVN (`<file URL>?p=<revision>`, a peg revision that the SVN web server understands, with your SVN login). A BOM that did not exist or was moved at that revision gives "not found"
- **Storage:** `bom_history.json` in the data folder; it grows by one small entry (about 100 bytes) per change of verdict, never per run or per revision (60 entries per BOM at most). It is read and written whole in milliseconds, and the page embeds at most the last 20 entries per BOM
- **Starts at the first run after this feature was added**; the older revisions are not known. A BOM can change verdict without a new revision (an IP BOM it depends on changed): that is a change of verdict too. Delete the file to start again

- **Pages never disappear while the script runs:** the new pages are built in a staging folder and then moved over the old ones file by file (atomic `os.replace`); the `output/` folder is never renamed or removed, so the web server cannot answer "not found". Pages of removed sheets are deleted only when older than 3 days (a partial run keeps the other pages).

## BOM check: IP BOM revision vs IP release ticket
- **Rule:** an IP release ticket (`--ip_release_sum` sheets) is **official** when its status is Closed or Approved&Closed. From its description table the script reads `BOM File Name` (one or several `.csh`), `BOM File version` (a repository revision such as `r41759`, shared by the files of that ticket) and `BOM File Path` (links, used to tell equal file names of different projects apart).
- **Error "No release ticket":** the last-changed revision of the IP BOM in SVN is higher than the newest official ticket that lists that BOM file (baseline = last revision that has an official ticket). The text names the ticket and the revision it covers. It clears when a ticket with `BOM File version >= the revision` is closed.
- **Not an error:** the ticket exists but is not closed yet ("release in progress"), or the BOM file never had any ticket ("never released", baseline missing). `--bom_release_never error` makes "never released" an error too. `--bom_release no` switches the check off.
- **Needs `--ip_release_sum`** (the tickets of the run); with `--bom_only yes` no tickets are read, so the check is skipped. It only knows the tickets returned by the IP release sheets of that run.
- **Shown in:** chart category "No release ticket", the card "Revision without release ticket", the IPs table column "Official release" (ticket, revision, release number, and the updates that were YES), the IP panel (click a row) and the Teams BOM card. The clean-revision history counts it as an error.
- **What changed in an official release (IP panel, "Official releases"):** per ticket: revision (a link to that revision of the BOM file), IP release number, designer, the YES / NO flags (RTL, Top level port list, META FLOP LIST, DRC, SDC, TMR, Filelist), Design updates summary, Design bugs fixed / open, UT verification, Other update. An SVN log between two official revisions is a possible next step.
- **Hierarchy BOM <-> IP BOMs table:** the "IP BOM released" count is split into "With release ticket" (official ticket covers the IP BOM revision) and "Without release ticket" (revision newer than the last ticket, never released, or ticket not closed). Click a number: the side panel lists the IPs, each with a badge, the last official ticket (link, revision, release number); click an IP for the full release details.
- **IPs table:** there is no separate release column. The column "IP BOM revision (SVN)" shows the revision with a coloured tag: `released` (green: an official ticket covers it; hover = ticket), `not released` (red: newer than the last official ticket), `release in progress` / `never released` (amber). The details are in the IP panel ("Official releases").
- **Two ticket layouts are read:** (1) `|BOM File Name|` + one `|BOM File version|` (e.g. r41759) for all files; (2) a table with one row per file `|BOM file|BOM file revision|BOM file path|` (textile `~.`, `+{color:..}url+`), where each file has its own revision. Update flags, Design Bugs and UT rows are read from every table of the description; "Design updates summary: None" is ignored.
- **Hierarchy of an IP release ticket reads ALL its BOM files:** every `.csh` of the ticket (the per-file table and every link of "BOM File Path") is read, and the modules of all of them are collected, so a ticket with 17 BOM files gets the hierarchies of all 17 IPs. The "BOM file name" fallback also uses every file name. The BOM files are read in parallel before the run (cached).
- **IPs table:** Status is next to the IP name (left); the "Last clean IP BOM" column is removed. IP BOMs have no clean/dirty history: the IP panel shows everything (BOM, hier BOM, problems, files, tickets) plus the history of OFFICIAL releases (every IP release ticket with revision, release number, update flags, summary). Clean/dirty history exists only for hierarchy BOMs and project BOMs (always official).
- **Hierarchy BOM <-> IP BOMs:** click a row for a panel like the IP panel: hier BOM link and revision, status, status in the project BOM, last clean revision, extra entries, the lists of IPs (all / released / with or without release ticket / no IP BOM / missing / older), the recommended BOM and the clean/dirty history.

## BOM comparison and summary of official releases
- **Summary between releases (from the tickets):** in the IP panel, pick two official releases ("after release A up to and including release B"): a flag is YES when ANY ticket in the range says YES; the design updates / other updates / bugs fixed texts are listed per ticket. Needs 2 or more official tickets for the BOM file.
- **BOM comparison (from SVN, no ticket needed):** the IP BOM file is read at two revisions (`?p=<revision>`) and parsed with the csh parser: files ADDED, REMOVED and listed with ANOTHER REVISION; HEAD entries cannot be compared (counted). Two comparisons per IP: the last two official releases, and the last official release -> the IP BOM now (the changes that still need a release ticket).
- **Commits (--bom_diff log, default):** for every file with another revision, the SVN commits in between (revision, author, date, message) through a WebDAV `REPORT` log request. If the server does not answer, the log shows only the files (a warning is printed). `--bom_diff bom` = files only, `--bom_diff no` = off.
- **Cache:** `bom_diff_cache.json` (a pair of revisions never changes, so each pair is computed once; max 6000 pairs). `--bom_diff_max N` (default 400) limits the NEW comparisons per run so the first run stays short; the rest follows in the next runs.
- **Status next to the name in all three BOM tables** (project BOM, hierarchy BOM, IPs). The IPs table has no separate "In hier BOM" column any more: the problem is in Status, and "Revision in hier BOM" carries a red tag when the IP is missing in the hier BOM or listed older than its IP BOM.
- **IPs table Status shows ALL problems:** one short coloured tag per kind of problem (No IP BOM, Not in hier BOM, Older than IP BOM, File problems, Revision mismatch, No release ticket); the full text of the problem is the tooltip and is listed in the IP panel. The Status filter lists each kind once and matches an IP that has it (a column heading that starts with `*` in `table()` marks such a multi-value column; the hidden `;` between the tags is the separator).
- **Same Status tags for hierarchy BOMs and project BOMs:** the hierarchy BOM Status lists ALL its problems as short tags (No hier BOM file, Missing IPs, Older IP revisions, Extra entries, Wrong hierarchy; the tooltip and the hier panel give the counts and names); "In project BOM" (hier table) and the project BOM Status use one short tag per kind (Missing in project BOM, Older than hier BOM, Extra, No hier BOM file, No project BOM file) with the revisions in the tooltip, so their filters list a few kinds instead of every revision text.
- **Release states simplified (replaces "never released"):** `released` (an official ticket covers the revision), `release in progress` (a ticket that is not closed yet covers it, not an error), `not released` (nothing covers the current revision: red, an error, also when the BOM file never had a ticket). `--bom_release_never info` makes the case "no ticket at all" an amber tag that is not counted (default `error`).
## Streamlined BOM tables (Status covers all problems)
- **IPs:** Hierarchy, [Function team], IP, Status, Receptionist, IP BOM revision (the revision is the link to the IP BOM + released / not released tag), Revision in hier BOM, IP release ticket. Removed: BOM location, IP BOM, IP BOM files (all in the IP panel).
- **Hierarchy BOM:** Hierarchy, Status (hier BOM problems + how it is listed in the project BOM), Hier BOM (link and revision), Last clean revision, IPs, With release ticket, Without release ticket, No IP BOM, Missing in hier BOM, Older than IP BOM, Recommended BOM. Removed: IP BOM released (still a list in the panel), Extra entries and In project BOM (now in Status), the separate Revision column.
- **Project BOM:** Hierarchy, Status, Hier BOM, Revision in project BOM, Revision of hier BOM in SVN (the last clean revision is in the hierarchy table and the history link of the heading).

## IP BOM change log (replaces the two comparison blocks)
- **Table "IP BOM change log"** (BOM page, after the IPs table): one row per recorded revision change of an IP BOM: Date, Hierarchy, IP, Revisions (r40027 -> r41500), Release (released #ticket / release in progress / not released), Files added, Files removed, Files with another revision, Updated (the YES flags of the covering release ticket), Receptionist. Newest first (max 800 rows). Click a row: the IP panel lists the files and the SVN commits of every change of that IP.
- **Recorded run after run** in `bom_changes.json` (data folder, max 40 entries per IP): when the revision of an IP BOM is higher than the last recorded one, a new entry is added. The first time an IP is seen, the log is seeded with its last 4 official release tickets (revisions known, date unknown) plus the current revision, so the table is useful at once.
- **What a change contains:** the IP BOM is read at both revisions (`?p=<revision>`) and the file lists are compared (added / removed / another revision, + commits with `--bom_diff log`). Cached in `bom_diff_cache.json`; `--bom_diff_max` limits the new comparisons per run (the rest follows); `--bom_diff no` switches the change log off.
- **"Released" is not stored:** it is worked out each run: a change is released when an official ticket has a revision >= the change; else "release in progress" (current revision, open ticket) or "not released".
- **Change log: only released revisions are compared and kept.** Every official release ticket revision of a BOM file is one permanent entry, compared with the previous release (files added / removed / another revision, commits). A revision that is not released yet uses ONE slot, not compared: a newer unreleased revision replaces it; when a release ticket covers it, it becomes a released entry. Needs the IP release tickets (without them only the slot of the current revision exists). Entries of an earlier format in `bom_changes.json` are rebuilt.
- **The change log is shown in the IP panel, not as a page table:** a table (Date, Revisions, Release, Added, Removed, Changed, Updated); click a row to open the files and commits of that change. The separate "IP BOM change log" table of the page was removed.
- **Hierarchy BOM table:** the Revision column is back (Hier BOM, Revision, Last clean revision, ...).
- **Hierarchy BOM change log (hier panel):** a table Date, Revisions, Commit (author: message), IPs added, IPs removed, IP revisions changed; click a row for the names and revisions. Every revision of a hierarchy BOM is official, so each one is recorded and compared with the previous one (`?p=<revision>`, cached). The first time, the last 8 commits of the hier BOM come from the SVN log (real dates); then a new entry is added whenever the revision changes. Stored in `bom_changes.json` under `<project>|hier|<HIER>`. `--bom_diff no` switches it off; `--bom_diff bom` records without the SVN log (only the revisions seen).

## DFT spec column
- **IPs table "DFT spec":** the IP BOM entries whose path contains `DFTSPEC` (any case) are the DFT spec file(s): the column shows the listed revision (`r123`, or `HEAD`); `-` when the IP BOM has no such file. When the LAST RELEASED change of the IP BOM (change log) touched it, a tag shows `changed` / `added` (or `removed` when the file left the BOM). A change that is not released yet is not compared, so it is not tagged.
- **Hierarchy BOM table "DFT spec updated":** the number of its IPs whose DFT spec changed in their last release (inherited from the IPs); click it for the list (each IP shows its DFT revision). The IP panel has a "DFT spec" row (links to the file at its revision) and the change log detail names the DFT spec changes.

## DFT spec summary ticket (--dft_ticket)
- `--dft_ticket <id>` (with --bom_sum): the script writes the DFT spec summary into that Redmine ticket. `--dft_ticket_write dry` only writes the preview `output/DFT_Summary.textile.txt` (nothing in Redmine); `yes` (default) writes.
- **Description:** a block between `<!-- DFTSPEC-SUMMARY-BEGIN -->` and `<!-- DFTSPEC-SUMMARY-END -->` (added at the end the first time; the rest of the description is never touched): a Textile table `|Hierarchy|IP|BOM Revision|Change Points|` with a navy header, white / grey rows and amber rows for IPs whose DFT spec differs from the last official release. IPs = those whose IP BOM lists a file with DFTSPEC in its path. BOM Revision = a full link to that revision of the IP BOM (`<svn url>?p=<revision>`). Change Points = every RELEASED revision of the change log with a DFT spec change (revision, release ticket, date, `file rA -> rB` / added / removed; newest first, 12 lines), preceded by an amber line when the DFT spec in the current IP BOM differs from the IP BOM as it was at the last official release.
- **Journal:** when the DFT spec of an IP differs from the one of its last official release, a note with the same table (changed IPs only) is added, ONCE per change (`dft_summary_state.json` remembers it; when the IP is back to the official one, a later change is reported again). The description is rewritten only when the table changed (not for the time stamp alone).
- **The description is rewritten only when the DFT spec side changes** (an IP listed or not listed, a DFT spec file or its revision, a change point, an amber line). A plain IP BOM revision change does not rewrite it; its BOM Revision link is refreshed at the next DFT spec change. The signature is kept in `dft_summary_state.json` (key `_desc`); a missing marker block always triggers a write.
- **DFTSPEC removed from an IP BOM:** the IP stays in the summary table as a RED row ("DFTSPEC removed from the IP BOM: <file rN>", and whether the last official release still has it), it counts in the heading ("N had it removed"), the description is rewritten, and ONE journal note reports it (heading "DFTSPEC changed or removed ...", red row). The script remembers every IP that had a DFTSPEC file (`_seen` in `dft_summary_state.json`; first run: also from removals found in released changes of the change log); an IP that gets a DFTSPEC file again returns to the normal rows.
- **DFTSPEC newly added to an IP BOM:** an IP that appears with a DFTSPEC file after the first run is a GREEN row ("DFTSPEC newly added to the IP BOM (first seen <date>)", shown for 7 days), is counted in the heading, rewrites the description and gets one journal note. If the IP has an official release that does not have the file, the amber "Changed since the last official release ... added" line also applies. The very first run marks nothing as new.
- **Textile pitfall (fixed):** a link `"r727":http://...?p=727|{background:..}. x|` makes Textile read the closing `|` and the next cell style as part of the address (a link ends at the next SPACE), which merges the cells and breaks the table. Every cell of the DFT summary table now ends with a space before its `|`. A format tag in the fingerprint (`table-format-N`) makes a layout change rewrite the description once.
- **Textile table block:** the marker comments and the table are separated by blank lines (a table block ends only at a blank line; a `<!-- -->` line directly under the last row can turn the whole table into plain text). Format tag `table-format-3`.
- **Journal on every description rewrite:** when the description is rewritten and there is no DFT change to report in the table note, a short note says what happened ("The summary table was created: N IPs", "K IP rows changed: a, b, c", or "The table layout was refreshed"). A DFT change (changed / new / removed IP) posts the table note instead.
- **Journal = every DFT spec change (replaces the earlier "once per change vs official release" rule):** whenever the DFT spec side of any IP changes since the previous run (a DFT spec file or its revision, a new released change point, the comparison with the last official release, newly added, removed), the journal gets a note "DFTSPEC changed (N IPs)" with the table of THOSE IPs, in the same run in which the description is updated. In that note an extra blue line "Changed since the last run: file rA -> rB" shows what moved. State: `_jrows` in `dft_summary_state.json`; the first real run only creates the table (short note), later runs compare with it. A description rewrite without such a change (layout refresh, the green "new" mark expiring) adds only a short note.
- **BOM Revision link:** the full SVN URL of the IP BOM file of that IP (`.../svn/<project>/.../trunk/...` or `.../trunk_IP/...`, from the BOM location found for the IP) + `?p=<revision>`; the text is short: `"r727":<full url>?p=727`.
- **DFT summary table, new column "Release Ticket":** |Hierarchy|IP|BOM Revision|Release Ticket|Change Points|. Release Ticket = the last official release ticket of the IP BOM (link, revision, release number), with an amber note when the IP BOM is newer than it. Change Points are written per release ticket: `"#350334":<ticket url> (r41759, <date>): <file> rA -> rB` (also added / removed), newest first. The Release Ticket column is refreshed whenever the table is rewritten (a DFT spec change); a release without a DFT spec change does not rewrite the description. Format tag `table-format-4`.
- **Correction: no separate "Release Ticket" column.** The DFT summary table is again |Hierarchy|IP|BOM Revision|Change Points|; every line of Change Points starts with the release ticket it belongs to (`"#350334":<url> (r41759, <date>): <file> rA -> rB`, also added / removed); the amber line for a change since the last official release names the last official ticket. Format tag `table-format-5`.
- **DFT spec changed while the release ticket is still open:** the amber line "Changed since the last official release #X (rN): ..." now ends with "release in progress: #Y (status)" (link) when an open IP release ticket covers the current IP BOM revision. Only Closed / Approved&Closed tickets are official, so the change is compared with the last official release until the open ticket is closed; then it becomes a Change Points line of that ticket.
- **Change Points wording (engineer friendly):** one line per change, each starting with `Release #ticket (v<release number>, r<revision>, <date>)`: `DFT spec file X updated, r40027 -> r41500` / `added to the IP BOM` / `taken out of the IP BOM`. Not released yet (amber, one line each): "Not released yet: the DFT spec in the IP BOM differs from the last official release #T (rN)", then `file X: r40027 in the release, r41500 now` (or "not in the release, added now" / "in the release, taken out now"), then "Release in progress: #Y (status)". Newly added (green): "New: DFT spec file added to the IP BOM (first seen date)". Removed (red): "Removed: DFT spec file taken out of the IP BOM: ..." + whether the last official release still has it. A "How to read Change Points" line under the heading explains `rA -> rB` and the colours. Format tag `table-format-6`.
- **DFT summary table, new column "Receptionist"** (after IP; from the master module list): |Hierarchy|IP|Receptionist|BOM Revision|Change Points|. Format tag `table-format-7`. `DFT_Summary_Example.textile.txt` is a made-up example of the description and of a journal note (paste into a Redmine ticket and press Preview).
- **Textile bold inside a coloured span:** `%{color:#b45309;}*Not released yet:* ...%` did not show bold; a SPACE after the style (`%{color:#b45309;} *Not released yet:* ...%`) fixes it. All coloured lines of the DFT summary use it (format tag `table-format-8`).

## DFT summary: ONLY official releases (replaces the earlier amber / green / run-to-run rules)
- The DFT summary ticket is made only from OFFICIAL releases (IP release ticket Closed / Approved&Closed). A DFT spec change with no closed release ticket (also: IP BOM change before its release, an open ticket "in progress", a newly added DFTSPEC file not yet released) is NOT shown and does NOT update the description or the journal, until its release ticket is closed. The "Not released yet", "New" and "Since the last run" lines and the green rows were removed.
- Rows: every IP whose IP BOM lists a DFTSPEC file now (white / grey); amber = its last official release changed the DFT spec; red = an official release took the DFTSPEC out of the IP BOM. Change Points = one line per change of each official release (newest first, 12 lines): `Release #ticket (v<release number>, r<revision>, <date>): DFT spec file X updated, rA -> rB / added to the IP BOM / taken out of the IP BOM`.
- Description rewrite and journal note happen only when an official release adds a change point (or takes the DFTSPEC out); the journal note (heading "DFTSPEC changed in an official release") has the table of those IPs. The very first real run creates the table with a short note. A layout change (format tag `table-format-9`) rewrites the description once. `DFT_Summary_Example.textile.txt` shows the layout.

## DFT summary: updated only when an IP release ticket is involved (replaces the "official only" rule)
- A DFT spec change is recorded (description + journal) only when an **IP release ticket exists for it**: an official release (Closed / Approved&Closed) = a Change Points line of that release; or a ticket that is **issued but not closed yet** and covers the current IP BOM revision = amber "Not released yet" lines (the DFT spec in the IP BOM against the last official release, "Release ticket issued: #id (status)"; if there is no official release yet: "first release of this IP BOM, with the DFT spec ..."). A DFT spec change with NO IP release ticket is not shown and updates nothing; the green "New" row and the "Since the last run" line stay removed.
- Colours: red = taken out of the IP BOM by an official release, amber = not released yet (ticket issued), blue = changed in the last official release. The journal note is titled "DFTSPEC changed, with an IP release ticket" and has the table of the IPs whose lines changed; a change of the ticket status (e.g. In Progress -> Resolved) also changes the line and is reported. Format tag `table-format-10`; `DFT_Summary_Example.textile.txt` shows it.
- **Revision numbers in the DFT table:** BOM Revision = last-changed revision of the IP BOM file in SVN; in "Release #T (vN, rR, date)" rR = the revision in the release ticket ("BOM File version"); "rA -> rB" = the revision of the DFT spec file listed in the IP BOM (its `-r` number). The BOM Revision is at or above the release revision; a higher one means the IP BOM changed after that release.
- **BOM Revision (DFT table) = the LATEST RELEASED revision** of the IP BOM: the revision of its last official release ticket (for that BOM file), as a full link `"r700":<svn url>?p=700`; `-` when the IP has no official release. A new official release refreshes it (the description is rewritten; the journal only reports DFT spec changes). Format tag `table-format-11`.
- **Column title "BOM Revision (released)"** in the DFT summary table (it is the revision of the last official release ticket, not the current IP BOM revision). Format tag `table-format-12`.
- **Size guard of the DFT summary ticket:** a Redmine description is a text column (about 64 KB on MySQL). If the block is longer than 60000 characters, the script lists fewer Change Points lines per IP (12 -> 6 -> 3 -> 1; the table says so, the log prints a NOTE); the full history stays in `bom_changes.json` and the IP panel of the BOM page. Description rewrites and journal notes happen only on release events, so the ticket history grows slowly.

## DFT spec summary ticket per project: column "DFT Ticket" of the BOM sheet (replaces --dft_ticket)

The DFT spec summary ticket belongs to the BOM sheet now, so several projects can be followed, each with its own ticket.

- **Column `DFT Ticket`** in the `--bom_sum` sheet (also read as `DFTSPEC Ticket`, `DFT Spec Ticket`, `DFT_Ticket`; `#351046` or `351046`): the Redmine ticket of the DFT spec summary of THAT project row. Its description gets the table of the IPs of that project only, and the journal note for their official DFT spec changes (same rules as before: rewritten only when an IP release ticket is involved).
  - **Empty cell** = no Redmine ticket for that project: its IPs are still on the DFT spec page and in the Summary group (when `--dft_sum` is on).
  - **Several rows with the same ticket** = one table for those projects, with a first column **Project**.
  - Not a number = ignored with a warning.

  | Name | IP SVN | SOC SVN | ... | DFT Ticket | DFT Sum |
  |---|---|---|---|---|---|
  | SHURA | http://.../ip | http://.../soc | | 351046 | |
  | X5Lv2 | http://.../ip | http://.../soc | | 352210 | yes |
  | Project E | http://.../ip | http://.../soc | | | yes |
  | Project F | http://.../ip | http://.../soc | | 353000 | no |

- **Column `DFT Sum`** (also `DFTSPEC Sum`, `DFT Spec Sum`): turns the DFT spec on / off PER PROJECT row: `yes` = on (its IPs on the DFT spec page, a line in the Summary group DFTSPEC, and its DFT Ticket updated when it has one); `no` = off (not on the page, no Summary line, its DFT Ticket is NOT updated, the log says so); `auto` = on when the project has a DFT Ticket; **empty = `--dft_sum`** (so an old sheet works as before). In the example: SHURA follows `--dft_sum`, Project E is on the page without a ticket, Project F is off although it has a ticket. The page and the group DFTSPEC exist when at least one project is on.

- **`--dft_sum yes | no | auto`** is the DEFAULT of the column DFT Sum (for the rows where it is empty; `auto` = on for a project that has a DFT Ticket). `--dft_ticket_write yes | dry` applies to every ticket (dry = only the previews `output/DFT_Summary_<ticket>.textile.txt`; `output/DFT_Summary.textile.txt` = every project, preview only).
- **`--dft_ticket` is deprecated:** it is used for EVERY project only while no row of the sheet has a DFT Ticket (a note says so in the log); once one row has one, it is ignored with a warning. To move: put the ticket number in the DFT Ticket cell of the project row(s), then remove `--dft_ticket` from `run_redmine_subticket_summary.csh`. The state of the ticket (`dft_summary_state.json`) is kept per ticket number, so the same ticket continues without a new table (a ticket shared by several projects gets the Project column once: one rewrite).
- **DFT spec page:** with several projects, a first column **Project** (filter like the other columns); `DFT_Summary.html#proj=<name>` opens it filtered to one project. The header lists the ticket of each project.
- **Summary, group DFTSPEC:** one line per project (link = the page filtered to the project, plus a link to its DFT Ticket; Open = IPs with a change not released yet), or one line when the sheet has one project.

## DFT spec dashboard page and its group in the Summary (--dft_sum)
- `--dft_sum yes|no|auto` (default `auto` = on when `--dft_ticket` is given; `no` switches the page and the group off, the Redmine ticket update is controlled only by `--dft_ticket` / `--dft_ticket_write`). With `--bom_sum` the script writes `output/DFT_Summary.html` and adds a separate group **DFTSPEC** to the top dashboard (Summary) with a link to it (Open = IPs whose DFT spec change is not released yet but has a release ticket issued; Close = the others). `--bom_only yes` does not write it.
- **The page** (same look as the BOM page): cards (IPs with a DFTSPEC file, changed in the last release, not released yet, taken out, no change), charts (amCharts: status donut - click a slice to filter the table, status per hierarchy, DFT spec changes per month of the official releases) and a table that scrolls (vertical + horizontal) with: the multi-select column filters of the other dashboard tables, a search box, sorting, paging, **Copy / CSV / Excel / Print** buttons (links are exported as text, change points joined with `;`). Columns: Hierarchy, IP, Receptionist, [Function team], Status, BOM revision (released) (link `?p=<revision>`), Release ticket (link, release number, status), DFT spec file (now) with its revision, Last change, Changes (count), Change points (each line starts with its release ticket; amber "Not released yet" lines when a ticket is issued; scrolls inside the cell).
- Same rules as the Redmine ticket: only changes that have an IP release ticket (official release, or issued and not closed yet) are listed. Needs internet access to cdn.datatables.net / cdn.amcharts.com (like the BOM page); without it the table is still readable.
- **New column "DFT Spec Revision (released)"** (Redmine table and dashboard page, next to the released BOM revision): the DFT spec file(s) as they are in the IP BOM of the LATEST OFFICIAL RELEASE (the IP BOM is read at the release revision of the last official ticket): `file "r41500":<svn url of the DFT spec file>?p=41500`; `-` when the IP has no official release. The dashboard keeps the column "DFT spec file (now)" too (the revision in the current IP BOM). A new official release refreshes the column (description rewritten). Format tag `table-format-13`.

## 3DS requirement specifications (--3ds_sum)
- **Sheet of Configuration.xlsx** (like the Jira sheets): columns `Name` (sub-group of the group in the Summary), `Action` (`none` = skip the row), `Object_ID` (the requirement specification), `HTML_File_Name`, optional `Security_Context` (default `--3ds_security_context`, HTTP 500 = wrong role). Option `--3ds_sum "<sheet>"`; the sheet is a group of the Summary with one line per row.
- **Column `Ticket` (one Redmine ticket per specification row, like the DFT Ticket of the BOM sheet):** also read as `3DS Ticket`, `Spec Ticket`, `Change Ticket`, `Redmine Ticket` (`#123456` or `123456`; empty = no ticket for that specification). When a run finds changes in the specification, the ticket gets **one journal note** (Redmine account of the script):
  - `h3. 3DS changes of <specification> (<date>)`, the counts (added / updated / moved / removed), a link to the change page (`--dashboard_url` + `output/3DS_Changes.html#spec=<name>`) and the 3DS object id;
  - the table `|Kind|Name|Title|Chapter|What changed|Who|When|` (row colour = kind; at most 200 rows, the rest = "N more" + the link). "What changed" is the same text as on the change page (title / name / type / content diff, revision, maturity, moved, id changed);
  - every change of every kind is reported (not only content changes); a run without change posts nothing; the first run (baseline) posts nothing;
  - several rows with the same ticket: one note with one block per specification;
  - a note that cannot be written (Redmine down, no right on the ticket) is kept in `ds3_spec_tickets.json` (data folder) and posted together with the changes of the next run;
  - `--3ds_ticket_write dry` = nothing in Redmine, previews `output/3DS_ticket_<ticket>.textile.txt` (default `yes`);
  - **Never posted twice:** every change written to a ticket is remembered in `ds3_spec_tickets.json` ("posted") by specification, item, kind, what changed and the 3DS modification time. A later run that finds the same change again (a snapshot that was not saved, two runs at the same time ...) skips it; the log says `N change(s) already in the journal of their specification ticket: not posted again`.
  - the ticket is shown (link to Redmine) in: the Summary line of the specification; the 3DS change page (a "Ticket #N" button next to "Open the full content of ..." when the table is filtered to one specification, else "(#N)" after each specification in the list of full content pages); the header of the full content page of the specification.
  - This is separate from the tickets of single 3DS items (created / linked on the change page, `--3ds_reopen`): those still get their own notes for content changes.
- **What it does** (port of the Windows script): CAS login (`3dpassport/login`, ticket `lt` + user/password) -> CSRF token (`3dspace/resources/v1/application/CSRF`) -> `RetrieveRSStructure` for the Object_ID (Level, Child Id, Type, Title ...) -> every Requirement / Comment / Chapter item through `dsreq:<Type>/<id>` (fetched in parallel, 3 tries) -> `output/<HTML_File_Name>.html` with a left navigation built from the headings. Other item types are skipped. Chapters are numbered 1, 1.1, 1.2 ... by level (Python replacement of the Excel macro `ConvertLevels_ToSectionNo_ChapterOnly`; chapters only - CHECK against the macro).
- **Login:** `--3ds_cred_file <file with one line user:password>` (chmod 600) or `--3ds_cred` or the environment variable `DS3_CRED`; never printed. **Certificate:** `--3ds_verify yes|<PEM file of the Renesas CA>|no` (the Linux host does not trust the 3DS CA: curl error 60; the Windows script used `truststore`). `ContentData` HTML is written into the page as it is (internal system); images that need the 3DS login will not load.
- **Relative login file:** with `--data_dir` the script works in the data folder, so `--3ds_cred_file 3ds_credentials.txt` is looked for where the command started, next to the script and in the data folder (the log lists the places tried when it is not found); `--3ds_cred_file` is made absolute like `--jira_cred_file`.

## 3DS change tracking
- **Every run is compared with the previous one** (snapshot `ds3_snapshot.json` in the data folder: type, name, title, hash + the first 3000 characters of the plain text of the content, parent chapter, section, who / when when 3DS gives them). The FIRST run only saves the baseline (no changes yet). Kinds: **Added** (new item id), **Removed** (id gone), **Updated** (title, name, type or content changed; the line says what, e.g. `title: "a" -> "b"`, `content changed (+12 / -3 words): "old" -> "new"`), **Moved** (another parent chapter). Section-number shifts caused by an added / removed chapter are not reported. An item that could not be read in a run keeps its old record (it is not reported as removed).
- **Page `output/3DS_Changes.html`** (dashboard style): cards (recorded / last 7 days / added / updated / moved / removed), charts (kind donut - click to filter, changes per week, changes per specification) and a scrolling table with the multi-select column filters, search, Copy / CSV / Excel / Print. Columns: Date (the day the change was found), Modified (3DS) and Who (only what the 3DS answer gives: any key that looks like modified / owner / originator / creator / author), Specification, Change, Type, Section, Name, Title, What changed, **Open** (link to the item in the full content page). The log `ds3_changes.json` keeps 3000 changes per specification. The sheet group of the Summary gets a line "3DS changes (N recorded, M in the last 7 days)".
- **Full content stays in its own page** (`output/<HTML_File_Name>.html`, not loaded in the table): every item is an anchor (`#item_<id>`), items changed in the last 7 days carry a NEW / UPDATED / MOVED badge.
- `--3ds_dump yes` prints the key names (and short values, never the content) of the first structure item and first Requirement / Chapter / Comment answers in the log: use it once to see whether 3DS gives who / when modified (the key names are not known in advance); send me the line if "Who" stays empty.
- **Summary lines of the 3DS sheet:** one line per sheet row, in the sub-group named by its `Name` column (no extra "Other" sub-group any more; an empty Name uses the specification title). The main link opens the CHANGE TABLE of that specification (`output/3DS_Changes.html#spec=<name>`: the page filters itself to it; "Clear all filters" shows all specifications), and a second link on the same line opens the full content page. The content page has a link back to the changes of its specification.
- **One link per specification in the Summary** (correction): the line of a sheet row has ONLY the link to its change table (`3DS_Changes.html#spec=<name>`). The link to the full content page is on the change page: a button "Open the full content of <specification>" at the top, which follows the Specification filter (all full-content links are listed when no single specification is selected). The content page keeps a link back to the changes of its specification.

## 3DS: tickets, progress and Summary line (latest; replaces the older progress / cards / chart notes above)

**Two kinds of ticket, two behaviours**

| | Per-spec ticket (`Ticket` column of the 3DS sheet) | Per-item ticket (created / linked on the change page) |
|---|---|---|
| Journal note | Every change of the specification found in the run: Added, Updated, Moved, Removed; requirements, comments and chapters. One note per run: summary line + table + link to the change page | Only when the CONTENT of its linked requirement changed in the run, listing the content changes of that item |
| Status | Never changed (journal only) | Open: note only. Closed: note + status set to **Feedback** in the same update. Ended (Aborted, Stopped, Suspended, Rejected, Duplicated, Cancelled): not touched at all |
| Not a trigger | | Title, name, type, revision, maturity, place, id change, added / removed item: history only |
| Items covered | All item kinds | Requirements only (comments and chapters have no ticket) |
| Switch | `--3ds_ticket_write yes / dry` | `--3ds_reopen yes / no` |

A change is never posted twice to the same ticket. Reopening needs a Redmine status named "Feedback" and a workflow that allows the move for the script's account; otherwise the ticket stays closed and the log warns.

**Progress of a specification** = (requirements with a ticket + requirements whose tickets are all closed) / (2 x requirements). Example: 2 of 98 requirements have a ticket and 1 of them is closed: (2 + 1) / 196 = 2%. As in the other groups, Aborted / Stopped (ended) tickets count as closed, and they are also counted in the **Rejected** column. The group header shows the average of its sub-groups. The 3DS change page uses the same formula in the Progress card and the gauge of the navy card.

**Summary line of a specification**: ID, Subject, Progress, Total, Requirements, Comments, Chapters, Changes, Status, Open, Close, OverDueDate, Rejected (no Assignee). The counters are pills like Open / Close / Overdue in the other groups, grey when zero. The Summary script finds the Open / Close / OverDueDate cells by their header name, not by position.

**3DS change page**: six aligned cards (Progress, Requirements, With a ticket, Without a ticket, Changes in the last 7 days, Overdue tickets). The charts "Progress by specification" and "Requirements by ticket state, per specification" were removed as redundant; the "ticket filter" label (with its clear link) is now on the "Tickets by state" card.

**Summary page**: the welcome chip (initials avatar and "Welcome, <Redmine login>") is at the top right of the header; it shows **Guest** when nobody is logged in or the page is opened from disk. The group headers use one navy / blue / teal palette (closed navy, open light blue, overdue teal, rejected grey-blue dashed); the IP_Development group uses the same bar and sizes as the others.

Not run: no working Python on the PC that made these changes, so generate once and check the pages.

## IP development progress: IP Central Shelf (--ip_dev_sum)

After `IP_Central_Shelf_Proposal.pptx`: the IP team writes ONE `ip_manifest.yaml` per exact release; the dashboard reads it, judges progress / quality / maturity automatically, and a leader approves the exact version to PUBLIC.

- **Configuration:** `--ip_dev_sum "IPDEV_Gen5;IPDEV_Common"` = sheet(s) of Configuration.xlsx (separated by `;`). Each sheet = one group of the Summary and one page `output/IPDEV_<sheet>.html`. Columns:
  - `Name` = the line of this row in the Summary (e.g. a function team or a project of IPs). All rows with the SAME Name (exact match: case and inner spaces count, leading / trailing spaces are ignored) are merged into ONE line; an empty Name = `UNKNOWN`. When versions of one IP are under different Names (e.g. ECM 1.x under `Demo`, ECM 2.0 under `Gen5`), the IP counts in BOTH lines, each with its newest version under that Name (ECM 1.x in Demo, ECM 2.0 in Gen5); the group header (whole sheet) counts it once with its newest version,
  - `Manifest` (also `Manifest URL`, `IP Manifest`, `URL`, `Folder`, `Path`) = the address of ONE `ip_manifest.yaml`, OR of a **folder**: every file whose name contains `manifest` and ends with `.yaml` / `.yml` below it is read (`--ip_manifest_depth`, default 4 levels; e.g. `.../ip/ECM/1.2.0/ip_manifest.yaml`, `.../ip/DMA/5.1.2/ip_manifest.yaml`). Several addresses in one cell (new line / `;`) are allowed. One line per IP or one line for a whole folder of IPs (mass IP).
  - optional `Action` = `none` skips the line.
  - optional `History` = for a manifest FILE in SVN: number of revisions to read (`--ip_manifest_history`, see below), `yes` (= the option, or 50 when it is 0), `no` / `0` = read it once. Empty = the option.
- **Three ways for an IP team to keep its manifests** (all can be mixed in a sheet):

  | Layout | The cell `Manifest` | Notes |
  |---|---|---|
  | One folder (or SVN tag) per version: `ecm/1.2.0/ip_manifest.yaml` or `ecm/tags/1.2.0/ip_manifest.yaml` (svn copy of trunk at each release) | the folder, e.g. `svn://hpc/common/ip/ecm/tags` | Recommended when the team tags releases: every tag is an immutable copy. Point at the `tags` folder of the IP, not at a big repository root (`svn list -R` of a large tree is slow) |
  | One file, pinned revisions | `.../trunk/ip_manifest.yaml@120 ; .../trunk/ip_manifest.yaml@145` | One record per revision; somebody adds the new `@rev` at each release |
  | **One file, its SVN history** | `.../trunk/ip_manifest.yaml` + `--ip_manifest_history 50` (or column `History` = 50) | Nothing to add at a release; see below |

- **One manifest file for all versions (`--ip_manifest_history N`):** the IP team keeps ONE `ip_manifest.yaml` in SVN and commits it; at a release it changes `ip.version` (and `compatibility_line` for a new line). The script runs `svn log` on the file (last N revisions that changed it) and reads each revision:
  - one version per `compatibility_line` / `version`; its record = its **newest** commit (link `...ip_manifest.yaml@<rev>`);
  - its results (`ip_results.yaml` next to it) = as they were just before the next version was committed (`@<next rev - 1>`); the newest version uses the newest results;
  - the version panel lists the **SVN commits of this version** (revision, date, author, message). Several commits under one version are normal while it is a DRAFT; an edit after the request / PUBLIC is caught by the manifest monitor (CHANGED AFTER ...);
  - needs the `svn` command on the host (svn://, svn+ssh://, file://; http(s) too when svn is installed) and the SVN login cached for the account that runs the script; without it (or for a pinned `@rev`, or a local file) the file is read once, as before;
  - each committed revision is read once and kept in `ip_dev_svn_cache.json` (data folder; only the revisions used by the last run are kept); every run still runs one `svn log` per file to see new commits;
  - limits: a version that was never committed (two `ip.version` bumps without a commit in between) cannot be seen, so commit once per release; a version older than the last N revisions drops out (raise N).
  - **Where the manifests can be** (file or folder, the same for `ip_results.yaml` and `--ip_maturity_schema`):

    | Address | Example | Read with |
    |---|---|---|
    | SVN over http(s) | `http://masl002.eda.renesas.com/svn/common/ip/ecm/trunk/ip_manifest.yaml` | the Redmine login of the script, like the BOM files (folders: the SVN folder page) |
    | SVN `svn://`, `svn+ssh://`, `file://` | `svn://hpc/common/ip/ecm/ip_manifest.yaml` | the `svn` command on the host that runs the script (`svn cat`, `svn list -R`), with the SVN login cached for that account: run `svn list <url>` once by hand to store it; no password on the command line |
    | local / NFS path | `/shsv/.../ip/ECM/1.2.0/ip_manifest.yaml` | the file system |

  - **Pinned revision** (reproducible release): `ip_manifest.yaml@123` or `ip_manifest.yaml?p=123` reads the file as it was in revision 123 (`@HEAD` = newest). On a folder (`.../ip@123`) every manifest found is read at that revision (an http(s) folder with a revision needs the `svn` command; without it the newest files are listed, warning in the log). `ip_results.yaml` next to a pinned manifest is read at the same revision.
  - The manifest link of the version panel opens http(s) addresses; svn:// / file:// addresses are shown as text. A version (`name|line|version`) given twice is read once (warning in the log). A file that cannot be read (HTTP error, svn error, not valid YAML) is skipped with a warning; the other IPs of the line are kept.
- **Manifest** (schema 1.0, see `examples/ip_dev/`): `schema_version`, `repositories` (`{type: svn|sharepoint, root: ...}`, defined once), `ip` (`name`, `function`, `compatibility_line`, `version`, `owner_team`, `designer`, `approver`, optional `library: {node: N7}`), `design_status: {spec, interface, compat}`, `collaterals` (each `required: true/false`, `repo`, `path`, `revision`), `release_notes` (`impact`: patch / minor / major / new_line, `features` [{text, ig_ref}], `changes` [{type: added / changed / removed, text}]).
  - **Results** (until the database / RiDE gives them): `checks` (`rtl`, `io`, `bbox`, `vcs`, `xrun`, `drc`, `cdc`, + any other; value `passed` = 100, `in review` = 50, `failed` = 20, `NY` = 0, or a number in %; `{score: .., url: ..}` adds a link to the report), `coverage: {code, func, trace}`, `issues` (`{open: n, blocking: n}` or `items: [{id, title, blocking, state}]`; a numeric id links to the Redmine ticket), `evidence: {RiDE: url, RxAUTO: url}`. They can also be in a file `ip_results.yaml` NEXT TO the manifest (it overrides the same sections), so the release record itself does not change when a result is updated. A missing check = NY (0%).
  - **Schema check** shown in the version panel / Needs attention: missing required fields, a collateral without `required`, a required one without path or revision, a repo not in `repositories`, a declared `impact` that differs from the version jump.
  - PyYAML is used when installed; else a small built-in reader that handles the manifest format (maps, lists, `{..}` / `[..]` also over several lines, quotes, comments).
- **Judged automatically** (the rules of the deck; `ip_dev.py`):
  - **Progress** = average of the check scores (RTL, IO, BBOX, VCS, XRUN, DRC, CDC + any extra check of the manifest).
  - **Maturity** = the highest level (ALPHA / BETA / GA) whose criteria are ALL met: design_status (alpha: spec frozen, interface may be open; beta: spec + interface frozen; ga: + compat), documents (alpha: release notes; beta / ga: + integration_guide collateral), check minimums (alpha: 100%, DRC / CDC 70%; beta: CDC 90%; ga: all 100%), coverage minimums (code / func / trace: 70/50/70, 85/80/90, 95/95/100), blocking bugs (alpha: any; beta / ga: none). NONE when even ALPHA is not met. The version panel shows each criterion per level (✓ / ✗).
  - **Quality** is judged against the minimums of the level the version AIMS at (the highest level whose design_status + documents are declared): **DEVELOPING** = a check failed (< 50%) or NY; **QUALIFIED** = every check and coverage meets the minimums; else **IN REVIEW**. E.g. CDC 75% = QUALIFIED for an ALPHA-type release, IN REVIEW for a BETA-type one.
  - **Update** of a version vs the previous one of the same IP: PATCH / MINOR / MAJOR (same compatibility line), NEW LINE (first version of a new line = contract change, migration), BASELINE.
  - Other minimums: `--ip_maturity_schema <address of a maturity_schema.yaml>`, see [section 8](#8-ip-dev-how-to-write-the-maturity-schema).

### How to write a maturity schema (--ip_maturity_schema)

Moved to the reference part: see [section 8, IP dev: how to write the maturity schema](#8-ip-dev-how-to-write-the-maturity-schema). The ready-to-copy file is [examples/ip_dev/maturity_schema.yaml](examples/ip_dev/maturity_schema.yaml).
- **The page** (theme of the main dashboard, three tabs):
  - **OVERVIEW**: tiles AVG PROGRESS (▲ / ▼ points vs one week ago), PUBLIC (ready to shop), PENDING (awaiting leader), QUALIFIED (ready to request), DRAFT (still developing), ISSUES (open, n IPs) - click a tile = the catalog filtered; Progress by IP (bars, lowest first); Maturity mix (donut); Needs attention (DEVELOPING / IN REVIEW / pending / qualified but not requested / manifest errors, with the checks under their minimum, e.g. "3 open · DRC 0% · CDC 20%"); 5-week trend (IPs per maturity level, from `ip_dev_history.json`, one point per day and sheet).
  - **IP CATALOG**: one row per IP (newest version; pick another line / version in the row): IP / Function, Line, Version, Quality, Status, Progress, the 7 check scores (coloured: passed / meets the minimum, in review, failed, NY; a link when the manifest gives a report URL), Issues, Maturity, Update. Filters Function / Line / Quality / Status / Maturity / Checks + the search box.
  - **Version panel** (click a row): ALL lines and versions of the IP (Line, Version, Maturity, Quality, Status, Progress, Features, Changes; click one to select it), then for the selected version: COMPARE (with any other version: quality, maturity, every check / coverage, interface, issues, features, collateral paths + revisions; differences highlighted), the approval buttons, checks with their minimums, evidence links (RiDE / RxAUTO), coverage, features (+ Integration Guide link) and changes, owner team / designer / approver / node, design status and the maturity criteria per level, collaterals (root + path + revision as a link, problems), issues, the manifest schema check, the approval history, the manifest link. `#ip=ECM&v=A/1.2.0` in the address opens it (the Summary links use it).
  - **APPROVALS**: the versions waiting for approval (APPROVE / REJECT for the person who may decide) and the log of every request / decision.
- **Approval** (needs `redmine_dashboard_server.py`; the page is read-only when opened as a file): DRAFT → **REQUEST APPROVAL** (quality QUALIFIED or IN REVIEW; a DEVELOPING version cannot be requested; with a note to the leader) → PENDING → **APPROVE** → PUBLIC, or **REJECT** (comment needed) → DRAFT (rejected). Approving an IN REVIEW version needs a note. **WITHDRAW** (the requester or the approver) puts a pending request back to DRAFT; **REVOKE** (approver, comment needed) puts a PUBLIC version back to DRAFT. Who decides: the `approver` of the manifest (Redmine login, name or e-mail, several separated by `,`), or a delegate in `ip_dev_leaders.txt` in the data folder (`login` = for every IP; `ECM: login1, login2` = for one IP). Every step is logged with the name, login, date, note and the quality / progress at that moment, in `ip_dev_approvals.json` (data folder, shared). The server only accepts versions of `ip_dev_index.json` (written by the last run of the script) and uses the quality of that run. Exact version only: a new version starts as DRAFT.
- **Who can approve (the `approver` of the manifest):**
  - The server compares the person logged in to the dashboard (Redmine `/users/current.json`) with the `approver` field. Case, spaces and punctuation are ignored; it tries the Redmine **login**, the **full name** (first + last name), the **e-mail** and the **part of the e-mail before @**.
  - **Use the Redmine login** (e.g. `a1234567`): it always matches and does not change. The e-mail (`first.last.xx@company.com`, or `first.last.xx`) also works.
  - **Do not use the Redmine display name** when it has extra text such as `First Last [GPU, ...]`: the comma inside it is read as a separator between two approvers, so it never matches.
  - **Several approvers** (any one of them can approve / reject / revoke):
    ```yaml
    ip:
      approver: "a1234567, b7654321"      # separated by , or ;
      # or
      approver: [a1234567, b7654321]
    ```
  - **Delegates for many IPs** without editing each manifest: `ip_dev_leaders.txt` in the data folder (`#` starts a comment). They can decide in addition to the approvers of the manifest:
    ```
    a1234567              # may decide for every IP
    ECM: b7654321         # for ECM only
    DMA: c1111111, d2222222
    ```
  - **Start the server with `--per_user`** for approvals: each person then logs in with their own Redmine account. Without it (fixed-account mode, the server uses its own Redmine login for everybody), every visitor is that account: only an approver matching that account can decide, and the log shows that account, not the real person.
- **Summary** (one group per sheet): **one line per sheet row** (not one per IP, no sub-groups): `Name` (link to the page filtered to the IPs of that row, `output/IPDEV_<sheet>.html#row=<Name>`; the page shows "Showing the IPs of <Name> ... show all"), `IPs` (IPs / versions), `Avg progress` (average of the newest versions of its IPs), `Quality` (qualified / in review / developing), `Status` (public / pending / draft), `Maturity` (count per level), `Issues`. No Open / Closed / Overdue columns.
- **Group header of the sheet in the Summary:** badge "N IPs · M versions", the bar = average progress of ALL IPs of the sheet (the parent value, i.e. over the IPs of every row), pills Public / Pending / Qualified / Draft (4 pills like the other groups, so the bars line up; same numbers as the OVERVIEW tab of the page) instead of open / closed / overdue. The open issues are in the Issues column and in the tooltip of the bar. The group is not counted in the ticket totals of the main page.
- **Live approval states in the Summary:** Summary.html is written by the script (a snapshot), but approvals are made later in the IP pages. When Summary.html is served by the dashboard server it reads the live approval states (`/api/ipdev/approvals`) and recounts **Public / Pending / Qualified / Draft** in the group header pills and the **Status** column of each line (hover: "live approval states"); it does it again when you come back to the tab (e.g. after approving in the IP page). Quality, progress, maturity and issues stay as judged by the last run (only the script reads the manifests). Opened as a file, the Summary shows the numbers of the last run.
- **IP CATALOG columns** (as in the deck): IP / Function | Line | Version | Maturity | Quality | Status | Progress | RTL | IO | BBOX | VCS | XRUN | DRC | CDC (the checks of the schema) | Issues. Under the version: the update type (PATCH / MINOR / MAJOR / NEW LINE / BASELINE) and the monitor badge. The tick box and the Consumers column of the deck belong to SoC shopping (ADD TO SOCTAG / SOC SELECTIONS), which is not built yet.
- **Version panel columns** (same order as the catalog): Line | Version (update type + monitor badge under it) | Maturity | Quality | Status | Progress | Features | Changes.
- **What the OVERVIEW tiles count:** PUBLIC / PENDING / QUALIFIED / DRAFT count every **version** (approval is per version, so PENDING = the number on the APPROVALS tab; e.g. ECM A/1.2.0 pending while its newest version B/2.0.0 is a draft counts as 1 pending + 1 draft). AVG PROGRESS, ISSUES and the maturity mix use the **newest version of each IP** (a bug is not counted once per version). Clicking a status tile lists one catalog row per matching version. Needs attention also lists older versions that are pending or changed after approval. The Summary uses the same rules (Status column and header pills = versions).
- **OVERVIEW layout** (in the look of the main page): tiles, then **Progress by IP** (compact, scrolls) | **Status per week** | **Maturity mix**, then **Needs attention** | **Approvals per week**.
  - **Status per week:** stacked bars for the last 8 weeks (Monday = week start): Public / Pending / Qualified / Draft, every version, same rules as the tiles. The current week = the live numbers (approvals made in the page show at once); past weeks = the last run of that week, stored in `ip_dev_history.json` (fields `pub` / `pen` / `qua` / `dra` / `nv`, written from this version on, so past weeks fill in from the next runs). The **Status | Quality | Maturity** switch shows, instead, the quality per week (Qualified / In review / Developing, newest version of each IP; stored as `qok` / `rev` / `dev` in `ip_dev_history.json`) or the maturity levels per week (newest version of each IP). With a `#row=` filter the current week follows the filter; past weeks are for the whole sheet (the history is per sheet).
  - **Approvals per week:** grouped bars per week: Requested, Made public (approve), Rejected / revoked. Rebuilt from the approval log of every version (`ip_dev_approvals.json`), so past weeks are shown from the first run. Hover a week = its numbers.
- **Manifest monitor (every version, every run):** each run reads all manifests again and compares every version with what it was at the last run (`ip_dev_watch.json` in the data folder, per sheet and version: last snapshot + change log, 60 entries kept). Two kinds of change:
  - **Release record** (owner team, designer, approver, function, design_status, process node, repositories, collaterals: added / removed / path / revision / required, release notes impact / features / changes). One manifest = one exact release, so this should not change once requested or public: if it changes after the approval request (PENDING) or after the approval (PUBLIC), the version gets a red **CHANGED AFTER PUBLIC / REQUEST** badge and comes first in Needs attention; the leader re-checks it (REVOKE takes it off the shelf). The status is not changed automatically.
  - **Results** (check scores, coverage, open / blocking issues, report links): expected to move while the IP is qualified; logged only.
  - New version found: teal **NEW** badge (not on the first run with the monitor: that run is the baseline). Last change within 7 days: blue **UPDATED mm-dd** badge (hover = what changed).
  - Version panel, section **Manifest monitor**: first seen date and the log (date, kind, status at that time, what changed, e.g. `collateral dft_spec revision: 45 -> 47`, `DRC: 50% -> 100%`).
  - A version whose manifest is not found any more (removed, or the read failed) is listed in Needs attention as NOT FOUND with the date; it is logged "found again" when it comes back. The run log prints `N manifest change(s) since the last run`.
- **Not yet** (next steps of the deck): SoC selections (ADD TO SOCTAG registry) and the update queue (same-line updates / new-line migrations of pinned versions), notification e-mail / Teams of a request and of a new PUBLIC version, reading the results from RiDE / RxAUTO instead of the manifest, library / node progress per node.
- Files: `ip_dev.py` (manifest reader + rules) and `templates/ip_dev_template.html` must be next to the script. Needs a re-run of the summary script and a restart of the dashboard server (new routes `GET /api/ipdev/approvals`, `POST /api/ipdev/approval`).

## 3DS change page: one row per 3DS item, its change history and its Redmine tickets (one per ECR#)
- **One row per 3DS item** (requirement / comment / chapter that changed at least once): columns Last change, Specification, Type, Section, Name, Title, **Revision**, **Maturity**, Change + What changed (the LAST change), **Changes** (how many; the tooltip gives the kinds), Who, **Ticket**, **ECR#**, **Status**, Open. The cards add "Items changed", "With a ticket", "Requirements without ticket"; the charts still count changes.
- **Same item** = the same id, else the same Name (the requirement id), else the same title, inside one specification - used everywhere: the change tracking (`_ds3_diff`: an item whose id changed is ONE `Updated` change `id changed: a -> b (same name)` and keeps its row and history; name / title pair only when exactly one old and one new item have it, so repeated titles like "Overview" are not paired; the parent chapter is compared through the same pairs), the tickets (page, server, script).
- **Revision / Maturity**: from the 3DS answer of the item (`revision`; `maturity` or the lifecycle `state`, e.g. `IN_WORK` shown as "In Work"); a change of them is a change of the item (`revision: A -> B`, `maturity: In Work -> Frozen`), from the second run with this version on (older snapshots do not have them). If the columns stay "-", run once with `--3ds_dump yes` and send the "3DS dump" lines (the key names).
- **Tickets: one per ECR#, so an item can have several.** Kept in `ds3_tickets.json` in the data folder (written by `redmine_dashboard_server.py`, shared by everyone; read by the summary script so the links / ECR# / status also show when the page is opened as a file). Ticket column = `#101 #205`, ECR# = `ECR0001, ECR0003` (given in the form when the dashboard created the ticket, else the `[ECR...]` of the ticket subject), Status = the status of each ticket (live from Redmine when the page is served by the dashboard server, else from the last run). An orange dot = a change of the item that is in NO ticket yet. **Chapters: no ticket, no status** ("n/a").
- **Click a row** = side panel: the item (revision, maturity, link to the full content), then
  - **Tickets**: one card per ticket (ECR#, status, subject, who linked / created it): **Add the N changes in no ticket to #... as a note** (pre-filled, editable; the changes are then marked "in ticket #..."), **Unlink** (the item loses the link to this ticket, the ticket is not changed; when the ticket came by name / title from another item, only this item is unlinked), and the ticket itself (description, history);
  - **Change history** of the item, newest first (date, change, what changed, revision, maturity, who; "In ticket" ✓ #... or the orange dot);
  - **Link an existing ticket / Link one more ticket** (`#12345`, checked in Redmine), **Create a ticket** (for another ECR# when the item has tickets already: refused only when the item has a ticket with the SAME ECR#). Form: Redmine project, tracker, assignee, then the template:
    - **Subject** (made from the fields, shown read-only): `[<Project>][<IP name>][02_01_Doc]_TS >> <Milestone> >> <IP name> >> [<ECR#>] <title>`. Project = the Redmine project name (can be shortened, remembered per project), IP name and milestone (list of the Release plan milestones, any text allowed) = your last ones, ECR# (`1` / `ecr1` / `ECR0001` all give `ECR0001`), title = the 3DS title (free text). All fields are needed.
    - **Description**: `h2. 3DS requirement` with the name / title / section / revision / maturity and a link to the item, the CONTENT of the requirement (read from the full content page and turned into Textile: paragraphs, lists, bold / italic, tables; pictures are not copied because they need the 3DS login), then the mandatory part `h2. Progress`, `h3. RTL` ([Input_spec_status] [Impl_spec] [RTL_release_info] [Impact_hier] [CTsim_target] [Map2TS_number] [RTL_PIC]) and `h3. How to verify` ([UT_vms] [UT_item_name] [UT_number_of_item] [UT_status] [CT_vms] [CT_item_name] [CT_number_of_item] [CT_status] [VER_PIC]). `[Map2TS_number]` is the requirement id = the Name column (`-` when the item has no name: fill it by hand); the other values are empty the first time, then the values of your last ticket (kept in your browser). The text can be edited, but a ticket whose description lost a header or a [tag] is refused (by the page and by the server); the subject must contain `[02_01_Doc]_TS >> `. The headers / tags are `DS3_TEMPLATE` in `redmine_dashboard_server.py`.
    - The ticket is created as the logged-in person; the changes of the item that were in no ticket are marked as in this one. Two people pressing Create for the same item and ECR# at the same time make one ticket.
- **Content changed -> journal note on the tickets, closed ones -> Feedback** (summary script, `--3ds_reopen yes` = default; `no` = never change a ticket): when the CONTENT (the requirement text) of a requirement / comment changed in THIS run, ONE update per ticket of the item:
  - **open** ticket: a journal note only, "The content of the 3DS requirement of this ticket changed (the status is not changed):" + the content changes (date, what changed, item, specification);
  - **closed** ticket (Redmine "is closed" statuses): the note "... changed after the ticket was closed: the dashboard set the status from Closed to Feedback." + the changes, AND the status **Feedback**, in the same journal entry;
  - **ended** ticket (Aborted / Stopped / Suspended / Rejected / Duplicated / Cancelled): **nothing**, no note, no status change.
  The changes are then marked "in ticket #..." (no orange dot). A change already in the ticket (added by a person with "Add ... as a note", or by an earlier run) is never posted again; a ticket shared by two items gets each change once. Only a content change reopens: a change of title, name, type, revision, maturity or place (moved), an id change, an added or removed item never does (they are still in the history and the orange dot). Made with the Redmine account of the script; the log says which tickets; a tracker workflow that does not allow Closed -> Feedback for that account gives a warning and the ticket stays closed.
- **Status column = a badge per ticket, in 3 classes:**
  - **open** (blue): any status that is not closed / ended. An open ticket whose due date is before today is **overdue**: red badge `In Progress · overdue (2026-11-30)`; the card "Overdue tickets" counts them.
  - **closed** (green): the Redmine "is closed" statuses (Closed, Approved&Closed ...). Only these are set to Feedback when the content changes.
  - **ended** (grey): **Aborted, Stopped, Suspended** (also Rejected, Duplicated, Cancelled). Ended is NOT closed: never overdue and never reopened. The list is `DS3_ENDED` (same in the summary script and the server).
- **Charts, in the look of the main page overview** (navy hero card, rounded cards, the navy / blue / teal palette of Summary.html; changes and tickets in the SAME charts):
  - **Hero (navy)**: requirements changed (that have a ticket or need one), the ring = % of them with a ticket, "n with a ticket", "n changes in no ticket", "n overdue"; like the hero of the main page: **▲ +n pts / ▼ −n pts vs <date>** = the % with a ticket compared with the run one week ago, and a **trend line** of that % (last 30 run days). The trend comes from `ds3_history.json` (data folder, one point per day and specification, 400 days; it starts with the first run after this version).
  - **Counting the same way everywhere** (replaces the wording above): **requirements** = requirements and comments; chapters need no ticket and are not counted (the hero says "n chapters: no ticket needed"). The ring and the tiles "Requirements with a ticket" / "Requirements without ticket" count requirements (with + without = the hero number). "Changes not noted in a ticket" (tile and hero, was "changes in no ticket") counts CHANGES not added to a ticket as a note yet (the orange dots), so a requirement can have a ticket and still have changes not noted. The ring is coloured: green at 80% or more, amber from 50%, red below. A line under the tiles gives these definitions; hovering a tile explains it.
  - **The Specification filter drives the hero, the week chart and the two donuts**: opened from a Summary line (`#spec=X5Lv2_SRD`) they show ONLY that specification (its name in the hero title; "0" / "Nothing to show yet" when it has no change); with no filter they show all. The "Requirements with a ticket" list and the per-specification chart always show every specification (to compare them). Before this, the hero and charts always counted every specification, so a specification without change showed the numbers of the others.
  - **Changes and tickets per week** (last 12 weeks): TWO bars per week, left = the changes by kind (Added navy, Updated blue, Moved teal, Removed violet), right = the tickets linked / created that week (date of the link in `ds3_tickets.json`) by their state now (Open light blue, Overdue red, Closed green, Ended grey). Click a part = filter the table by that kind / state.
  - **Kind of change** donut and **Tickets by state** donut (Open, Overdue, Closed, Ended, Status unknown, No ticket); click a slice = filter.
  - **Requirements with a ticket**: one line per specification (with a ticket / requirements, %, bar), like "Closed by hierarchy" of the main page; click = show that specification in the table.
  - **Changes and tickets per specification** (wide): the same two bars per specification (changes by kind / tickets by state + requirements with no ticket). Click a part = that specification AND that kind or state.
  - Counting: chapters are not counted for tickets; a removed requirement without ticket needs none; a ticket linked to two requirements counts twice (per week it counts once). The ticket filter shows next to the title of the wide chart ("× clear"; "Clear all filters" also removes it). All charts follow the live statuses when the page is served by the dashboard server (and after an edit in the panel).
- **Edit button on each ticket card** (when the page is served by the dashboard server): opens the SAME edit panel as the bug / summary pages (`templates/partials/ticket_panel.html`): status, priority, assignee, start / due date, % done, custom fields, notes, journals (quote / edit), attachments, watchers, relations, checklist, + My Tasks. Esc or × closes it and the 3DS panel is still there; the Status column and the cards are then read again from Redmine. A ticket linked after the page was made can be edited too.
- Server options: `--ds3_ticket_project` / `--ds3_ticket_tracker` = the defaults of the form (else `--ip_release_project` / `--ip_release_tracker`). API: `GET /api/ds3/tickets` (links + statuses), `GET /api/ds3/meta`, `POST /api/ds3/ticket` (`action` = create / link / unlink / note; `tid` for unlink / note; `ecr` for create).
- Needs a re-run of the summary script (new page) and a restart of the dashboard server (new routes). The old ticket links of `ds3_tickets.json` keep working.

## Hierarchy field with several values (bug sheets)
- A hierarchy custom field (SHURA / X5Hv2 / Hierarchical name) can hold SEVERAL values (a multi-select list, joined with ", "). Before, `master_hierarchy` returned the hierarchy of the FIRST value that the master list knew (as a module name or synthesis group), so a ticket with `u7808hshura000, u7800hrcarx5h000_top_nmain, ..._topn_dft_grp, ...` got ONE hierarchy. Now every value (split at `,` `;` or a new line) goes through `field_hierarchy` and the ticket belongs to ALL the hierarchies found (listed under each, like multi-hierarchy IP release tickets); a value the master list does not know is dropped when other values are known and appears as a note (the info mark of the Hierarchy cell).
- The log prints, for the first 30 tickets whose hierarchy field has several values, how each value was classified: `--> #349279: hierarchy field values -> u7808hshura000 => X; u7800hrcarx5h000_topn_dft_grp => Y; ...` (UNKNOWN = the master list does not know that value as a module name, synthesis group, or a hierarchy word).

## Multi-IP IP release tickets (new format) in --ip_release_sum
- **Format:** one plain Textile table, one row per BOM file, SORTED BY HIERARCHY; header cells (any order) `Hierarchy | IP Name | IP Release No. | BOM file | BOM file path | IP TOP RTL name | BOM file revision | DFT spec file (revision) | Updates | Design bugs fixed | Design bugs open | UT verification | Designer`. `Updates` = the YES items as a list (RTL, IO, BBOX, Port list, META FLOP, DRC, SDC, TMR, Filelist, DFT spec, MASTER_TIMING (SDC), SYN_CONSTRAINTS, MASTER_LAYOUT) or `None`. Subject: `IP release for <project> >> <IP names>`. The old key / value format stays supported. Example: `IP_Release_Template_Example.textile.txt`.
- **Reading** (`ip_release_table`): header names find the table (works with or without Textile styles: cell attributes, spans, bold, links are stripped, `_tx_cell`); the hierarchies of the ticket come from the BOM file names (modules of the master list) or the Hierarchy column; the ticket is listed under every hierarchy; the subject does not narrow them. Field "Hierarchy check (lead grabbed)" shows `CMN: ticked, DDR: not yet` on the IP release page.
- **Released = the checklist item of the hierarchy is ticked** (RedmineUP Checklists plugin, `include=checklists`): one item per hierarchy named `<HIERARCHY>: ...` (the text before the first colon is the hierarchy). A BOM file counts as officially released when the item of its hierarchy is ticked; the ticket status does not matter; un-ticking makes it not released again at the next run; an item that is missing counts as not ticked. Only the ticked / not yet state is known (no name). Without any checklist (plugin not answering / no items) the ticket falls back to the old rule (status Closed / Approved&Closed). The release number, designer, updates and bugs of the panel come from the row of that BOM file.

## Create IP release tickets from the BOM page
- **BOM page, IPs table:** a new first column **Select** (a tick box per IP that has an IP BOM; the header box ticks / unticks every IP that passes the filters, across all pages). Filter the table (hierarchy, status ... "not released") and tick the BOM files of one release; the top bar shows **Create IP release ticket (N)** and "clear selection".
- **The form** (side panel): Project and Tracker (lists read from Redmine with your login; defaults from the server options `--ip_release_project` / `--ip_release_tracker`), the name used in the subject (`IP release for <name> >> <IP names>`, preview shown), the selected BOM files sorted by hierarchy with the **IP Name** (required, "apply to all" button) and **IP TOP RTL name** to type, then per IP name: **IP release no.** (required), designer (default = you), the **Updates** tick boxes (RTL, IO, BBOX, Port list, META FLOP, DRC, SDC, TMR, Filelist, DFT spec, MASTER_TIMING (SDC), SYN_CONSTRAINTS, MASTER_LAYOUT), design bugs fixed / open and UT verification; and the checklist preview (one item per hierarchy: `<HIER>: lead (<name>) has grabbed this release`, the lead from the master module list). Hierarchy, BOM file, path, revision (the file latest revision) and the DFT spec file come from the page.
- **The server** (`redmine_dashboard_server.py`, `GET /api/ip_release/meta`, `POST /api/ip_release`): builds the subject, the description (Textile: one plain table, one row per BOM file sorted by hierarchy, the format read by `--ip_release_sum`) and creates the ticket with the LOGGED-IN person login (Redmine decides the permissions), then the checklist items (first as `checklists_attributes` of the new ticket, checked with `include=checklists`, the missing ones added with `POST /issues/<id>/checklists.json`). The answer names the ticket and how many checklist items exist; if the plugin refuses them the items to add by hand are listed. Needs the page to be opened from the dashboard server address (same origin) and the browser login of that server.
- **Project and tracker are chosen in the form** (both required, first entry "-- choose ... --"): a filter box narrows the project list; the server options `--ip_release_project` / `--ip_release_tracker` and your last choice (kept in the browser) are only PRE-selected. The server options are optional.
- **Hierarchy / function team classification of ANY sheet:** a sheet named in `--bug_sum` is processed like a normal `--sheet` sheet PLUS the hierarchy classification (hierarchy custom field -> Module/IP name -> subject; every value of a multi-value field) and the hierarchy / function team views; `--ip_release_sum` does it from the BOM of release tickets (and the multi-IP table); `--jira_sum` with `--jira_hier yes` for Jira. A sheet only in `--sheet` has no classification.
- **`--sheet_w_classification "A; B"`:** sheets of ANY Redmine tickets that are summarised like `--sheet` sheets AND classified by hierarchy / function team with the bug rules (hierarchy custom field -> Module/IP name -> subject, every value of a multi-value field), but kept apart from the bug and IP release data: the page is called "Classified Report" (bug sheets: "Bug Analysis Report", IP release sheets: "IP Release Report"), the My_Task entries made from it are of type Redmine (not Bug), and the sheet has its own group in the Summary. A sheet named in both `--bug_sum` and `--sheet_w_classification` stays a bug sheet. Custom field columns: `--bug_fields`.
- **`--sheet_w_classification` pages are LIGHT:** the table has only the core columns (Project, ID, Tracker, Subject, Review, Status, Hierarchy, % Done, Priority, Assigned To, Start / Due Date) + the IP Modules / Function Team fields when known; no Redmine custom field columns and no Columns button (`--bug_fields` does not apply). Everything else of the bug page stays: filters, search, copy / CSV export, review marks, side panel with editing, manual hierarchy.
- **Views per sub-group:** when a Configuration sheet has a `Name` column (sub-groups), the views By function team, By assignee and Flat list list their rows UNDER THE SUB-GROUP HEADERS (like By hierarchy) and have their own page sets per sub-group (`..._TEAM_<team>__<Name>`, `..._ASG<n>_<who>__<Name>`, `..._ALL__<Name>`); the flat list also links "open the flat table of this group" in each header. The whole-sheet flat page stays. Without Names nothing changes.
- **The create button is always in view:** the selection bar is fixed at the bottom left of the BOM page (it stays when scrolling): "N BOM files ticked", a large orange-red pulsing button "Create IP release ticket" and "clear selection"; it appears as soon as one IP is ticked.
- **New Yes/No items in the ticket form:** the "Updates (YES)" list (RTL, IO, BBOX, Port list, META FLOP, DRC, SDC, TMR, Filelist, DFT spec, MASTER_TIMING (SDC), SYN_CONSTRAINTS, MASTER_LAYOUT) is no longer fixed: under it, a box "a new Yes/No item" + "+ add item" adds an item, ticked for that IP and offered for the other IPs of the form. The item names must not contain `, ; / |` (replaced by a space), 40 characters at most. When the ticket is created the new items are stored by the server (`ip_release_flags.json` in the data folder) and offered to EVERYBODY in the next form. They are written in the "Updates" cell like the standard ones (a list of the YES items) and read back as updates.
- **Review notes in the exports:** Copy and Export CSV of the ticket pages add the columns **Review note** and **Reviewed on** right after the Review column (when that column is shown); the note is the one the person who exports typed (or the static snapshot when the page is not served by the dashboard server).
- **Standard Yes/No items of the ticket form** (server constant `IP_FLAGS`): RTL, IO, BBOX, Port list, META FLOP, DRC, SDC, TMR, Filelist, DFT spec, **MASTER_TIMING (SDC)**, **SYN_CONSTRAINTS**, **MASTER_LAYOUT** (+ the items users added).
- **Reviews of other people are visible:** the status New / Updated / Reviewed stays PERSONAL (it is "changed since I reviewed it"), but every Review cell now shows a small badge with the number of other people who reviewed the CURRENT version of the ticket (grey = only older versions were reviewed); its tooltip lists each reviewer, when, whether it was the current or an older version, and their review note. `GET /api/review` returns `others` for it. Copy / Export CSV add the column **Reviewed by others** (reviewer (date): note) after Review note and Reviewed on.
- **Review notes are merged for everybody:** the notes of ALL reviewers of a ticket (yours and the others') are listed together, newest first, each with its author, date and whether it was the current or an older version: in the tooltip of the Review badge (the badge is marked as having a note when anybody left one), in the popup that opens on click ("Notes of the other reviewers" above your own editable note), and in the exports (column "Review notes (all reviewers)" = `You (date): ...; alice (date): ...`, then "Reviewed on" = yours, "Reviewed by others" = who and when). Every person still edits only their own note.

## IP release ticket form: editable fields, duplicate checklist fix

- **Duplicate checklist item (fixed, server):** the items were sent with the new ticket and then added a second time when the server could not read the list back. Now the server reads the list and adds only items that are really missing; if the plugin does not return the list, nothing is added twice. An already duplicated item on an old ticket must be deleted by hand in Redmine. Restart `run_dashboard_server.csh` to get the fix.
- **Editable form (BOM page, after re-running the summary script):** Hierarchy, BOM path and Revision of every row can be edited, a row can be removed (cross), and the checklist can be edited (change text, delete, "+ add an item", "back to the default items"). The edited list is sent as `checklist` and replaces the default one. A warning is shown when a hierarchy has no item starting with `<HIER>:` (the lead could not release it by ticking).

## IP release ticket form: assignee

- New field **Assignee** in the form (BOM page). The list shows the members (people and groups) of the chosen project and is loaded when the project changes (server endpoint `GET /api/ip_release/members?project=<id>`, uses `/projects/<id>/memberships.json` with your own login). The last choice per project is remembered in the browser. "-- not assigned --" leaves the assignee to Redmine (project default or nobody).
- The value is sent as `assigned_to_id`; Redmine refuses it if the person cannot be assigned tickets in that project and the form shows Redmine's message. If your account may not see the memberships, the list is empty and a note says so.
- Needs a restart of `run_dashboard_server.csh` and a re-run of the summary script.

## IP release ticket: assignee = hierarchy lead, leads as watchers

- Lead table: `hier_leaders.txt` (from X5Lv2_Hierarchy_Leader.xlsx; the server cannot read SharePoint, so edit the text file when a lead changes). Line format `02_VIO | first.last@renesas.com` (several e-mails separated by `/`). Put it in the DATA_DIR (a copy next to the server script is used when there is none there). Hierarchy names are matched without number, `_`, `-` and case (`12_HSC_UCI` = `HSCUCI`). `13_PER_STORAGE` has no e-mail in the sheet: no lead is added for it.
- Form: Assignee default is "Hierarchy lead (automatic)" = the first e-mail of the first hierarchy of the ticket (sorted); the tick box "add all hierarchy leads as watchers" (default on) adds every e-mail of every hierarchy in the ticket. You can still pick a project member or "not assigned".
- E-mail -> Redmine user: 1) `redmine_email_data.json`, 2) `/users.json?name=` (works for administrators only), 3) the project member whose name has the first and last name of the e-mail (only if exactly one fits). Leads that cannot be found, or who are not project members, are listed in the green/red message after creation. If Redmine refuses assignee/watchers the ticket is still created without them.
- Restart the dashboard server and re-run the summary script.

## Custom field "Hierarchy Name of X5Lv2" (id 219)

- Used like the SHURA (208) and X5Hv2 (186) fields: `BUG_HIER_FIELD_IDS = [219, 208, 186, 115]` (the first field with a value wins), and shown by default in the bug / IP release tables (`BUG_DEFAULT_FIELD_IDS`). It is also a "hierarchy field present" marker: a ticket with this field empty stays UNKNOWN (proposals from the subject / Module-IP name are only shown).
- The values may be numbered like the lead sheet (`05_GPC`, `12_HSC_UCI`, `Wave6`): the leading number is dropped and the name is compared with the known 1st hierarchies ignoring `_`, `-` and case. A multi-select field is handled as before (every value is classified, the ticket is listed under each).
- Not changed: the ticket creation does not fill this field yet (I need the list values, see the message).

## DFT spec summary: DFTSPEC taken out of an IP BOM without a release ticket

- Nothing is reported: no Change Points line, no amber "Not released yet" text, no journal note. The row of that IP **stays** in the table exactly as the last official release has it (BOM revision and DFT spec revision of that release). Before this fix the row disappeared from the table at the next run (no DFTSPEC in the current IP BOM and no ticket), which looked like a removal.
- When a release ticket is issued (open) the row shows the amber "taken out now" text; when the release is closed the row turns red "removed" and the journal reports it.

## New format of hierarchy BOM / project BOM (`!Section1 List of BOMs`, 3rd column IP_BOM / SOC_BOM)

```
!Section1 List of BOMs
u7800hufs000top0   41854  IP_BOM
u7797hrscpe0top0   347    SOC_BOM
```
- `parse_list_bom` skips the `!...` line and `#` comments; the 3rd column is read as the BOM type (`IP_BOM` = the IP BOM is in the IP SVN, `SOC_BOM` = in the SOC SVN). The old 3rd column (hierarchy name) is still accepted as "extra" text, so it no longer reports every line as "Wrong hierarchy".
- Checks on a hierarchy BOM (tags in the Status column / panel, all red): **Wrong format** (first non-empty line is not `!Section1 List of BOMs`, case and spacing ignored), **Wrong BOM type** (type differs from where the IP BOM lives: IP SVN -> IP_BOM, SOC SVN -> SOC_BOM), **No BOM type** (entry without the 3rd column). Project BOM: only the first-line check (status `WRONG FORMAT ...`).
- **Recommended BOM** (the "Recommended" link of the hierarchy table, and the project BOM one): the file text now starts with `!Section1 List of BOMs`, every entry is `name  revision  IP_BOM|SOC_BOM`, revisions raised to the IP BOM revision, missing IPs added, IPs that are not of the hierarchy removed (shown as a comment). New change kinds in its list: `TYPE name: old -> new`, `FORMAT: first line must be ...`. Hierarchy BOMs listed in the project BOM are typed `SOC_BOM`.
- The project BOM lists hierarchy BOMs only (never IP names): an IP name there is reported as EXTRA.

## BOM rules (top / subsys BoM = .bom, IP BoM = .csh) - replaces the "!Section1 List of BOMs" note above

- **Two kinds:** top / subsys BoM (`.bom`) lists other BoMs and/or files; an IP BoM (`.csh`) lists files only (no sections).
- **Sections of a `.bom`** (hierarchy BOM, project BOM): `!Section1 List_of_BoMs` lines `<name> <rev> <type>`; `!Section2 List_of_Direct_paths` lines `<path> -r <rev>`. Every line must be under one of these headers (the first line must be a header); other sections are an error. Spaces / `_` / case of the title are ignored, so `!Section1 List of BOMs` is accepted too.
- **Types (3rd column):** `SOC_BOM` = `.bom` in trunk/VNET/SOC_BOM (top / subsys); `IP_BOM` = `.csh` in trunk_IP/VNET/IP_BOM (IP); `SOC_IP_BOM` = `.csh` in trunk/VNET/SOC_BOM (IP kept with the SoC BoMs).
- **Checks of a hierarchy BOM** (red tags): *Wrong format* (a line above any header, or an unknown section), *Wrong BOM type* (an IP of the master list must be `IP_BOM` when its IP BOM is in the IP SVN, `SOC_IP_BOM` when it is in the SOC SVN), *No BOM type*. An entry of type `SOC_BOM` that is not an IP of the hierarchy is another .bom (subsystem): it is NOT an extra entry and the recommended BOM keeps it. Section 2 lines are not IPs: they are never reported as extra and the recommended BOM keeps them as `!Section2 List_of_Direct_paths`.
- **Project BOM:** only the layout is checked; its entries are hierarchy BOMs (`SOC_BOM`).
- **Recommended BOM** writes `!Section1 List_of_BoMs`, then `name  rev  type` (IP in the SOC SVN = `SOC_IP_BOM`, no longer `SOC_BOM`).
- The earlier example with IPs of the SOC SVN marked `SOC_BOM` is therefore reported as "Wrong BOM type" (it must be `SOC_IP_BOM`), unless the entry is really a sub-hierarchy `.bom`.

## Recommended hier BOM: second version "Official releases only"

- The panel of the "Recommended" link of a hierarchy BOM has two versions (switch at the top): **Latest IP BOM revisions** (as before: every IP at the newest revision of its IP BOM, released or not) and **Official releases only**: every IP at the revision of its LAST OFFICIAL release (IP release ticket Closed / Approved&Closed; for the multi-IP ticket format the ticked hierarchy item). A listed revision that is newer than the last official release is lowered to it (note "UPDATE ... a newer, unreleased revision is listed"); an IP without any official release keeps its listed revision (note "WAIT ... no official release yet") and a missing one is not added. Each version has its own change list, Copy and Download.
- The project BOM recommendation is unchanged (it points to hierarchy BOM revisions in SVN).
- Not changed: the count shown in the hierarchy table cell ("N changes") is the latest-revisions version.

## Column filters: no need to untick "Select all" first

- The column filter of the ticket tables (`templates/partials/multi_filter.html`), My_Task.html and Release_Plan.html opened with every value ticked, so you had to untick "(Select all)" before choosing a value. Now a column without a filter opens with NOTHING ticked: tick the value(s) you want and press OK. OK with nothing ticked (or everything ticked) = no filter. "(Select all)" is still there for the opposite case (select all, then untick the values you want to exclude); with text in the search box it ticks / unticks only the values found.
- The BOM, DFT spec, 3DS and class pages (list with "Select all / Clear" links) already worked this way: nothing ticked = no filter, each tick filters at once.
- The generated ticket pages need a re-run of the summary script (the filter is part of the page template); My_Task.html / Release_Plan.html are used as they are.

## Column filters: ONE behaviour everywhere (type / tick, then OK)

Replaces the note above. Every column filter list of the dashboard now works the same way, Excel style:
- Open the list under the column header: nothing is ticked when the column has no filter; nothing is filtered until you press **OK**.
- Tick values, and / or type in the search box (the list narrows). "Select all" ticks all the values listed (with text in the search box: only those found), "Clear" unticks them.
- **Type a value and nothing ticked, then OK (or Enter)** = filter on all the values found by the typed text.
- OK with nothing ticked = no filter. **Cancel**, Esc or a click outside closes the list and drops what was ticked (the filter stays as it was).
- Pages: ticket / bug / IP release pages (`templates/partials/multi_filter.html`), My_Task.html, Release_Plan.html, BOM page, DFT spec page, 3DS change page, Tickets / classified report page. The old "ticks apply at once" lists (BOM, DFT, 3DS, Tickets pages) now have OK / Cancel buttons. The generated pages need a re-run of the summary script.

## Checklist item names: `05_GPC` = `GPC`

The hierarchy at the start of a checklist item (text before the first `:`) is compared without a leading number, case, spaces, `_` and `-`. So `05_GPC: ...`, `GPC: ...` and `5 gpc: ...` all count for hierarchy GPC (release check, "Hierarchy check" field, and the "No checklist item starts with ..." warning in the ticket form). Code: `hier_key()` / `chk_done()` in the generator, `rfHk()` in the form. Not run (no Python on this PC).

## Trace tag (SOC RTL version) of a release

The IP release ticket has a **Trace tag** = the SOC RTL version the IP was released against. It is read from the field "Trace tag" of the description table, else from the Redmine custom field named "Trace tag".

- **BOM page, table IPs:** new column **Trace tag (SOC RTL)** = the tag of the newest official release ticket of the IP (with the ticket link); when only a ticket in progress has one, it is shown with "not closed yet". The IP panel shows it too, and each release ticket block lists its own tag
- **Recommended hier BOM (both the latest and the official-only one):** every IP line gets a comment `# Trace tag (SOC RTL): <tag> [release #<id>]` for the ticket whose BOM revision is the one written on that line (nothing when that revision has no ticket or the ticket has no tag). The comment is ignored by the BOM parser
- Not run (no Python on this PC). The generator needs a re-run

### Trace tag: latest in the tables, history in the panels (replaces the "not closed yet" fallback of the IPs column)

- **Latest Trace tag (SOC RTL)** = the tag of the newest (highest ticket number) OFFICIAL (Closed / Approved&Closed) IP release ticket that has a tag. Tickets not closed never count
- **IPs table:** latest tag of that IP. **Hier BOM table:** new column "Latest Trace tag (SOC RTL)" = the latest over all IPs of the hierarchy (the IP name is shown next to it)
- **Panels** (click an IP or a hierarchy): "Trace tag (SOC RTL) history" = every release ticket with a tag (hier panel: with the IP), newest first, with BOM revision and closed / not closed yet
- The recommended hier BOM comments are unchanged (the tag of the ticket whose revision is on that line)
- "Newest" is decided by the ticket number, not by comparing tag texts

## SOCTAG and 1st hier lead (replaces the "Trace tag" wording above)

- **SOCTAG** = the SOC RTL version of an IP release ticket, format `SOCRTL_x.y.z` (e.g. `SOCRTL_0.1.0`). Read from the field "SOCTAG" / "Trace tag" in the description table, else from the Redmine custom field of that name; the first `SOCRTL_x.y.z` found in the value is used, any other value is shown with a red "format?" badge
- **Position:** IPs table: right after "IP BOM revision". Hier BOM table: right after "Revision" ("SOCTAG (latest)" = newest official ticket with a tag over all IPs of the hierarchy, IP name shown). Both panels list the latest SOCTAG and the SOCTAG history
- **Change log of an IP BOM:** new column SOCTAG next to Revisions (the tag of the release ticket that covers that revision). **Hier BOM change log and clean / dirty history:** column SOCTAG next to Revisions = the latest SOCTAG of the hierarchy (project BOM: of all IPs) recorded when that period was last updated, so it is empty for periods recorded before this feature and a revision shows the tag that was latest at the last run in which it was current
- Recommended hier BOM comments: `# SOCTAG: <tag> [release #<id>]`
- **Hier lead** (1st lead = first e-mail of the hierarchy in `hier_leaders.txt`, same file as the ticket creation; the name is made from the e-mail, mailto link): new column after Hierarchy in the project BOM, hier BOM, IPs and IP quality tables; also in the IP and hier panels. The file is read from the folder the script runs in, else next to the script
- Not run (no Python on this PC). Re-run the summary script

## Rejected releases, change points, revision switcher (BOM page and IP release pages)

- **Rejected release (special case):** an IP release ticket with status Aborted / Stopped (also Rejected / Cancelled) means the 1st hier lead refused the release. It is never official (even if checklist items were ticked), never "release in progress", and never counts as a release. It is recorded: in the IP panel ("N rejected" note, the ticket card with a red "rejected (aborted / stopped)" badge), in the change log (a row whose revision was refused shows "rejected (aborted / stopped)" with the ticket link) and in the SOCTAG history (state "rejected"). Code: `REJECTED_STATUS`, key `rejected` of the release tickets, `x['rel']['nrej']`
- **Change log of the IP BOM:** new column **Change points** = the YES flags of the release ticket (IP RTL, IO ...), its design updates text and bugs fixed / open; without a ticket the file counts (added / removed / changed). A release **in progress** now shows its ticket (link, status), SOCTAG and change points in the row, like a closed one
- **IPs table:** a switcher above the table chooses what the column "IP BOM revision" shows: **latest** (revision in SVN with its release state) or **last official** (revision of the newest closed release ticket, with the ticket). The column title says which one is shown
- **Hier BOM table:** "Revision (latest in SVN)" and the new column **Revision accepted (in project BOM)** = the revision of the hier BOM listed in the project BOM
- **IP release summary (Summary.html):** new column **Rejected** per hierarchy (a link opens the list of the rejected tickets; they are also counted in Close). Not in the Overview cards
- **IP release pages (tickets of a hierarchy):** new columns **BOM Revision** (r-numbers of the BOM files of the ticket) and **SOCTAG** next to the IP release number; the **YES / NO** cells are coloured (amber YES, green NO) and the **Status** is a coloured badge per status (New blue, In Progress amber, Resolved / Feedback violet, Closed green, Approved&Closed dark green, Aborted / Stopped / Rejected red)
- Not run (no Python on this PC). Re-run the summary script

### IP release pages: column "Revision in hier BOM" (accepted)

New column right after "BOM Revision" on the IP release ticket tables: the revision of the ticket's IP BOM as LISTED in the hier BOM. `r1079` = the hier BOM lists the IP at (or above) the revision of the ticket = accepted into the hierarchy; `r1050 (older than the ticket r1079: not accepted yet)`; `not in hier BOM`; `HEAD`. A ticket with several IPs gets one line `ip: value` per IP. It needs the BOM data of the same run (a BOM sheet / project BOM configured), otherwise the column is not added. Code: `_rev_in_hier()` and `build_bug_table()`. Not run (no Python on this PC).

## Charts (BOM, DFT spec and 3DS pages)

- The amCharts logo is hidden on every page: `root._logo.dispose()` plus the CSS rule in `templates/partials/theme.css` (pages written through `with_theme`)
- Donut: labels of slices under 5% are hidden (they overlapped, e.g. "Revision mismatch" / "Older than IP BOM"); a legend under the donut lists every status, hover a slice for its number
- BOM page: the summary cards (Hierarchies ... Common files) are on ONE row (equal width, scrolls sideways on a narrow window)
- Not run (no Python on this PC)

## Edit a BOM file and commit it to SVN from the dashboard (BOM page)

- **Where:** "Edit" next to the IP BOM (IP panel) and next to the hierarchy BOM (hier panel), "Edit & commit to SVN" in the heading of the project BOM, and a button in the Recommended BOM panel. All kinds are editable: project BOM, hier BOM (.bom) and IP BOM (.csh)
- **How:** the box loads the current file from SVN (with its revision), you edit the text in the box, optionally fill in the recommended BOM (latest, or official releases only: hier BOM and project BOM), write a commit message and press **Commit to SVN** (a confirmation asks first). The dashboard server runs `svn commit` on its machine **with your own login** (the commit is in your name, SVN checks your rights). The password is passed through stdin, never on a command line, and is not stored
- **Safe by design:** refused when the file changed in SVN after you opened it (reopen the box); refused when nothing changed; a .bom file must start with `!Section1 ...` / `!Section2 ...`; the line ending style of the file is kept; nothing is committed without your click. Every commit is logged in the server console (user, file, revision)
- **Needs:** the `svn` client (1.10 or newer, for `--password-from-stdin`) on the machine that runs `run_dashboard_server.csh`. For a self-signed https certificate start the server with the environment variable `DASHBOARD_SVN_TRUST_CERT=1`. Editing is limited to the SVN address prefixes listed in `bom_edit_allowed.txt` (next to the server or in the data folder; without a prefix only the Redmine host is allowed): list the SOC and IP SVN addresses there, otherwise the box says why it refuses
- The pages show the new revision after the next run of the summary script. Not run (no Python / svn on this PC)

### IP release pages: column order and highlighted columns

After the function name (IP Modules / Function Team) the description-table columns come in this order: **IP name, IP designer name, IP designer e-mail** (now shown by default), then **IP release (version), BOM version / revision, Revision in hier BOM, SOCTAG** - these last four have a teal header and a light green bold cell so they stand out. All other fields follow as before. Not run (no Python on this PC).

## Rejected tickets in every view, and "Add to hier BOM"

- **Rejected (Aborted / Stopped / Rejected / Cancelled) everywhere:** every hierarchy sheet (bug, IP release, classified) now has the **Rejected** column in the by-hierarchy, by-function-team and by-assignee tables (a number that opens the list of the rejected tickets), the flat list marks them with a red "rejected" badge, the grey sub-group headers show "N rejected" next to the ticket count, and the group label (card header) of the Summary page has a red dashed **N Rejected** pill (tickets counted once). They stay counted in Close. Ordinary sheets (parent ticket -> sub-tickets rows) do not have this column or pill
- **Add to hier BOM (IP release pages):** tick release tickets (check boxes, "Select visible" works too): a dark bar at the bottom left shows "N release ticket(s) ticked" with the blue **+ Add to hier BOM** button. The side panel lists, per hierarchy BOM, the IPs of the tickets with the release revision, the SOCTAG, the revision in the hier BOM now and the action (add / update / already / hier BOM has a newer revision). Accepted tickets (hierarchy checklist item ticked, or Closed / Approved&Closed) that need a change are pre-ticked; others are not. **Preview & edit the hier BOM** reads the file from SVN, changes the revision of the listed IPs (or adds the others at the end of Section 1, with type IP_BOM / SOC_IP_BOM and a `# SOCTAG: ... [release #id]` comment), lets you edit the text and commit it to SVN **in your name** with a commit message (same server calls and safeguards as "Edit & commit to SVN" of the BOM page; the address must be in `bom_edit_allowed.txt`). Needs the dashboard server and the BOM data of the same run. Not run (no Python / svn on this PC)

### Highlighted columns: same font, and every revision / version / SOCTAG column

The teal header keeps the font of the other headers (and the cells the normal weight; only colours and borders differ). Every column of the ticket pages whose name has SOCTAG / Trace tag, revision, version, rev or release no. / number stands out (description-table fields and custom fields), not only the four fixed ones. Not run (no Python on this PC).

### The highlight now applies to EVERY table

`templates/partials/hl_cols.html` (script) + `theme.css` (colours): in every generated page (BOM, DFT spec, 3DS, Tickets, Summary, Overview, My Task, Release Plan, ticket pages and the tables of the side panels such as the change log and the clean / dirty history) a column whose header has SOCTAG / Trace tag, revision, version, rev or release no. / number gets the teal header and light green cells. It runs at load, after each DataTables redraw and when a panel adds a table. The tickets table of the ticket pages keeps its own highlight (same look). To change the words, edit the `RX` regular expression in `hl_cols.html`. Not run (no Python on this PC).

### Coloured changes when editing a BOM

Both editors (Edit & commit to SVN on the BOM page, Add to hier BOM on the IP release pages) show a **Changes** box above the text: green lines = added or new value (the part that changed is in bold), red lines = removed or old value, grey = two unchanged lines around each change, the rest folded ("... N unchanged line(s) ..."). It is a line-by-line comparison with the file in SVN and updates while you type. Not run (no Python on this PC).

### SVN revisions are links (BOM page)

Every SVN revision of the BOM page tables opens that revision of the file in SVN (`<file>?p=<revision>`; HEAD opens the file): project BOM table (both revision columns), hier BOM table (Revision, Revision accepted), IPs table (Revision in hier BOM; the IP BOM revision was already a link), IP BOM quality table (Listed revision, Last change in SVN), the change log revisions and the BOM revision of the SOCTAG history in the IP panel. Not yet links: the DFT spec revision in the IPs table, the DFT spec and 3DS pages, and the BOM Revision columns of the ticket pages. Not run (no Python on this PC).

### BOM page: top in the style of the Summary / Overview dashboard

Per project: the summary numbers are KPI cards with an icon tile (one row, white rounded cards, numbers in green / red; a problem count of 0 turns neutral), then a dark **hero card** (IPs fully OK, ring with the percentage, IPs with a problem, without release ticket / IP BOM) next to the "Status per hierarchy" chart, and the donut "Status of all IPs" next to "Checks passed per hierarchy" in rounded cards. All charts, clicks and tables are unchanged. Not run (no Python on this PC).

### Rejected pill on every group label

Every group label of the Summary page now has the red dashed "N Rejected" pill (grey "0 Rejected" when there is none), so the label pills line up. For the groups with hierarchy rows it counts the tickets once; for the other groups it counts their tickets with the status Aborted / Stopped / Rejected / Cancelled (from the tickets seen in the run). Not run (no Python on this PC).

Note: the dark card of the BOM page is called `bhero` (the class `hero` is repainted white by the dashboard theme, which made the text invisible).

BOM page KPI cards, new layout: the label on top (room for 3 lines, so every card has the same height), and the big number with its icon on ONE bottom row, so all numbers and icons line up across the cards. Not run (no Python on this PC).

## Sorting, hierarchies from the checklist, ticking the checklist

- **Sort (Summary page):** click a header of any group table or view table (by hierarchy / function team / assignee / flat list): **Progress** sorts by its percentage, the counts (Open, Closed, Overdue, Rejected, Total) by their number, the others as text; click again to reverse (arrow in the header). Rows stay inside their sub-group (Name) block
- **Hierarchies from the release checklist:** the checklist of an IP release ticket names the impacted hierarchies (one item per lead). A hierarchy in the checklist that the BOM files do not give (the master module list does not define all the hierarchies of an IP) is now ADDED to the classification of the ticket; its Hierarchy cell shows the warning (tooltip): "Also classified to ... please check the hierarchies of these IPs in the master list". Only checklist items that look like `<HIER>: ...` count (a known hierarchy of the master list, or a name without spaces before the colon)
- **Checklist in the ticket panel:** the side panel shows the **Checklist (n / m ticked)** of the ticket with check boxes; tick the item of your hierarchy to confirm that you grabbed the release: it is saved in Redmine in your name (REST of the Checklists plugin: `PUT /checklists/<id>.json`, else `checklists_attributes` of the ticket; Redmine checks the permission) and the list is read back, so the panel shows what really happened. Needs the dashboard server; the hierarchy / release state in the tables changes at the next run of the summary script
- Not run (no Python on this PC); the checklist REST calls depend on the version of the Checklists plugin (the panel says so when Redmine does not accept them)

### One way to read the hierarchy of a checklist item

The release check (ticked or not), the "Hierarchy check" field and the classification from the checklist all use the same extraction (`hier_of_item`): `05_GPC: lead ...`, `GPC lead ...`, `[GPC] ...`, `GPC - ...` or `HSC UCI: ...` all name GPC / HSC_UCI. A name is accepted when it is a hierarchy of the master module list or of `hier_leaders.txt` (13_PER_STORAGE has no lead e-mail but counts); an unknown name that stands alone before a colon is also taken (shown with the warning). Not run (no Python on this PC).

### Fixes: checklist of every ticket format, panel checklist, default order

- **Classification from the checklist now works for EVERY IP release ticket**, not only those with the multi-IP table: the checklist (items like `00_TOP`, `05_GPC`, `12_HSC_UCI`, with or without text after a colon) is read for every ticket, and its hierarchies are added to the classification whatever decided the first ones (BOM files, subject or the hierarchy custom field), with the warning on the Hierarchy cell. The field "Hierarchy check (lead grabbed)" is added to the ticket fields. The run log prints "hierarchies added from the checklist: [...]"
- **Checklist reading:** the ticket answer is tried first (`include=checklists`), then the list route of the plugin (`GET /issues/<id>/checklists.json`), by the summary script and by the dashboard server
- **Panel:** the checklist is shown (and tickable) in the ticket panel; when it cannot be read the panel says why ("Not available: ...")
- **Summary tables:** the by-hierarchy / function team / assignee tables open sorted by Progress, the most advanced (highest) first; click a header to change the order
- Not run (no Python on this PC)

Note: the function that normalises a hierarchy name is `hier_nkey()` (an older loop variable of the script is called `hier_key` and replaced the function: "'str' object is not callable").

## Release checklists and the BOM features (hierarchies named by the checklist)

A release ticket can name hierarchies that the master module list does not give for its IPs (the checklist, one item per impacted hierarchy). The (IP, hierarchy) pairs of these tickets (not rejected) are now used by the BOM features; the master list stays the source of truth for what an IP should be, so the warning "please add it to the master module list" stays.

- **Recommended hier BOM of H:** the IPs of other hierarchies whose release checklist names H are added to it (`ADD <ip> rNNN (named by the release checklist; not an IP of H in the master list: please add it there)`, the line comment says why). An IP that the hier BOM of H already lists for that reason is kept and updated, not removed. **Official releases only:** such an IP is taken at the revision of the release that **H accepted** = H ticked its own checklist item (not: the ticket is Closed); otherwise `WAIT <ip>: not yet accepted by H (its checklist item is not ticked)`
- **Hier BOM check:** an IP listed in the hier BOM of H because a release checklist names H is NOT an "Extra entry" any more (no error); the hier panel lists them under "IPs named by release checklists" (information + warning). The counts of the table (IPs, with / without release ticket ...) still come from the master list
- **Add to hier BOM (IP release pages):** for every IP of a ticket the panel also offers the other hierarchies named by the checklist (their hier BOM, the revision listed there now, a yellow "from checklist" badge); such a row is pre-ticked when that hierarchy ticked its item
- Not run (no Python on this PC)

### Add to hier BOM uses the LIVE state of the tickets

The accepted / not accepted state in the panel is read from Redmine when the panel opens (status and checklist of the ticked tickets, through the dashboard server): a hierarchy lead who ticks the checklist item, or a ticket set to Closed / Approved&Closed, can add the IPs to the hier BOM at once, without re-running the summary script. Accepted = the checklist item of that hierarchy is ticked (no checklist: the ticket is Closed / Approved&Closed); Aborted / Stopped never. When Redmine cannot be read the panel shows the state of the last run and says so. The tables and recommended BOMs of the pages still change at the next run. Not run (no Python on this PC).

### Common files: a folder and a path inside it

"Common files listed with different revisions" now also finds a **folder listed in one BOM and a file or sub-folder inside it listed in another (or the same) BOM with another revision**: e.g. `VNET/MASTER_RTL_IP/INTAPABRG -r 123` in one IP BOM and `VNET/MASTER_RTL_IP/INTAPABRG/file1 -r 125` in a third (the exact same path at two revisions was already found). One row per folder: the folder with its revisions and IPs, then the paths inside it with theirs (5 at most, "+N more"); status `MISMATCH (folder / path inside it)`; the IPs involved get the problem "MISMATCH" like before and the card "Common files, different revisions" counts the rows. HEAD against a number counts as different. Not run (no Python on this PC).

## BOM page: trend line in the top card
The dark card of the BOM page shows a trend line of "IPs fully OK" per day (like the open-ticket line of the Summary). One point per day per project is kept in bom_trend.json in the data folder (second run of a day replaces the point); the line appears after two runs on different days.

## Quick refresh after a commit (no re-run)
After "Commit to SVN" (BOM page editor or "Add to hier BOM") the server writes live_overrides.json (data folder): per hier BOM the revisions its Section 1 lists. GET /api/live returns it. "Add to hier BOM" panel and the column "Revision in hier BOM" use it at once; the next run of the summary script reads SVN afresh and drops the old entries. Charts, recommended BOMs and other people's changes still need a run. Ticket status/checklist were already read live.

## Quick refresh: tickets edited through the dashboard
An edit of a ticket (fields, status, checklist tick) in the dashboard is noted in live_overrides.json ("tickets"). The ticket pages (templates/partials/live_rows.html) re-read the status of those rows from Redmine on load, so everybody sees it after a reload. Group counts and charts change with the next run; entries older than a run are dropped by the script.

## IP release sum: tickets without SOCTAG
Hierarchy table of the --ip_release_sum sheets has a column "No SOCTAG" (amber pill, tooltip open/closed split) linking to a page of those tickets (<hier>_nosoctag_subticket_summary.html); sub-group labels show "N no SOCTAG". Rejected tickets (Aborted/Stopped/Rejected/Cancelled) are never counted. Missing = field SOCTAG / Trace tag empty (a wrong format is not counted as missing).

## Bad SOCTAG format, more views, aligned group bars
- Column "Bad SOCTAG" (red pill, own page <name>_badsoctag_subticket_summary.html) next to "No SOCTAG" in the hierarchy, function-team and assignee tables of the --ip_release_sum sheets; sub-group labels show "N bad SOCTAG". Rejected tickets are never counted.
- Every table (also ticketTable, BOM page, panels): a cell of a SOCTAG / Trace tag column that is not SOCRTL_x.y.z gets class badsoc (red, warning sign, tooltip) - done by partials/hl_cols.html at load / redraw.
- Summary group cards: the 3rd grid column (pills) has a fixed width (520px) and pills a fixed min-width, so the progress bars of all groups line up.

## Fixes: old-format release tickets, SOCTAG check
- Old key/value format (|BOM File Name|x.csh|, |BOM File version|r925|, |BOM file path|link|) was not read as a BOM file list: bom_file_kv() now fills ex["files"], so these tickets get BOM data (Add to hier BOM, Revision in hier BOM). IP lookup by file name also accepts a module the name ends with (_ip_for_stem).
- Bad SOCTAG check (hl_cols.html): composite BOM-page cells (tag + ticket link + IP name) are only bad when a SOCRTL_ word has the wrong format.

## Ticket panel: links and Back
A link to a ticket of the same page (e.g. #348250 in the description / table) opens in the panel and a "Back" button returns to the previous ticket; other links open in a new tab, so the panel is never lost. Closing the panel clears the history.

## BOM page panel: Back
The side panel of the BOM page keeps a history: a click on a link INSIDE the panel (IP, history, recommended BOM, list ...) adds a step and the panel shows "<- Back" to return to the previous view; a click on the page (table row, count) starts a new history; closing the panel clears it. The old "back to the list" link is only used when there is no history.

## Function team / assignee views: pills
Open / Close / OverDueDate cells of the other views are round pills like the hierarchy table (grey for 0); the count columns "No SOCTAG" / "Bad SOCTAG" are no longer treated as SOCTAG value columns (no red warning on every 0, no green column highlight).

## Teams: new report type iprelease (IP release status)
In the Notify sheet set `Report` = `iprelease` (also `ip release`, `ip_release`). The card shows number tiles (IP release tickets / Open / Closed / Overdue / Rejected / No SOCTAG / Bad SOCTAG), a banner (SOCTAG to fill / fix, overdue, or all good), then one coloured bar per hierarchy (closed / open / overdue) with the line "Open n . Overdue n . Rejected n . No SOCTAG n . Bad SOCTAG n" (non-zero values coloured). Columns: `Hierarchy`, `Team`, `Assignee` (filters, several values with ; or ,), `Sheet` (one of the --ip_release_sum sheets, default all), `Group by` = hierarchy | team | assignee (default: assignee if Assignee is filled, team if Team is filled, else hierarchy), `Max` = tickets listed under each bar that still need a SOCTAG (0 = bars only, default). Rejected tickets are counted on their own and never asked for a SOCTAG; the numbers are those of the hierarchy table of the dashboard (a ticket in several hierarchies is counted once in the tiles). `Min` counts tickets without / with a bad SOCTAG plus overdue ones; `Only on change` compares the state of the tickets. Frequency, Time, Webhook / Target work as for the other reports; try it with `--notify test`.

Teams iprelease card layout (v2): tiles in two rows (4 + 3); one aligned table: Group | bar | Closed | Open | Late | Rej. | No tag | Bad tag (fixed column widths, zeros shown as a grey dot, non-zero coloured) and a one-line legend.

Teams iprelease card (v3): the table is drawn with a fixed-width font, one text block per group (about 0.5 KB instead of 2.4 KB), so all hierarchies fit in the Teams size limit (about 40 groups); columns: Group, bar, Closed, Open, Late, Rej., NoTag, Bad.

Teams iprelease card (v4): ALL groups are always shown. Every known hierarchy is listed (also those without a ticket: all zero). When the table does not fit one card (about 26 KB) the ticket lists (Max) are shortened first; if that is not enough the card continues in further messages "(2/3)" posted right after the first one (1 s apart); nothing is dropped.

## Fix: checklist hierarchies and "Extra entries"
The BOM check of the hier BOMs ran before the IP release tickets were read, so chk_pairs() was empty (and cached empty): an IP named by a release checklist (e.g. u7808hbuscommon ticked for GPC) was reported as "not an IP of this hierarchy". chk_pairs() is no longer cached while empty and _recheck_chk_pairs() corrects the hier rows (extra list, "Extra entries" problem, status EXTRA / WRONG -> OK, info list hxl) once the tickets are known, before the release check and the page.

## Teams iprelease card: new look (v5)
Same report (`Report` = iprelease), styled like the sample card: header (icon, "SoC IP Release Status - date", scope, "51 / 142 Closed (36%)" in green), coloured status banner (warning / attention / good, markdown bold), two rows of four tiles (Tickets, Open, Closed, Rate / Overdue, Rejected, No SOCTAG, Bad SOCTAG), a table with one ColumnSet per group in fixed pixel columns (name, 8-block progress bar, done, open, late, rej, notag, bad; zeros as a grey dash), a TOTAL row, and the buttons. New optional column `Visible` = number of rows shown at first; the others sit behind the button "Show All N hierarchies" (Action.ToggleVisibility); empty = all rows. Cards are posted as compact UTF-8 JSON (about 1/3 smaller); when all groups still do not fit in one card (~26 KB) it continues in further messages (2/3) ... nothing is dropped. Buttons as on the other cards: "Open the dashboard" and (when the run has the BOM page) "Open the BOM page".

## Teams: HTTP 202 but no message
202 only means the Workflow accepted the request; if the card is not valid for Teams, or the flow fails afterwards, nothing is posted and the error is only in Teams > Workflows > the workflow > Run history. The script now prints "report <type>, card N bytes" and saves the card as notify_last_<rule name>.json in the data folder (paste it into https://adaptivecards.io/designer to see what is wrong). The post uses Content-Type application/json as before.

Teams iprelease: hierarchies WITHOUT any ticket are no longer added by default (the card is smaller, like the sample); Notify column `All hierarchies` = yes brings them back. Check the printed card size and the saved notify_last_<name>.json; leave `Max` empty for the clean table.

## Teams: RequestEntityTooLarge (413) in the step "Post card"
The workflow carries the card as a string, so every double quote counts twice: the 26.9 KB card of the iprelease report counted about 32.4 KB (limit about 28 KB) and the step "Post card" failed with RequestEntityTooLarge although the webhook answered 202. The iprelease card is now measured the same way (_card_len = bytes + number of quotes, limit 26000); what does not fit goes to a continuation message (2/2). The log line shows both sizes. The digest and BOM cards were already measured with a larger (escaped) JSON text.

## Teams iprelease card: look of the sample (v6)
Rows are now 3 columns: [coloured dot (worst quarter red, then amber, rest grey) + name] [bar: closed green / open grey / overdue red] [all numbers in one fixed-width, coloured text: done, open, late, rej, notag, bad; zero = grey dash]; header labels coloured (DONE green, OPEN blue, LATE / REJ red, NOTAG amber, BAD grey); TOTAL row with "35.9% Complete" and the closed ratio with one decimal in the header. A row is about 1.2 KB (was 1.7 KB): 11 groups fit in one card.

## Teams iprelease card (v7, smoother) + preview
Rounded panels (banner, tiles, table in one emphasis panel), no lines between rows, thick tri-colour bars, non-breaking-space padding so the number columns stay aligned, plural names (hierarchies). Preview: Teams_Card_Preview.html (open it in a browser: renders a sample card with the official Adaptive Cards renderer; add ?light for the light theme) and the pictures Teams_Card_Preview_dark.png / _light.png. It is a sample with the numbers of the screenshot, drawn by the generic renderer: Teams itself may differ a little (fonts, spacing).

## Teams iprelease card (v8): like the sample JSON
Title "SoC IP Release Mission Control" + subtitle "<sheet> . Tapeout Readiness Gate" (optional Notify columns `Title`, `Subtitle`), logo image, header "51 / 142 Closed (36%)", banner (bleed), 2 rows of 4 tiles (NO SOCTAG / BAD SOCTAG), table with a line between rows, rows labelled with an emoji + badge (red CRIT, yellow WARN, white NORM, green PASS = all closed and tagged, white TBD = no ticket), tri-colour bar, TOTAL row "35.9% Done". The first 4 rows are open, the others sit behind "Show All N hierarchies" (column `Visible`: a number, or 0 / all = every row at once). Buttons: "Fix Missing SOCTAGs (n)" -> BOM page (only when SOCTAGs are missing / wrong), "Open EDA Dashboard" -> Summary page. Preview: Teams_Card_Preview.html (?all = all rows, ?light), pictures Teams_Card_Preview_*.png.

## Teams iprelease card (v9) and IP release sum filter
- Default title is now "IP Release Digest" (column `Title` overrides). The TOTAL row sits in a Container with bleed, so its label, "
## Teams iprelease card (v9) and IP release sum filter
- Default title is now "IP Release Digest" (column `Title` overrides). The TOTAL row sits in a Container with bleed, so its label, "% Done" and numbers line up with the columns of the table above (a ColumnSet with its own style added padding and shifted them).
- IP release sum (--ip_release_sum): a ticket whose description does not give the BOM file NAME, VERSION (revision) and PATH (SVN link) is left out of the sheet (tables, counts, Teams card, BOM release check); the log says "left out of the IP release sum". The keywords are matched loosely: table header "BOM file" / "BOM file revision|version" / "BOM file path", key / value rows "BOM File Name" / "BOM File version" / "BOM file path" (a name key without the word "name" is accepted too), or the multi-IP release table. At least one file must have all three; an unreadable description keeps the ticket. The ticket still appears on the other pages (Tickets.html, other sheets).

## Corrections (v10)
- Teams iprelease card: buttons are the same as on the other cards - "Open the dashboard" (the BOM card keeps "Open the BOM page" + "Open the dashboard"); the "Fix Missing SOCTAGs" and "Open EDA Dashboard" buttons of the sample are gone; "Show All N hierarchies" stays when rows are hidden.
- IP release sum filter wording: a ticket is left out as soon as ONE of BOM file name / version / path is missing (not only when all three are missing).

## DFT spec page: clickable revisions
On DFT_Summary.html every SVN revision is a link to that revision (url?p=<rev>): the BOM revision (released), the DFT spec file revisions "now" and of the latest release, the revision of each release in "Change points", the old -> new revisions of an updated DFT spec file, and the revisions of a "Not released yet" difference (the last official release too). Data: dft records carry the links (files[2], changes bu / ou / nu, pending items ou / nu, pending last bu). The 3DS pages show 3DS object revisions (A.1, B.2 ...), not SVN revisions: there is no SVN address to link.

## Teams cards (v11): back to the simple table + one icon on every card
- The iprelease card is the simple version again: banner, tiles (2 rows), then "By hierarchy (most to fix first)": ONE fixed-width text line per group (name, bar closed green / open amber / overdue red, Closed, Open, Late, Rej., NoTag, Bad; non-zero numbers coloured), a TOTAL line with the same widths (always aligned), a legend, the button "Open the dashboard". Padding uses non-breaking spaces so the columns stay aligned. Title "IP Release Digest" (column `Title`); `All hierarchies` = yes still adds hierarchies without ticket. All groups are kept (a further message "(2/2)" when the card is too big). The columns `Visible` and `Subtitle` of the previous version are not used any more.
- Every card (digest, BOM check, IP release) now starts with the same 40 px icon (`_TEAMS_LOGO`) left of the title; a leading emoji of the title is dropped.
- The preview files of the previous layout (Teams_Card_Preview*) were removed.

## BOM page: IP kinds and SOCTAG statistics
- **Kinds of IP** (master module list): dummy IP = column "IFCHK enable" is no (checked first, whatever its trunk); IP = "trunk or trunk_IP" is trunk_IP; common IP = trunk. The three add up to the IPs of the hierarchy. A dummy IP is released and checked like any other IP.
- **Table Hierarchy BOM <-> IP BOMs**: new columns IP, Common IP, Dummy IP after IPs (a number opens the list of those IPs in the panel).
- **Second row of charts** (under the first one): IP kinds per hierarchy (stacked IP / common / dummy); every numeric column of the table per hierarchy (clustered; IPs, without release ticket, no IP BOM, missing, older, DFT spec hidden until you click their name in the legend); IPs per SOCTAG per hierarchy (stacked by SOCTAG, the boxes IP / Common IP / Dummy IP choose which kinds are counted, first column ALL hierarchies); official releases per month by SOCTAG (all hierarchies or one, month = closing date of the release ticket). Tags that are not SOCRTL_x.y.z are shown as "bad format", IPs without a tag as "(no tag)".
- **Latest SOCTAG** (IP and hierarchy): the HIGHEST version SOCRTL_x.y.z among the official (closed) release tickets (SOCRTL_0.2.0 beats SOCRTL_0.1.9 even if its ticket is older); without a valid tag the newest official ticket.

## BOM page: SOCTAG history (change log + accepted over time)
- Panel of a hierarchy: "SOCTAG changes of this hierarchy" (every time its highest SOCRTL_x.y.z moved up: date = closing of the release ticket, tag, IP, ticket) and "SOCTAG accepted in the hier BOM" (IPs per SOCTAG at the revision listed in the hier BOM).
- Accepted SOCTAG of an IP = the tag of its official release whose revision is the one listed in the hier BOM (or the newest below it; HEAD = the newest official). Not listed = not counted; no tag = "(no tag)".
- soctag_history.json (data folder): per project, per day, only when something changed (400 entries at most): {"d": date, "h": {HIER: {SOCTAG: IPs}}}. It starts with the first run after this version; the chart "SOCTAG accepted in the hier BOM over time" (all hierarchies or one) is made from it.

## BOM page: charts moved next to their tables (Table / Chart switch), SOCTAG overview
- The second and third row of charts under the KPI cards are gone. Each statistic now sits with its table and a switch **Table | Chart** next to the heading (the table is shown first; the chart is built the first time you click Chart).
- **Hierarchy BOM <-> IP BOMs**: the Chart view is ONE chart, "Every column of the table per hierarchy": one column per table column (IP, Common IP, Dummy IP, With / Without release ticket, No IP BOM, Missing, Older, DFT spec; "IPs (all)" is hidden at first). The legend shows / hides a column, a click on a bar lists the IPs. The choice "IP kinds, stacked" shows only IP + Common IP + Dummy IP stacked (they add up to IPs).
- **SOCTAG overview** (new, above the Project BOM table), switch Table | Chart:
  - IP release = one official (Closed) release ticket of one IP that carries a valid SOCRTL_x.y.z tag (per IP and ticket; a ticket of several IPs counts once per IP). IPs without tag and tags of a wrong format are not in this section.
  - **Table**: one row per SOCTAG, newest first. Columns: First / Last release (closing date of the tickets), IP releases, IPs (different IPs), Project BOM revision, Hier BOM revision, IP releases per hierarchy, and one column per Yes/No item of the release tickets ("RTL update", "IO update", "BBOX update" ... the 12 most used; the number = IP releases whose ticket answers YES). The drop-down Hierarchy switches between all hierarchies and one hierarchy.
  - **Chart**: x axis = SOCTAG (oldest first), y = IP releases; amCharts area lines: a thick line for the total and one line per hierarchy. The boxes above the chart tick / untick the lines (the total and the 6 biggest hierarchies at first; all / none links). Hover a point: SOCTAG, IP releases, IPs, first / last release, project BOM and hier BOM revision, the Yes counts (and for the total the split per hierarchy).
  - **Project BOM / hier BOM revision of a SOCTAG** = the revision recorded by the dashboard when the SOCTAG was first ACCEPTED (an IP is listed in the hier BOM at the revision of its release, see the section before). They come from soctag_history.json, which now also stores the project BOM revision and every hier BOM revision of each recorded day: {"d", "h": {HIER: {SOCTAG: IPs}}, "pr": revision, "hr": {HIER: revision}} (a new entry also when a BOM revision changes). Nothing older than the first run of this version is known: a revision with * was already accepted at the first recording (the real revision may be older); "-" = the SOCTAG is not (or no longer) the accepted SOCTAG of an IP, so no revision was recorded.
  - **Shown as a range `first → last`** (replaces "first accepted only"): the first revision is when the SOCTAG was first accepted; the last is the newest recorded revision that still accepts it (later commits such as "Add IPs of release ticket(s)" keep the same SOCTAG). E.g. GPC `r1174* → r1327`. One revision = no BOM change since. From the history already in `soctag_history.json`, so the range shows at the next run.
- The chart "SOCTAG accepted in the hier BOM over time", "IPs per SOCTAG per hierarchy" and "releases per month" were removed; the hierarchy panel still has the two SOCTAG tables (changes, accepted per recorded day).
- Chart look (follow-up): the hierarchy chart is now horizontal rounded bars (height grows with the number of hierarchies, value at the end of each bar, stacked mode shows the value inside); the SOCTAG line chart hover is an HTML card (title, big IP-release number, then sections: Releases, BOM revisions, Updated (YES) chips, Per hierarchy) with a white background and a border in the colour of the line.
- SOCTAG overview, **Change points**: the table has a last column "Change points" (per IP release of the SOCTAG: IP, ticket link, closing date, the design update text of the ticket, and "bugs fixed" when written; scrollable, 40 entries at most per row, filtered by the chosen hierarchy). The hover card of the chart shows the first 4 of them. Tickets that wrote nothing are left out; "none written in the tickets" when no ticket of the SOCTAG has text.
- SOCTAG overview, **kind of release** (design update / bug fix / collateral): per IP release from the ticket's structured fields. Design update = RTL, IO, BBOX or Port list answered YES; Collateral = any other item answered YES (META FLOP, DRC, SDC, TMR, Filelist, DFT spec, MASTER_TIMING, SYN_CONSTRAINTS, MASTER_LAYOUT ...); Bug fix = "Design bugs fixed" has a text other than NA / None / "-". A release can have several kinds, so the three numbers do not add up to the IP releases. Table: columns Design updates / Bug fixes / Collaterals; the change points carry the badges D / B / C. Chart: a drop-down in the heading chooses what the lines count (all IP releases, design updates, bug fixes, collaterals); the hover card shows the three counts. The rule is in the loop that builds `sc_rows` (regex `rtl|io|bbox|port list`): edit it to move an item.
- BOM page, titles: "Project BOM", "Hierarchy BOM", "IP BOM" (were "Project BOM <-> hierarchy BOMs", "Hierarchy BOM <-> IP BOMs", "IPs").
- Hierarchy BOM chart: always stacked horizontal bars; a choice of three groups: IP kinds (IP + Common + Dummy = IPs), Release state (With release ticket + Without release ticket + No IP BOM), Issues (Missing in hier BOM + Older than IP BOM + DFT spec updated; an IP can be in more than one). The side-by-side view was removed.
- SOCTAG chart: smoothed STACKED areas, one per hierarchy (the stack height is the sum of the ticked hierarchies), plus the total as a dark line on top; tick / untick, hover card and the metric drop-down as before.

## BOM page: tidier SOCTAG overview, bug fix inside design / collateral, IP status per hierarchy
- Bug fix is NOT a kind of its own any more: a release is a design update and / or a collateral update, and a bug fix ("Design bugs fixed" has a text) sits inside one of them (a fix without any YES item counts as a design update). The table shows "5 (2 with bug fix)"; the chart drop-down: All IP releases / Design updates / Collaterals / Bug fixes (inside those); badges D, C, B (B = contains a bug fix). Counts in the data: c = {d, k, b, db, kb}.
- SOCTAG overview table made narrower: the YES answers are one cell of chips ("Updated items"), all hierarchies are one folded cell "Per hierarchy" (open it: hierarchy / IP releases / hier BOM revision), change points show 3 lines and fold the rest.
- Hierarchy panel: the table "SOCTAG changes of this hierarchy" was removed (the SOCTAG history table already shows it); "SOCTAG accepted in the hier BOM" stays.
- Hierarchy BOM table: new column "IP status" = the status of the IPs listed for the hierarchy, aggregated from the IP BOM data (e.g. "OK 40", "Missing in hier BOM 3", "No IP BOM 2"; the column filter lists each tag). The column "Status" is still the check of the hier BOM file itself.

## BOM page: release state with rejected / SOCTAG, issues = IP status
- "With release ticket" = an OFFICIAL (closed) ticket covers the IP BOM revision; a rejected (aborted / stopped) ticket is never official, so it is not counted there.
- Hierarchy BOM table and chart: three new columns after "No IP BOM": **Rejected release** (IPs with at least one rejected release ticket), **No SOCTAG** (IPs with official release tickets but none with a SOCTAG), **Bad SOCTAG** (an official ticket whose SOCTAG is not SOCRTL_x.y.z). A number opens the list of IPs. They overlap with the other columns (an IP can be in several), so in the chart view "Release state" they are stacked next to With / Without release ticket and No IP BOM but the stack is not exactly the number of IPs.
- Chart view "Issues" = the IP status classes (first problem of each IP: No IP BOM, Not in hier BOM, Older than IP BOM, File problems, Revision mismatch, No release ticket - they add up to the IPs with a problem; the same numbers as the IP status column) + DFT spec updated. A click on a part lists those IPs.
- Hierarchy BOM table: the panel list opened by "Rejected release", "No SOCTAG" and "Bad SOCTAG" now shows under each IP the release tickets to fix (links, with their SOCTAG and status): the official tickets for No / Bad SOCTAG, the rejected tickets for Rejected. It is not linked to the Summary pages <sheet>_nosoctag_subticket_summary.html (those are ticket lists per Summary sheet, with another population: any not-rejected ticket, open or closed).
- Hierarchy panel: new row "IP problems" = the IP status of the hierarchy (OK, No IP BOM, Not in hier BOM, Older than IP BOM, File problems, Revision mismatch, No release ticket, each with its number); a click lists those IPs (with Back). The same classes are also listed under "IPs of this hierarchy (click to list them)".

## BOM page: table tools (copy, export, print, image)
- Every table of the BOM page (project / hierarchy / IP BOM / quality / common files, and the SOCTAG overview) has a toolbar above it: **Copy** (tab separated, paste into Excel / Teams), **Excel** (.xls, opens in Excel), **CSV**, **Print** (opens a print window), **Image** (PNG of the table, copied to the clipboard when the browser allows it, else downloaded; needs cdn.jsdelivr.net for html2canvas).
- They take ALL the rows that pass the column filters, the search box and the chart filter (not only the page of 25), in the sorted order; the filter row and the Select column are left out. Cells with several values are separated by "; ". File names: BOM_<table id>_<date>.
- Image captures what is on screen: the rows of the page shown (set "Show All entries" first to capture everything).

## BOM quality: file missing in HEAD but listed with a revision

A file listed as `path -r N` that is not in HEAD (svn mv / svn delete later) is still reported as `MISSING in SVN`, now with the reason:
- `MISSING in SVN (exists at listed rN, removed or moved later; now at <url>)`: the file was there at rN (checked with the peg URL `<repo>/!svn/bc/N/<path>`), the new place is found by file NAME (`svn_find_file`).
- `MISSING in SVN (not at listed rN either; same name found at <url>)`: wrong path or revision.
- Still a problem: `svn co -r N <url>` takes HEAD as peg revision and fails; the BOM must use the new path, or `<url>@N`.

## BOM files in another repository: bom_path_map.txt

Default address of a file listed in an IP BOM = `<root>/<path>` (root from IP SVN / SOC SVN, or the "IP SVN Root" / "SOC SVN Root" columns).
Folders kept elsewhere (e.g. MASTER_CONF_RTL_IP in `shura_sec/trunk_IP`) are mapped in `bom_path_map.txt` (data folder, else next to the script):
`MASTER_CONF_RTL_IP = http://host/svn/shura_sec/trunk_IP/MASTER_CONF_RTL_IP`. Used by the file check, BOM comparison logs and the revision links (`bom_file_url`).

## Configuration.xlsx: SEC SVN, and "Apply to all IPs" in the release ticket form

- BOM sheet columns `SEC SVN` (or `SEC_SVN`) and optional `SEC Folders` (comma separated, default `MASTER_CONF_RTL_IP`): BOM paths starting with one of the folders are checked at `<SEC SVN>/<folder>/...` (only for the BOMs of that row's IP/SOC root). `SEC SVN` may also be the folder itself. `bom_path_map.txt` stays as a global alternative.
- Release ticket form: the "Per IP" section has checkboxes (release no., designer, updates YES, bugs fixed / open, UT) and an "Apply to all IPs" button in each IP: it copies the chosen fields of that IP to all other IPs of the ticket.

## BOM entries with a full SVN address

An IP BOM line that lists the full address (`http://host/svn/shura_sec/trunk_IP/MASTER_CONF_RTL_IP/crac/x.v -r 8`) is used as it is (`bom_file_url`); no root, SEC SVN or bom_path_map.txt is applied. The same file listed once as a full address and once as a relative path counts as one file (same revision check).

## BOM page: wrappers are excluded

Modules whose master module list column `Module Category` starts with `wrapper` (case ignored) are left out of the BOM page: no IP BOM check, not counted in the hierarchies, and wrapper entries in a hierarchy BOM are not reported as extra. The log prints how many were left out (`_is_wrapper`). Only the BOM page; Summary / IP release pages are unchanged.

## BOM page: sticky header and first columns

The table cards of the BOM page scroll inside the card (max 78% of the window height). The header row and the filter row stay at the top (`.t th` sticky, filter row offset by `stickT`), and the first 2 columns (3 for the IP table with the Select column; 1 for the SOCTAG overview) stay at the left while scrolling sideways. `stickT(table, n)` is re-applied after every DataTables redraw and window resize. The Summary / Overview pages already scroll their tables (fixed header); first columns are not fixed there.

## Summary page: line of open tickets rebuilt from ticket dates

The small line in the "Open tickets" card is now computed for each of the last 60 days from the created / closed / due dates of the tickets (open on day D = created <= D and not closed before D; today = this run's real numbers), so it shows real progress from the first run. history.json is still written (fallback when the dates give a flat line). Limit: a ticket that was re-opened counts as open only from its last close date on; tickets that are not tracked any more are missing.

## IP release ticket with one table COLUMN per IP

A description table like `|IP Name|abppv|abapv|`, `|BOM File Name|a.csh|b.csh|`, `|BOM File version|r957|r957|` (key + one column per IP, 3+ cells) was not read (readers expect |key|value|), so the ticket was left out of the IP release sum ("no BOM File Name / version / path"). `_merge_ip_cols` rewrites such a table (first row `IP Name`) into |key|value| rows before parsing: equal cells once, Yes/No cells = YES if any IP says YES, other cells joined with ", ". The BOM files stay separate (one per IP); release number, updates, bugs and designer are shared by the IPs of the ticket (a per-IP difference is merged). Used by parse_desc_table, release_extra, bom_file_kv and ip_release_has_bom_info. Better for the long run: the one-row-per-file table of IP_Release_Template_Example.textile.txt (or the ticket form of the dashboard).
Update: the layout is recognised generally, not only when the first row is `IP Name`: any table of 3+ cells per row whose first column holds items (one of them `IP Name` or `BOM File ...`) and whose other cells of the first row hold no header words (`BOM file`, `IP Name`, `Hierarchy`; those mean the one-row-per-file table) is read as items x IPs.

## IP release description: BOM tables read by meaning, not by exact wording

`bom_file_table` now reads ANY table: columns are found by header words in any order/wording (file: bom|csh|file|name; revision: revision|version|rev; path: path|url|link|location/address/svn; DFT / designer / top RTL columns are never taken), file names may be `.csh` or `.bom`, and a table without a header is read by its values (one file name + a revision r123 / 123 / link ?p=123 per row). The file name can come from the link, the revision from `?p=N` / `@N`. `bom_file_kv` accepts any key about the BOM (`bom` / `csh`), links of the path row give the file names when there is no name row, and `_merge_ip_cols` (items x IP columns) triggers on any BOM key. `bom_files()` combines table + key/value readers and is what all callers use.

## Chip Explorer (Chip_Explorer.html) inside the dashboard

- `Chip_Explorer.html` (next to the script; the master copy to edit is THIS file) is copied as it is to the data folder at the start of a run, so the dashboard server serves it: open it from the Summary ("Chip Explorer" button), not from a file share (file:// has no server: use its Load button there).
- The script saves the master module list workbook it loaded as `master_mod_list.xlsx` (data folder) and writes `chip_status.json` (per project and module: IP BOM class + problems, release state, latest official release, SOCTAG, BOM revision, leader) every time the BOM page is written.
- The server gives both to the explorer after login: `GET /api/chip/master` (workbook), `GET /api/chip/status` (JSON). The explorer loads them by itself; "Load MMS" still works for another workbook.
- Explorer additions: tree dot + "Dashboard status" block in the module panel, colour modes "dashboard status / release state / SOCTAG" of the chip map, columns "Dashboard status" and "SOCTAG" in Modules, project selector when several projects.
- Links: BOM page IP panel -> "Open in Chip Explorer" (`/Chip_Explorer.html#mod=<module>`); explorer -> "Open on the BOM page" (`/output/BOM_Summary.html#ip=<module>` opens the IP panel).

## Chip Explorer: bug summary per hierarchy

- The script writes `chip_bugs.json` (data folder) when the bug pages are built: for every real `--bug_sum` sheet (IP release / Jira hierarchy sheets excluded) the totals per hierarchy {total, open, close, overdue, page}. No per-ticket data. The server serves it as `GET /api/chip/bugs`.
- The explorer maps a bug hierarchy to a unit by NAME (case, a leading number like `05_` and non-alphanumerics ignored: `05_GPC` = `gpc`). Where shown: a red open-bug badge on the unit rows of the Hierarchy tree, a "Bugs" block (open / overdue / total with links to the Summary hierarchy pages) in the unit panel, a "Bugs by hierarchy" card on the Overview (click = open the unit; hierarchies without a unit are listed as "(no unit)"), and the chip-map colour mode "open bugs of the unit" (0 / 1-5 / 6-20 / 21+). Several bug sheets: a selector in the header.
- A sheet split in Name sub-groups still gives the totals, but the links to the Summary pages are left out (several page sets).
- The explorer now says why the master list was not loaded (no master_mod_list.xlsx on the server yet, server not reachable) in the header and a toast.

## Chip Explorer: re-merging after the original page changes

The dashboard integration of `Chip_Explorer.html` is kept as exact text patches in `chip_explorer_merge/` (`patches.txt` + the blocks `main.js`, `loader.js`, `css.txt`). After the original page (`mms_dashboard.html`) changes, run `perl chip_explorer_merge/merge.pl <original.html> Chip_Explorer.html`: each anchor must be found exactly once, otherwise it stops and names the patch whose anchor changed (fix that line in `patches.txt`). The patches add: live status (IP BOM class, release, SOCTAG), bug summary per hierarchy, the dashboard links and the auto-load of the master list.

## Chip Explorer dashboard look
`chip_explorer_merge/css.txt` ends with a "dashboard look" block: same palette (blue #2563eb, slate), font, glass header card with logo icon, rounded cards, pill tabs and buttons as Summary.html, plus the same page background (`./templates/background1.jpg`). Light theme only (the dark-mode override is neutralised so it matches the other pages). Re-merge to apply after editing it.

## Chip Explorer: Clock tab (clock spec)
Reads the clock-user workbook (example `RCarX5Lv2_Clock_user.xlsm`) in the browser; nothing is uploaded.
- **Load:** the "Load clock spec" button on the Clock tab, or drag the file on the page (a file name containing "clock" goes to the Clock tab, the others are the master module list). Opened through the dashboard server it loads by itself when the script ran with `--clock_spec <path or URL>`: the script saves the file as `clock_spec.xlsm` in the data folder and the server serves it as `/api/chip/clock` (restart the server once). Later the option can be given from `Configuration.xlsx` like the other options.
- **Sheets used:** `Clock_USER` (one row per clock, columns found by header name: group, name, MHz/ns spec and STA, DIV/LIST/EDGE, `#SRC_CLK`, c/g, definition point, hier, owner ...), `Initial_Clocks` (initial-clock group ICN), `False_USER` (launch x capture matrix, read only on request because it is about 5000 x 5000 cells), and the checker sheets `Check_Definition`, `Period-Check`, `Reference-Check`, `Start-End_Order`, `Table-Check` (only the findings are kept).
- **Views:** Overview (counts per hierarchy / group / owner / frequency, click a bar to filter), Clock tree (a generated clock hangs under its `#SRC_CLK`), Clock table (filter, sort, CSV), False paths (true/false of a launch/capture pair, ICN groups), Checks. The side panel of a clock shows the source chain, the generated clocks, all fields and the true/false counts. Row = Launch, column = Capture.
- **Link to the chip structure:** the instance names in the clock's definition path are looked up in the master module list ("In the chip structure", a best guess). A link `Chip_Explorer.html#clock=<clock name>` opens a clock.
- Code: `chip_explorer_merge/clock.js` (+ the "Clock tab" block of `css.txt`), 5 patches in `patches.txt`; re-merge as usual.

## Table cells that run over several lines
A Textile row like `|BOM File Name |a.csh` / `b.csh` / `c.csh|` (a cell written on several lines, the row ending on the line that ends with `|`) was skipped by the line-by-line readers, so a ticket whose BOM name / path rows were written that way was left out of the IP release summary as "no BOM info" (example #350918, Wave6). `_join_rows` now puts such a row on one line before any reader looks at it (line breaks inside the cell are kept and turned back in `_tx_cell` / `parse_desc_table`).
Rule used by `_join_rows` (follows how Redmine / RedCloth draws a table): a row starts on a line that starts with `|`; it goes on over the following lines until a line that ends with `|`. It is also closed (a `|` is added) when the next row, a blank line or the end of the text comes first, so a row written without its closing `|` is still read. A row longer than 30 lines is not joined. `ip_release_table` uses it too (it had its own, weaker, continuation rule).

## IP release tickets whose BOM table cannot be read: kept as UNKNOWN
A ticket of an IP release sheet with no readable BOM File Name / version / path used to be left out (`ip_ignored`). Now, when its description has one of the IP release keywords (`BOM`, `.csh`, `IP Name`, `IP release`, `release number`, `IP TOP RTL`; list `IP_REL_KEYWORDS`), it is KEPT with the hierarchy **UNKNOWN** and the note "BOM File Name / version / path could not be read from the description table: check the ticket by hand". A hierarchy that the subject / module names suggest is shown as the proposal only. The log line says: `#id: BOM ... not readable ... kept ... with hierarchy UNKNOWN`. Only a ticket without any keyword (or with an empty description) is still left out.
Second form handled by `_join_rows` (ticket #350665): the key alone on a line, `|BOM File Path |`, the value (the links) on the lines below, the last one ending with `|`. A line that starts and ends with `|` but has only ONE cell, followed by a line that does not start with `|`, opens a row too; the lines that follow are its value, so the row reads as `|BOM File Path |link1 link2 ...|`. Before, the path row was lost, so the ticket had no link and was kept as UNKNOWN.

## .csh files as the last choice
`ip_info_from_desc` (IP release hierarchy) has a last fallback C: when the table, the BOM contents, the BOM file name row and the "IP release of X" text found no module, every `*.csh` named anywhere in the description (parentheses such as `(r41763)` removed) is matched with the master module list (exact, or equal when `0` and `_` are ignored, at most 3 hits); if still nothing, the `.csh` links of the description are read from SVN like a BOM path. The log line says `found through the .csh file name found in the description` / `.csh file linked in the description`. A ticket kept as UNKNOWN because its BOM table was unreadable shows this result as the proposed hierarchy.

## Revisions written next to the file name; lists of different length
`bom_file_kv` (ticket of VIOTX: 15 names, 14 versions, 14 links, one file listed twice with two revisions): a file listed twice counts once; a revision written beside the name, `u77990hfcpf00top0.csh (r41764)`, in the BOM File version cell (or, when there is none, in the BOM File Name cell) belongs to THAT file, whatever the number of lines; the version cell wins over the name cell. Only when no name carries its revision are the revisions matched by position (same count) or one revision (or one repeated value) is given to all files. Before, 15 names with 14 revisions gave NO revision to any file, so the ticket looked like it had no BOM info.

## Clock tab: clock map, columns, V label, search words, multi-select filters
- **Clock map** (view "Clock map"): a treemap of the clock tree, a box per clock, the generated clocks inside their source clock (box size = number of clocks below it). With a filter set, only the matching clocks and the clocks above them are drawn (the others faded), so the structure of the selection is visible. Click = details, double click = zoom in (breadcrumb on top), "Colour by" type / hierarchy / group / owner / frequency. The Clock tree view does the same (matching clocks + their sources, all opened).
- **Clock table**: ALL columns of Clock_USER are available (66 headers, the "Columns" button lists them with the number of filled cells; "Default", "All filled columns", "Only the name"). The choice is remembered in the browser (`localStorage ck.vis`). Sort by any column, the name column stays in place when scrolling sideways, the CSV export has the shown columns. The detail panel has a section with all filled columns.
- **V label**: a clock whose `#net/pin/port/virtual` cell is `virtual` gets a purple **V** next to its C / G label (map, tree, table, detail, filter "Type" = Virtual, KPI).
- **Search**: every word must be found, part of a word is enough, any case, in ALL columns of the clock; `-word` leaves the clocks that contain it out. The same rule is used by the Checks filter and by the False-path check, where words select SEVERAL launch and capture clocks at once: a coloured matrix (T / F / S / H / blank) up to 40 x 40, a list of transfers above that.
- **Filters**: Type (master / generated / virtual), Hier, Group, Owner, User mode, ICN: several values each (a clock passes when it matches one value of every filter that is set); the list has its own search box and "Select shown".

## MMS: a 1st hier with several instances is a repeated 1st hier
In the explorer, a 1st-hier row counts as Repeated when it has more than one instance: several instance names, several grouping paths (names x paths) or "Number of instance" > 1 (`instCount`). The instances of all the rows of the same 1st hier are added together for the R x N mark on the block (tree, map, hierarchy) and the "Repeated" tag. The count is of DISTINCT instances (instance name + grouping path): a row listed twice, or the "Number of instance" number, does not add to it. Wrappers keep the old rule (several instance names). Patches 21 and 22 of `chip_explorer_merge/patches.txt` (`isRep` and `markUnits` rule 3).

## Clock map legend with tick boxes; detail table width
The legend under the clock map has a tick box per value of the "Colour by" choice (type, hierarchy, group, owner, frequency range) with the number of clocks; unticking hides those clocks from the map (the clocks above them stay, faded, so the structure is kept); "all" / "none" set every box; "Clear filters" ticks everything again. Each colour choice remembers its own unticked values. The key / value tables of the detail panel (including "All filled columns") now keep a readable value column (the name column wraps) instead of squeezing the value to one character per line.

## Clock tab: blank = true, source chain with hierarchy boundaries
- **False_USER**: a blank cell means TRUE (as the workbook's How-to says: blank is "true in the SDC"). Everywhere in the False paths view / detail panel "true" = T + blank (the counts show both: "136 true (130 T + 6 blank)"), "false" = F only, the "True towards" list includes the blank partners, the matrix shows a blank as a pale green dot, S / H stay "false for setup / hold only".
- **Source chain** (detail panel of a clock): one card per clock from the master clock down to the selected one with its MHz / divider, the hierarchies of the `Hier` column (pills), `Hier c/g` and the hierarchy definition point (`Hier Definition Part of SPEC`). Between two cards a line says `hierarchy boundary · into X, Y · not in Z` when the Hier lists differ (the clock appears in new hierarchies / is not defined in some any more), or `same hierarchies`.

## Chip Explorer: protection against browser crashes / heavy loads
- The clock spec (10 MB file, ~30 MB of memory once read) is fetched from the server only when the **Clock tab is opened for the first time** (`ckAuto`), no longer when the page opens. A link `Chip_Explorer.html#clock=<name>` opens the tab, so it loads then.
- A big workbook (> 6 MB) that has a `Clock_USER` sheet is sent to the Clock tab whatever its file name (dropped on the page or chosen with "Load MMS"); the master-list reader builds a DOM per sheet and would crash on it.
- The master-list reader skips (with a message) any sheet whose XML is larger than 25 MB.
- The clock search waits 150 ms after the last key; the tree list shows at most 2500 rows, the table 300 (more on request), the clock map at most 6000 boxes; the False_USER matrix is read only on request (25 MB `Uint8Array`) and refused above 200 million cells.

## Clock tab: frequency ranges are a filter
The "Clocks per frequency range (STA)" bars of the Overview are clickable like the other bars (they were the only ones that were not): a click opens the Clock table with that range selected. "Frequency" is a multi-select filter next to Type / Hier / Group / Owner / ICN in the table, tree and map; the ranges are the ones of the map legend (`CK_FB`).

## Chip Explorer: lower memory use
- **False_USER** is read in chunks while the sheet is decompressed (row by row), not as one 26 MB string: measured peak 135 MB instead of 182 MB (JS heap total), same result (T / F / blank counts unchanged). A "Free the False_USER matrix" button releases the 25 MB matrix; "Unload clock spec" (top right of the Clock tab) releases everything of the clock spec.
- **Master list reader** (`readXlsx` of the page, patch in `patches.txt`): the sheets are read by scanning the XML text (`ckSheetDense`) instead of building a DOM node per cell. The rows are identical to the old reader's (hash compared on 5 sheets of the clock workbook), about 3x faster, and a sheet above 60 MB is skipped with a message.
- Clock spec only when the Clock tab is opened; False_USER only on request (see the crash-protection section).

## Open tickets card: change since the last day

- The card (Overview, "Open tickets", ring and line) now shows, under the closed %, the change against the previous day: `▲ +0.8 pts (-12 open) vs 11-25` (green up, red down, grey no change). Hover for the exact values.
- Closed % of a day = (tickets that existed that day - open that day) / tickets that existed that day. The daily trend list got a 4th value (tickets that existed that day) next to open and overdue; today uses the real numbers of the run.
- Python and template changed, not run: re-run the summary script to see it.

## BOM page card: change since the last run day

- The "IPs fully OK" card of the BOM page shows under "IPs with at least one problem" the change of the OK % in points and of the number of fully OK IPs, against the last earlier day in `bom_trend.json` (`▲ +1.5 pts (+6 fully OK) vs 11-25`; the day is the previous run day, not always yesterday). Nothing is shown before a second run day exists.
- Python only, not run: re-run the summary script to see it.

## Top KPI cards: change since the last day

- The cards Tracked Tickets / Open / Closed / Overdue (top of the summary page) show a small line `▲ +12 vs 11-25`, from the same daily trend as the Open tickets card. Green = better (closed up, open or overdue down); Tracked Tickets is grey (neutral).
- Template only, not run: re-run the summary script to see it. The DFT and 3DS tickets are already inside these numbers (they come from the same overview).

## BOM page: sticky header / columns made more robust

- Found: the SOCTAG overview table sat in a div with `overflow-x:auto`, which became the scroll container, so its header could not stick to the card. The inline style is removed.
- `position:sticky` on the header and the fixed columns is now `!important` (a library style could not override it).
- `stickAuto` re-applies the fixed column offsets and the filter-row offset whenever the table changes size (ResizeObserver: fonts, charts, a hidden part shown, window resize) and on page load. Before, they were measured only once, so after a layout change the columns could overlap or leave a gap.
- When cdn.datatables.net is not reachable (plain filters), the fixed columns are now also applied; before they were not.
- Not run (no generated BOM page here to test): re-run the summary script. If it still does not stick, tell me which table (IP table, hierarchy table, SOCTAG) and whether the header or the first columns fail.

## Notification center (bell on every page)

A round **bell** with a red unread count (like MS Teams / Facebook) is on **every page served by `redmine_dashboard_server.py`**: Summary.html, the group / ticket pages, My_Work, Chip_Explorer, BOM, 3DS, the IP Central Shelf, Tickets ... (not when a page is opened as a file). Click it to open the panel on the right (Esc or click outside closes it); the bell is highlighted while it is open and rings when there is an unread overdue / rejected item.
- **How it gets on every page:** the server adds `<script src="/__ntc.js" defer></script>` before `</body>` of each HTML page it sends; `/__ntc.js` = `templates/partials/notify_bell.js` (code folder). No page has to be regenerated for it, and a change of that file is live at the next page load.
- **Where:** inside the element `id="ntcBellHost"` when the page has one (header of Summary.html, top bar of the IP Central Shelf page next to the search box), else fixed at the top-right corner of the window. To place it on another page, add `<span id="ntcBellHost"></span>` where it should go. The browser tab title also shows the unread count, e.g. `(3) R-Car Development Hub`.

**What it lists (for the person logged in):**

| Section | From | When |
|---|---|---|
| Needs your decision | IP Central Shelf (`ip_dev_approvals.json`) | a version is PENDING and you are its `approver` (or a delegate in `ip_dev_leaders.txt`); not for your own request |
| Overdue | Redmine | an open ticket assigned to you whose due date has passed (Aborted / Stopped / Suspended / Rejected / Duplicated / Cancelled are ended: never listed) |
| Overdue | My Tasks (My_Work page) | your own task not Resolved / Closed / Cancelled whose due date has passed |
| Decisions on your requests | IP Central Shelf | a version you requested (or you are its `designer`) was approved, rejected, revoked or withdrawn by somebody else (last 14 days) |
| New assignments | Redmine | a ticket newly assigned to you (kept 14 days, or until it is no longer yours) |
| Due soon | Redmine, My Tasks | due today or within 3 days |
| Your pending requests | IP Central Shelf | your request still waits for the leader |

- Each item links to the Redmine ticket (new tab), the IP version panel (`output/IPDEV_<sheet>.html#ip=...`) or My_Work.html. Clicking an item marks it read; the small **read / unread** link toggles it; **Mark all read** marks every item. Filters: All, Unread, Tickets, Approvals, My Tasks; the &#8635; button asks Redmine again at once.
- Read marks are per Redmine login, in `notify_state.json` in the data folder (with the tickets already known, to tell new assignments apart). The very first time a person opens it, the tickets already assigned are the baseline: only those created in the last 2 days show as new.
- An overdue / due-soon item comes back as unread when the due date changes. A decision or new assignment leaves the list after 14 days.
- The panel refreshes every 5 minutes while the page is visible and when you come back to the tab. The server asks Redmine at most once a minute per person; an approval action or a My Tasks change shows at once.
- **Start the server with `--per_user`:** each person logs in with their own Redmine account and sees their own notifications. Without it (one shared account) the panel shows the notifications of that account and says so.
- Redmine tickets assigned to a **group** are not listed (only `assigned_to = me`); Jira issues are not included.
- Server API: `GET /api/notify` (`?refresh=1` = ask Redmine now), `POST /api/notify/seen` `{ids: [...]}` / `{ids: [...], unread: true}` / `{all: true}`; both need the `X-Requested-By: dashboard` header and a valid Redmine login.
