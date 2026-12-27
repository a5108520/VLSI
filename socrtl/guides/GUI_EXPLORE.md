# Exploring the design

How to find your way around a compiled design: the hierarchy, the schematic, the inspector, search, and the RTL.
Everything shown comes from the compiled model, not from text matching.

## Hierarchy

1. Click **Hierarchy** in the activity bar.
2. Expand the elaborated instance tree, or type in its search box (plain text, glob `*` / `**`, or `re:`): searches run on the server (`GET /api/hierarchy/search`) so large SoCs stay fast, showing matching instances and their ancestor paths (up to 2000 matches; type more to narrow it).
3. Red / amber badges show instances with findings.
4. Click an instance to select it (Properties shows it); the schematic follows. Right-click an instance to open its **Connectivity** table, RTL, or Port map.

## Schematic

The Schematic tab shows one scope (one module instance) at a time. The breadcrumb above it shows where you are: click any part to go there.

| View | Toolbar button | What you see |
|---|---|---|
| Grouped (default) | **Grouped** | Bounded overview: repeated instances folded, ports grouped, wires bundled, interfaces as one logical connection |
| Pins | **Pins** | Every port of every instance as a pin row with its exact range, its binding (`= scan_enable`) and `unconnected` in red; every wire pin to pin, labelled with the net and the bits used |

- The ports of the scope's module are **port terminals**: inputs at the left edge, outputs (and inouts) at the right.
- Every instance has a language tag: `SV`, `V` or `VHDL`.
- Pin colours: inputs blue, outputs green, inouts amber; buses are heavier; wires are coloured by the findings on their pins.
- A partial binding shows only the bits that connect (tooltip such as "4 of 8 bits").
- **Pins view tools**: *find pin / net* box (plain, glob, `re:`) and *unconnected only*.
- **Double-click** an instance to drill in; double-click a pin or wire label to open its RTL beside the schematic.
- Click a connection to list its signals in the bottom **Connections** tab and in Properties.
- Big scopes: high-fanout nets (clock, reset, ...) are drawn as short labelled stubs (net flags), long chains wrap, far-zoomed nodes show only their name. In the Pins view of hundreds of instances a banner suggests the grouped view, a pin filter or drilling in.

## Moving around (Go menu)

- **Go to top**, **Up one level** (also the back arrow in the title bar), **Go to selected instance**.
- **Quick open… (Ctrl+P)** or the title bar search box: fuzzy-find any instance of the hierarchy or any compiled file.
- **Command palette… (Ctrl+Shift+P)**, or type `>` in Quick Open: every menu item plus view commands (toggle docks, Explorer, Hierarchy, Recipes, Applied changes, ...).
- **Port map of the selected instance**.

## Properties, Outline, Connectivity (right inspector)

Select something, then read the **Properties** tab:

- **Instance**: module, path, port and child counts, RTL location, parameters, unconnected inputs, ports by group. Buttons: *Open RTL*, *Drill in*, *Port map*, *IO Studio*, *Add port…*, *Change set…*, and for non-top instances *Replace IP…*, *Remove…*, *Parameters…* (see [Editing the design](help:gui-edit)). The issue badge is clickable: Problems is filtered to that instance.
- **Port / net**: path, drivers, loads, fully driven. Buttons: *Trace loads*, *Trace drivers*, *Both*, *Open RTL*, *Path to…*, *Connect…* (input ports of instances), *Bulk connect from here…*. See [Tracing connections](help:gui-trace).
- **Connection**: its signals and kind; for an interface link the **interface compatibility** table.

**Outline** lists the ports of the selected instance (click one to see its connectivity). **Connectivity** shows drivers, loads and driven bits of the selected port / net.

## Port map

Properties > **Port map**, Go > *Port map of the selected instance*, or right-click an instance > *Port map*. A tab with every port: direction, width, what it is connected to, driver / load counts and a status (unconnected / unloaded / partially driven). Filter (glob, `re:`), sort, **Export CSV**, trace any row, click a row to inspect it.

## Instance connectivity table

Right-click any instance (in the Schematic or Hierarchy) > **Connectivity…**, or open it from Properties / the Command Palette (`GET /api/instance/connectivity`).

- Lists every peer instance, top port, constant, or logic driver/load connected to the instance's ports, with clickable **peer filter chips** (showing incoming `↓` / outgoing `↑` counts).
- Sortable table showing **Target Port**, **Target Bits** (bit-slice range), **Dir**, **Width**, **Net**, **From (Instance : Port)**, **To (Instance : Port)**, peer bit-slice range, mapping, and hops.
- **Filters**: text/glob/`re:` search box, direction (`all` / `incoming` / `outgoing` / `inout`), peer kind (`instance` / `top port` / `constant` / `logic` / `unconnected`), **show unconnected**, **hide Clk/Rst**, **hide DFT**, and **Resolved** (through transparent pass-through hierarchy) vs **Direct** (immediate sibling/parent) mode.
- **Actions**: jump to any peer instance (or open the peer's own connectivity table), trace any row, **Open RTL**, and **Export CSV**.
- CLI: `socbuilder connectivity <instance>` (with `--direction`, `--mode resolved|direct`, `--limit`, `--json`, `--csv`).

## Logic Detail View

Inspect the internal combinational and sequential RTL logic of an instance (`GET /api/logic`), built on demand from the compiled expression trees and process trees (cached per snapshot):

- **Levels**: switch between **Abstract** (schematic), **Functional** (collapsible logic groups), and **Detailed** (individual operators—gates, muxes, comparators, arithmetic, and `DFF` registers with clock edge, async reset, and enable).
- **SystemVerilog & mixed VHDL**: SystemVerilog combinational (`always_comb`, continuous `assign`) and sequential (`always_ff`) logic is decomposed into operator and `DFF` nodes (including SV modules elaborated under a VHDL top). Constructs without a decomposed tree (blocking assignments in clocked blocks, latches, `casez`/`casex`/`inside`, loops, and VHDL procedural blocks) render as explicit opaque `PROCESS` nodes with their reason—never guessed.
- **In-view search (`Ctrl+F`)**: opens a find bar inside the logic view to search and jump between matching signals and operator nodes.
- **Trace overlays**: right-click any node to trace its logic cone forward or backward (optionally showing only the traced nodes); click a node to inspect it or open its RTL.
- **Bounds**: warns above 500 nodes and caps automatic expansion at 1000 nodes (with explicit `EXPAND` boundary nodes and a Cancel button during fetch/layout).
- CLI: `socbuilder logic <target>` (`--max-ops`, `--only`, `--skip`, `--json`).

## Design overview

Activity bar (chip icon) or View > **Design overview**: instance, module, port / net, connection and finding counts; a sortable module table (kind, language, instance count, ports, issues, source; **CSV**) that jumps to an instance or its RTL; findings by check, which filter Problems.

**What are the errors?** Click the **Errors** tile (or **Warnings**): the Problems panel at the bottom opens with only that severity. Click a finding to see the explanation (why it matters, how to fix or waive it) and jump to the schematic and the RTL line; *Report* there exports them all as HTML / CSV.

## Pattern search and bulk selection

Activity bar (magnifier) or Design > **Pattern Search & Bulk Selection…**.

1. Type a query, for example `kind:port name:scan_* dir:input state:open`, then **Search**. **? Syntax** lists every filter with clickable examples; **Presets…** fill ready-made queries (flip-flops, latches, combinational, reset / clock signals by name, unconnected inputs, undriven, every instance).
2. Results are grouped (**Group by** hierarchy / module / name / RTL statement), each with the RTL statement it comes from. Tick objects or whole groups; *Select all* / *Clear*.
3. If you select only some objects of a shared statement (generate copies), it is flagged ("2 selected / 4 affected"); the selection is widened only when you press *Expand selection to all N affected objects*.
4. **Export ▾** writes every match (never truncated) or only the selected ones: csv / tsv, txt (one path per line) or json.
5. **Save Selection…** keeps it (listed in *Selection sets*). **Trace first selected** traces the first object.
6. **Connect Selected…** applies one operation to the selection: see [Editing the design](help:gui-edit).

| Filter | Values |
|---|---|
| `kind:` | `port` (default), `net`, `variable`, `signal` (= ports + nets + variables), `instance` |
| `name:` | text, glob, `re:`, or comma-separated OR list (`clk,rst_n`) |
| `scope:` | path (prefix), glob (`*` one level, `**` any), `re:`, or comma-separated OR list |
| `dir:` | `input`, `output`, `inout`, or comma-separated OR list (`dir:input,inout`) |
| `state:` | `open`, `connected`, `driven`, `undriven`, or comma-separated OR list (`state:open,undriven`) |
| `width:` | exact width (`8`), comparison (`>1`, `>=32`, `<8`, `<=16`), or inclusive range (`8..32`) |
| `def:` | the module the object belongs to (glob, `re:`, or comma-separated OR list) |
| `driver:` | `ff`, `comb`, `latch`, `always`, `assign`, `none`, or comma-separated OR list (`driver:ff,latch`) |
| negation (`-` or `!`) | exclude matches: `-name:clk*`, `-scope:...`, `-def:...`, `-dir:output`, `-state:open`, `-driver:ff`, `-unconnected`, `-word` |
| free words / `unconnected` | must match the name / same as `state:open` |

## Patterns (one syntax everywhere)

Used by Pattern Search, the path finder and every filter box (hierarchy, pins, port map, module table, Problems). Case-insensitive.

| Form | Meaning | Example |
|---|---|---|
| plain text | exact name, scope prefix, or substring (filters) | `scan_en` |
| `*` | any characters inside one hierarchy level | `soc_top.*.clk` |
| `**` | any characters across levels | `soc_top.**.u_gpc.rs` |
| `?` | one character | `gp?_top` |
| `re:expr` or `/expr/` | regular expression, anywhere (anchor with `^` `$`) | `re:_(i\|o)$` |

`[` and `]` are literal: `g_gpc[3]` is one generate copy, `g_gpc[*]` all copies. A bad regular expression turns the box red with the reason.

## RTL source and editor navigation

Open RTL from Properties (*Open RTL*), a finding, a pin, Quick Open, View > *RTL source* or the Explorer. The editor is VS Code-like (Monaco).

- **Definition** (F12 / Ctrl+click), **References** (Shift+F12), **◀** back, **Rename…** (F2): resolved from the compiled model (modules, instances, signals, ports; the copies of a generate statement are one symbol). Rename is offered for local signals only. Navigation is disabled while the buffer has unsaved edits or the file changed on disk.
- **Right-click in the RTL**: *Show in Schematic* (Alt+S), *Properties*, *Trace Drivers* (Alt+D), *Trace Loads* (Alt+L), *Trace Drivers and Loads*, *Connect…*.
- **Completion** while typing: keywords, snippets (`always_ff`, `module`, `process`, ...), the ports / signals / parameters of the module under the cursor and any compiled module as an instantiation with named connections.
- **Inside an instantiation** (`gpu_top u_g (` then type `.`): only that module's ports that are not connected yet (its parameters inside `#(`), and *connect all open ports*.
- **Insert block…** (editor bar, while editing) or completion: `always_ff` (async / sync / no reset), `always_comb`, `fsm`, `counter`, `sync2`, `edge_detect`, `shift_reg`, `pipe_reg`, generate `forgen` / `ifgen` / `casegen`, `typedef_enum` / `typedef_struct`, `function`, `task`, `package`, `interface`, assertions, `` `ifdef ``... Clocked blocks use the module's own clock and reset (e.g. `negedge rst_n` / `!rst_n`). Tab moves between the fields to fill.
- **Hover** a name: what it is in the compiled design (port / signal / parameter with direction, width, value; a module's ports).
- More blocks: `sync_fifo`, `ram_sp` / `ram_dp`, `reset_sync`, `pulse_sync`, `gray_counter`, `skid_buffer`, `rr_arbiter`, `req_ack`, `prio_enc`, `onehot2bin`, `decoder`, `lfsr16`, `tick_gen`, `debounce`, `timeout`, assertions (`assert_onehot`, `assert_known`, `cover_property`, `assume_property`), `module_header`... **Verilog files** (`.v` / `.vh`) get Verilog-2001 blocks (`always @(posedge ...)`, `reg` / `wire`, `genvar` generate, localparam FSM).
- **IP from the catalog** (Insert block… menu): an instance with its parameter defaults, clock / reset connected to this module's and the manifest's tie values. An IP whose files are not in the build is flagged - place it from the IP catalog (drag it onto the schematic) to get its files too.
- **Naming style**: the other half of a register pair not declared yet (`cnt_d` offers `cnt_q`; `_nxt` / `_r`, `_next` / `_reg`, `_ns` / `_cs`), and typing `name_` offers `name_q` / `name_d` in the style this module uses.
- **Closers on Enter**: after `begin`, `case (...)`, `fork`, `` `ifdef `` or a module / function / task / class / interface / package / generate header, the matching `end`, `endcase`, `join`, `` `endif ``, `endmodule`... is added on the line below. Not when the block is already closed; Ctrl+Z removes it.
- **Live checking** while editing (the chip in the editor bar; click it or F8 for the next problem):
  - lint hints right away, from the compiler's syntax tree: L001 blocking `=` in a clocked block, L002 `<=` in a combinational block, L003 case without default (a latch), L004 `always @*` → `always_comb`, L005 `always @(posedge ...)` → `always_ff`. **Ctrl+.** (or right-click → *Quick Fix (lint hint)*) applies the fix under the cursor, *Fix All Lint Hints in This File* all of them;
  - after a pause, the design is compiled in memory with your buffer: this file's errors / warnings are underlined, errors caused in other files are counted. Nothing is written until *Validate & Review*.
- The editor uses the app's colours: blue / pink for hover, suggestions, selection and find.
- The usual editor commands: Ctrl+F / Ctrl+H, Ctrl+/ comment, Ctrl+D next match, Alt+Up/Down move lines, Shift+Alt+Up/Down copy lines, Ctrl+Shift+K delete line, folding, Alt+click multi-cursor.
- Editing text: see [Editing the design](help:gui-edit).

## Interfaces

Activity bar > **Interfaces**: logical interfaces recognised on the design (AXI, APB, AHB, CHI, clock, reset, irq, DFT) and how they connect, each link with PASS / WARN / ERROR (and which rows fail). **Click a link** to open its check table: every row compared (protocol, roles, address / data / ID widths, members) with the source and target values and why a row fails; **Show in Problems** lists its IF findings (explanation, fix or waive, jump to the RTL), **Connectivity** selects the source port. Design > **Interface Compatibility…** (or a click on an interface connection in the Grouped schematic) shows the per-check table: width, protocol, ...

## Selection sets

Activity bar > **Selection sets**: *Export selection sets* (made in Export & filelists; *Export…* opens it) and *Saved search selections* (made with Pattern Search > *Save Selection…*). See [Export and filelists](help:gui-export).

## Explorer

Activity bar > **Explorer**: the project folder, each file marked with its role in the build. Adding and removing sources is described in [Editing the design](help:gui-edit).
