# SoC Builder (phases A-N): what exists, how to try it, what is NOT implemented

`socbuilder` is an alias of `socrtl` (same Typer app). Everything below is implemented and tested
(`pytest socrtl/tests`); the GUI is `socbuilder serve`.

## Pipeline (never skipped)

```
semantic operation -> preconditions (recorded) -> minimal text edits (+ new files)
   -> atomic plan -> temp workspace -> recompile -> semantic verification
   -> unexpected-change diff -> change set (change-plan.json, rtl-change.patch, validation.json)
   -> engineer review -> `apply --yes`  (hash-verified; the ONLY step that writes your files)
```

A rejected plan contains no edits. A plan whose validation fails is never appliable. The validated
snapshot id equals the id of the later real recompile.

## Quick demo (regression SoC)

```bash
. ./activate.sh
D=$(mktemp -d); cp -r socrtl/tests/regression_designs/soc_v1 $D/soc && cd $D/soc
export SOCBUILDER_DB=$D/design.db
socbuilder compile project.yaml
socbuilder hierarchy --depth 3
socbuilder check                                   # CONN001: u_gpu.scan_mode unconnected
socbuilder trace soc_top.dft_en --direction loads --collapse
socbuilder edit connect --source soc_top.scan_mode \
    --destination soc_top.u_cluster.u_accel.u_gpu.scan_mode --promote --out $D/c1
socbuilder replay $D/c1 && socbuilder diff $D/c1   # reproducible; review the patch
socbuilder apply $D/c1 --yes && socbuilder compile project.yaml
socbuilder serve                                   # GUI: select a port -> Connect...
```

`socrtl/tests/unit/test_acceptance_soc.py` is the same story in 30 numbered, asserted steps.

## Phases

| Phase | What | Where |
|---|---|---|
| A | connectivity DB (endpoints, edges, drivers/loads, bit ranges, UNKNOWN never guessed) | `model/connectivity`, `docs/PHASE_A.md` |
| B | expression model (slice, concat, replicate, cast, operators, constants) | `model/schema`, `frontends/slang` |
| C | deep hierarchy tracing, `hierarchy/show/ports/drivers/loads/trace`, instance connectivity table (`connectivity`), server-side hierarchy search | `services/query_service`, `apps/cli` |
| - | operator-level combinational & sequential (`DFF`) logic detail view (SV + mixed SV/VHDL), `Ctrl+F` search, trace overlays, `logic` CLI | `services/logic_service`, `gui/src/components/LogicView.tsx` |
| D | check engine CONN001-012 (stored in the snapshot, stable fingerprints) | `services/check_service` |
| E | GUI: React Flow + ELK schematic, Monaco, bounded graph (max_nodes 500) | `gui/`, `socrtl/apps/api` |
| F | logical interfaces (AXI/APB/AHB/CHI/clock/reset/irq/DFT), links, IF001-007 | `services/interface_service` |
| G | semantic edits: add/remove port & signal, rename, connect, reconnect, disconnect | `services/transformation_service` |
| H | `connect --promote` (PROMOTE_THROUGH_PORTS), atomic across the hierarchy | `transformation_service/promote.py` |
| I | connection GUI (Pins view, draw-to-connect, new pins, type-ahead search, create wire/port) + advisory candidate ranking (`/api/candidates`), plan/validate/apply REST | `services/connection_service`, `gui/src/components/ConnectPanel.tsx` |
| J | IP manifest (`ip.yaml`, JSON Schema), catalog, manifest-vs-RTL verification | `services/ip_service`, `schemas/ip-manifest.schema.json` |
| K | `edit add-ip` (vendors files, registers in project.yaml, inserts the instance) | `transformation_service/addip.py` |
| L | `edit remove-ip` with SAFE_TO_REMOVE / KEEP / REQUIRES_REVIEW analysis | `transformation_service/removeip.py` |
| M | `edit replace-ip`, `edit change-ip-version` (interface migration plan) | `transformation_service/replaceip.py` |
| N | `edit set-parameter` with hierarchy / connectivity delta | `transformation_service/setparam.py` |
| - | VCS/xrun filelists (`-y/-v/+libext+`, `-makelib`, simulator-only options recorded), library resolution | `project_service/filelist.py`, `frontends/slang/adapter.py` |
| - | `project new/init`, IP catalog tools `ip new/import/add/register-catalog`, GUI IP catalog tab | `project_service/scaffold.py`, `ip_service/tools.py`, `gui/src/components/IpPanel.tsx` |

## Safety rules that the tests pin

* No operation accepts raw RTL. Names are never auto-connected: candidate ranking is advisory.
* Edits are refused (with the reason) for generated / vendor / macro / included / read-only / stale
  files, replicated or generate-scoped instances, ordered connections, ambiguous anchors.
* Any failing precondition rejects the *whole* plan. Validation checks the requested change AND that
  nothing else changed (new instances/endpoints/edges/definitions/files outside the expected set).
* Files are never deleted by `remove_ip` / `replace_ip`; they are only unlisted from project.yaml.
* `latest` snapshot = what the last compile produced, even when that reused an older snapshot.

## Export / filelist (BuildGraph -> closure -> plan -> materialise -> validate)

* `build_service`: BuildGraph with syntax-preserving manifests (nested `-f`, conditionals kept as UNKNOWN), BuildPath
  (raw / logical / resolved / variables), ownership vs editability, file dependencies from the compiler (`file_facts`),
  path- and content-independent configuration hash.
* `export_service`: selection -> CompilationClosure (DEFINITION / ELABORATED / COMPILATION / STANDALONE, file granularity,
  explain chains, unresolved dependencies) -> FilelistPlan (F_FILELIST / YAML serializers; RELATIVE / LOGICAL / ABSOLUTE) ->
  ExportPlan (FULL / SELECTION / STANDALONE / CHANGED) -> COPY / SYMLINK / HYBRID into `.out.tmp.<id>` -> validation by compiling
  the exported tree -> atomic rename.
* Rules: several roots need a generated wrapper whose boundary comes from the connectivity cut (INTERNAL / INBOUND / OUTBOUND);
  the plan is BLOCKED until the boundary is reviewed; nothing is tied off silently; `standalone` is claimed only after validation.

## Build-description edits

`edit extract-filelist` (operation `extract_filelist`) is the first manifest operation: it edits a `.f`, never RTL. The sources must be
plain lines of one writable filelist, adjacent in compile order, default library, outside conditionals; the first becomes
`-f <new.f>`, the rest move verbatim into the new file. Validation recompiles a copy and compares the effective build
(source order, language, library, include dirs, defines) of the original and the edited project (`build_unchanged`).

## Text editing, restructuring, search

* `edit_file`: a text edit predicts nothing; its plan is a minimal diff, validation recompiles a copy, compile/elaboration errors block it, the semantic delta is reported and new findings are informational. Generated / vendor / read-only / non-UTF-8 files are refused.
* `extract_hierarchy`: see README (Design menu). Expectation `hierarchy_extracted`: every moved instance exists under the new level with the same definition, nothing else moved, driver/load counts of moved ports unchanged.
* `search_service`: indexed/memoized pattern search over the elaborated design (per-snapshot cached context, prefix-max-end `drivers()`, zero-disk-read `template_members()`, width ranges `>1`/`8..32`, negation `-name:...`, OR lists `dir:input,inout`); objects sharing one RTL statement are reported together (`template_impact`).
* `services/pattern.py`: ONE name/path pattern syntax (literal, glob `*` one level / `**` any levels / `?`, regex `re:` or `/.../`; `[ ]` literal) used by search (`name:` `scope:` `def:` words), `QueryService.find_paths` (path finder over patterns: one BFS per source, shortest first, capped), `GET /api/paths`, the CLI `path` / `search` and, mirrored in `gui/src/pattern.ts`, every GUI filter box.
* **Instance Connectivity Table**: `QueryService.instance_connectivity()` / `GET /api/instance/connectivity?path=<inst>&mode=resolved|direct` / GUI *Connectivity* tab (right-click any instance in Schematic or Hierarchy, or open Connectivity) + CLI `socbuilder connectivity <instance>`. Shows all peer instances/ports/nets with bit-slice ranges, clickable peer chips, direction/peer-kind/search/`hide Clk/Rst`/`hide DFT` filters, Resolved vs Direct mode, jump-to-peer, trace, and CSV export.
* **Logic Detail View**: `services/logic_service` (Schema 10 `process_trees`, `GET /api/logic`, `GET /api/logic/stats`, CLI `socbuilder logic <target>`). Builds operator-level combinational and sequential (`DFF`) logic graphs on demand per instance (Abstract / Functional / Detailed levels), with in-view `Ctrl+F` search, right-click trace overlays, 500-node warning / 1000-node expansion cap, and weak-ref/snapshot cache pruning. In mixed SV+VHDL designs, SV instances under a VHDL top keep full `process_trees`; unsupported constructs and VHDL procedural blocks render as explicit opaque `PROCESS` nodes with a `reason`.
* **Big-design scale & performance**:
  * Schematic: `query_service/schematic.py` builds a per-snapshot `_Index` (children, endpoints per instance, edges by owner, findings rolled up by hierarchy) so a scope request costs its scope only; the GUI lays out in a Web Worker with a layout cache, draws high-fanout nets (> 12 loads) as net flags (one routed wire kept), wraps long chains, and uses level-of-detail nodes in big scopes. `socrtl/tests/perf/gen_big.py` and `gen_real.py` generate stress designs.
  * Server-side hierarchy search (`GET /api/hierarchy/search`), read-only `SnapshotStore` open (`read_only=True`, HTTP 409 on read-only mutation), single-pass Slang blackbox elaboration (`single_pass_bb`), `LogicService` cache pruning on snapshot clean/switch, single-pass `diff_snapshots()`, in-memory plan validation (`CompilationManager(None).compile_project(..., persist=False)` skipping throwaway SQLite writes), fast directory symlink/NTFS-junction validation workspace staging, and configurable compile timeout (`SOCBUILDER_COMPILE_TIMEOUT`, default `900` s).

* `bulk_connect`: many ports, one source, one atomic plan. Destinations that are copies of one shared generate/array statement (the same `)` region)
  must ALL be listed: the template is edited once (`PlanContext.shared_ok` waives AMBIGUOUS_LOCATION only for exactly those instances), every copy gets
  its own `connected` expectation; at most one output destination; PROMOTE_THROUGH_PORTS reuses route segments built earlier in the same plan.
* `navigation_service`: `symbol_at` resolves a (file, line, col) to declaration / references from the model's declaration, reference, instantiation and
  `.port(` regions; positions the compiler recorded nothing for give 404, never a text guess.

## Findings, waivers, reports, installation check

* `services/check_service/explain.py`: what / why / how to fix for every check (`check --explain`, `GET /api/checks`, GUI details, reports).
* `services/waiver_service.py`: `waivers/waivers.yaml` next to the project (plus extra files listed under `waivers:` in `project.yaml`; an older root `waivers.yaml` is still read until the new file exists); applied when findings are VIEWED (CLI, REST, GUI, schematic colours), never stored in a snapshot; reason required; stale / expired / malformed reported, never ignored silently. Supports full CRUD (`GET/POST /api/waivers`, `PUT/DELETE /api/waivers/{index}`, `POST /api/waivers/prune`, `POST/DELETE /api/waivers/files` with optional `idempotent`), Problems **Waivers** drawer (add/edit/delete/prune stale, `Browse file…` / `Attach file…` via in-app disk browser `GET /api/fs/browse`), and CLI `socbuilder waive` / `socbuilder waivers` (`add-file`, `remove-file`, `remove`, `prune`).
* **On-app disk browser (`GET /api/fs/browse`)**: local-only endpoint (`mode=dir|file`, `exts`, `~` expansion, shallow catalog/project hints) shared by the IP Catalog (`＋ Catalog…`, New IP `Browse…`) and Problems Waivers (`Browse file…` / `Attach file…`); works both locally and over a remote SSH tunnel.
* **Black boxes & equivalence**: `project.yaml` `blackbox:` (`modules`, `missing_files`, CLI `socbuilder blackbox list|add|remove`, single-pass Slang blackbox elab, `CONN001`/`CONN005` SV blackbox `INOUT` guard). Equivalence check (`socbuilder equiv`, `POST /api/equiv`, async cancellable `POST /api/equiv/start` / `GET /api/equiv/progress` / `POST /api/equiv/cancel`) uses `yowasp-yosys`, bundled in both the Windows installer and the Linux installer's `runtime.tar` (works offline out-of-the-box, no separate Yosys install needed).
* `services/report_service.py`: `check --format html|csv|json --out F`, `GET /api/report` - totals, per-check summary, every finding with RTL lines and waiver.
* `services/doctor.py` + `frontends/ghdl/runtime.py`: `socbuilder doctor` (real VHDL test compile through the worker) and GNAT runtime preload from `SOCRTL_GHDL_LIBS` / `.tools/gnat/lib` (VHDL without root); `SOCRTL_WORKER_TMP` for a worker on another host.

## Restructuring and undo

* `extract_hierarchy`: expression bindings at the cut (concatenations including constants like `{1'b0, sig}` / `{4{1'b0}}`, slice bus connections with split-slice ports, operator expressions, multi-dim / indexed part-selects, implicit `.sig`) are handled cleanly (every parent signal they name becomes its own boundary net);
  the new file is registered just before the parent's file in its `.f` (same path style), else in project.yaml; nets that move inside
  are removed from the parent's declarations when no other reference uses them (mixed declarations keep the remaining names).
* `flatten_instance`: structural modules only (no processes / assigns); parameters and resolved `localparam`s are replaced by
  the values that instance elaborated with (unresolved localparams are refused); internal nets become `<inst>_<net>`; supports
  named and implicit `.sig` connections, concatenations (including constants like `{1'b0, sig}`, `{4{1'b0}}`), replications,
  operator expressions, multi-dim & indexed part-selects, 2-pass constant slice folding (`bus[15:8]` + `p[3:0]` -> `bus[11:8]`),
  and intermediate proxy nets + `assign` when slicing a port bound to a non-foldable expression/concat/constant; expectation
  `hierarchy_flattened` (mapped structure and per-port driver / load counts).
* `move_instance`: into a sibling whose module has one instance; nets only it used move inside; supports split-slice bus ports
  (`.slice_port(bus[hi:lo])`), concatenations/expressions, and implicit `.sig`; expectation `hierarchy_moved`. Several moves in
  one plan (into the same module) reuse the ports an earlier move added, and their `hierarchy_moved` expectations are verified
  together as one mapping. In the Schematic, hold **`Alt+drag`** to regroup an instance (or selection) into a sibling or out to
  a parent breadcrumb without triggering accidental moves during normal repositioning.
* `move_instance_out`: the inverse, one level up (X inside single-instance Q, Q inside G). Q's output ports only X drove are
  removed, nets X still shares with Q's other content become `<net>_i`/`<net>_o` ports on Q (targeting only the driven slice
  when split-driven), Q's parameters and resolved `localparam`s in X's statement are replaced by Q's values (unresolved
  localparams refused). Supports named and implicit `.sig` connections, multi-dim & indexed part-selects, constant slice
  folding, pure constant expressions (`{4{1'b0}}`, `~1'b0`) kept verbatim, and intermediate proxy nets for non-foldable slices.
  Generate copies and children of the top are refused. Expectation `hierarchy_moved` with `into` = G. Non-constant expression
  bindings (`{a, b}`, `a[3:2] & b[1:0]`) are materialised as a new net `<inst>_<port>` in G driven by `assign` (operands renamed
  like any other binding), and the port binds to that net; the report lists them under `expression_nets`, and validation compares
  only the unchanged side of such a port (loads of an input, drivers of an output). Refused when an operand is open, is not a
  net, port or parameter of Q's module (a function, unresolved localparam, hierarchical name), or for unsupported inout slices.
* `convert_named`: strict validation (no connectivity change allowed) plus `connections_named`.
* `bulk_connect per_copy`: the template uses the given genvar; each copy's expectation carries its own source bits, so a wrong loop
  variable or mapping FAILS validation.
* Undo: `apply` keeps `backup/` + `applied.json` in the change-set directory; `revert` checks every written file still has the applied
  hash before restoring (created files are deleted).

## Guides

[project.yaml](PROJECT_YAML.md) (every key, with examples) and [IO Studio](IO_STUDIO.md); in the app: the **Help** menu.

## IO Studio (.io definitions per module)

Generate / open / compare / validate / export `.io` files from the compiled design and rulesets (GUI, `socbuilder io ...`,
`/api/io/*`). Guides: [IO_STUDIO.md](IO_STUDIO.md) (index), [IO Studio guide](../socrtl/iostudio/docs/IO_STUDIO_GUIDE.md),
[Writing rulesets](../socrtl/iostudio/docs/RULESET_FORMAT.md); also in the app's Help menu.

## NOT IMPLEMENTED / explicitly unsupported (each is rejected with a message, never faked)

* Export: `KEEP_INTERFACE` / `BLACKBOX_BOUNDARY` boundary actions; generate-template based export (M3);
  closure edges for macros/types/configurations; manifest restructuring during export
  (only `edit extract-filelist` exists; merge/flatten/move, project.yaml sources, conditionals and non-default libraries are refused); closure is per file, not per module.

* VHDL: implemented through libghdl (see README, section VHDL). Mixed-language elaboration works in both directions (SV top elaborates VHDL entities under SV instances via GHDL graft; VHDL top elaborates SV modules under VHDL instances via Slang), except 3-level alternation (VHDL under SV under VHDL). Not modelled: `case` generate, blocks, configurations, unconstrained / record ports, partial associations, selected assignments; GHDL does not yet emit `process_trees`, so VHDL procedural blocks appear as explicit opaque `PROCESS` nodes in Logic Detail View; semantic VHDL edits cover ports, signals and port maps only (README, Editing VHDL).
* Interface ports. (Non-ANSI port lists: add / remove port are supported; named and implicit `.sig` connections are supported for restructuring; positional / `.*` connections: `convert_named` first;
  inout ports connect to nets / inout ports.)
* `connect --promote` to output/inout destinations and through generate/array scopes. A module with other instances on the route
  needs `shared_tie` (the constant its off-route instances get); an already-connected destination needs `replace_existing`
  (`bulk_connect` mode=reconnect).
* `add_ip`/`replace_ip`: IPs with `include_dirs`/`defines`; two `add_ip` that both register new sources
  in one plan; non-UTF-8 files; project.yaml in flow style (`sources: [...]`).
* `replace_ip` when old and new IP define the same module name and another instance uses that module
  (all instances would have to move together).
* `remove_ip`: several instances in one statement; instances in generate/array scopes. Orphaned nets
  are reported (SAFE_TO_REMOVE) but not removed automatically.
* `set_parameter`: ordered parameter overrides, shared (generate-replicated) statements, project-level
  parameters (only instance overrides).
* Parameter expressions are checked syntactically (constant-looking text); semantic checking is the
  recompile in the validation workspace.
* GUI / shared templates (NOT built): conditional (parameter / generate-if) mapping, shared-template editing for operations other than `bulk_connect` (`replace_ip`, `remove_ip`, `change_ip_version` of a copy stay refused; a single-copy `disconnect` / `set_parameter` is refused as AMBIGUOUS_LOCATION and has the all-copies forms `bulk_disconnect` / `bulk_set_parameter`), promotion THROUGH generate scopes (a route may END at all copies of one generate statement: `bulk_connect` with every copy selected), rename of modules / instances / ports, semantic navigation through macros, interfaces and packages (only module, instance, signal and port symbols).
* GUI: every semantic edit is available from the schematic (context menus on pins / wires / instances / canvas, multi-selection,
  fan-out by dragging onto a selected pin, Del / Ctrl+Z) and through the Change set tab (queued into one plan). Drawn wires: no pass-through boundary-in to boundary-out
  (needs an `assign`), no wire across scopes (use select port + Connect… with promotion), inputs/outputs only (no inout).
