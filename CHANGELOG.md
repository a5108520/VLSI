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
