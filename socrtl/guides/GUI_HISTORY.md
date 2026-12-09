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

Tick **Auto snapshot** in the title bar (or in the *Changes & snapshots* panel) to keep a snapshot of every applied change, so you can browse or compare it later. Each one costs about one copy of the design model (for example ~19 MB for a 244-instance SoC). The setting is stored in the database. CLI: `socbuilder snapshots auto on|off`.

## Browse an older snapshot (read-only)

1. Open the **Snapshot** list in the title bar. Snapshots are listed by date and time with their kind (`2026-12-04 11:22:48 ✓ checkpoint`, `· auto`, `· working`); the newest is marked *(latest)*. The id is in the tooltip. Older working snapshots are hidden behind *▾ show all N snapshots*.
2. Pick one. Or click a row in the *Changes & snapshots* panel.
3. A banner says *Viewing an older snapshot — read-only*; the snapshot chip says *read-only snapshot*. Hierarchy, schematic, Problems, trace and search show that build.
4. Edits, waivers and recipe runs that apply are disabled (their buttons say why). Click **Back to latest** to change the design again.

## The Changes & snapshots panel

Activity bar > **Changes & snapshots** (camera), or the command palette (*Design: Applied changes (undo)*). It has two parts.

### Applied changes (History) and Revert

Every change set applied through the GUI (edits, Change set, recipe steps, project.yaml edits from the Explorer) is listed with its summary, the time it was applied and the files it wrote.

1. Press **Revert** on a row.
2. Confirm: the files it wrote are restored and the design is recompiled.

The revert is refused when a file was edited after the apply. Ctrl+Z in the schematic reverts the last applied change set (with confirmation). Reverted rows stay listed as *reverted*.

### Snapshots and cleanup

The list shows every snapshot with its date, kind (checkpoint / auto / working), *latest*, estimated size, id, status and why it is kept; the header gives the count and database size (and free space inside).

To clean up:

1. Press **Clean up…**.
2. Set the options; they pre-tick what they would remove: **Keep newest** N candidates, **Older than (days)**, **keep auto** (remove only working snapshots), **include checkpoints**.
3. Tick or untick any row yourself (checkpoints too); **Select all removable (N)** / **Select none**.
4. Press **Remove N selected and compact** and confirm. The database is compacted so the file shrinks. With nothing ticked, **Compact only** gives free space back.

Never removable (the box is disabled and says why): the latest snapshot, the first build, and any snapshot a selection set or export plan refers to. A snapshot is removed whole or not at all. CLI: `socbuilder snapshots clean`.

## Compare snapshots

Activity bar > **Compare snapshots**, or View > **Compare snapshots…**.

1. Pick **From** and **To** (⇄ swaps them). By default the two newest.
2. Press **Compare**.
3. Chips summarise the differences; click one to open its section:

- Instances added / removed
- Modules added / removed
- Ports added / removed / changed
- Connections changed (port: old → new binding)
- Parameters changed (parameter: old → new)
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
