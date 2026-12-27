# What's where in SoC Builder

A map of the window: every menu item, every panel and dock, with one line on what it does and the guide that explains it.
Menu items that cannot be used right now are disabled and say why in their tooltip (for example "select an instance first" or "read-only: viewing an older snapshot").

## Title bar

| Item | What it does | Guide |
|---|---|---|
| Search box (*Search instances, files, commands*, Ctrl+P) | Quick Open: fuzzy-find an instance or a compiled file; type `>` for commands | [Exploring the design](help:gui-explore) |
| Snapshot chip | *elaborated*, *read-only snapshot* or *files changed — rebuild* | [Snapshots, history and comparing](help:gui-history) |
| Up one level (back arrow) | The schematic shows the parent scope | [Exploring the design](help:gui-explore) |
| **Build & Check** | Recompile the project, run the checks, keep a checkpoint snapshot | [Getting started](help:gui-start) |
| Top / Compile PASS or FAIL | The top module; the compiler result only (not the design checks) | [Findings, checks and waivers](help:gui-checks) |
| Snapshot list | Pick an earlier snapshot to browse it read-only | [Snapshots, history and comparing](help:gui-history) |
| **Auto snapshot** box | Keep a snapshot of every applied change | [Snapshots, history and comparing](help:gui-history) |
| Version, project | The SoC Builder version and the open project | - |
| **Issues: N** | Count of active findings; click to open Problems | [Findings, checks and waivers](help:gui-checks) |
| Sun / moon button | Switch dark / light theme | [Getting started](help:gui-start) |
| **remote: server** badge | Shown when connected to a server; *← back to local* | [Working on a remote Linux server](help:gui-remote) |

## File menu

| Item | What it does | Guide |
|---|---|---|
| Open Project… | Open a `project.yaml` (desktop app only) | [Getting started](help:gui-start) |
| New Project from Filelist… | Write a `project.yaml` for a VCS / xrun `.f` and open it (desktop app only) | [Getting started](help:gui-start) |
| Recent: *name* | Switch to a recently opened project (desktop app only) | [Getting started](help:gui-start) |
| Connect to Server… | Open a design that lives on a Linux server | [Working on a remote Linux server](help:gui-remote) |
| Export Design… | Open *Export & filelists* | [Export and filelists](help:gui-export) |
| Generate Filelist… | Open *Export & filelists* | [Export and filelists](help:gui-export) |
| Edit RTL (open the RTL editor)… | Open the RTL source tab | [Editing the design](help:gui-edit) |

## View menu

| Item | What it does | Guide |
|---|---|---|
| Theme: switch to Light / Dark | Change the theme (remembered) | [Getting started](help:gui-start) |
| Split editor | Show a second editor group | [Getting started](help:gui-start) |
| Left dock / Inspector / Bottom dock | Show or hide each dock | [Getting started](help:gui-start) |
| Grouped schematic / Pins schematic | The two schematic views | [Exploring the design](help:gui-explore) |
| Problems | Open the Problems view | [Findings, checks and waivers](help:gui-checks) |
| Trace tab | Open the Trace tab | [Tracing connections](help:gui-trace) |
| RTL source | Open the RTL source tab | [Exploring the design](help:gui-explore) |
| Design overview | Counts, module table, findings by check | [Exploring the design](help:gui-explore) |
| Compare snapshots… | What changed between two builds | [Snapshots, history and comparing](help:gui-history) |

## Go menu

| Item | What it does | Guide |
|---|---|---|
| Go to top | Schematic scope = the top module | [Exploring the design](help:gui-explore) |
| Up one level | Schematic scope = the parent | [Exploring the design](help:gui-explore) |
| Go to selected instance | Schematic scope = the selected instance | [Exploring the design](help:gui-explore) |
| Quick open… (Ctrl+P) | Find an instance or file | [Exploring the design](help:gui-explore) |
| Command palette… (Ctrl+Shift+P) | Every menu item plus view commands | [Exploring the design](help:gui-explore) |
| Port map of the selected instance | Every port with its connection and status | [Exploring the design](help:gui-explore) |

## Design menu

| Item | What it does | Guide |
|---|---|---|
| Add IP… | Open the IP catalog panel | [Editing the design](help:gui-edit) |
| Connect… | Open the Connection composer | [Editing the design](help:gui-edit) |
| Change set (ports, signals, connections, parameters)… | Queue edits, then one preview and apply | [Editing the design](help:gui-edit) |
| IO Studio (.io of the selected instance's module)… | Build or check the `.io` file of a module | [IO Studio guide](help:io-studio) |
| Virtual Design Studio (several instances in a virtual hierarchy → .io)… | Place instances in a virtual hierarchy and build their IO | [IO Studio guide](help:io-studio) |
| Replace IP / Compare Versions… | Move an IP instance to another version | [Editing the design](help:gui-edit) |
| Remove IP / Dependency Review… | Remove an instance after reviewing what depends on it | [Editing the design](help:gui-edit) |
| Change Parameter… | Change one parameter of an instance | [Editing the design](help:gui-edit) |
| Interface Compatibility… | The check table of an interface link | [Exploring the design](help:gui-explore) |
| Restructure / Extract Hierarchy… | Group sibling instances into a new module | [Editing the design](help:gui-edit) |
| Pattern Search & Bulk Selection… | Find objects by pattern, export them, bulk edit | [Exploring the design](help:gui-explore) |

## Trace, Build, Tools and Help menus

| Item | What it does | Guide |
|---|---|---|
| Trace > Trace drivers of selection | Trace a selected port / net back to its drivers | [Tracing connections](help:gui-trace) |
| Trace > Trace loads of selection | Trace it forward to its loads | [Tracing connections](help:gui-trace) |
| Trace > Find connection path… | Shortest connection path between two ports / nets | [Tracing connections](help:gui-trace) |
| Build > Build & Check | Same as the title bar button | [Getting started](help:gui-start) |
| Tools > IP Catalog | Open the IP catalog panel | [Editing the design](help:gui-edit) |
| Help > guides | These guides, the project.yaml guide and the IO Studio guides | - |
| Help > About SoC Builder | The version | - |

## Activity bar (far left) and left dock

Top to bottom. A panel entry opens or closes the left dock; the others open a tab or a dialog.

| Entry | What it does | Guide |
|---|---|---|
| Design overview (chip) | Opens the Design overview tab | [Exploring the design](help:gui-explore) |
| Hierarchy | The elaborated instance tree with search and issue badges | [Exploring the design](help:gui-explore) |
| Explorer | The project folder: files, their role in the build, add / remove sources | [Editing the design](help:gui-edit) |
| Pattern search (magnifier) | Opens Pattern Search & Bulk Selection | [Exploring the design](help:gui-explore) |
| Interfaces (bus) | Logical interfaces (AXI, APB...) and their links | [Exploring the design](help:gui-explore) |
| IP catalog (package) | Browse IPs, add one to the design | [Editing the design](help:gui-edit) |
| Selection sets | Saved export sets and saved search selections | [Export and filelists](help:gui-export) |
| Changes & snapshots (camera) | Applied changes with *Revert*; snapshots, auto snapshot, *Clean up…* | [Snapshots, history and comparing](help:gui-history) |
| Compare snapshots | Opens the Compare snapshots tab | [Snapshots, history and comparing](help:gui-history) |
| Recipes | Saved changes to replay on a new design delivery | [Recipes](help:gui-recipes) |
| Export & filelist (bottom) | Opens *Export & filelists* | [Export and filelists](help:gui-export) |

## Editor area (centre)

Tabs: **Schematic** (always there; switches between Abstract / Functional / Detailed **Logic Detail View** for an instance), any number of **RTL** files, **Trace**, **Connectivity** (instance connectivity table), **Connection composer**, **Edit**, **Change set**, **Design overview**, **Ports: instance** (the port map), **Path finder** and **Compare snapshots**. Tabs close with ×. The split button at the right of the tab strip shows a second group (draggable divider). See [Getting started](help:gui-start) and [Exploring the design](help:gui-explore).

## Bottom dock

| Tab | What it shows | Guide |
|---|---|---|
| Problems (N) | Findings: filter, group, details, waive, **Waivers (N)** drawer (edit/delete/prune, attach files), report | [Findings, checks and waivers](help:gui-checks) |
| Output | What the GUI did: load, build, apply, trace | [Getting started](help:gui-start) |
| Connections | The signals of the selected schematic connection | [Exploring the design](help:gui-explore) |

## Right inspector

| Tab | What it shows | Guide |
|---|---|---|
| Properties | The selected instance, port / net or connection, with action buttons | [Exploring the design](help:gui-explore) |
| Outline | The ports of the selected instance | [Exploring the design](help:gui-explore) |
| Connectivity | Drivers, loads and driven bits of the selected port / net | [Tracing connections](help:gui-trace) |

## Keyboard

| Keys | Action |
|---|---|
| Ctrl+P / Ctrl+Shift+P | Quick Open / Command Palette |
| Ctrl+B / Ctrl+J / Ctrl+Alt+B | Toggle left dock / bottom dock / inspector |
| Del | Disconnect the selected pin(s) or wire; on an instance: the remove dialog |
| Esc | Clear the selection / trace highlight |
| Ctrl+G / Ctrl+Shift+G | Group the selected instances / ungroup (flatten) the selected instance |
| Alt+drag | In the Schematic: regroup an instance (or selection) into a sibling or out to a parent breadcrumb |
| Ctrl+F | In RTL source or **Logic Detail View**: search within the current view |
| Ctrl+Z | Revert the last applied change set (asks first) |
| F12, Shift+F12, F2 | In the RTL: definition, references, rename |
| Alt+S, Alt+D, Alt+L | In the RTL: show in schematic, trace drivers, trace loads |
