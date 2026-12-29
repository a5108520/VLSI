# SoC Builder - changes

Releases use versions `YYYY.MM.NN` (year, month, release number) (`socbuilder --version`, the GUI title bar, `GET /api/health`).
Build a release with `python tools/release.py` (zip + sha256 + wheel in `dist/`).

## 2026.12.35

**Spec Studio panel.** Sections are a list on the left (one click, with a written / not written mark) instead of a drop-down; existing specs open from a list; Cancel drops unsaved text; Esc closes the panel.

## 2026.12.34

**Spec Studio in the app.** Right-click an instance (or Properties) > Spec Studio; live preview, Insert FSM / timing, add and remove sections. A block without sub-blocks shows its ports, registers and signals instead of an empty chapter; block diagrams keep the real instance names (`u_many`).

**New module.** The RTL box is a code editor (completion, snippets, hover, auto-closed begin/end); reserved words as names are refused before the preview. Logic Detail shows a reset value on the register, not as an unconnected constant.

## 2026.12.33

**Export dossier** (GUI button and `export dossier`) now uses the Spec Studio layout, with the written spec of the block when there is one. Virtual and wrapper scopes keep the previous layout.

## 2026.12.32

**Spec Studio.** RTL logic diagrams; wires with dots (joined) and hops (crossing); one **Design description** chapter with `fsm` and `timing` figures written as text; `socbuilder spec edit` (browser editor with preview, add or remove sections, no compiled design needed); draft specs and `spec shells`; the I/O table uses the IO Studio columns; `spec export --dossier` adds charts, findings, changes and filelist.

Windows build.

## 2026.12.31
(Built on 2026-12-28; the number follows 2026.12.30 so that it sorts as the newer release.)

**Spec Studio (first version).** `socbuilder spec new / check / refresh / export`, and **File > Specification...** in the app: an implementation spec per block in `spec/<name>/` (sections from a template, ports and sub-blocks from the RTL), edited in the panel, exported as one HTML page with the block diagram. Spec and dossier use a documentation-site layout.

**Level-by-level opening (large designs).** Each build also stores per-block data, so the first screen (summary, hierarchy, findings, top schematic) is served without loading the whole design. Rebuild the database once. The database is larger (about 2.6x on a 40k-instance test design) and saving it takes longer and more memory. Search, trace, editing and expanded blocks still load the whole design.

**Edit validation:** the progress log says why the full chip is compiled; module headers with macros can be stubbed (port widths are verified). `tools/why_full_validation.py` and `tools/time_design_load.py` diagnose slow cases.

## 2026.12.30
**Huge-design performance overhaul (Wave 6 — backend & GUI).**
- **Bounded `instance_connectivity` (86x faster on 5,000-load nets, 22x on `gen_real`)**: added `max_peers_per_port=200` (`0` = unlimited), `max_rows=2000` (`0` = unlimited), `ignore_clk_rst=False`, `truncated_ports` / `rows_truncated` / `skipped_clk_rst`, eliminated per-pop `_next_edges` and O(fanout) pass-through list allocations inside BFS, and added a 64-entry thread-safe LRU cache on `QueryService`. GUI `InstanceConnectivityView` now shows an actionable truncation banner with one-click *Hide Clk/Rst* and *Load all rows*.
- **Fast DB opening, `Graph`, `QueryService`, & `scope_graph`**: single-SQL `_load_packed` with parallel GIL-free `zlib.decompress`, `pydantic_core.from_json` + specialized fast `model_construct` entity decoding, `DesignModel.model_construct`, pipelined `save()`, and safe SQLite pragmas (`cache_size`, `temp_store=MEMORY`, read-only local-fixed-disk-only `mmap_size`); lazy full-chip indexes & sibling sort in `QueryService` (5.5x faster init), GC-paused local-binding `Graph` build (14x faster), and O(E) `scope_graph` eliminating O(E²) `kinds` / O(N²) `seen` / full-chip `port_order` scans (up to 4.9x faster on wide scopes).
- **API GZip & `/api/graph` caching**: added Starlette `GZipMiddleware(minimum_size=1024)` (>60% payload compression on large JSON endpoints) and a bounded 64-entry-per-snapshot serialized JSON cache for `GET /api/graph` evicted on snapshot prune.
- **Big-schematic & Logic Detail instant layout + paginated tables**: added 32-entry schematic ELK LRU cache, stale ELK Web Worker cancellation (`AbortSignal`), adaptive fast ELK tuning (`41..150` nodes / `121..500` edges), and pure-JS instant topological layered layout (`fastLayeredLayout` above 150 nodes or 500 edges; `fastLogicGeometry` above 400 nodes) with a `Fast layout · Xms` chip and one-click *Full ELK layout* button; paginated Connectivity, Problems, and Snapshot Diff tables to 200 rows initially (`Show +500/+200` / `Show all`; CSV exports all filtered rows).

**84x faster edit validation & planning (`fast-validate`).** Replaced eager full-chip dict builds in `PlanContext` with O(log N) bisect views (20x faster on 50k instances), added `for_validation=True` light compile mode (2x faster), and added sound automatic local-scope validation (`validation_scope="auto"|"full"`, port-interface child stubs, automatic full-chip fallback) with a `Fast local scope` badge and *Run full-chip validation* button in the preview (84.5x faster on 2,011-instance designs).

**Checks, Search, Path Finder, IO Studio, Equiv & Workbench polish (Wave 5).**
- Added sound `COMB001` combinational-loop check (Tarjan SCC + bit-slice-aware DFS excluding FF-broken feedback and disjoint slices) and optional `project.yaml` `checks: { disable, severity }` overrides.
- Added `loads:` / `drivers:` numeric range predicates and uncapped `POST /api/search/group-paths` for groups >200 matches; `mode=direct|resolved`, `max_depth`, and K-shortest `max_paths` in `GET /api/path` and Path Finder (with autocomplete, Open in Trace, and CSV export); single-request `POST /api/io/bulk-fill` and wired `DELETE /api/io/state` Start Over; flattened fixed-size unpacked-array blackbox stubs in `equiv_service`.
- Added responsive menubar breakpoints, editor tab middle-click/context menu/overflow dropdown, consistent read-only gating on older snapshots, structured Problems filters + Bulk waive filtered, Change Set move-down (`↓`), and Add IP parent-scope signal autocomplete.

**VHDL `process_trees`, lazy Logic Detail, SV `casez`/`casex`, Remote polish & CLI `edit` parity (Wave 4).**
- Exported synthesizable clocked/combinational VHDL `process(...)` trees in `ghdl/adapter.py`, decomposed SV `casez`/`casex`/`case ... inside` into `MUX` + wildcard equality (`==?`) in Logic Detail, switched Logic Detail indexing to O(log N) lazy per-instance slices, added 24-entry Logic Detail LRU layout cache, element-wise streaming `.fecache` gzip I/O, `RemoteDialog` request Cancel + VHDL unavailability banner, and CLI `edit` parity (`create-module`, `clone-instance`, `set-top`, `wrap-top`, `add-ip --leave-open`).

## 2026.12.29
**CLI parity & desktop DB override.** Added `socbuilder connectivity <instance>` (with `--direction`, `--mode`, `--limit`, `--csv`, `--json`), `socbuilder logic <target>` (instance or endpoint driving cones & process trees, `--max-ops`, `--only`, `--skip`, `--json`), `socbuilder blackbox` (`list`, `add`, `remove`), and `socbuilder waivers` (`list`, `add-file`, `remove-file`, `remove`, `prune`). `socrtl/apps/desktop.py` now honors `SOCBUILDER_DB` in `project_db()` and `run_app()`.

**IP & Waivers on-app disk browser.** Added `GET /api/fs/browse` (`mode=dir|file`, extension filters, `~` expansion, catalog/`ip.yaml`/`project.yaml` hints) and `idempotent` support on `POST /api/waivers/files`, plus a reusable `PathBrowser` modal wired into IP Catalog (`+ Catalog...`, New IP wizard) and Problems/Waivers (`Browse file...`, `Attach file...`, target waiver file picker).

**SV hierarchy restructuring expressions & slices.** `flatten_instance`, `move_instance`, `move_instance_out`, and `extract_hierarchy` now handle concatenations (including constants), slice bus connections (constant slice folding, split-slice bus ports, proxy wires + `assign`), operator expressions, multi-dim/indexed part-selects, implicit `.sig` bindings, and resolved `localparam`s; schematic drag-to-regroup is gated behind `Alt+drag`.

**Waiver CRUD, async equivalence, expanded trace/diff & GUI UX upgrades.** Added read-only `SnapshotStore` opens + HTTP 409 `StoreError` handling, `logic_service` cache pruning, waiver edit/delete/prune endpoints & UI, `DELETE /api/bulk_selections/{name}`, `GET /api/trace` (`stop_at_ff`, `ignore_clk_rst`, `bits`) and `GET /api/path` (`src_bits`, `dst_bits`), expanded `GET /api/snapshots/diff`, multi-step redo (`can_reapply`), non-blocking cancellable equivalence (`POST /api/equiv/start`, `GET /api/equiv/progress`, `POST /api/equiv/cancel`), scope back/forward history, dirty RTL tab badges, draggable split-editor divider, and debounced Command Palette search.

**Big-design validation, workspace, diff & search performance.** Added in-memory `CompilationManager(None).compile_project(..., persist=False)` validation path, directory-linked (symlink / NTFS junction) workspace staging, single-pass `diff_snapshots()`, O(A log P) prefix-max-end `drivers()`, and zero-disk-read `template_members()`. Updated `README.md`, `docs/SOC_BUILDER.md`, and `socrtl/guides/*.md`.

## 2026.12.28
**Instance connectivity trace (connected instances/cells table).** New `GET /api/instance/connectivity?path=<inst>&mode=resolved|direct` endpoint and GUI *Connectivity* tab showing every instance, cell, top port, constant, or logic block connected to a target instance. Includes clickable peer filter chips (incoming/outgoing counts), a sortable/filterable detail table (`Target Port`, `Dir`, `Width`, `Net`, `From (Instance : Port)`, `To (Instance : Port)`, `Peer Cell`, `Hops`), *Resolved* vs *Direct* mode toggle, unconnected port visibility, click-to-jump / trace actions, and CSV export. Reachable from the schematic node right-click menu (*Connectivity trace*), Properties panel (*Connectivity* button), right-hand Connectivity dock panel, and Command Palette.

**Big-design search and hierarchy performance.**
- `search_service`: memoized `where(region_id)` and `group_of(inst)`, `bisect`-accelerated `drivers()` with per-region caching and lazy evaluation, indexed candidate pruning for literal `name:`, `def:`, and `scope:` queries, and skipping full hit dictionary creation past `limit` while preserving exact `total`, `truncated`, `groups`, and `templates`.
- Hierarchy search: new server-side `GET /api/hierarchy/search?q=...&limit=...` endpoint; `HierarchyTree` now debounces and searches on the server instead of downloading the entire `depth=64` instance tree for large designs.
- `app.py`: pre-indexed active finding counts per instance (and ancestors) in `waiver_view` for O(1) `/api/instance` lookups, and indexed `self._edges_by_binding` in `QueryService.get_port_binding` for O(1) lookups.

**Linux equivalence check: bundle `yowasp-yosys`.** Added `yowasp-yosys>=0.71` (`yowasp-yosys` + `wasmtime` `manylinux1_x86_64`) to `server_deploy.REQUIREMENTS` so the Linux runtime pack and `SoCBuilder-<version>-linux-x86_64.tar` include WebAssembly Yosys for equivalence checks. `tools/build_linux.py` now checks `runtime.tar`'s `requirements.txt` and automatically rebuilds stale cached runtime packs.

**Problems panel: Waivers button and collapsible panel.** Added a *Waivers (N)* toggle button in Problems showing loaded waiver files, summary counts (files, entries, covered, stale, expired), waiver rows, and an *Add file* form calling `POST /api/waivers/files` (with inline validation errors and `wcache.clear()` under lock on write).

**Release build & test fixes.** `tools/build_windows.py` now deletes `ROOT / "build"` before `pip wheel` so stale `build/lib/` GUI assets never leak into Windows Setup builds. `test_linux_gui.py` now detects a working bash (`_working_bash()`) so Windows skips the broken WSL bash stub and uses Git Bash. Added mixed SV/VHDL `process_trees` + `/api/logic` regression test in `test_mixed_soc.py`.

## 2026.12.27
**Logic Detail: the glue logic of a scope as functional groups and operators (first version, SystemVerilog).** New *Logic Detail* control next to Grouped / Pins: *Abstract* (default, as before), *Functional* and *Detailed*. Double-click the glue-logic block to open *Functional*: operators are grouped from their structure only, never from signal names (Select, Compare, Register, Reduction, Arithmetic, Logic, Bit manipulation, Process, or a generic Expression); a group expands to its operators on its own (double-click or right-click), or all at once with *Expand all groups* / *Collapse all*. *Detailed* shows every operator of the scope as an operator schematic: AND / OR / XOR / NOT, comparisons (signed and unsigned told apart), arithmetic, shifts, reductions, MUX (sel / true / false pins), concatenation, replication, constant selects, width changes, and registers as a DFF with its clock, optional asynchronous reset (polarity and value) and enable; a synchronous reset or an enable that holds the value is the MUX in front of the flop. All independent paths are shown at once, without any trace. Each node keeps its RTL text, width, signedness, instance and file:line:column (double-click opens the RTL). It is built on demand from the compiled design (nothing is extracted when the design opens), cached per design version, and capped at 200 operators per request: the rest sits behind a *+ Expand more* node and the view says it is partial. What is not modelled is shown as an explicit dashed node with the reason, never guessed: blocking and compound assignments in clocked blocks, `always_comb` blocks that cannot be decomposed exactly (a target that is part of a signal, a signal read after it is assigned in the block, a path that does not assign every target = a latch), latches, `casez` / `casex` / `inside`, loops, calls, and struct / array selects. An `always_comb` block that is exact (whole-signal targets, assigned on every path, plain `case`) is drawn as plain logic: a `case` is a MUX chain where the first matching item wins. Dynamic bit / part selects (`u[n]`, `u[i +: 4]`) are drawn as a select node with the index signal as a real input. VHDL processes have no extracted structure yet and show as explicit process nodes. `GET /api/logic`, `GET /api/logic/stats`.

**Trace on the Functional and Detailed views.** Right-click a node: Trace Fan-in, Fan-out or Both Directions, Clear Trace. The path is highlighted and the rest dimmed; *Show Only Traced Logic* / *Show All Logic*. Clear Trace keeps the level, the loaded logic and every node position. Trace is independent of Logic Detail. On a partial graph it says the path may continue behind *+ Expand more*.

**Database schema 10: the control structure of procedural blocks is stored.** For every `always` block the compiler export now also keeps its events (`posedge clk or negedge rst_n`), `if` / `else if`, `case` (unique / priority) and which assignment is where; unmodelled statements are explicit opaque nodes that keep the signals they touch (new `process_trees` table, expression role `condition`). Assignments, edges and checks are unchanged. A design database written by this version has schema 10 and is NOT opened by older SoC Builder versions; older databases open as before (their snapshots have no process trees until the design is built again).

**Filelists can write paths with `${VARIABLE}`.** A new path style, *With a variable*, writes each file as `${NAME}/rest` using the project.yaml `env:` variable whose folder contains it (the deepest one wins); a file inside no variable's folder is written relative. Only variables declared in `env:` are offered, never the whole shell environment. The files no variable contains are listed with a suggested new variable (the common folder of those files); you can define it and, only if you tick *Keep it in project.yaml (env:)*, it is added to `env:` as a minimal text edit (comments and layout stay; an existing variable with another value is never overwritten). The folder of a new variable is editable (absolute, or relative to the project folder; an empty folder is refused), and *Define a variable* is offered even when no folder is suggested. A preview never writes project.yaml. `POST /api/filelist` takes `path_style: VARIABLE`, `new_variables` and `apply_variables` and returns a `paths` report; `socbuilder filelist --path-style VARIABLE [--var NAME=FOLDER] [--apply-vars]` prints the unmapped files and the suggested `--var` instead of asking, and refuses `--var` / `--apply-vars` without that style.

**Schematic toolbar: Select / Wire mode, Redo, Review RTL diff; add a waiver file.** Redo puts back the change you just undid (the same validated change set is applied again; refused if the files changed since). Review RTL diff opens the review report. `POST /api/waivers/files` adds a waiver file to project.yaml `waivers:` (it must exist and parse; comments and layout of project.yaml are kept).

**Write the RTL when you create a module or an IP, and coloured Change set buttons.** New module (schematic and Change set) has an optional RTL box that goes below the port list (`create_module` `body`); leave it empty to write the RTL later. New IP > Empty template has an RTL box too: the ports, clocks, resets and interfaces of `ip.yaml` are inferred from it and verified (`rtl_text` in `POST /api/ip/new` and `/api/ip/new/preview`). Two-row schematic toolbar with Undo, Pending (N) and Validate. Bulk connect can drive the top's output port from a child output. The Change set buttons (toolbar, Add to Change set) are amber, solid when changes are waiting, and Validate turns green.

**A narrow output can drive part of a wider boundary output port.** Drawing a wire from a 1-bit (or any narrower) child output to a wider output port of the module being viewed no longer fails with "a narrower source cannot drive it": the Connect panel asks for the destination bits (`o2[3:0]`) and the other bits stay as they are. A narrower source into a child input is still refused. The Virtual System wrapper apply now recompiles the design.

**A port added after an IO Studio state was saved is never hidden.** IO Studio and the design dossier used the saved `io/<module>.iostate.json` as it was, so a port added later (e.g. to the top) was missing from both. Every read now adds a record for each RTL port the state lacks, flagged `new_in_rtl` until you edit it (IO Studio banner, dossier note, `new_ports` in `GET /api/io/state`). Ports that were removed or changed direction / range / look renamed are counted in `rtl_differences` and shown in a banner that opens Compare; they are never applied for you. The records are added on each read and written to the state with your next edit.

**Waivers, IP catalogs and listed recipes are loaded when a project opens.** Opening a project now reads the waiver files (`waivers/waivers.yaml` and project.yaml `waivers:`), scans the IP catalogs and loads every recipe listed under `recipes:`, and names whatever is missing or malformed instead of failing at first use. `GET /api/project-inputs` returns counts and a `problems` list (kind, file, message); `POST /api/app/open` returns the same as `inputs` when the design opens as is (problems are also written to `logs/socbuilder.log`); the GUI logs a one-line summary and shows a toast only when something is wrong. Nothing is applied or changed, and a failure never blocks opening. The IP catalog scan is reused until an `ip.yaml` or a file it lists changes (a new or removed IP is still noticed; a catalog with problems is never reused).

**New Empty Project.** The app can start a design from nothing: File > New Empty Project (also on the Welcome page) creates project.yaml, rtl/ with a starter top, filelists/, catalog/ and ip/ in a new folder, compiles it and opens it. A folder that holds anything is refused.

**project.yaml `waivers:` and `recipes:`.** `waivers:` lists extra waiver files (any folder, `${VAR}` allowed), merged in order with waivers/waivers.yaml; a missing or malformed file is an error that names it. `recipes:` lists recipes replayed in order; `apply: ask` (default) plans and validates only, `auto` applies when every step validates, `never` skips. `socbuilder recipe listed [--dry-run]`, `GET /api/project-recipes`, `POST /api/project-recipes/run`, and a "Replayed on every delivery" section in the Recipes panel (Check all / Run listed). A step whose port is already connected to the requested source is reported ALREADY_DONE, so a replay can be repeated safely.

**Recipes keep the search.** `bulk_connect`, `bulk_disconnect` and `bulk_set_parameter` take an optional `select` (a Pattern Search query) that is resolved on the current design each time the step is planned, so a recipe replayed on a new delivery finds new matches. Pattern Search has "Keep the search as a pattern", offered only when every match is ticked (a partial selection is never widened).

**History and Recipes in a source-control style.** History is a filterable list grouped by day with an applied / reverted badge, the ECR, and each change's files with M / A and their diff; Revert stays on the row.

**New project from the Virtual Design Studio uses the export engine.** Same closure, copy modes (COPY / SYMLINK / HYBRID), original file layout, include dirs, defines and library names as every export. Catalog IP files travel with their include dirs and defines (two IPs defining one macro differently are refused), VHDL catalog IP files are listed as VHDL in the IP's library (`add_sources` takes per-file `languages` / `libraries`).

**Export LINK mode.** Copies only what differs from a baseline; the filelist points to the original path of the rest. A CHANGED export now also writes project.yaml and filelists/export.f over the whole top and is validated by compiling it (still not standalone).

**Move out and group with expression bindings.** `move_instance_out` no longer refuses a port bound to an expression
(`{a, b}`, `a[3:2] & b[1:0]`): the expression becomes a new net `<inst>_<port>` in the grandparent driven by an `assign`, and the
port binds to the net. Refused only when an operand is open, selected but mapped to a select / constant, or not a net, port or
parameter of the module. Validation compares only the side of such a port that must not change. `extract_hierarchy` already kept
expressions verbatim (now tested).

**Build structure from the schematic and the Virtual Design Studio.** New edit operations `clone_instance` (same module, parameters
copied, inputs inherited only on request, outputs open) and `create_module` (a new module file listed in project.yaml, optionally
instantiated with all ports open), planned and validated like every edit. Schematic: *Clone…* on one or several instances,
*New module in <module>…* on the canvas; both are also in the Change set form. The studio (formerly *IO Virtual System*) takes
catalog IPs and clones as members with connect / parameter modes, an Auto-connect review (clock / reset / DFT / IRQ domains,
output-to-input pairs, inputs for the new top), a Create step (IO states, RTL wrappers gated on an IO review, and a NEW project
folder that starts from scratch or inherits the whole current design; it never overwrites a project.yaml).

**Virtual system: Generate SV wrappers.** Real SystemVerilog from a virtual system, one module per level, as one validated change
set (`create_file` + `add_sources`). GUI button, `POST /api/io/vsys/{name}/wrappers`, `socbuilder io vsys NAME --wrappers`. The generated `.sv` files and `rtl.f` go to `out/out_<system>_rtl_<time>/rtl/`; the project changes only when the change set is applied. The README and the Export guide (Help) now show the folder layout: inputs, state, outputs.

**Export tags every source O / M / A against a baseline** in any mode (not only CHANGED); HYBRID copies modified / new files and
links the originals. An unknown baseline id is a 422, not a 500.

**Export & filelists is a short wizard instead of four overlapping panels.** The first choice, *What do you want to make?*
(*Files in a folder* / *A filelist* / *Design dossier (HTML)*), decides which steps appear below it: *How much?* (only changed
files / selected blocks / selected blocks + new top / whole design), *Which blocks?* (only when blocks are needed; one list,
kept across choices) and the options with Preview / Check / Export for exactly that choice. Before, *Selected blocks + new top*
and *Whole design* were both a choice in panel 1 and a panel of their own, and the block list lived in the filelist panel.
The **Design dossier** is now its own choice with a scope and *Add the filelist* / *Add the change / review record* (it was a
button in the filelist panel that always used the first block). The design version is picked only in the title bar (panel 1
had a second copy). A failed *Save…* of a selection is now shown in *Which blocks?* for every choice.

**One output folder per session.** Every output of one session goes into ONE run folder next to `project.yaml`: `out/out_<what>_<YYYY-MM-DD_HHMM>/` (`_2`, `_3` if the name exists; nothing is overwritten), with `export/`, `filelist/` and `dossier/` inside, a `README.txt` and a `run.yaml` listing what was written; `out/index.html` lists every run. The first export or dossier in the Export & filelists window creates the run; every later output of that window goes into it; *New run* starts another. `output_dir:` in project.yaml or the environment variable `SOCBUILDER_OUTPUT_DIR` changes the root (e.g. for a read-only project). `GET /api/outputs` lists the runs.

**A new look for the design dossier.** Light and print-friendly, styled like an EDA report: a header with the scope, top,
snapshot, build time and compile status, and KPI cards (instances, boundary I/O, compile errors, check errors, changed
files); clean fonts (Segoe UI / Inter for text, JetBrains Mono / Cascadia / Consolas for signals and paths, tabular
numbers); numbered collapsible sections with sticky table headers, filter chips and a search box. **Boundary I/O** lists
only the ports of the chosen scope (no submodule pins), I/O-spec style: grouped as clock / reset / DFT / interrupt / bus /
data, with direction, width, range, type, interface and what each port connects to inside the scope (`open` when
nothing). Also: the interfaces on the boundary, the block diagram with zoom, findings by severity, the hierarchy with
repeated copies collapsed (`g_gpc[*]` ×4), parameter cards and the filelist with *Copy*.

**`socbuilder export dossier`: filelist and change report fixed.** The filelist section asked for a closure mode that does
not exist (`REACHABLE`), so it always said *not a valid closure mode*; it now uses the compile closure (`.f`), also for the
whole design. The change section is the change report itself (summary, by ECR, change log, files and diffs) instead of a
bare list of files.

**Faster and smoother on big designs** (measured on a generated 24,601-instance design, a fifth of a 125k-instance GPU):

* **No more pauses of seconds while working.** Python's garbage collector scanned the whole loaded design (millions of
  objects) at random moments: 1.5 s per pass at 25k instances, several times that at 125k. A loaded design is now set
  aside (frozen) for the collector, and the collector is paused while a design is loaded or compiled.
* **Opening is faster:** 11.5 s -> 8.9 s (building the lookup tables 2.3 s -> 0.45 s). **Compiling is about 30% faster**
  (25k instances: 92-106 s -> 67-72 s, the same peak memory).
* **Opening a project no longer reads the design three times.** After a build, looking for undefined modules / VHDL
  case statements read the whole snapshot twice; it now reads only the diagnostics.
* **Explorer, IP catalog, recompile, recipes, edit plans** no longer read the whole design from disk to learn the
  project folder (a minute each on 125k instances) or the design already in memory.
* **At most two designs are kept in memory** (the latest and one being viewed / compared): each takes GBs on a big
  design, and every snapshot viewed stayed loaded.
* **Problems** shows 500 rows at a time (*Show more*): ~100k findings were 100k rows, re-sorted at every click.
* **Hierarchy search** shows the matches and the path to them, at most 2000, instead of the whole subtree of every
  match (all 125k instances when the top matched), and filters while you type without blocking.

**Trace on from the trace schematic, like Verdi.** Hover a pin for ◂ drivers / ▸ loads; right-click a pin to trace to
the end (no depth limit) or start a new trace there; right-click an instance box to trace any of its other ports (not
only the traced one). What is traced is added to the trace on screen. A truncated trace marks the pins where it stopped
with **+**: click it to continue that path to its end (`GET /api/trace` gives them as `frontier`).

## 2026.12.26

**A database about 20x smaller, saved about 25x faster.** The full GPU build (125,215 instances) wrote a 176 GB database
and then stayed on "Opening…": every object of a snapshot was a row with promoted columns, a JSON copy and 17 indexes,
and every node of an expression tree repeated the dependency paths of its whole subtree (33.6 M expression rows).
Now:

* a snapshot is saved as compressed chunks of 20,000 objects per table (`snapshot_chunks`, schema v9), serialised and
  compressed on several threads; a generated 649-instance design: 40 MB -> 1.8 MB, save 6 s -> 0.2 s, open 0.85 s ->
  0.43 s, identical model;
* dependencies are stored once, on the root of each expression tree (they were only read there).

Databases from earlier versions are still read (rows, and archived blocks); build again or delete `db/` to get the
smaller form. Opening still loads the whole snapshot; per-definition storage with opening on demand is the next step.

## 2026.12.25

**"Show the errors" works.** After a failed build, the button on the "No design to show" banner opened an empty Problems
list: Problems showed only design checks, and a failed build has none. Problems now lists the compile errors of a failed
build (`COMPILE` rows with file and line; click to open the RTL there; not waivable).

**More VHDL port types seen from SystemVerilog.** Ports of a named constrained array type (`lod_U4p8_x4` =
`array (0 to 3) of std_logic_vector(11 downto 0)`), arrays of arrays and multi-dimensional arrays were declared 1 bit
wide, so `rgx_tag2` gave "value of type 'logic[31:0]$[2][4]' cannot be assigned to type 'logic'". They are now unpacked
arrays of packed elements with every dimension (`logic [31:0] x [0:1] [0:3]`, `logic [11:0] lod [0:3]`), and the model
gives them their full width (256 / 48 bits, unpacked).

## 2026.12.24

**VHDL names in another case from SystemVerilog.** `rgx_twiddle_addvolume #(.ADDRESS_W(...))` against a VHDL generic
`address_w` gave ParamHasNoValue (and `.CLK(...)` against a port `clk` gave PortDoesNotExist): GHDL gives VHDL names in
lower case, and SV names are case-sensitive. The SV declaration of a VHDL entity now uses the spellings its SV instances
write (taken from slang's syntax tree), as a mixed-language simulator matches them, and those connections reach the VHDL
ports. If instances spell one name in different ways, the most used spelling wins.

## 2026.12.23

**Fix: the VHDL step no longer dies in libghdl, second part** (still `vhdl-nodes.adb:875` with 2026.12.22). Line 875 is
the "node is not null" assertion of `Get_Kind`: the bridge asked for the kind of a missing node, for example a range
GHDL built itself (it keeps the computed limits, not an expression) or a loop range kept in another field. On Windows
pyGHDL turns this into an exception that the compile survives; on Linux it ends the worker. A null node is now never
handed to libghdl: it counts as "not modelled", computed range limits are used when no expression was kept, and a note
`ghdl-null-node` names the code that met it.

## 2026.12.22

**Fix: the VHDL step no longer dies in libghdl** (`ADA.ASSERTIONS.ASSERTION_ERROR : vhdl-nodes.adb:875`, "compile worker
died (exit 1) without output"). 2026.12.21 evaluates VHDL function calls, and on a large design it reached a function of
an instantiated VHDL-2008 package and read a field that kind of node does not have. libghdl ends the process when that
happens. Every field the bridge reads is now checked against GHDL's own field table first, and type / function /
package generics are skipped where only constant generics have a value. A port whose range goes through such a function
is still bound and is reported as `mixed-port-width`.

## 2026.12.21

**VHDL entities with generic-dependent ports bind from SystemVerilog.** An entity whose port ranges need the instance's
generics (`width-1 downto 0` with no default for `width`, `dpg_max(1, dpg_log2c(width))-1 downto 0`) got no SV
declaration, so its SV instances were "unknown modules" and ended up as inferred black boxes. The declaration now keeps
the ranges as SV expressions over the generics, and the functions become SV constant functions. Each instance gets its
own widths, both on the SV side and in GHDL's elaboration of its insides. Generics such as `hold_previous : std_logic`
accept `1'b0`.

**VHDL lane arrays no longer give BadAssignment.** A port of type `array (...) of std_logic_vector(5 downto 0)` was
declared to SystemVerilog as `logic [3:0]` (the lane count as the bit width), so connecting an unpacked slice such as
`x[ALU*N +: N]` failed. It is now `logic [5:0] x_lsbs [3:0]`, an unpacked array of 6-bit elements, and the model gives
it its full width (24 bits, unpacked).

## 2026.12.20

**Much smaller databases: older snapshots are stored compressed.** Only the latest snapshot keeps its rows (the views
and checks read it); every older one becomes one compressed block, about 25x smaller, right after each build and only
after it was read back identical. Same content, still read-only, and faster to open. Existing databases convert at their
next build or *Clean up* (showcase SoC with 18 snapshots: 356 MB -> 33 MB).

**Activity bar redrawn.** New line icons in one consistent style; the open panel's icon and its left bar are pink.

## 2026.12.19

**The option 1 / 2 question comes at once.** File > Open Project asks about VHDL-93 case statements GHDL rejects as soon
as the VHDL step finds them, while the rest of the compile goes on (and also after a compile that failed), not only after a
finished build: a big design's SystemVerilog step can take long. Option 2 records the agreement, stops that compile and
starts it again with the rewrite; option 1 lets it go on.

**Equivalence compares with the previous build by default** (what the last change did); `--since baseline` / "the baseline"
for everything since the first build. In a change report it still uses the report's own baseline.

**Quick tie / float in the Properties panel.** Hover a port: `0` / `1` / `⌀`; right-click: *Tie to* (1'b0, 1'b1, '0, a
constant), *Float*, *Connect…*; a selected port: *Tie 0* / *Tie 1* / *Float*; *Tie all to '0* for the unconnected inputs.
Each is one validated plan, previewed before it is applied.

**New app logo.** A flat, modern tile (a chip feeding a hierarchy) instead of the chip with pins and a check badge:
window, Start menu / desktop icon, Setup and the GUI.

## 2026.12.18

**Linux window fixed: "undefined symbol: gbm_bo_get_fd_for_plane".** Qt WebEngine 6.9 needs libgbm from Mesa 21.1 or
newer; the bundled one (Debian 10, Mesa 18.3) was older and, loaded first, hid RHEL 8's own. libgbm now comes from
AlmaLinux 8 (Mesa 23.1, rebuilt from RHEL 8: glibc 2.28). The Linux build now checks every symbol the Qt window imports
against the bundled library that must define it and refuses to build when one is missing (no more surprises at start).
The window uses the X11 platform plugin (ETX, VNC, ssh -X, LSF); the Wayland plugins are not loaded.

**Linux window no longer empty without OpenGL.** On ETX / VNC / LSF there is no GL: the web view (a Qt Quick widget)
asked for a GL context and logged "QRhiGles2: Failed to create context". Qt Quick now draws in software
(`QT_QUICK_BACKEND=software`); a non-UTF-8 locale ("C") is switched to C.UTF-8 for the window (no more locale warnings).

**Linux / server install: VHDL (pyGHDL) installed again.** The runtime pack stores the GHDL wheels as
`vhdl/<n>-<wheel>` (n = the order to try); pip refused that file name and the error was hidden, so `doctor` said
"pyGHDL: not installed". The installer now gives pip the real wheel name and prints pip's reason when a wheel does not
install (`SB_WARN VHDL wheel ...`). Also for the GUI's server deploy.

**Linux install check fixed.** `install.sh` ended with "No such option: --no-compile": the Verdi-style `-gui` switch
also caught `doctor --gui`. After a command, `-gui` / `--gui` is now that command's own option.

**Neater change report.** report.html: centred page, a toolbar with the sections, side-by-side / unified switch and
print; summary cards with a coloured edge; one panel per section; tables without empty columns; each file's diff in a box
with its path, status and coloured +/- lines; code lines wrap at word boundaries; a compact legend.

## 2026.12.17

**Install guide for PC and Linux; nothing generated in git.** README > Install: PC (Setup / portable), Linux
(`install.sh` into your folder, PATH for bash / csh, `-gui`, LSF) and the developer install; README > Releases: how to
build `dist/`. `.gitignore` keeps out everything that can be generated (`dist/`, `build/`, caches, and a project's
`db/`, `reports/`, `logs/`, `changes/`).

**Linux: `socbuilder -gui`, like Verdi.** SoC Builder runs on the Linux machine and opens a native Qt window (no
browser) on your display: ETX, VNC, `ssh -X` or an LSF job (`bs -os RHEL8 -M 64000 socbuilder -gui -project P.yaml`).
New self-contained install `dist/SoCBuilder-<version>-linux-x86_64.tar`: `sh install.sh /folder/you/choose`, no root,
no internet - Python, the dependencies, GHDL, Qt 6.9 (PySide6) and every library the window needs except glibc /
libstdc++ (from Debian 10 = glibc 2.28, each checked; computed from Qt's own dependencies) and fonts are inside. The
window is its own process on the system's C library; the server keeps its runtime. Verdi-style command lines (`-gui`,
`-batch`, `-project`, `-rebuild`, `-version`); `app --project`; `socbuilder doctor --gui` starts Qt offscreen and names any
library it cannot load; no display, no window or a RHEL 7 host (the window needs RHEL 8: `bs -os RHEL8`) gives exit
code 6 with what to do. `SOCBUILDER_WINDOW=qt|browser`.

**One change report.** The review report and the change record are merged into one page: `report.html` in
`reports/changes/changes_<what>_<date_time>/` has the summary (cards), *By ECR*, the *Change log* (every applied /
reverted change set: when, ECR, what, reason, who, validated), the *Files & diffs*, the design structure and the
equivalence check, with a sticky section bar and an ECR filter in the page (chips for each ECR, *no ECR*, *outside SoC
Builder*; `?ecr=ECR0001`). The folder also has `changes.patch`, `before/`, `after/`, `change-log.csv` and `report.yaml`.
*Write the change report* (By ECR tab), `socbuilder ecr --write` and `POST /api/ecr/report` write the same report;
`reports/trace/change-record.*` is no longer written. Earlier `reports/review/` reports stay listed and open.
GUI: *Changes…* with tabs *By ECR*, *Change report*, *Equivalence*.

**Snapshot times match everywhere.** The *Compare from* / *Compare with* lists (Change report, Equivalence), the
Compare snapshots tab and the ECR table showed UTC while the toolbar showed local time (e.g. 02:04 vs 09:04 for the
same checkpoint); all now show this computer's time like the toolbar, with *(latest)* on the last checkpoint.

## 2026.12.16

**VHDL-93 case statements GHDL rejects: option 1 or option 2.** *Choice subtype is not locally static* (accepted by
VCS / Xcelium) is asked about in File > Open Project: **option 1**, the designer makes the suggested change in the RTL
(shown per case statement); **option 2**, only if the designer agrees, SoC Builder makes that change in a copy for its
own compile - the files on disk are unchanged, SoC Builder does not edit them, every rewrite is listed
(`ghdl-compat-rewrite`), and project.yaml records it (`compat: vhdl_case_select_rewrite`, who and when). Black boxes and
this choice are applied with one rebuild.

**GHDL fix suggestions in the live progress.** The `ghdl-option-hint` / `ghdl-rewrite-hint` suggestions are
printed right after the GHDL errors while the compile runs (`fix: ...`), not only in the diagnostics at the end of the log.

## 2026.12.15

**Cancel while a project opens.** File > Open Project compiles in its own process; **Cancel** (next to the progress)
stops it at once, also in the middle of a long compiler stage, and the project's database stays as it was
(`POST /api/app/cancel`).

**Fixed: the app did not start again** (no window, no message) while an earlier SoC Builder was still running: the
launcher could not rename the log file that one held open. It now uses a log of its own then, and the icon opens a
window of the SoC Builder already running instead of starting a second server (two would compile and write the same
project database).

**Fixed: a big design froze the app.** The check for files changed outside the GUI (polled every 4 s) re-read and
hashed every file each time - minutes for 3000+ files on a share - and the polls piled up until no request was answered.
Now one scan runs at a time in the background, a file is hashed again only when its time or size changed, the poll
answers at once, and the GUI asks again only after the last answer.

**A failed build says so.** When the last build elaborated nothing (any compile error leaves the design empty), a banner
says why, with *Show the errors*, *Black-box undefined modules…* and *Build & Check*; the hierarchy no longer shows
"loading..." forever. Black boxes are offered also when other errors remain (they are listed next to them, e.g. a VHDL
file GHDL could not analyse after which the rest of the VHDL was not read), and again when a failed build is reopened.

## 2026.12.14

**The database lives next to the project.** The app keeps `design.db` and its outputs (change sets, kept source
copies) in `<project folder>/db/` (`db/<file name>/` for a project file not called project.yaml); only a folder that
cannot be written falls back to `%LOCALAPPDATA%\SoCBuilder\projects`. A database an earlier version built there is
copied to `db/` once, so the design is not compiled again.

**Fixed: "Failed to fetch" after a long first compile.** When the window was handed to an already open SoC Builder
window, the server stopped after 5 min without a *new* request, even while it was still compiling; it then quit as soon
as the compile finished. A request being answered now counts as activity, and that idle stop is 30 min.

**Fixed: MissingTimeScale.** Design elements without `` `timescale `` get 1ns/1ps (what `-timescale=` gives VCS), so a
design that sets it in only some files (generated packages) compiles; `compiler.slang.timescale` sets another one,
`none` keeps the check.

**Equivalence in the toolbar**, next to *Build & Check* (also *Build > Equivalence check…*), in a dialog.

**Change reports: one box, linked.** *Change reports…* (History, the overview's *Changes* tile) has three tabs: **ECR
record** (why / who / when), **Review report** (what changed: the diffs) and **Equivalence**. **Review…** on an ECR row
opens the review of only that ECR; an ECR in a review result opens its record. An **ECR filter** shared by the record and
the review takes one or more ECRs (`ECR0001, ECR0002`, ECR chips to click, `(no ECR)`); `--ref` / `ref` take the same
list in the CLI and REST; a filtered record is written as `change-record_<filter>.*`.

## 2026.12.13

**Traceability: the ECR / RFQ number of every change.** Each apply (GUI, `socbuilder apply --ref ECR0001`, REST
`refs`, each recipe step) records the request(s) it implements - as in Jira, Redmine or SPO - or the designer's reason
when there is none, and who applied it, in the change set. project.yaml `trace:`: `required` (an ECR or a reason, else
the apply is refused), `pattern` (default `^(ECR|RFQ)\d{4}$`: a typo is refused), `links` (numbers become links:
`{id}` = the number, `{n}` = what follows the prefix, e.g. `RM: http://<redmine>/issues/{n}` for `RM304108`). An
ECR is shown by its number and points to its ticket: the *Link* field next to *ECR* (or `ECR0001=http://.../issues/304108`
in `--ref`, REST and recipes); given once, it is used for every change of that ECR. A reference can also be just a
ticket link.
History shows the ECR of each change and **ECR…** corrects it (an amendment, never a rewrite); **Change record…** /
`socbuilder ecr` / `GET /api/ecr` sum everything up per ECR, with the changes without one, and write
`reports/trace/change-record.html` / `.csv` / `.yaml`. Recipes carry `refs:` (recipe or step); the last-run block names
them. Review reports tag each change with its ECR, add a *By request (ECR)* table and `--ref ECR0001` reports one ECR
only. The Design overview has a *Changes* tile and an *ECR* column per module.

### Fixed

- The History panel's Review report / Check equivalence / Change record boxes closed by themselves right after an
  apply (the panel is redrawn after the recompile); they stay open now.

## 2026.12.12

**Equivalence check of the changed modules.** *Changes & snapshots* > **Check equivalence…**, `socbuilder equiv` and
`POST /api/equiv` prove that each module whose RTL changed since the baseline build (or a kept snapshot) behaves the same
as before, for SystemVerilog and VHDL. Only changed modules are compared, each on its own with its sub-instances as black
boxes (ports from the elaborated design), in the whole design or a chosen scope (an instance path). VHDL goes through
GHDL's synthesizer in the bundled libghdl; the proof is Yosys (`yowasp-yosys`, WebAssembly, now installed with SoC
Builder). Per module: EQUIVALENT, NOT PROVEN (signals listed), INTERFACE CHANGED (ports listed) or NOT CHECKED (reason).
Results and Yosys logs in `reports/equiv/equiv_<scope>_<date_time>/`; a review report can include it (`--equiv`).

**IO Virtual System: multi levels.** A level of a virtual system can be *multi* (several instances, not repeated: its
instance names multiply `NET_<instance>` / `CONNECT_<instance>`), as in IO Studio; it stays *multi* in the module's
IO Studio structure. The engine accepted it already; the window now offers it, with its instance names.

**Interfaces panel: a click shows why.** A link (e.g. AXI4 ERROR) opens its check table - each row compared with the
source and target values and the reason - with **Show in Problems** (its IF findings) and **Connectivity**. Before, a
click only selected the interface and nothing visible happened.

**Design overview: the Errors / Warnings tiles open the Problems list** with only that severity (click a finding there
to see why and jump to the RTL).

### Fixed

- A compile with `review: keep_sources: true` could fail at its very end with `PermissionError: [WinError 32]` on
  `design.db.sources\...gz.<pid>.tmp`: several files with identical content were copied at once under one temporary
  name. Identical contents are now copied once, each writer has its own temporary name, and keeping the copies never
  fails the compile (a warning at most). The snapshot of such a failed run was already saved: reopening is up to date.
- Review report, *Design structure*: an added / removed finding now says its check title, where it is and its message
  (two findings of one check on two instances read as a duplicate before).

## 2026.12.11

**Review reports for DV and reviewers.** *Changes & snapshots* > **Review report…** (also after a recipe run) and
`socbuilder review` write one folder with every change to the design's files since the baseline build (or any kept
snapshot): `reports/review/all-changes_<title or files>_<YYYY-MM-DD_HHMM>/` next to project.yaml with `review.html` (one
offline page: summary, side-by-side / unified diffs, design structure changes; print = PDF), `changes.patch` (git apply),
`before/` + `after/` (only the changed files, for vimdiff / Beyond Compare), `review.yaml` and `README.txt`. Each file's
changes are labelled **by SoC Builder** (the change set, or the recipe and step) or **outside SoC Builder** (another
editor, a script, a new delivery), in the order they happened. REST `POST /api/review`, `GET /api/review/reports`,
`GET /api/review/page`.

**Diffs of edits made outside SoC Builder.** Their earlier text comes from the change sets, the project's git history or,
with the new `review: {keep_sources: true}` in project.yaml, from copies SoC Builder keeps next to the database (one
compressed copy per distinct file content; `snapshots clean` removes unused ones). `review.reports_dir` sets where reports go.

**A recipe run is recorded in the recipe file.** After a run that applied steps, a comment block at the end of the recipe
(`# >>> last run` ... `# <<< last run`) lists when it ran, each step's status and change set, and the files each step
edited with +/- lines. Comments only: replays ignore it and each run replaces it. Each applied step's change set gets
`origin.json` (recipe, step, title).

## 2026.12.10

**Big projects load in seconds.** Resolving every source path asked a network share once per file (`Path.resolve`), and
existence was checked one file at a time: loading a 3252-file project took 536 s. Paths are now normalised without the
file system on Windows (as before on Linux) and existence is checked in parallel: 11 s.

**GHDL on legacy VHDL.** `compiler: ghdl: ghdl_options` is now accepted in project.yaml (e.g. `[-fsynopsys, -fexplicit]`);
the compile log suggests options when GHDL's messages call for them, and for each `case <slice of an unconstrained
value> is` that VHDL-93 rejects it shows the rewrite to use (`ghdl-rewrite-hint`; nothing is changed); with `-fsynopsys`, `library synopsys` provides a stub
of the Synopsys `attributes` package. A libghdl internal failure is a `ghdl-internal-error` naming the file and the
construct GHDL printed, not a crash with a traceback.

**Fix**: a copy of a project in another folder compiled into the same database was taken as up to date (same
root-relative configuration); the project folder is part of the recorded inputs now.

**Faster builds: unchanged designs are not compiled again.** Every compile records its inputs (configuration, compiler and
SoC Builder versions, every file the compilers read - includes too - by content, and the folders they are in). Opening a
project, *Build & Check* and `socbuilder compile` first check them (exact; size / time first, content only when those
differ): nothing changed = the existing snapshot in seconds instead of a full compile. When something changed, each
compiler run whose own inputs are unchanged is reused (`<db>.fecache/`): editing only SystemVerilog skips the VHDL runs of
a mixed design (showcase: 29.8 s → 6.1 s), and the other way round. `compile --force` compiles everything. Opening a
project whose files changed since its last build lists them, with *Rebuild now* / *Open as is*.

**Compile log like a simulator's.** `logs/compile_<time>.log` (and `socbuilder compile -l LOG`): header (version, date,
command, project, top, defines, include dirs), `Parsing design file '…'` for every source, progress with times, every
error / warning as `Error-[code] message` with its file, line, source line and a caret, black boxes, `Top Level Modules`,
design summary, counts by code, stage times, CPU / elapsed time, peak memory, `N error(s), M warning(s)`, verdict.

**Missing RTL → black boxes, after asking.** Listed files that are not on disk, or modules that are used but defined
nowhere: the Open Project dialog lists them (with where each module is used) and asks *Black-box and continue?* Yes writes
`blackbox: {modules, missing_files}` into `project.yaml` (a marked block at its end). Missing files are skipped; the modules
are compiled as black boxes through slang's own handling of unknown modules (ports from the instantiations, widths from the
connected signals, direction unknown = inout). Other undefined modules stay errors; a listed module no longer needed is a
warning. New endpoint `POST /api/app/blackbox`.

**Activity log** `logs/socbuilder.log` next to `project.yaml`: opened, compiled (with the log), black boxes added, change
sets applied / reverted, Build & Check, files saved, recipe runs, exports, IO handoffs.

**The desktop app starts with no project open.** Double-clicking SoC Builder (or `socbuilder app` without a project) opens
a welcome page: *Open Project…* (which now lists the **built-in demo** and the recent projects), *New Project from
Filelist…*, *Connect to Server…*. Nothing is compiled at start, so a big or broken last project no longer blocks the
app before its window shows. A project dropped on the icon (or given to `socbuilder app`) that must be compiled is
compiled in the window, with progress and a log file; a failure leaves the window usable. `--no-window` still compiles
before serving and needs a project. `/api/app/state` reports the demo (`demo`).

**Open / New project: compile progress and log files.** While the first open (or a rebuild) compiles, the dialog shows the
elapsed time, the current stage (loading, each compiler run with its file count and time and first errors, normalizing,
checks, saving) and the last log lines. Every compile writes `logs/compile_<YYYYmmdd_HHMMSS>.log` next to the
`project.yaml` (the app's per-project folder when that one is read-only); a failed compile names its log. New endpoint
`GET /api/app/progress` (desktop app only).

**Fix: "Cannot load the design: no snapshots in the database".** A compile that failed (e.g. a bad filelist) or was
interrupted left an empty database, and the next open used it as is. The project is now loaded before the database is
created, and an open finding a database without snapshots compiles again.

**Filelists**: a commented-out file written `//${VAR}/f.v` (or `//$VAR/...`, `//$(VAR)/...`) is a comment again; it
was taken for a `//host/share` UNC path and compiled.

**IO Studio: HI\* columns used as far as they go.** Once a repeated IO boundary is seen (the first boundary counts), the
next IO boundaries of any kind get HINET / HICONNECT / HIUPTO, then HIHINET / HIHICONNECT; a second repeated level is no
longer needed for HIHI (ordinary → repeated → ordinary = NET, HINET, HIHINET instead of NET, HINET, TOP). Proposals,
reach and the TOP list follow; boundaries before any repeated one and beyond HIHINET still go to the TOP list.

**IO Studio: multi-instance levels.** New level kind *multi*: an IO boundary with several instances that is not a repeated
one. Its instance names (`grp0 grp1` / `2:grp`) multiply the module's `NET_<instance>` / `CONNECT_<instance>` columns
(`NET_grp0`, `NET_grp1`; with several module instances `NET_<grp>_<instance>`) instead of HI* per copy, and it does not start
the HI* columns. Structure editor (instance names, schematic stack, column preview), `io level --kind multi --copies`,
virtual systems.

**RTL editor, round 2**: live checking while editing - lint hints from the compiler's syntax tree (blocking `=` in clocked blocks,
`<=` in combinational ones, case without default, `always @*` / `always @(posedge)` → `always_comb` / `always_ff`) with quick fixes
(Ctrl+., right-click *Quick Fix (lint hint)* / *Fix All Lint Hints in This File*), and the in-memory compile of the design with the buffer (this file's errors as squiggles, errors elsewhere counted;
`POST /api/editor/lint`); `end` / `endcase` / `join` / `endmodule` / `endfunction` / `` `endif `` ... added on Enter; 30 more SystemVerilog
blocks (FIFO, RAMs, reset / pulse synchronizers, Gray counter, skid buffer, round-robin arbiter, encoders, LFSR, prescaler, debouncer,
assertions...) and a Verilog-2001 library for `.v` files (all parsed by the SystemVerilog parser in the tests); catalog IPs as
instances (Insert block…); naming-style suggestions (`_d` / `_q` pairs...). Hover, suggestions, selection and rows use blue / pink
families (editor themes *midnight* / light) instead of grey.

**IP catalog in a dialog + New IP wizard**: the catalog list stays in the left dock; an IP opens in a large dialog (versions, parameters
with defaults / ranges, ports, connections, plan). *＋ New IP…* makes an IP that is not in any catalog yet - from a module of the design,
from RTL files, or an empty template: the inferred `ip.yaml` is verified against the RTL, editable (verified again), created as
`<catalog>/<name>/<version>/`, its catalog registered through a reviewed plan if needed (`/api/ip/new*`).

**RTL editor**: completion inside an instantiation offers that module's open ports (parameters in `#(`) and *connect all open ports*;
a block library (FSM, counter, synchronizer, edge detect, shift / pipeline registers, generate if / case / for, typedef, function,
task, package, interface, assertions, `` `ifdef ``, VHDL equivalents) in completion and the new *Insert block…* menu, clocked blocks on
the module's own clock / reset; hover shows what a name is in the compiled design.

**Add IP without connections**: an IP can be added with nothing connected - inputs left empty are placed open (dashed,
*open: connect later*, listed in the plan) to connect afterwards on the schematic, instead of being refused (`add_ip`
operation field `leave_open: true`; a manifest `tie` still applies). Drag an IP from the catalog onto the schematic to
place it in the module being viewed; the panel shows its parameters and connections.

**Dark theme**: a new "midnight" palette - one blue-tinted family from the chrome to the canvas (deep navy chrome, lifted
canvas and nodes, cool blue-grey text, azure accent, teal / amber / coral states) instead of grey on black.

**Help**: every GUI feature now has an in-app guide (Help menu): *What's where* (every menu, panel and dock, linking to the
guide for each), *Getting started*, *Exploring the design*, *Findings, checks and waivers*, *Tracing connections*, *Editing
the design*, *Snapshots, history and comparing*, *Export and filelists*, *Recipes*, *Working on a remote Linux server*
(`socrtl/guides/GUI_*.md`). The Help window has a guide picker and links between guides.

**IO Virtual System** (new, *Design → IO Virtual System…*, `socbuilder io vsys`, `/api/io/vsys`): place several instances of
any modules in a virtual hierarchy of your own (new levels with a kind: ordinary / repeated / layout / custom); the
connections between them are kept from the real design. *Build IO* makes one IO Studio working state per module - its
structure = its chain of virtual levels; reach, UPTO / HIUPTO, `-` / TOP records, NET / HINET / HIHINET (the RTL net name)
from the lowest level that holds both ends of each connection, proposed for review. Signals meeting only instances outside
the system: RTL net proposed, reach yours. Instances of one module in differently shaped chains are refused with the
reason. Stored in `io/<name>.vsys.yaml`; the RTL is not changed.
IO boundaries in a virtual system: the level holding an instance, and every layout / repeated level (solid; others
dashed). Build IO saves the virtual system and can build one module at a time; IO Studio's *← Virtual system* goes back to
it as you left it (also kept in the browser). Repeated copies can be typed with spaces or as `4:g`; a level name typed
to equal another level's name no longer edits that other level.

**Edit recipes**: *Edit* on a recipe's file (Recipes panel - design and IO recipes - and IO Studio → Recipe) edits the YAML
in place; it is validated before it is written (an invalid recipe is refused, nothing changes), comments are kept, a new
`name:` renames it. `PUT /api/recipes/{name}`, `PUT /api/io/recipes/{name}`, `socbuilder recipe edit NAME --from FILE`.

**Recipes**: design recipes are saved in `recipes/rtl/` (IO recipes stay in `recipes/io/`); recipes of older versions in
`recipes/*.yaml` are still read and listed (*recipes/* badge), *Move to recipes/rtl/* / `socbuilder recipe migrate` moves
them. The Recipes panel lists every recipe of the folder - IO recipes too (*Preview in IO Studio…*). Every recipe view and
the IO recipe preview show the recipe file as it is next to the description in words (`recipe show --text`,
`io recipe-show --text`, `GET /api/io/recipes/{name}`). IO recipes replay regexes: a bulk set / a reach applied to every port a
port regex (+ direction) selects, and a column fill, are recorded as `operations` and re-run by the regex on the next
delivery (new matching ports included) instead of being frozen as per-cell values.

**Editing VHDL**: add / remove port, add / remove / rename signal, connect / reconnect / disconnect (also in bulk, e.g. the
copies of a `for generate`) now work on VHDL entities and port maps instead of being refused. The GHDL frontend exports source
anchors from GHDL's extended locations and scanner tokens (port clause, port and signal declarations, the architecture's
`begin`, each port-map association, every use of a port / signal, the context clause); the planners write VHDL (`p : in
std_logic := '0'`, `signal s : unsigned(2 downto 0);`, `p => x(3)`, `p => open`, constants as `'0'` / `"0101"`), add a missing
`library ieee; use ieee.<pkg>.all;`, and refuse what they cannot do safely (other types, grouped `a, b : in ...` removal,
positional / partial associations, other operations). The Changes tab lists VHDL entities. A newly added output port's
"undriven" finding no longer fails the validation (SV too: it is driven by a later edit).

**IO Studio** (new): `.io` definitions per module from the elaborated design, rulesets and an existing `.io`
(`socrtl/iostudio/`, project-independent). Generate (ATTR / PORT from the RTL, bus ranges as declared, nothing guessed),
open an existing file (byte-exact round trip), compare RTL / .io / edits (added, orphan, rename suggestion, direction,
range and bit coverage, instance columns), cell provenance and status, explicit column fill, IO boundaries (ordinary /
repeated / layout / custom) with NET / CONNECT / UPTO / HINET / HIUPTO / HIHINET proposals and a TOP manual-support list
beyond HIHINET, six validation layers (unknown grammar = Unverified), export with diff and overwrite confirmation, IO recipes
(`recipes/io/`). GUI workspace (Properties > IO Studio), `socbuilder io ...`, `/api/io/*`. Baseline ruleset, examples and the
IO rules reference shipped in `socrtl/iostudio/`.

**Connect to Server**: a message from the *By URL* tab no longer stays visible under the SSH form.

**Windows app**: when the app window was handed over to an already open one, its server kept running without a window
(it could not be stopped and blocked the next install: "python3.dll: Access is denied"). It now stops after 5 minutes
without a page. The Setup and the uninstaller stop every process running from the install folder first.

**Connect to Server**: servers that only offer `ssh-rsa` host keys (older OpenSSH) failed with "no matching host key type found"; the app now allows `ssh-rsa` for its own SSH connections. The key instructions use an RSA key (works with old and new servers).

**Connect to Server**: a server older than Linux kernel 3.2 (RHEL / CentOS 6) is recognised in the first check and explained (the SystemVerilog compiler cannot run there in any form), instead of failing later.

**IO Studio structure**: the Hierarchy tab models the IO structure around the module - the real parents plus virtual levels (a wrapper or repeated group not in the RTL yet), or a fully virtual structure; the module's own instances (real ones, copies of it, virtual names: one = `NET`, several = `NET_<instance>`); a repeated parent gives `HINET_<copy>` / `HIUPTO_<copy>` (a real one without copy names: `HINET_<its name>`); **signal reach** (how far a signal / group goes: UPTO / HIUPTO, '-' and TOP records follow, then a panel fills the columns it needs; the Table's filters and a reach filter on the signal list; the schematic shows each signal's reach and picks a level on click; unapplied structure edits are flagged since the levels follow the applied structure); a schematic shows the nested boundaries and their columns. The Table filters records by regex, direction and their connection in the real design (peers, parent port, tied, open, floating, undriven, unloaded, partial, through logic - traced through every level outward to a top-level pin / net / open / tie, with the trace per port) and the instances it is connected to (regex, parent or any level), has header filters (several values per column), and sets one or more columns of the selected records from a template. Clock ports get `ATTR` `INCLK` / `OUTCLK` (baseline ruleset). CLI `io structure`, `io level`, `io links`, `io reach`, `io bulk`; REST `/api/io/structure`, `/api/io/links`, `/api/io/reach`, `/api/io/bulk`. IO recipes keep the structure.

**Guides** in the app (Help menu) and in `docs/`: project.yaml (every key, examples, error messages), IO Studio, writing
IO rulesets, Renesas IO rules.

## 2026.12.04

First calendar release (previously 0.6.0).

**Installation and projects**
- `socbuilder doctor`: checks the installation (VHDL runtime: libghdl / libgnat / glibc) and says how to fix it; the GNAT
  runtime is preloaded from `SOCRTL_GHDL_LIBS`, `.tools/gnat/lib`, `GHDL_PREFIX`; remote / container VHDL worker
  (`SOCRTL_GHDL_WORKER_CMD`, `SOCRTL_WORKER_TMP`).
- Windows: `Install SoC Builder.cmd` (double-click), desktop / Start-menu icon, `socbuilder app` (own app window, per-user
  project databases), File > Open Project / New Project from Filelist / Recent.

**Findings**
- Explanations per check (what / why / how to fix), waivers (`waivers.yaml`, reason required, expiry, stale detection),
  reports (HTML / CSV / JSON), Problems details pane.
- Going to an error: the schematic moves to the instance (node selected and zoomed, pin selected) and the RTL opens
  beside it; issue badges on schematic nodes and in Properties are clickable.
- CONN010 (VHDL under a SystemVerilog top) explains the mixed-language boundary: the VHDL compiled; only its insides are
  not elaborated from the SV top.

**Pattern Search & Bulk Selection**
- Export to a file: every match or only the selection, csv / tsv / txt / json (`POST /api/search/export`,
  `socbuilder search QUERY -o FILE --format`).
- `driver:ff|comb|latch|always|assign|none` from the compiled processes (`kind:signal driver:ff` = the flip-flop list);
  new kinds `variable` and `signal`; hits carry the driver, range and declaration location.
- Presets (flip-flops, latches, resets / clocks by name, ...) and a **? Syntax** table of every filter with examples.

**Look**
- Application logo (title bar, favicon / app window, Windows shortcut icon `socrtl/assets/socbuilder.ico`).

- The Compile PASS / FAIL badge explains (tooltip) that it is the compiler result, not the design checks.

**GUI**
- Fix: *Highlight on schematic* (path finder / trace) lit every wire of a bundle and every port terminal of the scope (a path
  `clk_sys` → `u_many.clk` lit the other inputs too). Now only the path's own wires, terminals and pins are lit.
- Export section 3 renamed *Take blocks out as a separate design*, with a short explanation of what it produces and what
  the edge signals are.
- Export & filelists in plain words: *Only changed files / Selected blocks / Selected blocks + new top / Whole design*,
  *Changed since*, *Signals at the edge* (*Make it a port / Tie to a constant / Leave out*), *Check it builds*, *Build check*,
  versions shown by date / time instead of snapshot ids.
- After a tool update the app rebuilds a design built by the older version when it opens it (each build records the code
  that made it); a server shows a banner with *Build & Check now* instead (`built_by_older` in `/api/summary`).
- Activity bar reordered by workflow (Design overview first; navigate | design content | history) with icons drawn for each
  job and separators; *Hops* explained (tooltips, path finder help).

**Snapshots: what is kept, cleanup**
- Fix: after a tool update with the same version, Build & Check on unchanged (or restored) design files reused the
  snapshot built by the OLD code, so fixed findings came back (e.g. CONN010 on a VHDL entity under an SV top). The
  snapshot id now includes a fingerprint of the tool's code (cached per user under the files' sizes / times: about 1 s
  instead of about 10 s on a network install; a server warms it at start).
- Only Build & Check (and `socbuilder compile`, desktop open, the end of a recipe run) keeps a snapshot (checkpoint). After an
  applied change the design is recompiled into the one *working* snapshot, replaced by the next compile, unless **Auto
  snapshot** is on (toolbar / Snapshots panel / `socbuilder snapshots auto on`): then each applied change is kept (*auto*).
- `socbuilder snapshots clean` (dry run; `--yes`, `--keep-last`, `--older-than`, `--keep-auto`, `--checkpoints`,
  `--no-compact`) and Snapshots panel *Clean up…*: remove old snapshots and compact the database. Never the latest, the first
  build, or one a selection set / export plan uses. Pick exactly which ones (multiple selection: tick boxes in the panel,
  pre-ticked by the options; `socbuilder snapshots clean ID...`). `socbuilder snapshots` shows kind and estimated size.
  `/api/snapshots/usage`, `/api/snapshots/settings`, `/api/snapshots/clean`.

**Connect to Server**
- File > Connect to Server, one click: give the server and the project.yaml path there; the local app starts SoC Builder
  on the server over SSH (key-based login; `socbuilder app PROJECT --port N --exit-on-stdin-close`, compiled there on the
  first open), forwards a port and switches the window to it; progress while the server compiles; the server side stops
  with the session; a missing install / key is explained. Also by URL. Recent servers, "back to local" badge.
  `POST /api/remote/connect`, `/api/remote/*` (local clients only); `socbuilder app --port --exit-on-stdin-close`.
- Connect to Server needs **nothing installed on the server** (like VS Code): the first connection copies a self-contained
  Linux runtime (Python 3.12 + dependencies + GHDL + its own C runtime, glibc 2.41 from Debian 13: ~60 MB, once) and this
  app's own SoC Builder version (~3 MB, again only after an update) into `~/.socbuilder-server` over SSH, then starts it.
  Nothing is needed from the server's system (VHDL works on RHEL 7 / 8 / 9 alike); any login shell. The release zip ships the runtime (`server/`); `tools/release.py --no-server-runtime` leaves it
  out (the app then builds it once, with internet). Advanced: folder on the server, or an installed SoC Builder.

**Windows app**
- `SoCBuilder-Setup-<version>.exe`: a self-contained installer - its own Python 3.12, SoC Builder with every dependency, GHDL
  for VHDL, the GUI, the Linux server runtime and a demo; no Python, internet or admin rights needed. Per-user install, Start
  menu / desktop icons (no console window: `socrtl.apps.winlaunch`, log in `%LOCALAPPDATA%\SoCBuilder\logs`), optional
  `socbuilder` on PATH, uninstall in Settings > Apps, a newer Setup updates in place. Also a portable zip.
  `tools/build_windows.py` (run by `tools/release.py`, `--no-windows` to skip).
- Fix (Connect to Server, nothing installed): the copied Linux Python refused the offline install of the dependencies
  (python-build-standalone's EXTERNALLY-MANAGED marker); removed before installing.

**Recipes**
- Save applied change sets (or the Change set) as a recipe (`recipes/*.yaml`, semantic operations, `${VARIABLES}`) and replay
  it on a new delivery of the original design: each step re-planned, validated and applied only if it validates, per-step
  status, continue from a step, a step into the Change set. GUI Recipes panel, `socbuilder recipe ...`, `/api/recipes`.
- Auto-apply for next runs: `auto_apply: true` in the recipe (`socbuilder recipe set NAME --auto-apply`, `recipe save
  --auto-apply`, a checkbox in the panel) makes `socbuilder recipe run NAME` apply without `--yes`; `--dry-run` only checks.
- Recipes from any folder: GUI *Open recipe file…* (path or folder browser, recent files), run it from there or *Copy into
  project*; CLI accepts a file path as NAME (`show`, `run`) and `recipe import FILE`. `/api/recipe-files*`,
  `POST /api/recipes/{name}/settings`.

**Mixed language**
- VHDL under a SystemVerilog top is elaborated (GHDL, at the SV instance's path with its generics) and merged into the
  hierarchy; SV modules under a VHDL top are elaborated by Slang and re-rooted. CONN010 remains only for real black boxes,
  with a build warning saying why.

**Projects**
- `env:` in project.yaml: defaults for `$VAR` / `${VAR}` / `$(VAR)` in filelists and project paths (the environment wins).

**Findings**
- Waive from the Problems list: a Waive… button on each row, right-click → Waive…, Enter submits, a confirmation names the
  file; disabled buttons say why waiving is not possible; a waiver that adds nothing is refused ("already waived").

**Snapshots**
- Named by date and time; Build & Check makes a checkpoint, each apply only a working snapshot (hidden except the latest,
  *show all* lists every one). `GET /api/snapshots` returns `checkpoint` / `checkpoint_at`; `POST /api/recompile`
  accepts `{"checkpoint": true}`.

**Editing**
- Apply with override: a FAILED change set can be applied after review with a recorded reason, only if the patched design
  still parses, compiles and elaborates (`apply --override`, `override_reason`, `GET /api/edit/plans/{id}/override`).
- Disconnecting a hierarchical instance port validates (the semantic check looks only at the edited binding).
- Workspace (Explorer): the project folder like VS Code; new file / folder; Add to project / Remove from project /
  Register as IP catalog as reviewed change sets that edit project.yaml in place (new operations `create_file`,
  `add_sources`, `remove_sources`, `add_catalog`); files outside the build are saved as is.

**RTL editor (VS Code-like)**
- All Monaco editor commands: Ctrl+Shift+Enter / Ctrl+Enter, Alt+Up/Down, Shift+Alt+Up/Down, Ctrl+/, Ctrl+D,
  Ctrl+Shift+K, Ctrl+F / Ctrl+H, Ctrl+Space, folding, bracket matching, multi-cursor (Alt+click).
- Completion from keywords, snippets and the compiled design (ports / signals / parameters of the module under the
  cursor; every module as an instantiation with named connections); Tab accepts (`GET /api/completions`).
- Right-click: Show in Schematic (Alt+S), Properties, Trace Drivers (Alt+D) / Loads (Alt+L) / both, Connect…, next to
  Go to Definition / References / Rename.

**Schematic**
- Pins view: net names on the wires next to the pins (one label per pin, fan-outs do not stack labels).
- Partial bindings are drawn with the bits that really connect (`mux_y[3:0] → [3:0] ⚠`, tooltip "4 of 8 bits;
  din[7:4] zero-extended"); previously the full port range was shown.
- Double-click a pin or a wire label: its RTL (the binding line) opens beside the schematic.
- Language tags on instances (`SV` / `V` / `VHDL`, also in the Explorer), readable in the dark and light themes; node names
  and module names no longer use the dim grey.
- Trace schematic: the Trace tab draws the trace as a temporary schematic (only what the trace reached, endpoints in
  nested instance boxes, the traced port highlighted).
