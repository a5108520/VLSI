# Spec Studio

Write the implementation specification of a block or design. Open it with **File > Spec Studio...**. Specs are kept in `spec/<name>/` next to `project.yaml`; generated files go to `out/`.

Click an instance: **Properties** has a **Specification** section to create or open its spec. When you export a design dossier and the instance has no IO definition or spec, the export window offers to create it or **Skip**; export is never blocked.

## Changing connections of the real RTL

Open an instance's **Connectivity** tab. Type a new source in **Net** (for an output: the net or parent port it drives), or click the scissors to disconnect. A reconnect replaces only that `.port(...)`; the old net and its other readers stay. **By name** and **By interface** propose wires for unconnected pins, with tick boxes. Then **Review**, **Preview & validate**, check the RTL diff and apply. Nothing is written before that.

**Split** (on a multi-bit input) divides the port into bit ranges, each with its own source: a signal of the parent, a slice such as `status[7:0]`, or a sized constant such as `8'h00`. Each source must be exactly as wide as its range; the tool writes one concatenation. SystemVerilog inputs only.

In a **Net** or split-range field, type an instance name or path to list all its pins with direction, width and net; picking a pin wires to it.

**Bulk connect** (the pink buttons under the filter): name the other instance (empty = siblings; a name, path or pattern may be at any level of the hierarchy), optionally which ports (a pattern matching either end, e.g. `s_axi_*` or `m_axi_*`; **Disconnect matching** uses this instance's ports only), then **By name** or **By interface**. Tick **Replace existing** to move pins that are already connected. Across levels the tool adds ports on the way (SystemVerilog, into input pins; the driving output needs a plain net, and a module with several instances on the route is refused).

## Start a spec

| Button | What it does |
|---|---|
| **New** | a spec of a compiled design: ports and sub-blocks come from the RTL |
| **New editable copy of design** | an editable draft copied from the chosen instance: its ports, sub-blocks and pin-to-pin wiring. Glue logic and constants are listed, not copied; bit slices are not recorded; the RTL is not changed |
| **New blank (no RTL)** | a design that does not exist yet: you fill it in with **Tables** |
| **Check** | lists what is wrong or missing |
| **Refresh from RTL** | updates ports and blocks from the design; your text is kept |
| **Preview** / **Export** | shows the page / writes it to `out/` |

## Tables (drafts)

Press **Save tables** when done. An existing name is suggested while you type.

| Table | What to fill |
|---|---|
| **Ports** | the pins of the module you are specifying |
| **Blocks** | its sub-blocks. Type a new name, or pick a module under **Add from existing RTL** to get its real pins. **Colour in diagram** is optional |
| **Interfaces** | a whole bus in one row (below) |
| **Connections** | one row per wire or bus: **From (driver)** to **To (receiver)**. Use a port, a block or `block.pin`. **Width** is only needed between two blocks |
| **Parameters** | **Block** empty = this module. **Type** is the Verilog type (`int`, `bit [3:0]`, `string`) and may stay empty. **Value** is the default |

Values are suggested from the RTL blocks and your own rows: a parameter name fills its type and value; a port named like a block pin takes its direction and width; a new interface gets a name and the widths of one with the same protocol. **Propose pin connections** wires RTL pins to ports of the same name. Check what is filled in. The IP catalog is not a source yet.

To connect one signal to every block (a clock, a reset), use **Connect ... of every block** under Connections.

## Interfaces (AXI3, AXI4, AXI4-Lite, AHB, APB)

One row stands for all signals of a bus.

| Column | Meaning |
|---|---|
| **block** | the block that has the bus; empty = the module itself |
| **name** | prefix of the signals, e.g. `m_axi` gives `m_axi_awvalid` |
| **protocol**, **role** | the bus type; `master` starts transfers |
| **addr**, **data**, **id** | widths in bits (empty = 32, 32, 4) |
| **sideband** | extra signals: `awuser:8, ruser:4:s2m` is name:width; `s2m` = slave to master, otherwise master to slave |

Connect two buses with **one** Connections row, e.g. `gpc.m_axi` to `msys.s_axi`. **Propose interface connections** (and **Propose pin connections**) lists proposals with tick boxes; **Add ticked rows** puts only those into Connections. Interfaces of RTL blocks are listed in the Interfaces table, grey and read only. Type `blockname.` in From or To to see that block's interfaces and pins. Protocol, widths and sideband signals must be the same on both ends. AHB is the point-to-point (AHB-Lite) set. A block **added from existing RTL** brings the AXI / AHB / APB interfaces detected on its ports (the message after adding lists them). Use them in Connections like any other, e.g. `u_dma.m_axi` to `msys.s_axi`; signals that only one side has stay unconnected. If none is detected, connect pins one by one.

## Writing the text

Pick a section on the left. Select text, then use the toolbar.

| Button | Result in the file |
|---|---|
| **B**, **I**, **Highlight**, **Colour** | `**bold**`, `*italic*`, `==highlight==`, `{red:text}` |
| **List** | `- item` |
| **Table** | a grid; give it a caption to have it numbered. With the cursor in a table it edits that table |
| **Figure** | a picture (png, jpg, gif, svg) kept in `spec/<name>/images/` |
| **Link** | a web address |
| **Reference** | `[@label]` becomes "Table 3-1" with a link. A label is `{#label}` after a heading, caption or figure |
| **+ Add subsection** | a heading, at the end or after the one you choose |
| **Insert FSM** | one line per transition: `IDLE -> RUN : start` |
| **Insert timing** | one line per signal: `clk : clock 4` or `req : 0 1 1 0` |

Sections, subsections, tables and figures are numbered by themselves. **Save** keeps the text; **Cancel** drops it.

## Markdown you can type

Section text is Markdown. Type it yourself or use the toolbar.

```text
## Subsection                  (### and #### go one level deeper)

A paragraph. Leave an empty line between paragraphs.

- a bullet                     (* works too)
- another bullet

**bold**   *italic*   `code`   ==highlight==   {red:warning}
[link text](https://example.com)

Table: Channel priorities {#tbl-prio}
| Channel | Priority |
|---|---|
| 0 | high |

![Request path](images/path.png){#fig-path}

See [@tbl-prio].               (becomes "Table 3-1")

<!-- a comment: not shown in the export -->
```

The first `# Title` line of a section is not repeated in the export. Three backticks around lines keep them as they are (code); `fsm` or `timing` after the opening backticks draws a figure.

Not supported yet: numbered lists, nested lists, block quotes (`>`), `_underscore italic_`, strikethrough, horizontal lines, images from a web address, HTML tags.

## Module shells

For a draft, `socbuilder spec shells <name>` writes empty SystemVerilog modules with the ports and wiring into `out/`.

## Figures, registers, blocks and buses

- **State machine diagram / Timing waveform** (buttons above a section's text): a grid for the figure at the cursor, or a new one. **Put into text** writes the `fsm` / `timing` block. The timing editor suggests the ports and sub-block pins.
- **Find registers in RTL** (Registers section): adds rows found in a `case` on an address that writes (`wdata`) or reads (`rdata`) a signal. SystemVerilog, Verilog and VHDL. Check the rows, fill the descriptions, then Save.
- **Add from IP catalog** (Tables, Blocks): the IP's ports, AXI / AHB / APB interfaces and parameters. A spec kept in `spec/` beside the IP's `ip.yaml` is copied into the block's description when the tables are saved.
- **Pins of one block** (under Blocks): type the pins of a planned block, take them from its IO Studio definition, or later **Use this RTL module** / **Use this IP**.
- **Interfaces** include AXI4-Stream; **Signal prefix** replaces the default `name_` in the signal names.
- Block diagrams end with a legend of the colours they use.

The top of Spec Studio lists the specs of the project (name, what each describes, type, last change); type in **Find a spec** and click a name to open it.

**Browse...** opens a spec kept elsewhere (choose its `spec.yaml`) read-only; diagrams that need that design are not drawn. **Copy into this project** makes an editable copy; the original is never changed.

**Diagram from tables (shapes, gates)**: list the shapes (flow shapes, logic gates, multiplexer, flip-flop, latch) and which connects to which (arrow, line or bus; input number for gates). The layout is automatic, left to right. Saved as a `drawing` text block; put the cursor inside it and press the button again to change it.

**Generate SystemVerilog / VHDL shells** (drafts) writes empty modules with their ports and wiring under `out/`.

**Edit the original** changes the section texts of a browsed spec in place (tables and diagram editors need a copy). **Symbol...** in the text toolbar inserts arrows, maths, logic and Greek characters.

In a timing waveform a clock can carry its frequency (`clk : clock 8 100 MHz`), a signal a colour (`req [red] : 0 1`) and one cycle a shade (`1@yellow`; for a clock `2@green` after the frequency).

**Workflow drawing:** in Diagram from tables choose Layout **top to bottom** (or **Start from a workflow example**). **Insert example table** in Registers shows how to fill a register table.

**Full address map** (Registers): every register of every block below the described instance, each copy listed. Type one base address per block; address = base + offset. Overlaps and missing bases are reported. Only registers behind a `case` on an address are found.

**Find interfaces from pins and wiring** (Interfaces table) groups block pins with a common prefix into AXI / AHB / APB rows, from RTL, typed pins or pins copied from IO Studio; single wires are replaced by one bus connection only when all of them match. **Outer blocks** and **Connections to outer blocks** draw a System context diagram (your design among its neighbours) in the Architecture section.

## ECRs

**ECRs** at the top of Spec Studio opens the change records in `spec/ecr/<number>/`.

1. Type the ECR number and a title, then **New ECR**.
2. Fill in status, owner, Redmine and **IPs** (the spec names the change touches).
3. In the impact table, set each collateral to yes or no, with owner, summary and status.
4. Write the rationale. Tables, pictures, timing waveforms, state machines and drawings work as in a spec (type signal names by hand).
5. **Save**, then **Preview** or **Export HTML** (written under `out/`). The page lists the change sets applied under this number.

When you apply a change, tick the ECRs it implements under the ECR field (several are allowed). A star marks an ECR that names a block being changed.

## Code, reuse, clone and delete

- **Code / Diff**: paste a script, constraint or RTL snippet, or tick **Before / after difference** and paste both.
- **Insert from Spec / ECR...**: tables, figures, code and subsections that have a label such as `{#tbl-prio}` can be used elsewhere. **Link** names it, **Include** shows it and follows the source, **Copy** puts its text here to edit.
- **Clone spec** / **Clone ECR** start a new one from an existing one. **Delete spec** / **Delete ECR** remove the folder after asking; the change history in `changes/` is kept.
- An exported spec or dossier lists the ECRs of the block and of what is inside it.

## Text, diagrams and tables

- **Text**: headings, numbered lists, `~~removed~~`, `t~su~`, `2^32^`, `!rst_n!` (overbar), `{small:...}`, `Note:` / `Warning:` / `Important:`, `---`. Ctrl+Z / Ctrl+Y undo and redo, Ctrl+S saves, a pasted screenshot becomes a figure.
- **Drawings**: dashed and coloured wires, both-way arrows, `group`, blocks inside blocks, `note`, `legend`, `same`, wires entering from the `top` or `bottom`.
- **Waveforms**: `arrow a@1 -> b@3 "text"`, `span 1..3 "burst"`, `mark 2 "T0"`, `note 2 "text"`, `gap 4`, value `z`, `clock 8 /2`, `clock_inv`.
- **State machines**: `state ERR red dashed "irq=1"`, `A -> B : x [red dashed]`.
- **Register picture**: a `bits` block, one field per line: `15:8 BURST RW 0`.
- **Tables**: alignment, cell fill `{bg:green}`, two lines with `\\`, several heading rows, merged cells (`{merge}` above the table), paste from Excel. Exported pages offer SVG, PNG and CSV.
