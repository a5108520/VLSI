# Spec Studio: user requirements

Keep this file current: add every new request, and change a status only after it is tested.

## Ground rules
- The goal is a real spec studio that engineers find easy to use and visual.
- `spec_studio_prompt/` (text and images) is a reference for ideas only. Improve the current tool; do not replace it.
- Keep the folder structure and the export / output design. Generated RTL goes to `out/`, never into `spec/`.
- Every part of the tool explains itself, in the GUI and in a `.md` guide.

## Status
"Done" means in the source and tested as noted; not in an installer.

| # | Requirement | Status |
|---|---|---|
| 1 | Ports, blocks and connections typed in tables, not YAML (drafts) | Done |
| 2 | Connections accept `block.pin`; From / To suggestions; row warnings | Done |
| 3 | Bulk proposals in the connection table | Done: one signal to all blocks, and proposed interface connections |
| 4 | Architecture shows the connections typed in the table | Done |
| 5 | Blocks from existing RTL, with their pins | Done (pins of the first instance) |
| 6 | Blocks from the IP catalog | Done: Add from IP catalog (Tables, Blocks); not tested in a browser |
| 7 | Blocks from scratch, and how to make their ports; map to RTL / IP later | Done: Block pins panel (type pins, Map to RTL / IP later); Map to IP not tested in a browser |
| 8 | IO Studio data for blocks and ports | Partly: a block takes its pins from its IO Studio definition (not tested); other IO columns are not used |
| 9 | Each block of the top is described, as in a spec made from RTL | Done |
| 10 | Add subsections | Done, with a choice of place |
| 11 | Parameters in Tables | Done, with Type help |
| 12 | Exported parameters as one formatted table per module / block (spec and dossier) | Done, not reviewed visually |
| 13 | Interfaces: all common SoC protocols (AXI3, AXI4, AXI4-Lite, AHB, APB, ...); a whole interface in one row; AXI to AXI in one row; bulk | Done for drafts: AXI3, AXI4, AXI4-Lite, AXI4-Stream, AHB, APB, custom signal prefix; other protocols not yet |
| 14 | Real editor: add tables and figures | Done: table grid, image figures (toolbar) |
| 15 | Real editor: formatting and colour | Done: bold, italic, highlight, text colour, list |
| 16 | Real editor: links and cross-references | Done: web links and references to labels |
| 17 | Auto numbering of sections, subsections, tables and figures, with references that follow | Done: chapters, subsections, tables, figures; references follow |
| 18 | Colours for blocks and diagrams, with a legend | Done: legend of the colours used; not reviewed visually |
| 19 | Timing editor: pick signals from the top and sub-block interfaces | Done: grid editor, picks ports and sub-block pins |
| 20 | FSM editor | Done: transition-table editor (not drag and drop) |
| 21 | Explanations everywhere, and a `.md` guide | Done: help on each table and the toolbar, guide `socrtl/guides/GUI_SPEC.md` (Help > Spec Studio); keep it current |
| 22 | Sideband signals in interfaces | Done |
| 23 | Block diagram wires carry text saying what is connected | Done, not reviewed visually |
| 24 | Larger Spec Studio window | Done, not reviewed visually |
| 25 | Detect AXI / APB interfaces on existing RTL blocks (proposed by RICA) | Done (first instance of the module) |
| 26 | Suggest values (parameters, interfaces, connectivity) from RTL, IP catalog and defined rows | Done: from RTL blocks, the tables and the IP catalog |
| 29 | At export, when the IO definition or spec does not exist: offer to create it, or skip it | Done: Export window, Design dossier step |
| 27 | Spec Studio in the right panel when an instance is clicked | Done: Specification section in Properties |
| 28 | Import from design: copy an instance's ports, sub-blocks and connections into a draft | Done: Spec Studio button, `spec new IP --import`; glue logic and constants are listed, not copied; no bit slices |
| 30 | Suggest registers from existing RTL; the user can edit them | Done: Suggest from RTL (case on an address, SystemVerilog / Verilog); tested on a small example only |
| 31 | A block from the IP catalog brings the spec of the IP (kept beside ip.yaml) | Done: spec/ beside ip.yaml is copied into the block description; unit tested only |
| 32 | RTL interfaces listed in the Interfaces table; proposals with tick boxes; `block.` suggestions | Done, not reviewed visually |
| 33 | Connectivity / Port map: reconnect, modify or add connections; type an instance name to list its ports; propose by name or protocol interface (reuse bulk search / edit) | Done: Connectivity table; Port map has Edit connections; no bit-slice editing outside Split |
| 34 | Wildcard / regexp in connection editing | Done: peer instances, port pattern, disconnect matching |
| 35 | Edit partial bits: split a row into bit ranges with their own sources | Done for SystemVerilog inputs (Split in the Connectivity table) |
| 36 | Hover explanation on every control, plus help and README, for each feature | Ongoing rule |
| 37 | Bulk connect panel standing out, below the filter; replace existing; new master at any level | Done, cross-level not tested |
| 38 | Suggestions in every connectivity feature (pins of a typed instance, etc.) | Done: Connectivity fields, Change set form; the Connect dialog already searches signals and ports |
| 39 | Open existing specs: searchable list, Browse to another folder, read, edit the original or copy in | Done |
| 40 | Clear button names and visible descriptions; hover text on every control; messages at the top; tables replace the editor | Done, not reviewed by the user |
| 41 | Diagrams from tables (no dragging or resizing): shapes, gates, connections, workflow top to bottom; edit again | Done |
| 42 | Symbols in the text toolbar | Done |
| 43 | Timing waveform: clock frequency, colour per signal and per cycle | Done |
| 44 | Registers: example table, VHDL, full address map of every copy with typed base addresses | Done; only an address `case` is read |
| 45 | Interfaces from IO Studio pins and connectivity | Done; unit tested with APB only |
| 46 | Outer blocks and the top's connectivity to them | Done: two tables and a System context diagram; not reviewed visually |
| 47 | VHDL: split in Connectivity, module shells | Done: VHDL-2008 split, `spec shells --vhdl`; other features not checked on VHDL |

## Proposed order (not yet agreed)
1. Real editor (14 to 17): toolbar and live preview over the same `sections/*.md` files, so export and version control stay as they are.
2. Interfaces (13), then the rest of bulk (3).
3. Block sources (6 to 8).
4. Colours, timing, FSM (18 to 20).
5. The guide (21) grows with each step.

## Design (kept from the step 1 draft)
### Folders
- `spec/spec_template.yaml`: optional project template; a built-in one is used otherwise (`DEFAULT_TEMPLATE` in `socrtl/services/spec_service.py`).
- `spec/<name>/spec.yaml`: module, level, template version, status, ports, blocks, ECR history.
- `spec/<name>/sections/<id>.md`: one file per written or table section.
- `out/out_<what>_<date_time>/`: everything generated. `spec/` is source and goes into SVN / Git.

### Rules
- The spec is an implementation specification: how the design works, in enough detail to implement and verify it.
- Section IDs are stable; titles and order may change. A removed section keeps its text file.
- `state` is `real` or `planned`; `review` is `ok` or `needs_review`. Refresh updates facts and never overwrites descriptions or section files; something gone from the RTL is reported, not deleted.
- Existing output files are never overwritten.
- ECR history: a proposed change stays `planned` until the RTL matches; edits made outside SoC Builder are added by hand until automatic history exists.

### Open questions
- Are the sections right for designers, RTL and DV?
- Is HTML enough, or is Word needed?
- Where does register data come from (IP-XACT, sheet, RTL only)?
- Which IP is the pilot?

## ECR Studio and editor additions (2027-01)

Built, unit-tested; new diagram and table controls not yet tried by the user: ECR screen, tick list on apply, ECR history in exports, clone / delete, reuse across specs and ECRs, code and diff blocks, register import and bit-field pictures, strict check, richer drawings / waveforms / state machines, `bits` figures, rich tables, undo / crash recovery / screenshot paste. Waiting for 2-3 real ECRs: delta diagrams, Promote / Update from ECRs, `ecr check`. Open: CDC and interrupt sections, tabbed side-by-side screen, DOCX / PDF, `blocks.parent` in draft tables.
