# Getting started

SoC Builder compiles your SystemVerilog / Verilog / VHDL project into a design model, checks it, and lets you explore and safely edit it. This guide covers opening a project, the window layout and Build & Check.
For a map of every menu and panel see [What's where in SoC Builder](help:gui-index).

## Open a project (desktop app)

The desktop app (the **SoC Builder** icon, or `socbuilder app`) has project entries in the **File** menu. They do not exist in `socbuilder serve`.

1. **File > Open Project…** → tab *Open project.yaml*.
2. Pick a recent project from the *Recent* list, or browse to a `project.yaml` (type a folder path and press Enter; network paths work; the first box lists drives / home, ↑ goes up one folder).
3. Click **Open**. The first open compiles the design (big designs take a while); later opens are instant. The window then switches to the project.
   While it compiles, the dialog shows the elapsed time, the current stage and the last log lines. The full log is in
   `logs/compile_<date>_<time>.log` next to the `project.yaml` (or in the app's own project folder if that folder is read-only); a failed
   compile names the log file in its error. The log reads like a simulator's compile log: design files, progress, every error and
   warning with its file, line and source line, black boxes, top-level modules, a design summary, counts by code, stage times.
   **Cancel** (next to the progress) stops the compile at once, also in the middle of a long compiler stage; the project's
   database stays as it was.
   If the build fails, the design is empty (any compile error leaves nothing elaborated): a red banner says so, with **Show the
   errors**, **Black-box undefined modules…** (modules instantiated but defined nowhere, e.g. standard cells or memories) and
   **Build & Check**.
   VHDL-93 case statements GHDL rejects (*choice subtype is not locally static*) are asked about in the same dialog:
   **Option 1 - the designer fixes the RTL** (the suggested change for each is shown) or **Option 2 - the designer agrees**
   that SoC Builder makes that change in a copy for its own compile only (files on disk unchanged; recorded in project.yaml
   `compat:` with who and when). Black boxes and this choice are applied together, with one rebuild.
4. A project that already has a database opens at once if nothing changed. If files changed since its last build, the dialog lists
   them: **Rebuild now** (only what changed is recompiled; compiler runs with unchanged inputs are reused) or **Open as is**.
5. **Missing RTL**: if files of the project are not on disk, or modules are used but defined nowhere, the dialog lists them and asks
   **Black-box and continue?** Yes adds them to `project.yaml` (a marked `blackbox:` block at its end) and compiles again: missing files
   are skipped, those modules become black boxes (ports only). You can also manage black boxes from the CLI with `socbuilder blackbox`. See [project.yaml: black boxes](help:project-yaml).

Everything you do to a project is also written to `logs/socbuilder.log` next to its `project.yaml`: opened, compiled (with the log file),
black boxes added, changes applied / reverted, Build & Check, files saved, recipes run, exports.

Every key of `project.yaml` is described in the [project.yaml guide](help:project-yaml) (Help menu).

## New project from a filelist

Already have a VCS / xrun `.f`?

1. **File > New Project from Filelist…** (tab *New from filelist (.f)*).
2. Browse to the `.f` and select it.
3. Type the **Top module** (for example `soc_top`); *Project name* is optional (default: the folder name).
4. Click **Create & open**. A `project.yaml` that *references* the filelist (nothing is copied) is written next to it, compiled and opened.

## Recent projects

**File > Recent: name** switches back to one of the last projects. Double-clicking the **SoC Builder** icon opens the app with **no project**: a welcome page with *Open Project…* (the built-in demo
and the recent projects are listed there), *New Project from Filelist…* and *Connect to Server…*. Dropping a `project.yaml` on the
icon opens that one (compiled in the window with progress when needed). If SoC Builder is already running, the icon opens a
new window of it (one SoC Builder per user, so two never compile the same project at once).

## The window

| Area | What is there |
|---|---|
| Title bar | Menus, the search box (Quick Open), snapshot chip, Up one level, **Build & Check**, Top, Compile PASS / FAIL, snapshot list, **Auto snapshot**, **Issues: N**, theme button |
| Activity bar (far left) | Icons that open the left-dock panels (Hierarchy, Explorer, Interfaces, IP catalog, Selection sets, Changes & snapshots, Recipes) or a tab / dialog (Design overview, Pattern search, Compare snapshots, Export) |
| Left dock | The chosen panel |
| Editor area | Tabs: Schematic, RTL files, Trace, Connection composer, Edit, Change set, ... |
| Bottom dock | **Problems**, **Output**, **Connections** |
| Right inspector | **Properties**, **Outline**, **Connectivity** |
| Status bar | Project, top, snapshot id, build result, issue count, open file, current scope |

- **Resize** any dock by dragging its edge; the bottom dock can be minimised (▾ / ▴) or dragged taller.
- **Show / hide docks**: View > *Left dock* / *Inspector* / *Bottom dock*, or Ctrl+B (left), Ctrl+J (bottom), Ctrl+Alt+B (inspector).
- **Split editor**: the button at the right of the tab strip, or View > *Split editor*, shows a second editor group (for example the schematic and an RTL file side by side).
- **Theme**: dark (default) or light, with the sun / moon button or View > *Theme*; the choice is remembered.
- **Output** (bottom dock) logs what the GUI did: load, build, apply, trace. Compiler errors are listed there.

## Build & Check

**Build & Check** (title bar, or **Build** menu) recompiles the project, elaborates it, runs every design check and keeps the result as a *checkpoint* snapshot.

- **Compile PASS / FAIL** is the compiler result only: the RTL parsed and elaborated without compiler errors.
- **Issues: N** counts the design-check findings (CONN, IF, ...), listed in **Problems**. A design can be Compile PASS and still have errors. See [Findings, checks and waivers](help:gui-checks).
- When source files were changed outside the GUI, a banner names them and offers **Build & Check**; the snapshot chip says *files changed — rebuild*.
- When `project.yaml` changed since the last build, the Explorer offers **Build & Check** too.
- When the design was built by an older SoC Builder, a banner says the findings may be outdated, with **Build & Check now**. (The desktop app rebuilds on open after an update.)

## Snapshots in one paragraph

Each build is an immutable **snapshot** of the compiled design. **Build & Check** keeps a *checkpoint*. After an applied edit the design is recompiled too: that is a *working* snapshot (replaced by the next compile) or, with **Auto snapshot** ticked, an *auto* snapshot that is kept. Pick an older snapshot in the title bar list to browse it **read-only** (edits are disabled until you click *Back to latest*). Details: [Snapshots, history and comparing](help:gui-history).

## Nothing is written until you apply

Edits are semantic operations (connect, add port, ...). Each one becomes a plan that is validated in a temporary copy and shown as a patch; your files change only when you tick *I reviewed this patch* and apply. Every applied change can be reverted. See [Editing the design](help:gui-edit).

## Windows app

- **Install**: run `SoCBuilder-Setup-<version>.exe`. No Python, internet or admin rights are needed. It installs for the current user, adds **SoC Builder** to the Start menu (desktop icon optional). The app starts with no project; *File > Open Project* lists the built-in demo design (showcase_soc) to try.
- **Portable**: unzip `SoCBuilder-<version>-portable.zip` anywhere and double-click `SoC Builder.cmd`.
- **Update**: run a newer Setup (projects and settings are kept). **Uninstall**: *Settings > Apps > SoC Builder*.
- The app opens in its own window (no tabs / address bar); the server behind it stops when the window closes.
- Each project's database and outputs are kept next to its project.yaml, in `db/` (only a project folder that cannot be written uses `%LOCALAPPDATA%\SoCBuilder\projects\<name>-<hash>`). Add `db/` to your svn / git ignore list.
- The log is `%LOCALAPPDATA%\SoCBuilder\logs\app.log`; a failure to open a project is also shown in a message box.
- Designs on a Linux server can be read and edited through the SMB share (line endings are kept). The project must use relative paths or `$ENV` variables: absolute `/design03/...` paths do not resolve on Windows. The desktop app does not inherit a shell's variables: give defaults with `env:` in `project.yaml` (see the [project.yaml guide](help:project-yaml)).
- Or work on the server directly: [Working on a remote Linux server](help:gui-remote).

## Linux app (like Verdi)

- **Install** once, into a folder you choose (RHEL / Alma / Rocky 8 or newer; no root, no internet, nothing from IT - everything is inside, including GHDL for VHDL and `yowasp-yosys` in `runtime.tar` for offline equivalence checks):
  `tar -xvf SoCBuilder-<version>-linux-x86_64.tar -C /tmp` then `sh /tmp/SoCBuilder-<version>-linux-x86_64/install.sh /folder/you/choose`.
  It ends with a check (`socbuilder doctor --gui`) that must say ok.
- **PATH**: bash `export PATH=/folder/you/choose/bin:$PATH`, csh / tcsh `setenv PATH /folder/you/choose/bin:$PATH`.
- **Start** from your ETX / VNC terminal: `socbuilder -gui` or `socbuilder -gui -project /proj/soc/project.yaml`. On the farm, like Verdi:
  `bs -os RHEL8 -M 64000 socbuilder -gui -project /proj/soc/project.yaml` (the window needs RHEL 8: `-os RHEL8`, not `"RHEL7 RHEL8"`).
  Without a window (LSF jobs, RHEL 7 too): `socbuilder -batch compile /proj/soc/project.yaml`.
- **Large SoCs / shared disks**: set `SOCBUILDER_COMPILE_TIMEOUT` (seconds, default `900`) when compiling very large designs, and set `SOCBUILDER_DB` (for example `/tmp/$USER/design.db`) to keep the SQLite database on a local disk when the project lives on NFS/SMB.
- It opens its own window (not a browser); closing it stops SoC Builder. If the window does not open, `socbuilder doctor --gui` says why.
- **Update**: install the newer tar into the same folder. **Uninstall**: delete the folder.
- The PC and Linux use the same project: its database and outputs are next to `project.yaml` (`db/`).

## Next

- [Exploring the design](help:gui-explore): hierarchy, schematic, search, RTL.
- [Tracing connections](help:gui-trace): drivers, loads, paths.
- [Editing the design](help:gui-edit): connect, change set, IP, restructure.
