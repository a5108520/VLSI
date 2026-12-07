# SoC Builder - changes

Releases use calendar versions `YYYY.MM.DD` (`socbuilder --version`, the GUI title bar, `GET /api/health`).
Build a release with `python tools/release.py` (zip + sha256 + wheel in `dist/`).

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
- Activity bar reordered by workflow (Design overview first; navigate | design content | history) with icons drawn for each
  job and separators; *Hops* explained (tooltips, path finder help).

**Snapshots: what is kept, cleanup**
- Fix: after a tool update with the same version, Build & Check on unchanged (or restored) design files reused the
  snapshot built by the OLD code, so fixed findings came back (e.g. CONN010 on a VHDL entity under an SV top). The
  snapshot id now includes a fingerprint of the tool's code.
- Only Build & Check (and `socbuilder compile`, desktop open, the end of a recipe run) keeps a snapshot (checkpoint). After an
  applied change the design is recompiled into the one *working* snapshot, replaced by the next compile, unless **Auto
  snapshot** is on (toolbar / Snapshots panel / `socbuilder snapshots auto on`): then each applied change is kept (*auto*).
- `socbuilder snapshots clean` (dry run; `--yes`, `--keep-last`, `--older-than`, `--keep-auto`, `--checkpoints`,
  `--no-compact`) and Snapshots panel *Clean up…*: remove old snapshots and compact the database. Never the latest, the first
  build, or one a selection set / export plan uses. Pick exactly which ones (multiple selection: tick boxes in the panel,
  pre-ticked by the options; `socbuilder snapshots clean ID...`). `socbuilder snapshots` shows kind and estimated size.
  `/api/snapshots/usage`, `/api/snapshots/settings`, `/api/snapshots/clean`.

**Connect to Server**
- File > Connect to Server: open the GUI of a SoC Builder server on a Linux host, through an SSH tunnel the app opens
  (key-based login, optional remote command to start `socbuilder serve`) or a URL; version check, tunnel list, recent
  servers, a "back to local" badge. `/api/remote/*` (local clients only).

**Recipes**
- Save applied change sets (or the Change set) as a recipe (`recipes/*.yaml`, semantic operations, `${VARIABLES}`) and replay
  it on a new delivery of the original design: each step re-planned, validated and applied only if it validates, per-step
  status, continue from a step, a step into the Change set. GUI Recipes panel, `socbuilder recipe ...`, `/api/recipes`.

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
