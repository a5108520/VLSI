# Export and filelists

Copy RTL out of the project into a new folder, or write the filelist of some blocks, with exactly the files they need. The file set is derived from the compiler (the definitions the instances need, packages, included headers), in the project's compile order. Your project is never modified.

## Open it

**File > Export Design…**, **File > Generate Filelist…**, the **Export & filelist** icon at the bottom of the activity bar, or *Export…* in the Selection sets panel. All open **Export & filelists**. **Design version** in the title bar chooses which build to use; versions are shown by build date / time (the id in the tooltip).

It is a short wizard. Each step appears only when the choices above it need it:

1. **What do you want to make?** *Files in a folder*, *A filelist* or *Design dossier (HTML)*.
2. **How much?** (files only) *Only changed files*, *Selected blocks*, *Selected blocks + new top* or *Whole design*.
3. **Which blocks?** (only for selected blocks, a new top, or a filelist).
4. **Options** for exactly that choice, with its Preview / Check / Export buttons.

## How much? (files in a folder)

| Choice | Meaning |
|---|---|
| *Only changed files* | Files that differ since an earlier version. Needs the original design to build ("Not standalone") |
| *Selected blocks* | The chosen blocks and every file they need |
| *Selected blocks + new top* | A separate design with a new top module: it builds without the rest of the SoC |
| *Whole design* | Every file of the design |

For a folder that builds on its own, choose *Selected blocks + new top* or *Whole design*.

**Where the files go.** Every output of one session goes into ONE run folder next to `project.yaml`: `out/out_<what>_<YYYY-MM-DD_HHMM>/` (`_2`, `_3` if the name exists; nothing is overwritten), with `export/`, `filelist/` and `dossier/` inside, a `README.txt` and a `run.yaml` listing what was written; `out/index.html` lists every run. The first export or dossier in the Export & filelists window creates the run; every later output of that window goes into it; *New run* starts another. `output_dir:` in project.yaml or the environment variable `SOCBUILDER_OUTPUT_DIR` changes the root (e.g. for a read-only project). `GET /api/outputs` lists the runs.

## Folders: inputs, state and outputs

Next to `project.yaml`:

| Folder | Kind | What |
|---|---|---|
| `rtl/`, `project.yaml` | input | your design; only a change set you apply modifies it |
| `recipes/rtl/`, `recipes/io/` | input | recipes to replay on a new delivery |
| `waivers/waivers.yaml` | input | reviewed waivers (an older `waivers.yaml` beside project.yaml is still read) |
| `io/` | input / state | IO Studio working states and virtual systems |
| `db/`, `logs/` | state | snapshots, applied change sets, activity log |
| `out/out_<what>_<date_time>/` | output | one folder per session, with `export/`, `filelist/`, `dossier/`, `changes/`, `equiv/`, `checks/`, `io/` and `rtl/` (generated SystemVerilog + `rtl.f`) |

Generated RTL stays in the run folder until you add it to the project with a reviewed change set.

## Which blocks?

1. Type an instance path (for example `soc_top.u_gpu`) and **Add**; select one and **Remove**.
2. **Saved selection**: *load…* a saved set, or **Save…** the current blocks as a named selection set.

There is one list: it is kept when you change the choices above, so you can pick the blocks once and then make a filelist, an export or a new top from them.

## Only changed files / Selected blocks

1. *Only changed files*: **Changed since** (an earlier version) and, optionally, **Original files**: a folder with the original RTL, to also write a `.patch`.
2. **Save to folder**.
3. Options: *Add a patch file (the diff of the changes)*, *Add a record of how it was made (version, tool, commands)*.
4. **Preview** lists the files that will be written; **Export…** writes them.

## A filelist

A `.f` (VCS / Xcelium / Slang) or `project.yaml` with only what the chosen blocks need. Nothing is copied: it points at the project's own files. One block is the top of the filelist; several have no single top (for one, choose *Files in a folder → Selected blocks + new top*).

1. **Format**: *.f for VCS / Xcelium / Slang* or *SoC Builder project.yaml*.
2. **Include**: *Only the blocks' own files*, *Their files + everything instantiated below*, *Everything needed to compile them (recommended)* or *Everything, strictly self-contained*.
3. The table lists each file and what needs it; the summary gives source files, the top and include files (found through `+incdir`, not compiled on their own), and any missing file or module.
4. Click a file, then **Why is this file needed?…** to see why it is part of the filelist.
5. **Show filelist…** shows the text.

Defines, include folders and compile order are kept as in the project.

## Selected blocks + new top

For example to give one subsystem to another team, or to simulate it alone. It copies the chosen blocks (with every file they need) into a new folder and writes a **new top module** that instantiates them, so the folder compiles without the rest of the SoC.

1. **Top module**: *Generate a new top* or *Use their existing parent*; **New top name**; **Save to folder**.
2. **Signals at the edge**: inputs the blocks get from outside them in the SoC, grouped by kind (clock, reset, bus, IRQ, ...). For each group choose *Make it a port* (usual for clocks / resets / buses), *Tie to a constant* (inputs only; give the value) or *Leave out*. Nothing is tied or connected for you.
3. **Review signals…**: check the list and tick *I checked the list: every signal is made a port, tied or left out on purpose.*
4. **Check it builds**: builds the result in a temporary folder; nothing is written yet.
5. **Export…** (enabled only after the review and a passing check).

*Folder contents (preview)* shows the tree that will be written.

## Whole design

Copy the complete design into a folder and check that the copy builds.

1. **How**: *Copy every file*, or *Copy some, point to the rest (smaller)* (warns: not portable to another machine).
2. **Save to folder**, then **Preview** (the first lines of the filelist).
3. **Export…** runs the **build check**: files copied unchanged, compiles, top elaborates, same hierarchy, nothing missing.
4. **Build settings…** shows `export.yaml`, **How it was made…** shows `export.lock.json` (design version, tool version, file checksums), **Copy folder path** copies the output path.

## Design dossier

One self-contained HTML page (works offline, prints well) to mail or archive. The header shows the scope, top, snapshot, build time and compile status, with KPI cards: instances, boundary I/O, compile errors, check errors, changed files. Then numbered sections, each with filters and a search box where useful:

| Section | What it shows |
|---|---|
| Boundary I/O | Only the ports of the chosen scope (no submodule pins), grouped as clock / reset / DFT / interrupt / bus / data: direction, width, range, type, interface, and what each port connects to inside the scope (`open` when nothing) |
| Interfaces on the boundary | Protocol, role, parameters, missing required members |
| Block diagram | The schematic picture, with zoom |
| Errors & findings | Compile diagnostics (whole design) and check findings, by severity |
| Change & review report | The changed files and change sets |
| Elaborated hierarchy | Repeated copies collapsed (`g_gpc[*]` ×4), with a toggle to show every instance |
| Module parameters | One card per module |
| Filelist | The compile closure as a `.f`, with *Copy* |

1. **Scope**: an instance path, or empty for the whole design.
2. *Add the filelist*, *Add the change / review record*.
3. **Download dossier…** downloads `design-dossier.html`.

The schematic picture is included only when that scope is the one open in the schematic view; otherwise the result line says *no schematic picture*.

## What the validation proves

Every export is built in a temporary folder and published only after validation passed: the exported tree recompiles and elaborates, the selected hierarchy is preserved, no dependency is unresolved, hashes match. A failed export is kept as `OUT.failed` with `validation.json`. Behaviour is not checked: that needs simulation.

The output contains the files, a generated `project.yaml`, `filelists/export.f`, `export.yaml` and `export.lock.json`. For designs with VHDL the export lists the build steps per tool (one `.f` cannot hold VHDL libraries).

## Selection sets

Named sets of instance paths (globs `*`, `**`, `[*]` allowed), re-resolved on each snapshot. Save them in **Which blocks?** (**Save…**); see them in the activity bar **Selection sets** panel, together with the saved Pattern Search selections. A snapshot that a selection set refers to is never removed by a cleanup.

## CLI only

Not in the GUI: stored export plans, including bind files (`--include-binds`), and restructuring a filelist with `edit extract-filelist` (the Change set's *Extract filelist* operation does this from the GUI). CLI: `socbuilder filelist --select PATH`, `socbuilder export run OUT --mode ...`.
