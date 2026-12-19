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

**Clocks**: a clock input is `INCLK`, a clock output `OUTCLK` (the baseline ruleset). A port is a clock when its name
has `clk` / `clock` as a word: `clk`, `clk_i`, `sys_clk`, `aclk`, `hclk_o`, `clk2x`, `ref_clk_in`, `clk_core` - but not
`clk_en`, `clk_sel`, `clk_gate`, `clk_req`, `clk_div`, ... Every other port follows its direction (`IN` / `OUT` /
`INOUT`). Another naming convention: a rule on `ATTR` in your own ruleset (project / module level) outranks it, or edit the
cell.

*Italic* = from a rule or the connections, **bold** = your edit. Click a cell to see where its value comes from
(rule id, reason); **double-click** to edit (Enter saves, Esc cancels, empty = unresolved). Your edits are never
overwritten by rules or connection proposals.

Tools above the table:

* **only records needing attention**: hides finished records;
* **Fill empty**: set every empty cell of one column, e.g. `WLEN` = `-`;
* **All empty → '-'**: the same for every column (asks first);
* **Mark N proposed as reviewed**: after you have checked the yellow cells.
* **Filters**: a regular expression on the port name (`^scan_`, `_i$`), the direction, what the port is connected to
  in the real design (see below), and **connected to**: a regular expression on the instance / port it meets (`u_cpu`,
  `u_dma.*irq`; *any level* = also the instances met further outward). *show connections* adds a column with it.
* **Header filters**: the ▾ in each column header lists that column's values (with counts, `(empty)` for none): tick
  the ones to keep - several at once -, search them, *all* / *none* / *reset*. Filters of several columns combine;
  *clear N column filter(s)* removes them.
* **Select and fill several columns**: tick records (the header box ticks every shown record), write a value or a
  template, tick the columns, *Set*. *only empty cells* keeps what is already there. Template fields:

  | Field | Value |
  |---|---|
  | `{name}` / `{port}` | the port name / the PORT as written (`data_i[7:0]`) |
  | `{msb}` `{lsb}` `{width}` `{dir}` | from the PORT and the RTL |
  | `{suffix}` | the instance suffix of the column being filled (`NET_inst1_g0` -> `inst1_g0`) |
  | `{inst}` `{copies}` | the module instance name / the copy names of that column (`g0`) |
  | `{net}` `{parent_port}` `{top_pin}` | from the real design: the net the port is bound to, the parent's port it reaches, the top-level pin it ends at |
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

  The signal is also **traced through every level outward**: through each parent port it reaches, up to where it ends -
  a top-level pin, a net that stays inside a level, a constant, or an open port. The connections column shows the number
  of levels and the ends (`top pin clk_gpu`, `open at ...u_gpu.scan_mode`, `net cfg_bus in soc_top`); click it for the
  trace level by level (the net at each level, who else is on it, how it continues). More filters:

  | Status | Meaning |
  |---|---|
  | peers-up | meets other instances at an outer level (e.g. driven by another block two levels up) |
  | top | reaches a pin of the top module |
  | open-up / tied-up | unconnected / tied to a constant at an outer level |
  | stays in the parent | does not leave the first level |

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
| ordinary / custom | an IO boundary | the first IO boundary: `NET` / `CONNECT` / `UPTO`; after a repeated one: an HI* level (below) |
| repeated | an IO boundary repeated N times (its copies) | not the first: the next HI* level (below) |
| multi | an IO boundary with several instances that is **not** repeated (e.g. groups the IO guideline says to describe with `NET_*`, not HI*) | its instance names multiply the module's `NET_<instance>` / `CONNECT_<instance>` columns; as a boundary it counts like an ordinary one and does not start the HI* columns |
| layout | a layout unit: annotation only, never an IO boundary | - |

**HI\* columns are used as far as they go once a repeated boundary is seen.** Walking outward from the module: the first IO
boundary = `NET` / `CONNECT` / `UPTO`. From the first repeated boundary on (the first boundary itself counts), the next IO
boundaries - **of any kind** - get `HINET` / `HICONNECT` / `HIUPTO`, then `HIHINET` / `HIHICONNECT`. A second repeated level
is *not* needed for HIHI: `u_gpu` (ordinary) → `grp` (repeated) → `u_cluster` (ordinary) gives NET, HINET, HIHINET. IO
boundaries before any repeated one (other than the first) and beyond `HIHINET` go to the TOP list (there is no
`HIHIHINET`). The structure panel shows each level's columns. Two modes:

* **From the RTL** (default): the real parents in RTL order (the parent is the ordinary boundary). A real level cannot be
  removed or moved - set its kind to *none*. Click **+** to insert a **virtual level** (a wrapper or a repeated group that
  is not in the RTL yet) inside or outside any level; virtual levels can be renamed, moved and removed.
* **Fully virtual**: a structure of your own. Name the module's instance(s) (`inst1 inst2`); only the ports come from
  the RTL (from the instance you opened IO Studio on). NET / HINET are yours to fill (use the Table's bulk tools).

**The module itself** (row 0, the target): its instances in the .io - one = `NET` / `CONNECT` without a suffix, several
= `NET_<instance>` / `CONNECT_<instance>`. From the RTL: tick its real instances (e.g. the 4 of a generate loop), or name
**copies of it** that are not in the RTL yet (`inst1 inst2`: the ports and the RTL tracing come from the instance shown).
Fully virtual: name its instances.

A **multi** level lists its instance names: `grp0 grp1`, or `2:grp`. Each module instance is then one per level instance:
one module instance inside `grp0 grp1` = `NET_grp0`, `NET_grp1` (and `CONNECT_*`); module instances `inst1 inst2` =
`NET_grp0_inst1`, `NET_grp0_inst2`, `NET_grp1_inst1`, ... (an outer multi level's name goes in front). From the RTL, each of
them gets the net proposed for the real instance; rename the suffixes under *Instance columns*.

A **repeated** level lists its copies: `g0 g1 g2 g3`, `g0,g1`, or `4:g` (= g0..g3). Its columns are suffixed with the copy
names: `HINET_g0`, `HICONNECT_g0`, `HIUPTO_g0`, `HINET_g1`, ... (at the HIHI level: `HIHINET_<copy>`,
`HIHICONNECT_<copy>`). A level without copy names (a real repeated one, or an ordinary / custom one at an HI* level) uses its
own name: `HINET_u_accel`, `HIHINET_u_cluster`. Copies do not
multiply the NET columns: with target instances `inst1 inst2` and a repeated parent `g0 g1` the columns are `NET_inst1`,
`NET_inst2`, `HINET_g0`, `HINET_g1` (likewise CONNECT / HICONNECT / HIUPTO). At most 512 instances / copies.

The **schematic** next to the list draws the nested levels (dashed = virtual, stacked = repeated with its copies) and which
columns describe each boundary; it follows your edits before you apply them. *Apply structure* updates the instances and
columns; values are kept (one instance -> several: each starts with the value; columns that are gone are dropped unless
they hold your own or loaded values).

**Signal reach** (below the structure): how far a signal - or a group - goes through the IO boundaries. Level 1 = it
stays inside the first IO boundary, 2 = it leaves it and is inside the next one, ... (the last choice: it leaves the
outermost one too). *In the RTL* shows each port's reach in the real design (`+?` = a virtual level is in the way).
Select signals (regex, ticks), choose a level, *Set reach* (or *Use the RTL reach*): `UPTO` (1 / 2) and `HIUPTO_<copy>`
follow, the HI* columns of boundaries the signals do not reach become `-`, and each IO boundary beyond HIHINET they reach
becomes a TOP record. A panel then lists exactly the columns that reach needs (`NET`, `CONNECT`, `HINET_<copy>`, ...):
type a value or template per column (`{name}`, `{net}`, `{suffix}` = the column's instance / copy, ...) and *Fill*.

The reach levels follow the **applied** structure: one level per IO boundary plus "leaves the outermost one". While the
structure has unapplied edits (new virtual levels, kinds), the reach panel says so and offers *Apply structure*. The signal
list has the Table's filters (attention, port regex, direction, connection, connected to) plus a reach filter (not set /
set / set to a level / a level in the RTL). The **schematic** shows the reach: each IO boundary is numbered with its reach
level and counts the signals that stay inside it; the selected signals get an arrow up to their reach (solid) or to the
level you chose (dashed). Click a boundary - or the band above the outermost box - to choose that reach level, then *Set
reach*.
* **Propose NET / CONNECT / UPTO from the connections** traces each port outward through the compiled design and proposes:
  `NET` (the net name at the boundary), `CONNECT` (`-` when connected, `FLT` for an unconnected output, the constant when
  tied), `UPTO` (`1` stays inside, `2` leaves the boundary) and, at the HI* levels (see above), `HINET` / `HIUPTO` and
  `HIHINET`. All proposals are yellow with the reason in the cell note. Only real instances are traced:
  the columns of a virtual level stay for you to fill (its HI depth is still counted).
* **TOP manual-support list**: a crossing beyond what `NET` / `HINET` / `HIHINET` can describe becomes one record per boundary
  per signal and instance (there is no `HIHIHINET`). *Write CSV* / *Write Markdown* saves it in `io/` for the TOP team.

## 5b. Virtual system: several instances in a hierarchy of your own

*Design → Virtual Design Studio…* places several instances - of **different modules**, from anywhere in the design - in a
virtual hierarchy you build (the RTL is not changed):

1. **Instances**: search by a regex on the path or the module, `+` adds one to the chosen level (click a level to choose it).
2. **Levels**: `+ level` adds one inside, `+ outer level` wraps everything; each level has a kind (a repeated one lists its
   copies: `g0 g1 g2` or `4:g`). **IO boundaries** in a virtual system: the level that directly holds an instance (its first
   hierarchy level), and every **layout** and **repeated** level - drawn solid; the other levels are hierarchy only
   (dashed). In the module's IO Studio structure the first level becomes the ordinary boundary (a repeated one stays
   repeated), a layout level above it a boundary of its own (kind custom, with its name). Move an instance with its
   *→ level* menu.
3. **Check** (as you edit): each instance's chain of levels, the modules (one .io each), and the **connections kept** from
   the real design between the instances (pair, number of signals, the lowest level that holds both; through logic is said).
4. Tick the modules to build (one at a time, or all). **Build IO (preview)**, then **Build IO** (it saves the virtual
   system first): one working state per module. *← Virtual system* in IO Studio goes back to it as you left it. Its structure = its chain of virtual levels;
   for each signal meeting another instance, the lowest level holding both gives the **reach** (UPTO / HIUPTO, `-` for the
   HI* columns of boundaries it does not reach, TOP records beyond HIHINET) and **NET / HINET / HIHINET** = the RTL net name.
   Everything is *proposed*: review it in IO Studio (*Open in IO Studio*), then validate and export as usual.
5. **Generate SV wrappers…** (optional): writes real SystemVerilog from the same tree, one module per level
   (`<system>_<level>`), written to `out/out_<system>_rtl_<time>/rtl/` with an `rtl.f` (the change set is in `changes/` of the same run), each instantiating its instances and child levels. Directly connected signals
   share one wire; unmatched inputs, outputs and signals that meet instances outside the system become ports of every level up
   to the root. The files and their listing in project.yaml are one change set validated by a recompile; *Add to the project*
   applies it (History / revert as usual). CLI `socbuilder io vsys NAME --wrappers`.

Signals that meet only instances outside the system keep the current approach (the RTL net is proposed; set the reach
yourself, e.g. in the Hierarchy tab). Instances of one module must sit in identically shaped chains - one .io has one
structure - otherwise that module is refused with the reason (put them in one level, or as copies of a repeated level).
Saved as `io/<name>.vsys.yaml`:

```yaml
name: sys1
root:
  name: SYS
  kind: ordinary
  members: [soc_top.u_cluster.u_accel]
  children:
    - {name: GRP, kind: repeated, copies: [g0, g1], members: [soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc, soc_top.u_cluster.u_accel.u_gpu.g_gpc[1].u_gpc]}
```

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
makes the result the working state. *Show* / *Preview* also show the recipe file as it is; *Edit* there changes it by hand
(checked before it is saved: an invalid IO recipe is refused and nothing changes; a new `name:` renames it).

**Regexes are replayed.** When you select *every* port a port regex (and direction) shows - filter `^data`, tick the
header box, no other filter - a bulk set (Table) or a reach (Hierarchy) is recorded by the regex; a column fill (*Fill
empty*, *All empty → '-'*) is recorded too. The recipe stores them as `operations` and the next delivery re-runs them on
the ports that match then (new ones included), before your cell decisions:

```yaml
operations:
- {op: bulk, match: ^data, columns: [WLEN], template: '{width}'}
- {op: reach, match: ^scan_, direction: input, level: 2}
- {op: fill, column: CLOCK, value: '-', only_unresolved: true}
```

The panel under the selection says which way it is kept. A subset of the matches (or another filter) is kept as cell
values. The Recipes panel of the main window lists IO recipes too (*Preview in IO Studio…*).

## Command line

The same steps without the GUI (`socbuilder io --help`):

```
socbuilder io generate gpc_top --ruleset my_rules.yaml      # or: io load io/gpc_top.io gpc_top
socbuilder io boundary gpc_top soc_top.u_cluster.u_accel repeated
socbuilder io level gpc_top grp --kind repeated --copies 4:g --at 2    # a virtual repeated level outside the parent
socbuilder io structure gpc_top                                        # show it (--mode virtual --names inst1,inst2)
socbuilder io links gpc_top --status open-up --trace          # every level outward
socbuilder io links gpc_top --peer u_cpu --any-level           # ports that meet u_cpu, at any level
socbuilder io reach gpc_top -m "^data" --level 2               # reach (also --rtl); then fill what it lists
socbuilder io structure gpc_top --instances gpc_top            # every real instance of the module (or --names inst1,inst2)
socbuilder io bulk gpc_top -c NET_u_gpc_g0,NET_u_gpc_g1 -t "{net}" -m "^scan_"
socbuilder io connectivity gpc_top --handoff csv
socbuilder io set gpc_top en_i WLEN 2 --reason "long route"
socbuilder io fill gpc_top WLEN -
socbuilder io accept gpc_top
socbuilder io validate gpc_top
socbuilder io export gpc_top --dry-run                      # then without --dry-run (--overwrite for an existing file)
socbuilder io recipe-save gpc_top gpc_io && socbuilder io recipe-run gpc_io --dry-run
socbuilder io vsys sys1 --derive --dry-run                  # a virtual system: one .io state per module (--save FILE to store one)
socbuilder io recipe-show gpc_io --text                     # the recipe file as it is (without --text: in words)
```
