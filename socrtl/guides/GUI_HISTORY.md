# Snapshots, history and comparing

Every build of the design is an immutable **snapshot**: a complete copy of the compiled design model with its findings. Snapshots let you browse an earlier state read-only and compare two builds. The **History** of applied changes lets you undo them.

## Snapshot kinds

| Kind | Made by | Kept? |
|---|---|---|
| **checkpoint** | **Build & Check**, opening a project in the desktop app, the end of a recipe run (the first build is one too) | yes, until a cleanup that includes checkpoints |
| **auto** | an applied change (apply, revert, recipe step) while **Auto snapshot** is on | yes, until a cleanup |
| **working** | an applied change while Auto snapshot is off (default) | no: the next compile replaces it (at most one exists) |

The design is recompiled after every applied change, so the views always follow the files. By default only Build & Check adds a snapshot that stays.

## Auto snapshot

Tick **Auto snapshot** in the title bar (or in the *Changes & snapshots* panel) to keep a snapshot of every applied change, so you can browse or compare it later. Older snapshots are stored compressed, so each kept one costs about 1/25 of a copy of the design model (for example ~0.8 MB for a 244-instance SoC whose latest snapshot takes ~19 MB); only the latest is kept uncompressed. The setting is stored in the database. CLI: `socbuilder snapshots auto on|off`.

## Browse an older snapshot (read-only)

1. Open the **Snapshot** list in the title bar. Snapshots are listed by date and time with their kind (`2026-12-04 11:22:48 ✓ checkpoint`, `· auto`, `· working`); the newest is marked *(latest)*. The id is in the tooltip. Older working snapshots are hidden behind *▾ show all N snapshots*.
2. Pick one. Or click a row in the *Changes & snapshots* panel.
3. A banner says *Viewing an older snapshot — read-only*; the snapshot chip says *read-only snapshot*. Hierarchy, schematic, Problems, trace and search show that build.
4. Edits, waivers and recipe runs that apply are disabled (their buttons say why). Click **Back to latest** to change the design again.

## The Changes & snapshots panel

Activity bar > **Changes & snapshots** (camera), or the command palette (*Design: Applied changes (undo)*). It has two parts.

### Applied changes (History) and Revert

Every change set applied through the GUI (edits, Change set, recipe steps, project.yaml edits from the Explorer) is listed with its summary, the time it was applied, the files it wrote, who applied it and its **ECR** number(s) (or *no ECR* and the reason).

### ECR numbers and the change record

- Before **Apply to RTL files**, type the **ECR** the change implements (e.g. `ECR0001`; several separated by spaces) and, optionally, its ticket's **Link** (Redmine / Jira / SPO page): the ECR number is what is shown everywhere, the link is where it points. A link given once is remembered for that ECR (typing ECR0001 again fills it in), or, when there is none, a **Reason (no ECR)**. The last ECR you typed is proposed again. A number that does not look like one (e.g. `ECR001`) is flagged. With `trace: required: true` in project.yaml, Apply stays disabled until an ECR or a reason is given.
- **ECR…** on a row sets or corrects the number later. It is recorded as an amendment (who, when): the change set itself is never rewritten. The row then says *(corrected)*.
- **Changes…** (panel header; also the Design overview's **Changes** tile) is one box with three tabs:
  - **By ECR**: why / who / when. Per ECR the changes, files, authors and last date, and the changes without an ECR in red. **Write the change report** writes the one report below (for the ECRs of the filter, if any). **Report…** on a row goes to the report of only that ECR.
  - **Change report**: writes ONE page with everything (see below). Click an ECR in the result to see it in *By ECR*.
  - **Equivalence**: the check below.
- **ECR filter** (record and review): type one or more ECRs (`ECR0001, ECR0002`), or click the ECR chips to add / remove them; `(no ECR)` = the changes applied without one; **all** clears it. The Design overview's module table has an **ECR** column.

1. Press **Revert** on a row.
2. Confirm: the files it wrote are restored and the design is recompiled.

The revert is refused when a file was edited after the apply. Ctrl+Z in the schematic reverts the last applied change set (with confirmation). Reverted rows stay listed as *reverted*.

### Change report (one page for designers, DV and reviewers)

**Changes…** > **Change report** (or **Change report…** after a recipe run) writes one folder with every change to the design's files since a build and the change log by ECR:

1. **Compare from**: *the baseline (first build)*, or a kept checkpoint.
2. **Title** (optional; it also names the folder), and whether to include the design structure comparison.
3. **Create report**. The result lists each file with +/- lines and where its changes came from:
   - **by SoC Builder**: an applied change set (an edit, the Change set, a recipe step: named with its step), validated by recompiling;
   - **outside SoC Builder**: another editor, a script, a new delivery: not validated by SoC Builder.
4. **Open the report**: one page, in this order - **Summary** (cards: files, change sets, ECRs, without an ECR, edited outside SoC Builder, equivalent modules), **By ECR**, **Change log** (every change set: when, ECR, what, reason, who, validated, files; reverted ones struck through), **Files & diffs** (side-by-side or unified, each change labelled with its ECR), **Design structure**, **Equivalence**, **Notes**. The bar at the top links the sections and has an **ECR filter**: click one or more ECR chips (or *no ECR*, *outside SoC Builder*) to show only their rows and diffs; *all* shows everything. File names in the tables jump to their diff. Print it for a PDF (it prints what the filter shows).

The folder is `reports/changes/changes_<title, ECR or files>_<date_time>/` next to project.yaml (never overwritten). It also has
`changes.patch`, `before/` and `after/` (only the changed files: `vimdiff before/FILE after/FILE`), `change-log.csv` (spreadsheets), `report.yaml` and
`README.txt`: zip or copy it to share. *Earlier reports* lists the previous ones.

A file edited outside SoC Builder needs its earlier text to show a diff: SoC Builder finds it in the change sets, the git
history, or the copies kept with `review: {keep_sources: true}` in project.yaml. Otherwise it is listed with its current text
only. CLI: `socbuilder review -t "TITLE"`.

### Check equivalence

**Equivalence** (toolbar, next to *Build & Check*; also *Build > Equivalence check…* and **Check equivalence…** at the top of Applied changes) proves that each module whose RTL changed since a build behaves the same as
before (SystemVerilog and VHDL):

1. **Scope**: empty for the whole design, or an instance path (for example `soc_top.u_cluster`).
2. **Compare with**: the baseline (first build), or a kept checkpoint.
3. **Check equivalence** (runs asynchronously with live progress and a **Cancel** button). Each changed module is compared on its own, with its sub-instances as black boxes; unchanged modules
   are not compared. Per module:
   - **EQUIVALENT**: proven equal for all inputs;
   - **NOT PROVEN**: the listed signals could not be proven equal (a real difference, or a change the check cannot see through,
     such as renamed registers or a sub-instance whose ports changed);
   - **INTERFACE CHANGED**: the ports changed (what a connect or add port does);
   - **NOT CHECKED**: with the reason.

Build & Check first (the check compares what is built). `yowasp-yosys` is bundled in both the Windows installer and the Linux installer's `runtime.tar`, so equivalence checks work offline out-of-the-box with no separate Yosys install needed. The result folder `reports/equiv/equiv_<scope>_<date_time>/` has the
Yosys scripts and logs. *Change report* can include it (*also check the equivalence*). CLI: `socbuilder equiv`.

### Snapshots and cleanup

The list shows every snapshot with its date, kind (checkpoint / auto / working), *latest*, estimated size, id, status and why it is kept; the header gives the count and database size (and free space inside).

To clean up:

1. Press **Clean up…**.
2. Set the options; they pre-tick what they would remove: **Keep newest** N candidates, **Older than (days)**, **keep auto** (remove only working snapshots), **include checkpoints**.
3. Tick or untick any row yourself (checkpoints too); **Select all removable (N)** / **Select none**.
4. Press **Remove N selected and compact** and confirm. The database is compacted so the file shrinks. With nothing ticked, **Compact only** gives free space back.

Never removable (the box is disabled and says why): the latest snapshot, the first build, and any snapshot a selection set or export plan refers to. A snapshot is removed whole or not at all. Source copies kept for review reports (`review.keep_sources`) that no remaining snapshot uses are removed too. CLI: `socbuilder snapshots clean`.

## Compare snapshots

Activity bar > **Compare snapshots**, or View > **Compare snapshots…**.

1. Pick **From** and **To** (⇄ swaps them). By default the two newest.
2. Press **Compare**.
3. Chips summarise the differences; click one to open its section (with filter, CSV export, and clickable rows that jump to instances/RTL):

- Instances added / removed
- Modules added / removed
- Ports added / removed / changed
- Connections changed (port: old → new binding)
- Parameters changed (definition and per-instance parameter changes: old → new)
- Signals added / removed
- Files changed
- Findings added / resolved

Use it for ECO review: what a delivery or a set of edits really changed. With only one snapshot, apply an edit or rebuild after changing files first (keep *Auto snapshot* on to have one per change).

## Files changed outside the GUI

When source files change on disk (an editor, a new delivery), a banner names them and the snapshot chip says *files changed — rebuild*: the design shown is the last build. Press **Build & Check** to make a new checkpoint.

## Related

- [Editing the design](help:gui-edit): how changes are planned and applied.
- [Recipes](help:gui-recipes): save applied changes from History and replay them on a new delivery.
- [Export and filelists](help:gui-export): *Only changed files* exports what changed since an earlier version.
