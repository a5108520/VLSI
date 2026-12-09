# Export and filelists

Copy RTL out of the project into a new folder, or write the filelist of some blocks, with exactly the files they need. The file set is derived from the compiler (the definitions the instances need, packages, included headers), in the project's compile order. Your project is never modified.

## Open it

**File > Export Design…**, **File > Generate Filelist…**, the **Export & filelist** icon at the bottom of the activity bar, or *Export…* in the Selection sets panel. All open **Export & filelists**, a workspace with four parts. Design versions are shown by build date / time (the id in the tooltip).

## 1. Export files

Copy design files into a folder.

| What to export | Meaning |
|---|---|
| *Only changed files* | Files that differ since an earlier version (**Changed since**). Optional **Original files**: a folder with the original RTL, to also write a `.patch`. A banner warns that these files need the original design to build ("Not standalone") |
| *Selected blocks* | The blocks chosen in part 2 and the files they need |
| *Selected blocks + new top* | The same with a generated top (set it up in part 3) |
| *Whole design* | Everything |

1. Choose **What to export** (table above).
2. **Version**: which build to export.
3. **Save to folder**.
4. Options: *Add a patch file (the diff of the changes)*, *Add a record of how it was made (version, tool, commands)*.
5. **Preview** lists the files that will be written; **Export…** writes them.

For a folder that builds on its own, choose *Selected blocks + new top* or *Whole design*.

## 2. Filelist for selected blocks

A `.f` (VCS / Xcelium / Slang) with only what the chosen blocks need.

1. Type an instance path (for example `soc_top.u_gpu`) and **Add**; select one and **Remove**. One block is the top of the filelist; several have no single top.
2. **Saved selection**: *load…* a saved set, or **Save…** the current blocks as a named selection set.
3. **Format**: *.f for VCS / Xcelium / Slang* or *SoC Builder project.yaml*.
4. **Include**: *Only the blocks' own files*, *Their files + everything instantiated below*, *Everything needed to compile them (recommended)* or *Everything, strictly self-contained*.
5. The table lists each file and what needs it; the summary gives source files, the top and include files (found through `+incdir`, not compiled on their own), and any missing file or module.
6. Click a file, then **Why is this file needed?…** to see why it is part of the filelist.
7. **Show filelist…** shows the text.

Defines, include folders and compile order are kept as in the project.

## 3. Take blocks out as a separate design

For example to give one subsystem to another team, or to simulate it alone. It copies the blocks picked in part 2 (with every file they need) into a new folder and writes a **new top module** that instantiates them, so the folder compiles without the rest of the SoC.

1. **Top module**: *Generate a new top* or *Use their existing parent*; **New top name**; **Save to folder**.
2. **Signals at the edge**: inputs the blocks get from outside them in the SoC, grouped by kind (clock, reset, bus, IRQ, ...). For each group choose *Make it a port* (usual for clocks / resets / buses), *Tie to a constant* (inputs only; give the value) or *Leave out*. Nothing is tied or connected for you.
3. **Review signals…**: check the list and tick *I checked the list: every signal is made a port, tied or left out on purpose.*
4. **Check it builds**: builds the result in a temporary folder; nothing is written yet.
5. **Export…** (enabled only after the review and a passing check).

*Folder contents (preview)* shows the tree that will be written.

## 4. Whole design

Copy the complete design into a folder and check that the copy builds.

1. **How**: *Copy every file*, or *Copy some, point to the rest (smaller)* (warns: not portable to another machine).
2. **Save to folder**, then **Preview** (the first lines of the filelist).
3. **Export…** runs the **build check**: files copied unchanged, compiles, top elaborates, same hierarchy, nothing missing.
4. **Build settings…** shows `export.yaml`, **How it was made…** shows `export.lock.json` (design version, tool version, file checksums), **Copy folder path** copies the output path.

## What the validation proves

Every export is built in a temporary folder and published only after validation passed: the exported tree recompiles and elaborates, the selected hierarchy is preserved, no dependency is unresolved, hashes match. A failed export is kept as `OUT.failed` with `validation.json`. Behaviour is not checked: that needs simulation.

The output contains the files, a generated `project.yaml`, `filelists/export.f`, `export.yaml` and `export.lock.json`. For designs with VHDL the export lists the build steps per tool (one `.f` cannot hold VHDL libraries).

## Selection sets

Named sets of instance paths (globs `*`, `**`, `[*]` allowed), re-resolved on each snapshot. Save them in part 2 (**Save…**); see them in the activity bar **Selection sets** panel, together with the saved Pattern Search selections. A snapshot that a selection set refers to is never removed by a cleanup.

## CLI only

Not in the GUI: stored export plans, including bind files (`--include-binds`), and restructuring a filelist with `edit extract-filelist` (the Change set's *Extract filelist* operation does this from the GUI). CLI: `socbuilder filelist --select PATH`, `socbuilder export run OUT --mode ...`.
