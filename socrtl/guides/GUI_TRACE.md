# Tracing connections

Follow a signal through the hierarchy: who drives it, what it drives, and the shortest connection between two points. Traces come from the elaborated connectivity, so they cross ports, assigns and logic exactly as compiled, including inside VHDL blocks of a mixed design.

## Trace drivers or loads of a port / net

1. Select a port or net: click a pin in the Pins schematic, a port in Properties / Outline, a row in the port map, or a result in Pattern Search.
2. Start the trace (see the list below).
3. The **Trace** tab opens with the result.

Where to start a trace:

- Properties: **Trace drivers**, **Trace loads** or **Both**.
- **Trace** menu: *Trace drivers of selection* / *Trace loads of selection* (disabled until a port or net is selected).
- Right-click a pin or wire in the schematic: *Trace drivers*, *Trace loads*, *Trace from the driver*.
- Right-click in the RTL: *Trace Drivers* (Alt+D), *Trace Loads* (Alt+L), *Trace Drivers and Loads*.
- Problems: the **Trace** button of a finding.

Two options in Properties (port / net) change the next trace:

- **collapse pass-through hierarchy**: hide levels the signal only passes through (they are still counted in *Hops* and listed in *Skipped (pass-through)*).
- **resolved (driver to final loads)**: go from the driver to the final loads.

## The Trace tab

The header names the traced point, the direction, the mode and the node / edge counts (*truncated* when the trace hit its bound), with inline controls to change **Dir**, **Mode**, **Depth**, **Bits**, **stop at FF**, **ignore clk/rst**, clear the schematic highlight (`Esc` or the highlight button), and **Export CSV**. Pick a view: **Schematic + table**, **Schematic** or **Table**.

- **Trace schematic**: a temporary schematic with only the endpoints the trace reached and the connections between them. Each endpoint sits inside the box of its instance, boxes nest like the hierarchy, the traced port is highlighted, and a partial connection is labelled with its bits (`[3:0]→[15:12]`). Click an endpoint for its properties; double-click an endpoint (or a box) to show that instance in the main schematic.
- **Trace on from the trace schematic** (like Verdi), added to the trace on screen:
  - hover a pin: **◂** traces its drivers, **▸** its loads;
  - right-click a pin: trace its drivers / loads, **to the end** (no depth limit, up to 2000 pins), or start a **new
    trace** from it;
  - right-click an instance box: **all its ports**, also the ones the trace did not reach (filter them), each with
    ◂ / ▸: "sdm drives pin sdm of this instance; now trace its other pins";
  - a truncated trace marks the pins where it stopped with an orange **+** (on the side it stopped): click it to
    continue that path to its end. The header counts the stops and the pins traced on from.
- **Table**: one row per connection: *Source*, *Target*, *Kind* (and mapping), *Hops*, *Skipped (pass-through)*. Click a source or target to select that endpoint. Groups of endpoints and notes follow the table.

A **hop** is one connection step: a port binding, an assign, or a pass through logic.

View > *Trace tab* reopens the last trace.

## Connectivity at a glance

Without a full trace, the inspector shows the counts:

- Properties (port / net): **Drivers**, **Loads**, **Fully driven** (yes / NO / unknown).
- **Connectivity** tab (right inspector): path, kind, width, drivers, loads, fully driven, driven bits.
- Pins schematic: each pin shows what it is bound to, `unconnected` in red; *unconnected only* filters the view.
- Port map: driver / load counts and status for every port of an instance.
- **Instance connectivity table** (right-click an instance > *Connectivity…*): every peer instance, top port, constant, or logic driver/load connected to the instance's ports, with bit-slice ranges, peer filter chips, Resolved / Direct mode, Clk/Rst & DFT filters, jump-to-peer, and CSV export. See [Exploring the design](help:gui-explore).

## Find a connection path

Trace > **Find connection path…**, Properties > **Path to…** (starts from the selected port / net), or the command palette.

1. Fill **From** and **To** (port or net paths; ⇄ swaps them).
2. Press **Find path** (or Enter in *To*).
3. The result lists the shortest chain hop by hop: *#*, *From*, *To* (with bit ranges), *Kind*, plus the hop count and instances crossed.
4. **Highlight on schematic** lights exactly the path: the blocks it crosses, the port terminals and pins on it. In the Pins view only its own wire lights up (not other signals bundled with it, nor other loads of a fanned-out net); in the Grouped view the bundle that carries it.

### Paths between patterns

Either side may be a glob or regex (`soc_top.u_cpu.m_*` → `soc_top.u_noc.**`, or `re:irq`). Every matching (source, destination) pair is searched:

- the summary gives the paths found, the sources × destinations and the pairs that are **not connected**;
- the paths are listed shortest first; click one to see its hops and highlight it.

Example: From `soc_top.dft_en`, To `soc_top.u_cluster.**.scan*`.

CLI: `socbuilder trace`, `socbuilder path SRC DST`.

## Finding what is not connected

- Pattern Search: `kind:port dir:input state:open` (or the *unconnected inputs* preset) lists every open input; `state:undriven` with `kind:net` lists undriven nets. See [Exploring the design](help:gui-explore).
- Right-click an input pin > *Find every open '<name>' input…* searches the inputs of that name.
- Connectivity findings (`CONN...`) in Problems point at open and undriven signals: see [Findings, checks and waivers](help:gui-checks).

To connect what you found, see [Editing the design](help:gui-edit).
