# SoC Builder 2026.12.30: User Test Checklist

Install `dist/SoCBuilder-Setup-2026.12.30.exe` (Windows) and/or `dist/SoCBuilder-2026.12.30-linux-x86_64.tar` (Linux), or test from the latest `HDL_BOX` branch. Test on **your own real SoC** where you can; the automated tests only used `soc_v1` and synthetic designs.

> **Important:** Schema 10 databases do not open in older versions. Back up any shared `db/design.db`, or test on a copy of the project. The new build no longer upgrades a DB just by opening it read-only, but a compile still writes v10.

---

## 1. Install & open (do first)
- ☐ **Windows Setup** installs and launches. Open your project.
- ☐ **Linux tar**: `tar -xvf`, install, then launch `socbuilder app` (or the GUI).
- ☐ **Remote SSH**: connect to a Linux host. *Advanced > Folder on the server* set to a project disk should **not** fail with "not enough free space in your home".
- ☐ **LSF wrapper**: put an LSF command in *Installed SoC Builder* (e.g. `bs -os RHEL8 -R "rusage[mem=64000]" socbuilder`). It should be accepted.
- ☐ **Big compile**: set `SOCBUILDER_COMPILE_TIMEOUT=3600` on a large SoC. The compile should not be killed at 15 min.
- ☐ **New from filelist (.f)** with a VHDL or mixed `.f` file: the language is auto-detected, not forced to SystemVerilog.

## 2. Restructuring & Fast Scoped Validation (your reported bug)
- ☐ Repeat the original failing case: **flatten `u7808hrgx000top0.u_rgx_rogue4.i_rgx_spu_0`**. Preview & validate should **PASS** (no "expressions inside the module cannot be substituted") and complete in **seconds** via automatic local-scope validation.
- ☐ Verify the preview displays the **`Fast local scope: <scope> (X.Xs)`** badge and the **`Run full-chip validation`** button; clicking **`Run full-chip validation`** re-validates over the full design and shows `(full chip · X.Xs)`.
- ☐ Flatten / Move out / Extract hierarchy on instances whose ports use:
  - ☐ Concatenation `{a, b}` on an input **and** an output
  - ☐ Concatenation with constants: `{1'b0, sig}`, `{4{1'b0}}`, `'0`
  - ☐ Bus slices: `.p(bus[15:8])` where the child selects `p[3:0]` (should fold to `bus[11:8]`)
  - ☐ Indexed part-select `bus[i +: 8]`, multi-dim `arr[0][3:0]`
  - ☐ Implicit `.sig` connections, and localparams
- ☐ Open the generated RTL diff and check that it is readable and correct.
- ☐ **Alt+drag** an instance onto a sibling to regroup. A plain drag should only move the box.

## 3. Navigation & schematic
- ☐ **Hierarchy tree**: jump anywhere (Problems, Ctrl+P, Trace). The tree should auto-expand and scroll to it. Also try right-click, arrow-key navigation, and *Collapse all*.
- ☐ **Ctrl+P / Ctrl+Shift+P** on the big design should open fast (server-side search).
- ☐ **Ctrl+F** works in the Grouped schematic, Pins mode, and Logic Detail.
- ☐ Typing in the Pins filter should **not** re-layout or flicker the schematic.
- ☐ Trace something, then press **Esc** or the clear button. The highlight should go away.
- ☐ While **Logic Detail** is open, cross-probe from RTL, Problems, or Hierarchy. You should land in the schematic at the target.
- ☐ **Source editor**: Ctrl+S saves/validates, a dirty tab shows ●, closing a dirty tab asks first, and switching Dark/Light updates the editor.
- ☐ **Editor tab strip & header**: middle-click closes a closeable tab; right-click opens the tab context menu (**Close**, **Close Others**, **Move to Split**); opening >3 tabs shows the overflow dropdown; resizing the window to ≤1280px keeps right-edge header buttons visible without clipping.
- ☐ The **split editor divider** can be dragged.
- ☐ **Welcome** recent projects are clickable.

## 4. Connectivity, trace & search
- ☐ **Right-click an instance > Connectivity**: the table shows peer instance/port/net with **bit ranges** `[msb:lsb]`, the in/out/inout filter works, Clk/Rst and DFT hide works, and CSV export works.
- ☐ On a **shared bus** (e.g. `irq_bus`), peers on *different* bits should **not** be listed as connected.
- ☐ **Path Finder**: between two pins on different bits of the same bus should **not** report a false path; test **Mode** (`resolved` vs `direct` wire-only), **Max depth**, **Max paths (K-shortest)**, endpoint autocomplete, **Open in Trace schematic**, and **CSV export**.
- ☐ **Trace tab controls**: Dir / Mode / Depth / **Bits** / *stop at FF* / *ignore clk/rst* / CSV. Tracing a wide bus with `bits=3:0` should stay small.
- ☐ **Properties**: immediate driver/load *names* (not only counts) and the port filter box.
- ☐ **Search** syntax & results: `width:>1`, `width:8..32`, `loads:0`, `loads:>50`, `loads:1..10`, `drivers:0`, `drivers:>1`, `-name:clk*`, `dir:input,inout`, `kind:instance`; verify rich hit metadata (click-to-RTL / click-to-Schematic), recent query history chips, **SetsPanel** (Open in Search / Export CSV / Delete), and selecting a group with **>200 matches** loads ALL paths without dropping past 200.
- ☐ Driven-ranges display: a 32-bit bus shows `[31:0]`, not `[32:0]`.

## 5. Problems, checks, waivers & diff
- ☐ **Problems filters & triage**: filter by **Check ID**, **Category**, and **Current scope only**; test **Bulk waive filtered…** and verify CSV export respects active filters.
- ☐ **Combinational loops (`COMB001`)**: a purely combinational feedback cycle reports `COMB001` ERROR naming the cycle endpoints; FF-broken feedback and disjoint bus slices (`bus[7:4] = bus[3:0]`) do **not** false-positive.
- ☐ **Per-check config (`project.yaml` `checks:`)**: `checks: { disable: [CONN007], severity: { CONN005: warning } }` disables/overrides findings on compile; omitting `checks:` stays 100% backwards-compatible.
- ☐ **Problems > Waivers (N)**: add, edit, delete, set `until`, and *prune stale*.
- ☐ **Browse file… / Attach file…**: pick a waiver `.yaml` with the **in-app disk browser**, locally and over SSH.
- ☐ Unconnected **inout** ports are now flagged (CONN001/CONN005).
- ☐ **Snapshot diff**: per-instance parameter overrides show up, internal `assign` edits show (edges), rows can be clicked, and filter and CSV work.

## 6. Edits, ECO & IP
- ☐ Make **2+ edits**, then **Undo** and **Redo** several steps. There should be no HTTP 404, and History should show no duplicate Applied+Reverted rows.
- ☐ An edit that creates findings shows *accept new findings* in the preview, and the flag survives *Add to Change set*.
- ☐ **Virtual System** wrapper goes through the normal preview/review/ECR flow.
- ☐ **Change Set & read-only old snapshots**: reorder queued operations with both **↑** and **↓** buttons; when viewing an older snapshot, IP Catalog, History Revert, Connect, Change Set, and Search actions stay read-only.
- ☐ **IP Catalog > ＋ Catalog…** and **New IP > Browse…** (catalog folder and RTL files) use the disk browser; **Add IP** port inputs offer parent-scope signal autocomplete.
- ☐ **IO Studio**: batch *Accept all* in Compare; clicking a Validate finding jumps to the cell; **Start over** clears persisted server state (`DELETE /api/io/state`); **All empty → '-'** executes in one request (`POST /api/io/bulk-fill`); column header filter closes on outside click.
- ☐ **Equivalence check** (Windows and **Linux**: yosys is bundled now) shows progress and **Cancel**, supports child blackbox modules with fixed-size integral unpacked-array ports, and keeps the rest of the GUI usable while it runs.
- ☐ **Recipes**: a multi-step dry run runs **all** steps, not just step 1.
- ☐ **Export > Files**: path style and variables are respected.

## 7. Performance on your big design (Wave 6 huge-design overhaul)
Note rough times before and after, if you still have the old build.
- ☐ **Connectivity on huge SoCs (86× faster)**: open *Connectivity* on a top or high-fanout block (`clk`, `rst_n`, broadcast nets). It should load in milliseconds with default caps (`max_peers_per_port=200`, `max_rows=2000`), show the truncation banner naming capped high-fanout ports, and offer one-click **Hide Clk/Rst** (`ignore_clk_rst=true`) and **Load all rows** (`max_rows=0, max_peers_per_port=0`); revisiting the same instance hits the 64-entry LRU cache instantly.
- ☐ **Big schematic & Logic Detail first-time layout + LRU cache**:
  - ☐ Small/medium scopes (`<= 40` nodes, `<= 120` edges) keep full ELK layout unchanged.
  - ☐ Large scopes (`41..150` nodes or `121..500` edges) use fast ELK tuning automatically.
  - ☐ Huge scopes (`> 150` nodes or `> 500` edges; Logic Detail `> 400` nodes) open in milliseconds with the pure-JS topological layout, displaying the **`Fast layout · Xms`** chip and a one-click **`Full ELK layout`** button if you want slower crossing-minimized ELK routing.
  - ☐ Switching scopes rapidly while a big ELK layout is running cancels/terminates the stale Web Worker immediately (no queue backlog).
  - ☐ Revisiting a previously viewed schematic scope hits both the server `/api/graph` JSON cache and the 32-entry client ELK LRU cache in milliseconds; selection/hover/trace never re-triggers ELK layout.
- ☐ **Paginated 200-row tables**: Connectivity, Problems, and Snapshot Diff render the first 200 rows initially with **Show +500 / Show +200** and **Show all** controls (CSV exports and bulk actions still operate over all filtered rows).
- ☐ **Faster DB opening, Graph build, & GZip API transfers**: opening `design.db`, first-click Graph/Query (`Graph` 14× faster, `QueryService` lazy indexing 5.5× faster), and large JSON transfers (`/api/instance/connectivity`, `/api/findings`, `/api/graph` compressed via `GZipMiddleware`) should feel noticeably snappier with much smaller network payloads.
- ☐ Compile time and peak RAM (especially with `blackbox.modules`: the Slang elaboration should no longer run twice)
- ☐ **Preview & validate** time on an edit. This should be much faster now: automatic local-scope validation, no throwaway DB, and include dirs are linked instead of copied.
- ☐ Search / Ctrl+P / hierarchy search response
- ☐ Logic Detail first click on a small instance
- ☐ RAM after switching snapshots several times (it should not keep growing)

## 8. CLI (batch / LSF regressions)
```
socbuilder connectivity <inst> --direction in --csv out.csv
socbuilder logic <inst_or_endpoint> --json
socbuilder blackbox list | add <mod> | remove <mod>
socbuilder waivers add-file <path> --idempotent
socbuilder waivers prune --dry-run
```
- ☐ `socbuilder check` right after a GUI compile finds the same DB (`./db/design.db`). There should be no "database not found".
- ☐ `SOCBUILDER_DB=/local/scratch/x.db socbuilder app` uses that DB.

---

## 9. Logic Detail, VHDL `process_trees`, Remote & CLI `edit` parity (included in `2026.12.30`)
- ☐ **VHDL Logic Detail (`process_trees`)**: open Logic Detail on a VHDL instance with clocked / combinational `process(...)` blocks — DFFs (rising/falling edge, async/sync reset, enable) and `if`/`elsif`/`case` mux chains should appear as real operators instead of opaque `PROCESS` boxes.
- ☐ **SV `casez` / `casex` / `case ... inside`** in Logic Detail: non-range `casez`/`casex`/`inside` decompose into `MUX` + wildcard-equality (`==?`) chains.
- ☐ **Lazy per-instance Logic Detail indexing**: first click on a small instance in a huge SoC should be instant (O(log N) per-instance slice, no upfront full-chip scan).
- ☐ **Logic Detail layout cache**: revisiting a previously viewed scope or toggling trace highlights returns instantly without re-running ELK.
- ☐ **Remote dialog Cancel & VHDL warning**: clicking **Cancel** while an SSH connect or URL check is in flight aborts the request and resets the dialog cleanly; if a remote server reports `vhdl === "unavailable"`, a clear warning banner is shown before opening.
- ☐ **Streaming `.fecache` I/O**: lower peak RAM on large frontend cache writes/reads.
- ☐ **CLI `edit` parity**:
  ```
  socbuilder edit create-module ...
  socbuilder edit clone-instance ...
  socbuilder edit set-top ...
  socbuilder edit wrap-top ...
  socbuilder edit add-ip ... --leave-open
  ```

## What to send back if something fails
- A screenshot, the exact operation/instance path, and for edits the **REJECTED / FAILED** text (like your earlier screenshot)
- For performance: design size (instances/files) plus the times you measured
