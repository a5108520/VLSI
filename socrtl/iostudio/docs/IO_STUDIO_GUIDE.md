# IO Studio guide

IO Studio creates and maintains the `.io` file of a module: one record per port, one column per IO attribute (`ATTR`,
`PORT`, `WLEN`, ... `NET`, `CONNECT`, `UPTO`, ... `BBOX`). It works from the **compiled design**, **rulesets** and, if you have
one, an **existing `.io`**. It never guesses: a value comes from the design, a rule, a loaded file, the connections (as a
proposal) or you.

Related guides: **Writing rulesets** (`RULESET_FORMAT.md`) and the **Renesas IO rules** reference (`RENESAS_IO_RULES.md`),
both in the Help menu.

## 1. Open IO Studio

Select an instance, then one of:

* Properties panel > **IO Studio**;
* right-click the block in the schematic > **IO Studio (.io)…**;
* **Design > IO Studio**.

One `.io` describes one **module**. If the module has several instances (for example `g_gpc[0..3].u_gpc`), choose which ones
the file covers. With more than one, the per-instance columns become `NET_<suffix>`, `CONNECT_<suffix>` (the suffix is
the instance name, or more of its path when names repeat; you can rename it later).

## 2. Start: generate or open

* **Generate**: one record per RTL port, with bus ranges exactly as declared (`data_i[7:0]`). `ATTR` comes from the port
  direction (`IN` / `OUT` / `INOUT`), the other columns from the rules; everything else stays **empty (unresolved)**.
  Tick *also propose NET / CONNECT / UPTO* to trace the connections right away.
* **Open an existing .io**: a path (relative to the project folder) or *upload*. The file is kept byte-exact: when you
  export later, every record you did not change is written back as its original line, with its comments and order.
  IO Studio then shows the **Compare** tab.

The working state is saved automatically in `io/<module>.iostate.json` next to `project.yaml`; closing IO Studio loses
nothing. *Start over* discards it.

## 3. Table: review and edit

Each cell shows its value and, as a colour, its status:

| Colour | Status | Meaning |
|---|---|---|
| none | ok | decided (from the design, a rule, the file or you) |
| yellow | proposed | a suggestion (a rule with review, or the connections): check it |
| grey | unresolved | no value yet |
| red | conflict | two rules of the same priority disagree: click the cell and pick a candidate |

*Italic* = from a rule or the connections, **bold** = your edit. Click a cell to see where its value comes from
(rule id, reason); **double-click** to edit (Enter saves, Esc cancels, empty = unresolved). Your edits are never
overwritten by rules or connection proposals.

Tools above the table:

* **only records needing attention**: hides finished records;
* **Fill empty**: set every empty cell of one column, e.g. `WLEN` = `-`;
* **All empty → '-'**: the same for every column (asks first);
* **Mark N proposed as reviewed**: after you have checked the yellow cells.
* **Filters**: a regular expression on the port name (`^scan_`, `_i$`), the direction, and what the port is connected to
  in the real design (see below). *show connections* adds a column with it.
* **Select and fill several columns**: tick records (the header box ticks every shown record), write a value or a
  template, tick the columns, *Set*. *only empty cells* keeps what is already there. Template fields:

  | Field | Value |
  |---|---|
  | `{name}` / `{port}` | the port name / the PORT as written (`data_i[7:0]`) |
  | `{msb}` `{lsb}` `{width}` `{dir}` | from the PORT and the RTL |
  | `{suffix}` | the instance suffix of the column being filled (`NET_inst1_g0` -> `inst1_g0`) |
  | `{inst}` `{copies}` | the module instance name / the copy names of that column (`g0`) |
  | `{net}` `{parent_port}` | from the real design: the net the port is bound to, the parent's port it reaches |
  | `{1}` `{2}` ... | the groups of the port regex in the filter |

  Example: filter `^(\w+)_i$`, tick `NET_inst1_g0` and `NET_inst1_g1`, template `w_{1}_{copies}` -> `w_data_g0`, `w_data_g1`.
* **Connections in the real design** (from the compiled RTL of the project, the instance the ports come from):

  | Status | Meaning |
  |---|---|
  | peers | connected to other instances' ports in the parent (listed in the tooltip; "via logic" when through an expression) |
  | parent | reaches a port of the parent (directly or through plain `assign a = b`) |
  | tied | bound to a constant (a flop reset value is not a tie) |
  | open | nothing connected to the port |
  | floating | bound to a net nobody else uses |
  | undriven / unloaded | an input nothing drives / an output nothing reads |
  | partial / slices | only part of the bits are bound / bound to several nets or slices |
  | logic | goes through an expression or a process (`assign x = a \| b`, `always`) |

Filling with `-` is always your decision: export never writes `-` by itself and refuses while any cell is empty.

## 4. Compare (after opening a file, or after a new design delivery)

Differences between the RTL, the loaded file and your edits:

| Kind | Meaning | Button |
|---|---|---|
| added | a port only in the RTL | *Add record* (attributes unresolved) |
| removed | a record whose port is no longer in the RTL (orphan; shown struck through) | *Remove record* |
| rename? | a removed and an added port with the same direction and width and a similar name | *Rename* (keeps the attributes) |
| direction | `ATTR` disagrees with the RTL direction | edit `ATTR` |
| range | bits missing, described twice, or outside the declared range | *Use RTL range* (one record) or edit the slices |
| instance | an instance column without a selected instance, or the reverse | fix the columns / selection |

Nothing changes until you press a button. Split buses are fine: `bus[145:39]` + `bus[38:0]` cover `bus[145:0]` exactly once.

## 5. Hierarchy: the IO structure and connections

The structure is the list of levels around the module, from its parent outward. It is an annotation only: the RTL is not
changed. Each level has a kind:

| Kind | Meaning | Columns |
|---|---|---|
| none | plain hierarchy, not an IO boundary | - |
| ordinary / custom | an IO boundary | the first IO boundary: `NET` / `CONNECT` / `UPTO` |
| repeated | an IO boundary repeated N times (its copies) | the first repeated one after it: `HINET` / `HICONNECT` / `HIUPTO`, the second: `HIHINET` / `HIHICONNECT` |
| layout | a layout unit: annotation only, never an IO boundary | - |

IO boundaries beyond `HIHINET` go to the TOP list (there is no `HIHIHINET`). Two modes:

* **From the RTL** (default): the real parents in RTL order (the parent is the ordinary boundary). A real level cannot be
  removed or moved - set its kind to *none*. Click **+** to insert a **virtual level** (a wrapper or a repeated group that
  is not in the RTL yet) inside or outside any level; virtual levels can be renamed, moved and removed.
* **Fully virtual**: a structure of your own. Name the module's instance(s) (`inst1 inst2`); only the ports come from
  the RTL (from the instance you opened IO Studio on). NET / HINET are yours to fill (use the Table's bulk tools).

A **repeated** level lists its copies: `g0 g1 g2 g3`, `g0,g1`, or `4:g` (= g0..g3). The .io covers every combination of
module instance x copies: with `inst1 inst2` and a repeated level `a b c`, the instance columns are `NET_inst1_a`,
`NET_inst1_b`, ..., `NET_inst2_c` (likewise `CONNECT_`, `HINET_`, ...). A real repeated level without copies relies on the
instances you selected (e.g. the 4 instances of a generate loop). At most 512 instance copies.

The **schematic** next to the list draws the nested levels (dashed = virtual, stacked = repeated with its copies) and which
columns describe each boundary; it follows your edits before you apply them. *Apply structure* updates the instances and
instance columns; values are kept (one instance -> several: each copy starts with the value; columns of instances that
are gone are dropped unless they hold your own or loaded values).
* **Propose NET / CONNECT / UPTO from the connections** traces each port outward through the compiled design and proposes:
  `NET` (the net name at the boundary), `CONNECT` (`-` when connected, `FLT` for an unconnected output, the constant when
  tied), `UPTO` (`1` stays inside, `2` leaves the boundary) and, at a **repeated** boundary, `HINET` / `HIUPTO` (a second
  repeated boundary: `HIHINET`). All proposals are yellow with the reason in the cell note. Only real instances are traced:
  the columns of a virtual level stay for you to fill (its HI depth is still counted).
* **TOP manual-support list**: a crossing beyond what `NET` / `HINET` / `HIHINET` can describe becomes one record per boundary
  per signal and instance (there is no `HIHIHINET`). *Write CSV* / *Write Markdown* saves it in `io/` for the TOP team.

## 6. Rules

The **baseline** ruleset is always loaded (ATTR from the direction, allowed values, `FLT` not on inputs, constant widths, ...).
Add a shipped example or your own YAML file; the cells are re-evaluated immediately (your edits stay). Priority: your edit >
instance > module / boundary > project > baseline rules. How to write a ruleset: Help > **IO Studio: writing rulesets**.

## 7. Validate

Six layers: 1 syntax and cells, 2 RTL coverage, 3 column grammar (the rules), 4 hierarchy and instances, 5 TOP handoff,
6 official checkers. **Unverified** means the rule source is not available here (ISO, DFTWrap, ASYNR, COMM grammar; the
official IO / IFCHK / TOP checkers): it is never counted as passed. Run the official checkers on the exported file.

## 8. Export

Choose the file (default `io/<module>.io`) and look at the diff. A new file is written directly; an existing file is
replaced only after you confirm. With a loaded baseline, only the records you changed differ.

## 9. Recipe: the next delivery

*Save* stores your decisions (rulesets, columns, structure, boundaries, suffixes, cell values; never RTL facts) in
`recipes/io/<name>.yaml`. When a new version of the design arrives, *Preview* re-applies them to the current design:
**applied**, **already so**, or **stale** (the port or column no longer exists: not applied, shown so you can decide). *Apply*
makes the result the working state.

## Command line

The same steps without the GUI (`socbuilder io --help`):

```
socbuilder io generate gpc_top --ruleset my_rules.yaml      # or: io load io/gpc_top.io gpc_top
socbuilder io boundary gpc_top soc_top.u_cluster.u_accel repeated
socbuilder io level gpc_top grp --kind repeated --copies 4:g --at 2    # a virtual repeated level outside the parent
socbuilder io structure gpc_top                                        # show it (--mode virtual --names inst1,inst2)
socbuilder io links gpc_top --status floating
socbuilder io bulk gpc_top -c NET_u_gpc_g0,NET_u_gpc_g1 -t "{net}" -m "^scan_"
socbuilder io connectivity gpc_top --handoff csv
socbuilder io set gpc_top en_i WLEN 2 --reason "long route"
socbuilder io fill gpc_top WLEN -
socbuilder io accept gpc_top
socbuilder io validate gpc_top
socbuilder io export gpc_top --dry-run                      # then without --dry-run (--overwrite for an existing file)
socbuilder io recipe-save gpc_top gpc_io && socbuilder io recipe-run gpc_io --dry-run
```
