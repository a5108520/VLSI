# Spec Studio: user requirements

Keep this file current: add every new request, and change a status only after it is tested.

## Ground rules
- The goal is a real spec studio that engineers find easy to use and visual.
- `spec_studio_prompt/` (text and images) is a reference for ideas only. Improve the current tool; do not replace it.
- Keep the folder structure and the export / output design. Generated RTL goes to `out/`, never into `spec/`.
- Every part of the tool explains itself, in the GUI and in a `.md` guide.

## Status
"Done" means in the source, not committed or released.

| # | Requirement | Status |
|---|---|---|
| 1 | Ports, blocks and connections typed in tables, not YAML (drafts) | Done |
| 2 | Connections accept `block.pin`; From / To suggestions; row warnings | Done |
| 3 | Bulk proposals in the connection table | Done: one signal to all blocks, and proposed interface connections |
| 4 | Architecture shows the connections typed in the table | Done |
| 5 | Blocks from existing RTL, with their pins | Done (pins of the first instance) |
| 6 | Blocks from the IP catalog | Not started |
| 7 | Blocks from scratch, and how to make their ports; map to RTL / IP later | Partly: ports come from connections |
| 8 | IO Studio data for blocks and ports | Not started |
| 9 | Each block of the top is described, as in a spec made from RTL | Done |
| 10 | Add subsections | Done, with a choice of place |
| 11 | Parameters in Tables | Done, with Type help |
| 12 | Exported parameters as one formatted table per module / block (spec and dossier) | Done, not reviewed visually |
| 13 | Interfaces: all common SoC protocols (AXI3, AXI4, AXI4-Lite, AHB, APB, ...); a whole interface in one row; AXI to AXI in one row; bulk | Done for drafts: AXI3, AXI4, AXI4-Lite, AHB, APB (no USER signals, no custom prefixes); other protocols not yet |
| 14 | Real editor: add tables and figures | Done: table grid, image figures (toolbar) |
| 15 | Real editor: formatting and colour | Done: bold, italic, highlight, text colour, list |
| 16 | Real editor: links and cross-references | Done: web links and references to labels |
| 17 | Auto numbering of sections, subsections, tables and figures, with references that follow | Done: chapters, subsections, tables, figures; references follow |
| 18 | Colours for blocks and diagrams, with a legend | Partly: block colour can be chosen in drafts; no legend |
| 19 | Timing editor: pick signals from the top and sub-block interfaces | Not started |
| 20 | FSM editor | Not started |
| 21 | Explanations everywhere, and a `.md` guide | Done: help on each table and the toolbar, guide `socrtl/guides/GUI_SPEC.md` (Help > Spec Studio); keep it current |
| 22 | Sideband signals in interfaces | Done |
| 23 | Block diagram wires carry text saying what is connected | Done, not reviewed visually |
| 24 | Larger Spec Studio window | Done, not reviewed visually |
| 25 | Detect AXI / APB interfaces on existing RTL blocks (proposed by RICA) | Done (first instance of the module) |
| 26 | Suggest values (parameters, interfaces, connectivity) from RTL, IP catalog and defined rows | Partly: from RTL blocks and the tables; IP catalog comes with requirement 6 |
| 29 | At export, when the IO definition or spec does not exist: offer to create it, or skip it | Done: Export window, Design dossier step |
| 27 | Spec Studio in the right panel when an instance is clicked | Done: Specification section in Properties |
| 28 | Import from design: copy an instance's ports, sub-blocks and connections into a draft | Done: Spec Studio button, `spec new IP --import`; glue logic and constants are listed, not copied; no bit slices |
| 30 | Suggest registers from existing RTL; the user can edit them | Not started |
| 31 | A block from the IP catalog brings the spec of the IP (kept beside ip.yaml) | Not started, needs requirement 6 |
| 32 | RTL interfaces listed in the Interfaces table; proposals with tick boxes; `block.` suggestions | Done, not reviewed visually |
| 33 | Connectivity / Port map: reconnect, modify or add connections; type an instance name to list its ports; propose by name or protocol interface (reuse bulk search / edit) | Done in the Connectivity table: reconnect / disconnect (inputs and outputs), proposals by name and interface; not in Port map; no bit-slice editing |
| 34 | Wildcard / regexp in connection editing | Done: peer instances, port pattern, disconnect matching |
| 35 | Edit partial bits: split a row into bit ranges with their own sources | Done for SystemVerilog inputs (Split in the Connectivity table) |
| 36 | Hover explanation on every control, plus help and README, for each feature | Ongoing rule |
| 37 | Bulk connect panel standing out, below the filter; replace existing; new master at any level | Done, cross-level not tested |
| 38 | Suggestions in every connectivity feature (pins of a typed instance, etc.) | Partly: Connectivity Net / split fields; schematic Connect dialog and Change set form not checked |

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
