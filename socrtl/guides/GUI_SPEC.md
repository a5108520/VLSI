# Spec Studio

Write the implementation specification of a block or design. Open it with **File > Spec Studio...**. Specs are kept in `spec/<name>/` next to `project.yaml`; generated files go to `out/`.

## Start a spec

| Button | What it does |
|---|---|
| **New** | a spec of a compiled design: ports and sub-blocks come from the RTL |
| **New draft (no RTL)** | a design that does not exist yet: you fill it in with **Tables** |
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

Connect two buses with **one** Connections row, e.g. `gpc.m_axi` to `msys.s_axi`. **Propose interface connections** adds rows for free masters and slaves; check each one. Protocol, widths and sideband signals must be the same on both ends. AHB is the point-to-point (AHB-Lite) set. Blocks added from RTL keep their own pins and cannot use interface rows.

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

## Module shells

For a draft, `socbuilder spec shells <name>` writes empty SystemVerilog modules with the ports and wiring into `out/`.