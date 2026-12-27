# Editing the design

Every edit in SoC Builder is a **semantic operation** (connect, add port, set parameter, move instance, ...), never raw text you send. Each one is planned, validated in a temporary copy, shown as a patch, and written to your files only after you review and apply it. Every applied change can be reverted.

## The preview-first model

Whatever starts the edit (a menu, a right-click, a drag in the schematic, the Change set), it ends in the same steps:

1. **Plan**: the operations are listed (the *Edit* tab shows them under *Operations*). Any failing precondition rejects the whole plan: status **REJECTED** with the reason; nothing changes.
2. **Preview & validate**: the patched design is recompiled in a temporary copy. The stages (patch, parse, compile, elaborate, ...) show ✓ / ✗; the plan lists ports added along a route, findings **resolved** and **new** findings. Status **VALIDATED** or **FAILED**.
3. **Review the patch**: the diff of every file it would write.
4. **Apply**: tick **I reviewed this patch**, then **Apply to RTL files**. The design is recompiled and the views reload.
5. **Revert** later from *Changes & snapshots* (see [Snapshots, history and comparing](help:gui-history)), or Ctrl+Z for the last one (asks first).

Options on the way:

- **accept new findings**: an edit that is correct but leaves new error findings (for example disconnecting a driver leaves a net undriven) fails unless this is ticked. Accepted findings are listed in the plan and recorded with the change.
- **Apply anyway?** A FAILED plan whose patched design still parses, compiles and elaborates can be applied after review: tick *I reviewed the patch and the failed checks*, give a **reason** (required), press **Apply anyway**. The reason and the failed checks are recorded; History can revert it. A patch that does not build is never applied.
- **Add to Change set**: instead of applying now, queue the operations and apply them together with others (below).

Edits are refused with a reason on generated / vendor / macro / included / read-only (library) / stale files, on ambiguous anchors, and where an edit of a module with several instances would hit the others. Validation proves structure and connectivity, not functional equivalence: for that, *Check equivalence…* in the [History](help:gui-history) panel.

## Read-only when viewing an older snapshot

While an older snapshot is shown (title bar list), every edit is disabled: menu items say "read-only: viewing an older snapshot". Click **Back to latest** in the banner first.

## Connect a port

Three ways, all ending in the reviewed plan:

1. **Connect…**: select an instance input port, then Properties > **Connect…** (or Design > **Connect…**, right-click a pin > *Connect… (pick a source)*, right-click in the RTL > *Connect…*). In the **Connection composer** type to search every signal and port of the design. Candidates are ranked with reasons; unusable ones are greyed with the reason. If nothing fits, *Create something new*: a new wire or a new input port in the parent, in the same plan. Give bits when widths differ.
2. **Draw it** (Pins view): drag from a pin to another pin. The tool says what that means (reuse the net, create `<inst>_<pin>`, connect to a boundary port, replace an existing binding) and asks for bits when widths differ.
3. **Drop on `+ new pin`** (last row of every node): creates a new port on that module and connects it; a module with several instances warns that all get the port.

Nothing is ever connected by name: candidates are advisory. A brand-new undriven wire is reported as a finding (you still have to drive it).

## Schematic editing (right-click, select, drag)

Each action opens the **Edit** tab with its operations; then *Preview & validate* or *Add to Change set*.

- **Right-click a pin** (Pins view): *Connect…*, *Disconnect*, *Tie to* (1'b0, 1'b1, '0, a constant), *Connect to a new wire…*, *Export as … port of <module>…*, *Fan out to the N selected pin(s)*, *Bulk connect from here (Pattern Search)…*, *Find every open '<name>' input…*, trace, RTL, properties. On the scope's own ports: *Connect to the N selected pin(s)*, *Remove port*. A pin of a generate group acts on every copy (one statement edit).
- **Ctrl+click** pins or instances to multi-select. The selection bar's *Actions* (or right-click a selected pin): disconnect all, tie all, connect all to a signal or to a new wire, fan out from one of them.
- **Fan out by dragging**: with several pins selected, drag from a driver onto any selected pin: one bulk connect drives the whole selection.
- **Right-click a wire**: *Disconnect*, *Select its pins*, trace.
- **Right-click an instance**: properties, drill in, RTL, port map, **Connectivity…**, *Add port to <module>…*, *Disconnect all inputs…*, *Convert to named connections*, *Parameters…*, *Restructure ▸* (*Ungroup*, *Move out to <parent>*, *Wrap in a new module…*), *Move into ▸*, *Replace IP…*, *Remove instance…*, *IO Studio (.io)…*. With several instances: *Group N instances into a new module…*, *Move N instances into ▸*, *Move N instances out to <parent>*, *Set a parameter on N instances…*, *Remove N instances*.
- **Regroup by `Alt+drag`**: hold **Alt** while dragging an instance (or the selection) onto a sibling to move it inside, or onto the parent's breadcrumb to move it out one level. Normal dragging without `Alt` repositions nodes cleanly without triggering hierarchy moves.
- **Right-click the canvas**: *Add wire / Add port to <module>…*, *Add IP…*, *Ungroup this level*, view switch, *Up one level*.
- **Keys**: Del disconnects the selected pin(s) / wire (on an instance: the remove dialog), Esc clears, Ctrl+G groups, Ctrl+Shift+G ungroups, Ctrl+Z reverts the last applied change.

**SV syntax supported by restructuring** (`extract_hierarchy`, `flatten_instance`, `move_instance`, `move_instance_out`): named and implicit `.sig` connections, concatenations (including constants like `{1'b0, sig}`, `{4{1'b0}}`), replications, slice bus connections (constant slice folding, split-slice bus ports, and intermediate proxy wires + `assign` when needed), operator expressions (`~en`, `a & b`, `sel ? a : b`), multi-dimensional and indexed part-selects (`arr[0][3:0]`, `bus[i +: 8]`), and resolved `localparam`s. Restructuring limits (refused with a message): flattening a module that has logic of its own (processes / assigns), unresolved `localparam`s, moving more than one level per step, moving generate copies, and hierarchical references into moved instances.

## Change set

Design > **Change set (ports, signals, connections, parameters)…**, Properties > **Change set…** / **Add port…**, or the command palette. Queue several edits, then ONE preview: a single atomic plan, validated and applied together. Later operations may use what earlier ones add (a new signal, then a connection to it).

1. Pick an **Operation** and fill its fields, then **Add to change set**. Operations: *Add port*, *Remove port*, *Add signal*, *Remove signal*, *Rename signal*, *Connect port* (Route: *source visible in the parent* or *through new ports (other hierarchy)*), *Reconnect port*, *Disconnect port*, *Set parameter*, *Convert to named connections*, *Flatten instance (dissolve a level)*, *Move instance into a sibling*, *Move instance out (one level up)*, *Extract filelist*.
2. The queue lists each operation in words: ↑ moves it up, × removes it, **Clear** empties it. Edits from the Edit tab (*Add to Change set*) and recipe steps (*→ Change set*) land here too.
3. **Preview & validate…**, review, apply.
4. **Save as recipe…** keeps the queued operations as a one-step recipe (see [Recipes](help:gui-recipes)).

## Bulk connect, disconnect, set parameter

From Pattern Search (**Connect Selected…**) or a signal's **Bulk connect from here…** (Properties, pin menu). See [Exploring the design](help:gui-explore) for the search itself.

1. Search and select the destinations (*Group by* hierarchy / module / name / RTL statement, tick groups or single objects).
2. **Operation**: *Connect ports to one source*, *Disconnect ports*, or *Set a parameter on instances*.
3. For connect: the **Source**, optional **Bits**, **Existing connections** (*only unconnected ports* / *replace what is there*), **Route** (*auto: route through new ports when needed*, *source visible in each parent*, *promote through ports (shared routes built once)*), **Generate copies** (*same source for every copy*, `copy i ← source[i]`, `copy i ← source[i*W +: W]`, with the **Loop variable**), **Tie for other instances** when a module on the route has other instances.
4. **Preview RTL…**: ONE plan for all destinations; the plan lists the new ports of the route. Review and apply.

**The generate-copies rule**: ports (or instances) that are copies of ONE generate / array statement are changed by ONE text edit, and only when you selected every copy. Selecting some copies is refused at preview with the missing ones; nothing is widened for you (use *Expand selection to all N affected objects* in Pattern Search to select them all).

## Add an IP (IP catalog)

Design > **Add IP…**, Tools > **IP Catalog**, the activity bar package icon, or right-click the canvas > *Add IP…*.
You can also **drag an IP from the catalog onto the schematic**: it is chosen and placed in the module you are viewing,
and the panel shows its parameters and connections to fill.

1. Search the catalog (name, module, protocol, vendor). Broken manifests are listed, not hidden. Click **＋ Catalog…** in the IP Catalog panel to browse disk with the in-app folder picker (works locally and over remote SSH) and register another catalog directory in `project.yaml` via a reviewed change set.
2. Pick an IP and version: the manifest shows parameters with ranges, ports with roles, interfaces, required / optional / tie connections.
3. Fill *add to* (parent module), *instance name*, parameters and any connections you already know. Nothing has to be
   filled: inputs left empty are placed **open** (dashed, *open: connect later*; listed under the table and in the plan) and
   you connect them afterwards on the schematic (Pins view: drag pin → pin, or right-click a pin). Their *undriven input*
   findings are expected in the review. A manifest `tie` still applies to an input you leave empty.
4. **Preview & validate**, review, apply. The IP files are copied into `ip/<name>/<version>/` and registered.

The IP opens in a large dialog (Esc closes it); the catalog list stays in the left dock.

### New IP (an IP that is not in the catalog yet)

IP catalog → **＋ New IP…**:

1. **Source**: *A module of this design* (its file and the files of the modules below it are filled in: add packages / include files it needs), *RTL files* (type paths or click **Browse…** to pick `.sv`/`.v`/`.vh`/`.vhd`/`.vhdl` files via the in-app disk browser), or an *Empty template* (a compilable `rtl/<module>.sv` with clk / rst_n / done).
2. **Identity and catalog**: IP name, version, vendor, description, and the catalog folder (default: the project's first catalog, else `catalog/`; click **Browse…** to pick any folder on disk—works locally and over remote SSH).
3. **Infer & preview**: the `ip.yaml` inferred from the RTL (ports with roles, parameters, interfaces, required connections), verified against the RTL. Edit it if needed: it is verified again before it is written; an IP that does not verify is refused and nothing is written.
4. **Create IP**: written as `<catalog>/<name>/<version>/`. If the catalog is not in `project.yaml` yet, *Register … as an IP catalog* (a reviewed plan), then *Add it to the design…*.

VHDL IPs cannot be imported yet.

Catalogs come from `ip: {catalogs: [...]}` in `project.yaml` (or `serve --catalog DIR`). To grow a catalog use the CLI (`socbuilder ip import`, `ip add`, ...) or the Explorer's *Register as IP catalog…*.

## Design menu dialogs

All preview-first (sandbox validation, patch, *I reviewed this patch*, Apply). Also from Properties: *Replace IP…*, *Remove…*, *Parameters…*.

| Dialog | What it does |
|---|---|
| **Replace IP / Compare Versions…** | Pick the IP and target version (*Preview Migration*); the interface comparison (renamed / removed / newly tied ports, parameters, steps) comes from the plan |
| **Remove IP / Dependency Review…** | Every dependent object is listed as KEEP / SAFE / REVIEW; a removal with REVIEW items is rejected and nothing changes. Option: include reviewed orphan cleanup. Files are never deleted, only unlisted |
| **Change Parameter…** | Parameter and new value (*Preview Change*): sandbox validation, instances added / removed, findings before / after |
| **Interface Compatibility…** | The per-check table of an interface link (read-only) |
| **Restructure / Extract Hierarchy…** | Group sibling instances into a NEW module: module and instance name, proposed hierarchy, interface summary (*Preview RTL…*) |

Extract Hierarchy refuses, with the reason: generate / array instances, different parents, a parent used twice, hierarchical references into the moved instances, or unsupported interface ports. Concatenations (including constants), slice bus connections, operator expressions, multi-dim / indexed part-selects, and implicit `.sig` connections are supported.

## Edit RTL as text

File > **Edit RTL (open the RTL editor)…** or an RTL tab > **Edit**:

1. Edit a compiled, writable file.
2. **Validate & Review…** recompiles a temporary copy (compile / elaboration errors block it; new findings are reported), shows the diff and the hierarchy / findings delta.
3. Apply writes it. **Revert** drops your edits.

A file that is not part of the build is saved as is (**Save**). **Rename…** (F2) on a local signal is a validated edit of all its references.

## Explorer: files and project.yaml

Activity bar > **Explorer** shows the project folder; each file is marked with its role (hover it): *listed in project.yaml*, *compiled (listed through a filelist)* or *NOT in the build*; IP catalog and include folders are tagged; *only files of the build* filters.

- **+ File** / **+ Folder** (or right-click) create them; a new HDL file starts from a skeleton and is saved as is while it is not in the build.
- **＋ project**, a folder's right-click *Add N HDL file(s) under here to project…*, or **Add all to project…** add sources; right-click > **Remove from project… (keep the file)**; **Register as IP catalog…**.
- These edit `project.yaml` through a reviewed change set (comments and layout kept). A new source that does not compile is blocked.

## Editing VHDL

Supported on VHDL entities and port maps (schematic, Change set, Connection composer): add / remove port, add / remove / rename signal, connect / reconnect / disconnect, bulk connect / disconnect (for example all copies of a `for generate`), and text edits in the RTL editor (validated by recompiling with GHDL). Definition, references and rename work on VHDL too.

- Written as VHDL: `name : in std_logic_vector(7 downto 0) := (others => '0')`, `signal s : std_logic;`, `p => x(3 downto 0)`, `p => '0'`, `p => open`; SV constants such as `8'hA5` are converted; a missing `ieee` library clause is added.
- Types: std_logic, std_ulogic, bit, std_logic_vector, std_ulogic_vector, bit_vector, signed, unsigned, integer, natural, positive, boolean.
- Refused with the reason: other types, removing one of `a, b : in ...`, positional or partial associations, an instantiation without a port map, routing through new ports in VHDL, and every other operation (generic maps / set parameter, add / remove / replace IP, flatten, move, ...).
