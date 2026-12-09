# Exploring the design

How to find your way around a compiled design: the hierarchy, the schematic, the inspector, search, and the RTL.
Everything shown comes from the compiled model, not from text matching.

## Hierarchy

1. Click **Hierarchy** in the activity bar.
2. Expand the elaborated instance tree, or type in its search box (plain text, glob `*` / `**`, or `re:`).
3. Red / amber badges show instances with findings.
4. Click an instance to select it (Properties shows it); the schematic follows.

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

## Design overview

Activity bar (chip icon) or View > **Design overview**: instance, module, port / net, connection and finding counts; a sortable module table (kind, language, instance count, ports, issues, source; **CSV**) that jumps to an instance or its RTL; findings by check, which filter Problems.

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
| `name:` | text, glob, `re:` |
| `scope:` | path (prefix), glob (`*` one level, `**` any), `re:` |
| `dir:` | `input`, `output`, `inout` |
| `state:` | `open`, `connected`, `driven`, `undriven` |
| `width:` | exact bit width |
| `def:` | the module the object belongs to |
| `driver:` | `ff`, `comb`, `latch`, `always`, `assign`, `none` |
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
- The usual editor commands: Ctrl+F / Ctrl+H, Ctrl+/ comment, Ctrl+D next match, Alt+Up/Down move lines, Shift+Alt+Up/Down copy lines, Ctrl+Shift+K delete line, folding, Alt+click multi-cursor.
- Editing text: see [Editing the design](help:gui-edit).

## Interfaces

Activity bar > **Interfaces**: logical interfaces recognised on the design (AXI, APB, AHB, CHI, clock, reset, irq, DFT) and how they connect, each link with PASS / WARN / ERROR. Click a link to select it. Design > **Interface Compatibility…** (or a click on an interface connection in the Grouped schematic) shows the per-check table: width, protocol, ...

## Selection sets

Activity bar > **Selection sets**: *Export selection sets* (made in Export & filelists; *Export…* opens it) and *Saved search selections* (made with Pattern Search > *Save Selection…*). See [Export and filelists](help:gui-export).

## Explorer

Activity bar > **Explorer**: the project folder, each file marked with its role in the build. Adding and removing sources is described in [Editing the design](help:gui-edit).
