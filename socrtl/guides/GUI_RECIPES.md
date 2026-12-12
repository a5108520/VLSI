# Recipes

A **recipe** is a saved list of changes you can replay each time a new version of the original design is delivered. Each step holds the semantic operations of one change set (connect, add port, bulk connect, move instances, ...), never a text patch, so it is re-planned on the CURRENT design, validated in a temporary copy, and applied only when it validates.

## Two kinds, one folder

All recipes live in `recipes/` next to `project.yaml`:

| Kind | Folder | Holds | Replayed in |
|---|---|---|---|
| Design recipes | `recipes/rtl/` | steps of design operations | the Recipes panel |
| IO recipes | `recipes/io/` | IO Studio decisions for one module | IO Studio (Recipe tab) |

Design recipes saved by older versions directly in `recipes/` are still found: they carry a **recipes/** badge, and a note offers **Move to recipes/rtl/** (CLI `socbuilder recipe migrate`).

## The Recipes panel

Activity bar > **Recipes**, or the command palette (*Design: Recipes*). It lists every recipe:

- **Design recipes** (`recipes/rtl/ · N`): name, number of steps, variables used, description; an **auto-apply** badge when set.
- **IO recipes** (`recipes/io/ · N`): name, **IO** badge, module, number of cell decisions and actions *by regex*.
- Buttons: **+ New recipe from History…**, **Open recipe file…**, **↻** (reload the folder).

Click a recipe to open it.

## Save a recipe

**From History** (several applied changes, one step each):

1. Recipes panel > **+ New recipe from History…**.
2. Tick the applied changes (listed oldest first).
3. Give a **Name** (letters, digits, `_ . -`) and an optional **Description**.
4. **Save recipe (N steps)**.

**From the Change set** (the queued operations as one step): **Save as recipe…** in the Change set tab, then type the name. See [Editing the design](help:gui-edit).

Then edit the YAML to replace fixed names by `${VARIABLES}`.

## The recipe file

Every recipe shows its steps in words **and** the file as it is, in the **Recipe file** box:

- **copy** copies the YAML.
- **Edit** opens it in an editor. **Save** (or Ctrl+S) checks it first: an invalid recipe (bad YAML, unknown operation or field, an IO recipe without `kind: io`, ...) is refused with the reason and nothing is written. Comments and layout stay as you wrote them. A different `name:` **renames** the recipe (refused when that name exists). **Cancel** drops the edit.

```yaml
# recipes/rtl/hook_dft.yaml
name: hook_dft
description: scan_mode to the GPU
auto_apply: true                             # optional
variables: {SRC: soc_top.scan_mode}          # defaults; ${SRC} in any string of the operations
steps:
  - title: connect scan_mode
    operations:
      - {operation: connect, source: "${SRC}", destination: soc_top.u_cluster.u_accel.u_gpu.scan_mode, strategy: PROMOTE_THROUGH_PORTS}
```

## Replay a design recipe

1. Open the recipe in the panel: its steps, the operations of each, and the **Variables**. Required variables (outlined, *required*) must be filled; the defaults come from the file.
2. Optional: **From step** N, and **continue on error** (run the following steps even when one is refused or fails).
   **ECR**: the request the applied steps implement (or a reason when there is none). A recipe can carry it itself: `refs: ECR0001` at the top (every step) or in a step; typed here, it replaces that for this run. With `trace: required: true` in project.yaml every step must have one, checked before anything is applied.
3. **Dry run**: plans and validates the first step to run on the current design; nothing is written. (Later steps need the earlier ones applied.)
4. **Run (apply)** (asks first): each validated step is applied to the project files and the design is rebuilt before the next. When the recipe completes, a Build & Check checkpoint is made.

Each step then shows its status, the reason and the files it wrote:

| Status | Meaning |
|---|---|
| APPLIED | validated and written; the design was rebuilt before the next step |
| VALIDATED | validated in a temporary copy, nothing written (dry run) |
| ALREADY_DONE | the design already has this change: skipped |
| REJECTED | the plan was refused on the current design (the reason says what changed) |
| FAILED | validation failed in the temporary copy |
| ERROR | could not be planned |
| SKIPPED | not run (after a stop) |

A refused or failing step stops the run unless *continue on error* is ticked.

After a run that applied steps:

- **The run is written at the end of the recipe file** as comments (shown in *Recipe file*), for example:

  ```yaml
  # >>> last run: written by SoC Builder (comments only; ignored when the recipe is replayed)
  # 2026-12-11 14:02  design now: snapshot snap-1a2b...
  #   step 1 connect scan_mode: APPLIED  changes/plan-3f9a...
  #     rtl/cluster_top.sv  +4 -2
  #     rtl/soc_top.sv  +2 -1
  # <<< last run
  ```

  Each run replaces the block; a replay ignores it. A recipe file from another folder is not written.
- **Change report…** writes one page with every change since the baseline build (see [History](help:gui-history)): the files of
  each step are marked *by SoC Builder* with the recipe and step; edits made by hand are marked *outside SoC Builder*.

## Fix and continue

When a run stops at step N:

1. **→ Change set** on that step puts its operations into the Change set: adjust them and apply by hand (or edit the recipe file).
2. Then **continue from step N** (runs it again) or **skip it** (continues with N+1). Both set *From step*; press **Run (apply)** again.

Every applied step is an ordinary change set: it appears in History and can be reverted (see [Snapshots, history and comparing](help:gui-history)). A replay proves structure and connectivity like every edit, not functional equivalence: *Check equivalence…* in the [History](help:gui-history) panel proves that for the changed modules.

## Auto-apply

Tick **auto-apply on later runs** in an opened recipe: `auto_apply: true` is stored in the file, and from then on the CLI `socbuilder recipe run NAME` applies each validated step without `--yes`. The GUI always offers *Dry run* and *Run (apply)*. The panel shows the *auto-apply* badge.

## Recipes from another folder

1. **Open recipe file…**: type or paste the path of a `.yaml` (or of a folder to browse) and **Open**, pick a *Recent* file, or browse from the project folder (folders and `.yaml` files; recipes show their name and step count, other files *not a recipe*).
2. The file opens under **Opened file**: dry-run or run it from where it is.
3. **Copy into project** copies it into `recipes/rtl/` as it is (replacing a recipe of the same name asks first). A recipe opened from another folder is not edited here: copy it in first.

These are files on the machine running SoC Builder (the server, when connected to one).

## IO recipes

IO recipes are saved in IO Studio (*Recipe* tab > *Save*). In the Recipes panel an IO recipe shows:

- its module and instance(s), the structure levels, rulesets, the number of columns, cell decisions and TOP records;
- **Replayed by regex on the next delivery**: actions chosen by a port regex (a bulk column set, a signal reach, a column fill) are stored as operations and re-run by the regex, so new ports that match get the same treatment;
- the **Recipe file** box (copy, Edit, as above);
- **Preview in IO Studio…**: opens IO Studio on its module, Recipe tab, to preview (applied / already so / stale per decision) and then apply;
- **Delete**.

Details: the [IO Studio guide](help:io-studio) (Help menu).

## Delete

**Delete** at the bottom of an opened recipe removes its file (asks first).
