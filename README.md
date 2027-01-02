# HDLBOX / socrtl (SoC Builder)

Compiler-backed RTL design **query**, **check** and **safe semantic edit** platform. Slang (pyslang)
compiles SystemVerilog/Verilog into a normalized, immutable design snapshot; everything else (queries,
checks, GUI, edits) works on that model. **You never send raw RTL**: edits are semantic operations that
become a reviewed, validated patch. Nothing touches your files until you run `apply --yes`.

Phases A-N are implemented and tested. Details, phase table and the NOT IMPLEMENTED list:
[docs/SOC_BUILDER.md](docs/SOC_BUILDER.md). Connectivity model: [docs/PHASE_A.md](docs/PHASE_A.md).

> **Keeping this file true:** every change that adds or alters a command, option, default, rule or limit
> must update this README in the same change. `test_readme.py` fails if a CLI command is not mentioned here.

## Install

Releases are on the shared drive in `HDL_BOX/dist/` (or build them: [Releases](#releases)). Pick the one for your machine;
none needs admin / root rights, internet or anything from IT - everything is inside. A project's database and outputs live
next to its `project.yaml` (`db/`, `reports/`, `logs/`), so the PC and Linux open the same project.

### PC (Windows 10 / 11)

1. Run **`SoCBuilder-Setup-<version>.exe`** and click through (per user, into `%LOCALAPPDATA%\Programs\SoC Builder`;
   options: desktop icon, `socbuilder` on PATH).
2. Start **SoC Builder** from the Start menu: the window opens with no project; **File > Open Project…** (a `project.yaml`)
   or **File > New Project from Filelist…** (a `.f` file + the top module).
3. Check it any time: `socbuilder doctor` (in a terminal, if you chose PATH).

* **Portable** (no Setup): unzip `SoCBuilder-<version>-portable.zip` anywhere, double-click `SoC Builder.cmd`.
* **Update**: run the newer Setup (projects and settings are kept). **Uninstall**: *Settings > Apps > SoC Builder*.
* **Silent** (IT / scripts): `SoCBuilder-Setup-<version>.exe /VERYSILENT /TASKS=desktopicon`.
* Designs on a Linux disk: open them through the SMB share (`\\server\...\project.yaml`), or compile on Linux (below) when the
  design is too big for the PC's memory. Details: [Windows](#windows).

### Linux (RHEL / Alma / Rocky 8 or newer)

1. Unpack and install into a folder you choose (no root, no internet, any login shell):

   ```sh
   tar -xvf SoCBuilder-<version>-linux-x86_64.tar
   cd SoCBuilder-<version>-linux-x86_64
   sh install.sh /folder/you/choose
   ```

   The installer ends with `socbuilder doctor --gui`: SystemVerilog, VHDL and the window (started offscreen) must say ok.
2. Put it on your PATH (or call `/folder/you/choose/bin/socbuilder` directly):

   | Shell | Line (e.g. in `~/.bashrc` / `~/.cshrc`) |
   |---|---|
   | bash / sh / zsh | `export PATH=/folder/you/choose/bin:$PATH` |
   | csh / tcsh | `setenv PATH /folder/you/choose/bin:$PATH` |

3. Start it like Verdi:

   ```sh
   socbuilder -gui                                         # from your ETX / VNC terminal (or ssh -X)
   socbuilder -gui -project /proj/soc/project.yaml
   bs -os RHEL8 -M 64000 socbuilder -gui -project /proj/soc/project.yaml   # on the farm (big designs)
   socbuilder -batch compile /proj/soc/project.yaml        # no window: LSF jobs, regressions (RHEL 7 too)
   ```

* The **window needs RHEL 8** (`bs -os RHEL8`, not `"RHEL7 RHEL8"`) and a display; everything without a window also runs
  on RHEL 7. Problems: `socbuilder doctor --gui` names what is missing and the fix.
* **Update**: install the newer tar into the same folder. **Uninstall**: delete the folder (your projects are untouched).
* Details: [Linux: socbuilder -gui](#linux-socbuilder--gui-like-verdi). Working from the PC on a Linux design without
  installing there: [File > Connect to Server](#remote-linux-server-file--connect-to-server).

### Developer install (from this source folder)

For working on SoC Builder itself (editable; needs Python 3.12+ and internet). Windows: double-click
`Install SoC Builder.cmd` (see [Windows](#windows)). Linux:

```bash
bash install.sh                  # creates .tools/venv, installs the package with the [dev,api] extras
                                 # + VHDL: tries the GHDL `pyghdl` wheels (6.1.0, 6.0.0, 5.1.1) and keeps one only if libghdl loads on this
                                 #   host (old glibc: see the VHDL section). SKIP_VHDL=1 / PYGHDL_WHEEL=<wheel> / SKIP_TESTS=1 are supported.
```

Python 3.12+ is required (developed on 3.12/3.13; a proxy may be needed for pip).
To build the installers above from this folder, see [Releases](#releases).
**Activate in every new terminal with `source` (never `bash activate.sh`: a child shell cannot
change your terminal):**

| Your shell | Command | Result |
|---|---|---|
| bash | `source /path/to/HDL_BOX/activate.sh` | venv + `socbuilder` / `socrtl` aliases + `bin/` on PATH |
| csh / tcsh | `source /path/to/HDL_BOX/activate.csh` (use the full path) | same (less tested than bash) |
| any, no activation | `/path/to/HDL_BOX/bin/socbuilder ...` | the launcher runs the repo venv directly |

csh users who find activation fiddly can run `bash` first, or put `if ( $?prompt ) exec bash` in `~/.cshrc`.
`socbuilder` and `socrtl` are the same program. The alias goes through `python -m`, so a `noexec` mount
cannot cause "Permission denied". Scripts must keep LF line endings (a CRLF file breaks csh and bash).

## Project folder and filelists

`socbuilder project new my_soc --top soc_top` creates:

```
my_soc/
  project.yaml        top, sources (a filelist), defines, ip: {catalogs: [catalog], manifests: [...]}
  filelists/rtl.f     the source list: edit it like any simulator filelist
  rtl/                your RTL
  catalog/            this project's own IP catalog: `socbuilder ip add <ip-dir>` puts IPs here
  ip/                 IP that `edit add-ip` copied into the design: <name>/<version>/ (do not edit by hand)
  README.md
```

**Every key of `project.yaml`** (sources, filelists, defines, parameters, variables, library search, VHDL libraries, IP,
interfaces, a complete example, error messages): the [project.yaml guide](socrtl/guides/PROJECT_YAML.md), also in the app
(**Help > project.yaml guide**).

Already have a simulator list? `socbuilder project init sim.f --top soc_top` writes a `project.yaml` that
*references* it (nothing is copied). Work from the project folder: the database goes to `./.socrtl`.

**Variables** (`$VAR`, `${VAR}`, `$(VAR)`) are expanded in filelists and in the paths of `project.yaml` (`files`, `filelist`,
`include_dirs`, `library_dirs`, `library_files`, VHDL libraries). They come from the environment; `env:` in `project.yaml` gives
defaults for the ones the environment does not set - needed for the desktop app, which does not inherit a shell's variables:

```yaml
env:
  IP_ROOT: /proj/ip                 # a set environment variable wins over this default
  GPUBASE: ${IP_ROOT}/gpu/v3        # may use variables defined before it; relative = from the project folder
sources:
  - {language: systemverilog, filelist: filelists/rtl.f}      # rtl.f: ${GPUBASE}/rtl/gpu_top.sv
include_dirs: ["${GPUBASE}/inc"]    # quote ${...} inside [ ] (YAML flow lists)
```
A variable set nowhere is an error naming it and how to define it.

**Top-level structure edits.** `set_top` makes another module the project's top (`project.top`, edited in place, validated by a rebuild);
`wrap_top` creates a new module with the same ports as the current top, one instance of it, and makes it the top. `extract_hierarchy`
takes `expose: [net, ...]`: nets only the grouped instances use are promoted to OUTPUT ports of the new module (the GUI lists them
when you group). In the schematic: **Build ▾** (clone, wrap, new module with a port table, wrap in a new top, set top).

**Waivers and recipes as inputs.** `waivers:` lists extra waiver files (any folder, `${VAR}` allowed), merged in order with
`waivers/waivers.yaml`; a missing or malformed file is an error that names it. `recipes:` lists recipe files replayed in order,
each as `file` or `{file: ..., apply: ask | auto | never}` (`socbuilder recipe listed`, the Recipes panel):

```yaml
waivers: [waivers/team.yaml, "${TEAM}/common_waivers.yaml"]
recipes:
  - {file: recipes/rtl/hook_dft.yaml, apply: auto}   # applied when every step validates
  - recipes/rtl/tie_offs.yaml                          # ask: planned and validated only
```

**Filelists** (`filelist:` in a `sources` group) are VCS / xrun / Questa style:

| In the `.f` | Meaning |
|---|---|
| `file.sv`, `"dir with space/f.sv"`, `$VAR/f.sv`, `${GPUBASE}/rtl/a.sv`, `$(VAR)/b.sv` | sources (variables expanded, see below; undefined = error) |
| `+incdir+a+b`, `-incdir a`, `-I a` | include directories |
| `+define+A=1+B`, `-define A=1`, `-D A=1` | defines |
| `-f other.f` / `-F other.f` | nested list; relative paths from the project root / from that list |
| `-y dir`, `+libext+.v+.sv`, `-v file` | library search: a module that is instantiated but not defined is found as `dir/<module><ext>` or in a `-v` file; only needed files are compiled, transitively; they are read-only for edits |
| `-makelib NAME` ... `-endlib`, `-work NAME` | library assignment |
| `//`, `#`, `/* ... */` | comments (a line starting `//host/share` is a UNC path; `//${VAR}/f.v` is a commented-out file) |

Simulator-only options (`-sv`, `-full64`, `-timescale`, `-access`, `-debug_access+x`, `-l`, `-top`, `+vcs+...`,
`+nowarn...`, ...) are **ignored and listed** as `note:` lines by `compile` (and in `--json` as `notes`);
anything else is an error with file and line, so a filelist is never half-understood.
`project.yaml` can also say `library_dirs`, `library_files`, `library_exts` directly.

**Growing the IP catalog.** `socbuilder ip import rtl/uart.sv --module uart_top --name uart --version 1.0.0
--catalog catalog` makes an IP from RTL you already have: ports with roles (clock/reset/dft/interrupt),
parameters and defaults, logical interfaces (e.g. APB with prefix), required connections (clocks/resets
required, DFT inputs optional with a safe tie, plain inputs required) are *inferred*, the manifest is verified
against the RTL and written for you to review. `ip new` scaffolds an empty one, `ip add <dir>` verifies and
copies an IP into a catalog, `ip register-catalog <dir>` lists a catalog in `project.yaml` (comments and
layout are kept). Anyone can then `edit add-ip` it.

## Which database a command uses

The first rule that applies wins (`socrtl/apps/cli/dbpath.py`, tested):

1. `--db FILE` on the command
2. the file of the last `compile --db FILE` in this workspace (recorded in `./.socrtl/last_db`)
3. `$SOCBUILDER_DB`
4. `./.socrtl/design.db` in the **current directory** (the workspace)

`compile` without `--db` clears the record in rule 2. Work from one directory per workspace.
SQLite locking is unreliable on NFS/SMB: if you see "database is locked", set `SOCBUILDER_DB` to a
local disk (e.g. `/tmp/$USER/design.db`). WAL is intentionally off. `latest` snapshot = what the last
compile produced, even when it reused an older snapshot.

### Snapshots: what is kept, and cleaning up

Each snapshot is a complete copy of the compiled design model. **Storage** (since 2026.12.26): each table of a snapshot is
saved as compressed chunks of 20,000 objects (`snapshot_chunks`), about 20x smaller than the rows with indexes earlier
versions wrote, and about 25x faster to save (a generated 649-instance design: 40 MB -> 1.8 MB, save 6 s -> 0.2 s, open
twice as fast; a 125k-instance GPU had a 176 GB database). Serialising and compressing run on several threads. Its content
does not change and it stays read-only. Databases from earlier versions stay readable: their latest snapshot as rows,
older ones as one compressed block each (`snapshot_archive`, made after each build or *Clean up*, only after it was read
back identical). Their rows are not converted: build again (or delete `db/`) to get the smaller form. Kinds:

| Kind | Made by | Kept? |
|---|---|---|
| **checkpoint** | GUI *Build & Check*, `socbuilder compile`, opening a project in the desktop app, the end of a recipe run (the first build is the baseline) | yes, until a cleanup with `--checkpoints` |
| **auto** | an applied change (apply, revert, recipe step) while **auto snapshot** is on | yes, until a cleanup |
| **working** | an applied change while auto snapshot is off (default) | no: the next compile discards it (at most one exists) |

The design is still recompiled after every applied change (the views must follow the files), but by default only Build &
Check adds a snapshot that stays. Turn **Auto snapshot** on (toolbar check box, Snapshots panel, `socbuilder snapshots auto on`,
stored in the database) to keep every applied change for browsing / comparing later.

Cleanup: `socbuilder snapshots clean` lists what would go (working and auto snapshots); `--yes` removes them and compacts the
file (VACUUM; `--no-compact` skips it: the space is then reused by later snapshots but the file does not shrink). Options:
`--keep-last N` (keep the N newest candidates), `--older-than DAYS`, `--keep-auto`, `--checkpoints` (checkpoints too). Never
removed: the latest snapshot, the first build, and any snapshot a selection set / export plan refers to.
`socbuilder snapshots clean ID [ID...] --yes` removes exactly the snapshots you name (any kind, checkpoints too; refused with
the reason if one of them is protected; the rule options are then ignored). In the GUI: **Snapshots** panel → *Clean up…*:
every removable snapshot gets a tick box (protected ones a disabled box saying why); the options pre-tick what they would
pick, *Select all removable* / *Select none*, tick or untick any rows (multiple selection), then *Remove N selected and compact*. `socbuilder snapshots` lists each snapshot with
its kind, estimated size and why it is kept. A snapshot is removed whole or not at all; its content is never modified (the
delete triggers allow only this path). Replaying an old change set (`socbuilder replay`) needs its base snapshot: keep it as a
checkpoint or auto snapshot if you need that.

## Showcase SoC (`showcase_soc`): every feature in one design

`socrtl/tests/regression_designs/showcase_soc` is ONE SoC with all the demo scenarios (244 instances, 34 definitions, compiles in ~25 s).
It is generated: `python socrtl/tests/regression_designs/showcase_soc/generate.py` rewrites its `rtl/` and `project.yaml`.
The smaller designs it is assembled from stay unchanged as regression fixtures (their tests pin exact counts).

| Part | Path | Try |
|---|---|---|
| `soc_v1` (CPU, GPU cluster, NoC, SMMU, DDR; 4 generate copies) | `soc_top.u_cpu`, `u_cluster`, `u_noc`, ... | schematic editing, restructuring (Ctrl+G, drag & drop, Ungroup), path finder, port map, IP add / replace |
| deep `rs` fan-out | 4 x `...u_gpu.g_gpc[*].u_gpc.rs`, `...u_accel.u_pwr0/1.rs` | add top port `rs`, then *Bulk connect from here…* (steps below) |
| AXI / APB subsystem | `soc_top.u_axi` | Interfaces panel (a click shows the pair's check table; *Show in Problems* its IF findings), interface edges, compatibility table, IF findings |
| mixed VHDL + SystemVerilog | `soc_top.u_mixed` (VHDL `uart_tx`, `fifo_sync`, `mux4`) | `VHDL` tags, the VHDL insides elaborated under the SV instances (trace into `u_fifo`), defects to triage |
| 100-core array | `soc_top.u_many` | big-scope layout: wrapping, net flags for `clk` / `rst_n` / `cfg_i` / `scan_en`, level of detail |
| 10-level always-on branch | `soc_top.u_aon.u_pmu.u_pwr_seq.u_dom_ctl.u_isl.g_bank[1].u_sw_bank.u_sw_grp.u_sw_cell.u_rst_sync.u_ff` (and `g_bank[0]`) | deep hierarchy: tree, breadcrumbs, drilling down, a 10-hop path, an open `wake_i` at the bottom of each bank |
| findings from every part | Problems | 28 findings: 16 errors, 7 warnings, 5 notes (CONN001 / 003 / 005 / 007, IF004...) |

```bash
cp -r /path/to/HDL_BOX/socrtl/tests/regression_designs/showcase_soc ./showcase_soc    # always work on a copy
socbuilder compile showcase_soc/project.yaml --db showcase_soc/design.db
socbuilder serve --db showcase_soc/design.db --project showcase_soc/project.yaml --catalog /path/to/HDL_BOX/socrtl/tests/ip_catalog
```

A tour: Pins view at the top (port terminals); double-click `u_many` (100 cores, net flags); Trace → *Find connection path*
`soc_top.dft_en` → `soc_top.u_many.*.scan_en` (100 paths); Pattern Search `kind:port name:rs dir:input state:open` (6 hits)
then the deep fan-out steps of the next sections; Ctrl+click two instances → Ctrl+G; Problems filter `re:^CONN00[15]`.
Deep hierarchy: path `soc_top.clk_sys` → `soc_top.u_aon.**.u_ff.clk` (2 paths of 10+ hops, one per `g_bank` copy); Pattern Search
`kind:port name:wake_i dir:input state:open` (the 2 open inputs 10 levels down); `socbuilder hierarchy --depth 12`.
`socrtl/tests/unit/test_showcase.py` guards that every part keeps compiling and stays reachable.

## Quick demo (regression SoC `soc_v1`)

```bash
source /path/to/HDL_BOX/activate.sh
mkdir -p ~/work && cd ~/work                       # your workspace: the database goes to ./.socrtl here
cp -r /path/to/HDL_BOX/socrtl/tests/regression_designs/soc_v1 ./soc_v1    # edits touch this copy only
socbuilder compile soc_v1/project.yaml
socbuilder hierarchy --depth 3
socbuilder check                                   # exit 1 by design: CONN001 on u_gpu.scan_mode
socbuilder trace soc_top.dft_en --direction loads --collapse
socbuilder edit connect --source soc_top.scan_mode \
    --destination soc_top.u_cluster.u_accel.u_gpu.scan_mode --promote \
    --project soc_v1/project.yaml --out c1
socbuilder replay c1 --project soc_v1/project.yaml && socbuilder diff c1     # reproducible; review
socbuilder apply c1 --project-root soc_v1 --yes    # the ONLY step that writes your files
socbuilder compile soc_v1/project.yaml && socbuilder check
socbuilder serve                                   # GUI: http://127.0.0.1:8765/
```

`socrtl/tests/unit/test_acceptance_soc.py` is the same story in 30 asserted steps. On a remote host
use **File > Connect to Server** in the local app ([Remote Linux server](#remote-linux-server-file--connect-to-server): one click, nothing to start on the server), or tunnel the GUI yourself: `ssh -L 8765:127.0.0.1:8765 host`.

### Deep fan-out demo (`soc_v1_rs`): one top port to many dangling deep inputs

`soc_v1_rs` is `soc_v1` plus an input `rs` that nothing drives in six deep places: the 4 copies of ONE generate
statement `soc_top.u_cluster.u_accel.u_gpu.g_gpc[0..3].u_gpc` (depth 5) and two power controllers `soc_top.u_cluster.u_accel.u_pwr0` / `u_pwr1` (depth 3).
`soc_top` has no `rs` yet.

```bash
cp -r /path/to/HDL_BOX/socrtl/tests/regression_designs/soc_v1_rs ./soc_v1_rs
socbuilder compile soc_v1_rs/project.yaml && socbuilder serve --project soc_v1_rs/project.yaml
```

In the GUI:

1. Select `soc_top` (breadcrumb or hierarchy) → Properties → **Add port…** → name `rs` → *Add to change set* →
   *Preview* → tick *reviewed* → *Apply*.
2. Click the new port `rs` → Properties → **Bulk connect from here…** (or open Pattern Search from the toolbar and type the
   source yourself). Search `kind:port name:rs dir:input state:open` → 6 matches → *Select all*. The source is `soc_top.rs`.
3. Explore the selection with **Group by** *Hierarchy* / *Module* / *Name* / *RTL statement*: tick or untick whole groups,
   or open a group and pick single ports (*Select all* / *Clear*). Unticking only some copies of the generate statement is
   refused at preview (the statement drives all 4 copies; nothing is widened for you).
4. *Preview RTL…* (Route = *auto*): ONE plan, validated in a temporary copy. New input `rs` in `cluster_top`, `accel_top`,
   `gpu_top` (built once and shared by all six destinations), `.rs(rs)` on `u_pwr0` / `u_pwr1`, and ONE edit of the
   generate statement in `gpu_top` for all 4 copies. Tick *reviewed* → *Apply*. The six CONN001 findings are resolved.
   *Changes & snapshots* → *Revert* undoes it.

The same from the CLI:

```bash
socbuilder edit add-port --module soc_top --name rs --direction input --project soc_v1_rs/project.yaml --out c1
socbuilder apply c1 --project-root soc_v1_rs --yes && socbuilder compile soc_v1_rs/project.yaml
socbuilder edit bulk-connect --source soc_top.rs --promote --project soc_v1_rs/project.yaml --out c2 \
    $(for i in 0 1 2 3; do echo --destination soc_top.u_cluster.u_accel.u_gpu.g_gpc[$i].u_gpc.rs; done) \
    --destination soc_top.u_cluster.u_accel.u_pwr0.rs --destination soc_top.u_cluster.u_accel.u_pwr1.rs
socbuilder diff c2 && socbuilder apply c2 --project-root soc_v1_rs --yes
```

`socrtl/tests/unit/test_deep_fanout.py` and `gui/e2e/fanout.spec.ts` run exactly this story.

## Commands

| Command | What it does |
|---|---|
| `compile PROJECT.yaml [--db F] [--json] [--isolation inprocess\|subprocess] [--force] [-l LOG]` | compile, elaborate, record an immutable snapshot, kept as a checkpoint (exit 1 on errors). **Skipped when no input changed** since the latest snapshot (same configuration, compiler and SoC Builder versions, every file read - includes too - by content, no file added to / removed from their folders): the existing snapshot is reused in seconds. When something changed, compiler runs whose own inputs are unchanged are reused (editing only SystemVerilog skips the VHDL runs of a mixed design, and the other way round; cache next to the database, `<db>.fecache/`). `--force`: compile everything. `-l LOG`: a compile log like a simulator's (design files, progress, every error / warning with its source line, black boxes, top-level modules, design summary, counts by code, stage times, CPU / elapsed / memory) |
| `snapshots [--no-sizes]` | list snapshots: kind (checkpoint / auto / working), estimated size, why one is kept; database size, auto snapshot on/off |
| `snapshots clean [ID...] [--yes] [--keep-last N] [--older-than DAYS] [--keep-auto] [--checkpoints] [--no-compact]`, `snapshots auto [on\|off]` | [remove old snapshots](#snapshots-what-is-kept-and-cleaning-up): the ids given, or by rule (dry run without `--yes`; then VACUUM); keep a snapshot of every applied change or not |
| `app [PROJECT.yaml \| --project P.yaml] [--db F --rebuild --catalog DIR --no-window --port N --exit-on-stdin-close]` | desktop mode: serves on a free local port (`--port N`: that one, exit code 5 if busy) and opens the app window (Windows: Edge / Chrome; Linux: the native Qt window, exit code 6 when no window can be opened); closing it stops the server. No argument = no project open (a welcome page: *Open Project* lists the built-in demo and the recent projects). A PROJECT that must be compiled (the first open, `--rebuild`, or a build made by an older SoC Builder; database next to the project: `<project folder>/db/` (`db/<file name>/` for a project file not called project.yaml); only when that folder cannot be written the per-user app folder `%LOCALAPPDATA%\SoCBuilder\projects` / `~/.cache/socbuilder/projects`) is compiled in the window with progress and a log file (in its own process: *Cancel* stops it at once; `POST /api/app/cancel`); an `app` started while another is running opens a window of that one; with `--no-window` (PROJECT required) it is compiled before serving. `--exit-on-stdin-close`: stop when stdin closes (how [Connect to Server](#remote-linux-server-file--connect-to-server) runs it over SSH) |
| `doctor [--no-compile] [--gui] [--json]` | checks this installation: SystemVerilog, VHDL (GNAT runtime, libghdl, worker launcher, a real test compile), with `--gui` the app window (Qt WebEngine started offscreen: no display needed; names any library it cannot load) and prints the fix that applies (exit 1 if something fails) |
| `-gui [-project P.yaml] [-rebuild]`, `-batch COMMAND ...` | Verdi-style spelling of `app` / any command (single-dash long options accepted): see [Linux: socbuilder -gui](#linux-socbuilder--gui-like-verdi) |
| `hierarchy [--depth N]`, `show PATH`, `ports INSTANCE` | structure, objects, ports with their connections |
| `connectivity INSTANCE [--direction all\|in\|out\|inout] [--mode resolved\|direct] [--limit N] [--csv FILE] [--json]` | instance connectivity table: peer instances, ports, nets, bit-slice ranges, direction/hops, optional CSV export |
| `logic TARGET [--max-ops N] [--only IDS] [--skip IDS] [--json]` | inspect extracted combinational and sequential (`DFF`) RTL logic cones and process trees for an instance or endpoint |
| `drivers`, `loads`, `trace ENDPOINT [--direction --collapse --resolved --bits]` | connectivity (bounded; every hop kept unless collapsed) |
| `path SRC DST [--max-paths N]` | shortest connection path; SRC / DST may be [patterns](#patterns-glob-and-regex) - then every matching (source, destination) pair, shortest first |
| `search QUERY [--limit N] [-o FILE --format csv\|tsv\|txt\|json]` | the GUI's pattern search: `kind:port\|net\|variable\|signal\|instance name: scope: def: dir: state: width: driver:` (width ranges `>1`/`8..32`, negation `-name:...`, OR lists `dir:input,inout`) plus free words, with glob / regex; `-o` writes every hit to a file (`search "kind:signal driver:ff" -o flops.csv`) |
| `check [--severity --instance --check]` | CONN001-012 and IF001-007 findings (stored with the snapshot; exit 1 if errors that are not [waived](#findings-explanations-waivers-and-reports)) |
| `check --summary \| --explain \| --show-waived \| --format text\|json\|csv\|html [--out F] [--waivers F]` | one line per check / what, why and how to fix / waived findings too / a report file (`--format html --out report.html`) |
| `check --list [--explain]` | every check with what it detects, why it matters and how to fix it |
| `waive CHECK --reason TEXT [--where SCOPE] [--fingerprint ID] [--by --until --dry-run]` | records reviewed findings in `waivers/waivers.yaml` (refused without a reason or if it covers nothing) |
| `waivers`, `waivers add-file PATH [--project P] [--idempotent]`, `waivers remove-file PATH`, `waivers remove INDEX`, `waivers prune [--dry-run]` | list active waivers, remove/prune stale entries, and attach or detach external waiver YAML files in `project.yaml` (`waivers:`) |
| `blackbox list`, `blackbox add MODULE... [--missing-file F]`, `blackbox remove MODULE...` | list elaborated / configured black-box modules and add or remove entries in `project.yaml` `blackbox:` |
| `interfaces [--links]` | logical interfaces (AXI/APB/AHB/CHI/clock/reset/irq/DFT) and how they connect |
| `edit add-port`, `remove-port`, `add-signal`, `remove-signal`, `rename-signal` | declarations of one module |
| `edit connect`, `connect-port`, `reconnect`, `disconnect` | instance port bindings; `connect --promote` routes across hierarchy |
| `edit add-ip [--leave-open]`, `remove-ip`, `replace-ip`, `change-ip-version` | IP lifecycle (vendor + register + instantiate / remove / migrate); `--leave-open` keeps unconnected inputs open for wiring next |
| `edit bulk-connect --source S --destination P ... [--reconnect] [--promote]` | bind MANY ports to ONE source in one atomic plan; the copies of a shared generate/array statement are edited ONCE and only if every copy is listed (partial = refused); `--promote` builds shared routes once |
| `edit bulk-disconnect --port P ...`, `edit bulk-set-parameter --instance I ... --name N --value V` | the same all-copies-or-nothing rule for disconnecting ports / setting one parameter on the copies of a shared generate statement (ONE edit) |
| `edit extract-hierarchy --instance I ... --module M --name N` | group siblings into a NEW module: supports concatenations (incl. constants), slice bus connections, operator expressions, multi-dim/indexed part-selects, and implicit `.sig`; the new file is registered next to the parent's file in its `.f` (or project.yaml), nets that move inside leave the parent |
| `edit flatten-instance --instance I`, `edit move-instance --instance I --into Q` | dissolve a structural level (children + nets move up, parameters and resolved `localparam`s substituted, constant slice folding + proxy wires + concatenations/expressions/implicit `.sig`) / move an instance into a sibling's module (new ports / split-slice bus ports for what it needs) |
| `edit move-instance-out --instance I` | the inverse: move an instance out of its (single-instance) parent module into the grandparent; output ports only it drove are removed, nets it still shares with the old parent get new `<net>_i`/`<net>_o` ports, parameters and resolved `localparam`s are substituted with the parent's values (supports concatenations, slice folding/proxy wires, expressions, multi-dim/indexed part-selects, implicit `.sig`) |
| `edit convert-named --instance I` | rewrite positional, `.name` and `.*` connections as explicit `.port(expr)`; connectivity proven unchanged |
| `edit extract-filelist --source S ... --filelist filelists/new.f` | restructure a `.f`: move adjacent sources into a NEW nested filelist (`-f` in their place); minimal patch, effective build compared by validation (EXPORT acceptance test 6) |
| `edit set-parameter` | one instance parameter override, with hierarchy/connectivity delta |
| `edit create-module`, `clone-instance`, `set-top`, `wrap-top` | structural scaffolding: create a new module (and optionally instantiate it), clone an instance (with `--inherit-parameters` / `--inherit-inputs`), switch `project.top`, or wrap the current top in a new outer module |
| `recipe save NAME CHANGES... [-d TEXT] [--var K=V] [--auto-apply]`, `recipe list`, `recipe show NAME\|FILE [--text]`, `recipe delete NAME` | save applied change sets as a re-playable [recipe](#recipes-replay-saved-changes-on-a-new-design-delivery) (`recipes/rtl/NAME.yaml`); `list` marks `[auto-apply]` recipes; `show --text` prints the file as it is |
| `recipe edit NAME --from FILE` | replace recipe NAME by an edited YAML file (checked first: an invalid recipe is refused and nothing is written; a different `name:` renames it) |
| `recipe migrate` | move design recipes of older versions (`recipes/NAME.yaml`) into `recipes/rtl/` (they are still read where they are; IO recipes stay in `recipes/io/`) |
| `recipe run NAME\|FILE [--yes \| --dry-run] [--var K=V] [--from-step N] [--to-step N] [--continue-on-error] [--stop-if-done] [--ref ECR0001] [--reason TEXT] [--json]` | replay it on the current design: plan + validate each step; `--yes` applies each validated step and rebuilds (exit 1 if a step is refused / fails). A recipe with `auto_apply: true` applies without `--yes`; `--dry-run` only checks. `FILE`: a recipe .yaml anywhere. `--ref` / `--reason`: the ECR of every applied step (else the recipe's / step's `refs:`) |
| `recipe set NAME --auto-apply \| --no-auto-apply` | store in the recipe file whether later `recipe run NAME` applies without `--yes` (the line is edited in place; comments kept) |
| `recipe import FILE [--overwrite]` | copy a recipe .yaml from another folder into this project's `recipes/rtl/` (as it is) |
| `recipe listed [--dry-run]` | replay the recipes listed under `recipes:` in project.yaml, in order: `apply: auto` plans, validates and applies; `ask` (default) only plans and validates; `never` skips. A step that is already done is skipped, so it is safe to repeat after a new delivery; a refused or failing step stops the run (exit 1) |
| `io generate INSTANCE\|MODULE... [--ruleset R] [--fill COL=VAL] [--connectivity]`, `io load FILE INSTANCE\|MODULE...`, `io list`, `io rulesets` | [IO Studio](#io-studio-io-definitions-per-module): a new `.io` definition from the RTL and the rules, or open an existing one (kept byte-exact) and compare it with the RTL; working state in `io/<module>.iostate.json` |
| `io compare MODULE [--accept KIND:PORT]`, `io set MODULE PORT COLUMN VALUE [--reason]`, `io fill MODULE COLUMN VALUE [--all]`, `io accept MODULE [--column C]` | RTL vs .io vs edits (added / removed / rename? / direction / range / instance); accept chosen items; edit a cell; fill a column explicitly (e.g. `-`); mark proposed values reviewed |
| `io boundary MODULE PATH KIND`, `io connectivity MODULE [--handoff csv\|md]`, `io handoff MODULE [--format csv\|md] [-o FILE]` | mark an enclosing instance (or a virtual level `v:NAME`) as an ordinary / repeated / multi / layout / custom IO boundary; propose NET / CONNECT / UPTO / HINET / HIUPTO / HIHINET from the RTL connections; the TOP manual-support list (beyond HIHINET) |
| `io structure MODULE [--mode rtl\|virtual] [--instances P,...] [--names inst1,inst2] [-f FILE] [--json]`, `io level MODULE NAME [--kind K] [--copies g0,g1\|4:g] [--at N] [--rename NEW] [--remove]` | the IO structure around the module: the real parents (RTL order) plus virtual levels, or a fully virtual structure; the module's instances (real ones, copies of it, or virtual names: one = `NET`, several = `NET_<inst>`); a repeated parent gives `HINET_<copy>` (or `HINET_<its name>`) |
| `io reach MODULE [-m REGEX \| --ports P,...] [--level K \| --rtl]` | signal reach: how far signals go through the IO boundaries (1 = stay inside the first, 2 = inside the next, ...); shows the levels, each port's reach in the real design and yours; setting it fills UPTO / HIUPTO, puts '-' in the HI* columns of boundaries not reached, adds TOP records beyond HIHINET, and lists the columns left to fill |
| `io links MODULE [--status S] [--trace] [--peer REGEX [--any-level]] [--instance PATH] [--json]`, `io bulk MODULE -c COL[,COL] -t TEMPLATE [-m REGEX] [--ports P,...] [--only-empty]` | what each port is connected to in the real design (peers / parent / tied / open / floating / undriven / unloaded / partial / slices / logic), traced through every level outward to where it ends (top-level pin, a net, open, tied: peers-up / top / open-up / tied-up; `--trace` lists each level); fill one or more columns of the selected records from a template (`{name}`, `{suffix}`, `{net}`, regex groups `{1}` ...) |
| `io validate MODULE [--json]`, `io export MODULE [-o FILE] [--dry-run] [--overwrite]` | the six validation layers (exit 1 on an error); write the .io (diff shown; an existing file needs `--overwrite`) |
| `io vsys [NAME] [--save FILE] [--derive [--dry-run] [--module M]...] [--overwrite]` | IO virtual systems (`io/NAME.vsys.yaml`): several instances in a virtual hierarchy of your own; without options: list them / show each instance's chain, the modules and the connections kept; `--save` checks and stores a YAML; `--derive` builds one IO Studio working state per module (reach / UPTO / HI* / NET from the connections; an existing state needs `--overwrite`) |
| `io recipe-save MODULE NAME [-d TEXT] [--overwrite]`, `io recipe-run NAME\|FILE [--dry-run]`, `io recipe-show NAME\|FILE [--text]`, `io recipes` | IO recipes (`recipes/io/NAME.yaml`): the session's decisions, re-applied to a new delivery with applied / already so / stale per decision; actions chosen by a port regex (`io bulk -m`, `io reach -m`, `io fill`) are stored as `operations` and replayed by the regex; `recipe-show` = its parts in words, `--text` = the file |
| `replay CHANGES`, `diff CHANGES`, `apply CHANGES [--yes] [--override REASON] [--ref ECR0001]... [--reason TEXT]` | reproduce, show, and (with `--yes`) write a change set (apply keeps a backup of every file it writes); `--override` applies a FAILED set after review (see *Apply with override*); `--ref` records the [ECR](#traceability-ecr--rfq-numbers-of-every-change) it implements, `--reason` why when there is none |
| `ecr [--ref ECR0001] [--write] [--project P] [--changes DIR] [--db F] [--json]`, `ecr amend CHANGESET --ref ECR0002 [--reason TEXT]` | the [change record](#traceability-ecr--rfq-numbers-of-every-change): every applied change set with its ECR numbers, reason and author, a summary per ECR, the changes without one; `--write` = `reports/trace/change-record.html` / `.csv` / `.yaml`; `amend` corrects the ECR of an applied change set (an amendment, the change set is not rewritten) |
| `revert CHANGES --yes` | undo an applied change set (refused if a file was edited after the apply) |
| `equiv [--scope INSTANCE] [--since SNAPSHOT] [-o DIR] [--depth N] [-j N] [--project P] [--changes DIR] [--db F] [--json]` | [equivalence check](#equivalence-check-of-the-changed-modules) of every module whose RTL changed since the previous build (`--since baseline`: the first build) (SystemVerilog and VHDL), each on its own with its sub-instances as black boxes: EQUIVALENT / NOT PROVEN / INTERFACE CHANGED / NOT CHECKED per module, in `reports/equiv/equiv_<scope>_<date_time>/`; exit 0 = all equivalent (or none changed) |
| `review [--since SNAPSHOT] [-t TITLE] [-o DIR] [--project P] [--changes DIR] [--no-structure] [--equiv] [--ref ECR0001] [--db F] [--json]` | [review report](#review-reports-every-change-for-dv-and-reviewers) of every change since the baseline build (or `--since` a kept snapshot), each file labelled *by SoC Builder* (change set / recipe step) or *outside SoC Builder*: `reports/review/all-changes_<what>_<date_time>/` with review.html, changes.patch, before/ + after/, review.yaml, README.txt |
| `ip list`, `ip show`, `ip validate` | IP catalog and manifest-vs-RTL verification |
| `ip new`, `ip import`, `ip add`, `ip register-catalog` | grow the catalog: scaffold an IP, make one from RTL (manifest inferred and verified), add it to a catalog, register a catalog in project.yaml |
| `project new`, `project init` | create the project folder layout / wrap an existing simulator filelist |
| `build-graph [--json]` | the effective build: manifests (nested `-f`), every source with ownership and editability, include dirs, defines, configuration hash |
| `filelist --select PATH ... [--format F_FILELIST\|YAML --closure --path-style --wrapper --boundary NET=expose\|tie:V\|exclude --include-binds -o FILE]` | VCS/xrun filelist of the selected blocks and exactly the sources they need (compiler-derived closure) |
| `export run OUT [--mode FULL\|SELECTION\|STANDALONE\|CHANGED --select PATH --materialize COPY\|SYMLINK\|HYBRID --dry-run --include-binds --replace --baseline-snapshot ID --baseline-dir DIR]`, `export explain FILE --select PATH` | export RTL into a new tree (atomic, validated by compiling it); why a file is part of the closure |
| `export dossier OUT.html [--select PATH] [--no-filelist] [--no-changes]` | one self-contained HTML dossier of the (scoped) design: structure (schematic), hierarchy, parameters, interfaces, errors/findings, filelist and the change/review record |
| `spec new IP [--instance PATH] [--project P] [--db F]` | Spec Studio (first part): create `spec/IP/` (`spec.yaml` with sub-blocks and ports from the snapshot, `sections/*.md` to write) from `spec/spec_template.yaml` or the built-in template; an existing spec is never overwritten |
| `spec new IP --import [--instance PATH]` | **Import from design**: an editable draft copied from an instance (default: the top): its ports, sub-blocks and pin-to-pin wiring. Glue logic and constants are listed, not copied; bit slices are not recorded; the RTL is not changed |
| `spec new IP --draft [--block NAME]...` | a new design with **no RTL or database**: type `ports`, `blocks` and `connections` in `spec/IP/spec.yaml`; `spec check` tests their consistency and `spec export` draws them |
| `spec edit IP [--project P] [--port N]` | edit the spec in the browser with a live preview, add or remove its sections; no compiled design needed; only this computer can connect |
| `spec shells IP [--project P]` | from a draft: empty SystemVerilog modules (top ports, one shell per block, wiring from `connections`) in a new run folder `out/out_IP-shells_<date>/rtl/`; never overwrites. After adding them to the project set `instance:` in `spec.yaml` so `spec check` compares |
| `spec shells IP --vhdl` | the same shells as VHDL entities (`std_logic` / `std_logic_vector`), lower levels first in the file list |
| `spec check IP [--project P] [--db F]` | ports / sub-blocks that differ from the RTL, blocks marked needs_review, required sections not written or with TODO; exit 1 if any |
| `spec refresh IP [--project P] [--db F]` | update ports / sub-blocks of `spec.yaml` from the RTL: descriptions kept, a vanished item is marked `missing`, changed blocks `needs_review` (set `review: ok` after updating the text) |
| `spec export IP [-o FILE] [--project P] [--db F]` | the specification as one HTML page (template sections, `sections/*.md`, ports and parameters; no block diagram yet) in `out/out_IP_<date>/spec/`, or FILE; never overwrites |
| `spec ecr-new ID [--title T] [--project P]`, `spec ecr-export ID [--project P] [--db F] [--changes DIR]` | ECR Studio (first version): `spec/ecr/ID/` (`ecr.yaml` with status and the impact list, `rationale.md`), exported as one review page with the change sets applied under that ECR number; never overwrites. The record also shows under *By ECR* in the change report, and as *ECR history* in the spec of each name in its `ips` |
| ECRs in the GUI | Spec Studio > **ECRs**: edit `ecr.yaml` and `rationale.md`, preview, export (`/api/spec/ecr`, `/api/spec/ecr/open`, `/api/spec/ecr/new`, `/api/spec/ecr/save`, `/api/spec/ecr/preview`, `/api/spec/ecr/export`); the apply forms list the open ECRs to tick |
| Delete and clone (GUI) | Spec Studio: **Clone spec** / **Delete spec**, and in ECRs **Clone ECR** / **Delete ECR** / **Browse...**; deleting asks first and never touches `changes/` (`DELETE /api/spec/folder/{ip}`, `DELETE /api/spec/ecr/{id}`, `/api/spec/ecr/clone`, `/api/spec/ecr/external`, `/api/spec/ecr/external/text`, `/api/spec/ecr/applied`, `/api/spec/ecr/overlaps`, `/api/spec/ecr/blocks`) |
| Code, reuse (GUI and files) | **Code / Diff** inserts fenced blocks (`tcl`, `perl`, `sv`, `vhdl`, `sdc`, `upf`, ..., before / after `diff`). **Insert from Spec / ECR...** links `[@spec:NAME#id]`, includes `{{include: ecr/ID#id}}` or copies an item that has a `{#id}` label (`/api/spec/reuse`, `/api/spec/reuse/copy`) |
| Register import (GUI) | Registers section > **Import registers**: CSV, IP-XACT `.xml` or flat SystemRDL `.rdl` (`/api/spec/registers/import`); exports draw the bit fields of each register |
| `spec check IP --strict` | also register collisions, dead references, missing pictures and undescribed ports (GUI: **Strict** beside *Check for problems*); **Ctrl+S** saves the open section |
| `spec` in the GUI | **File > Specification...**: new (selected instance), check, refresh, export with the schematic as shown (`/api/spec`, `/api/spec/new`, `/api/spec/check`, `/api/spec/refresh`, `/api/spec/export`); section text is edited in the panel (`/api/spec/sections`, `/api/spec/section`; a file changed on disk is not overwritten) or in `spec/IP/sections/*.md` |
| `export set save NAME --select PATH...`, `export set list`, `export set show NAME`, `export set delete NAME`, `export plans` | named selection sets (paths and globs `*` `**` `[*]` `[a:b]`, re-resolved per snapshot; use with `--set NAME`) and the stored export plans (`export run OUT --plan-id ID` is refused when the design changed since) |
| `serve [--host --port --db --project --changes --catalog]` | GUI + REST API (OpenAPI at `/docs`), local only by default; `--port 0` picks a free port; a taken port is reported before starting |

Spec Studio in the GUI (**File > Spec Studio...**; guide: **Help > Spec Studio**) also has:

- a searchable list of the project's specs, and **Browse...** to read, edit or copy a spec kept elsewhere;
- **New from RTL**, **New editable copy of design** and **New blank (no RTL)**;
- grid editors for state machines and timing waveforms (clock frequency, colour per signal and per cycle), diagrams and workflows built from tables (shapes and logic gates, automatic layout), symbols, and a colour legend on block diagrams;
- register suggestions from the address decode (SystemVerilog, Verilog, VHDL) and a full address map (typed base address + offset);
- blocks from the design or the IP catalog (with the IP's own `spec/`), pin editing and later mapping, AXI3 / AXI4 / AXI4-Lite / AXI4-Stream / AHB / APB interfaces with custom prefixes, interfaces found from pins and wiring, and outer blocks in a System context diagram.

Common edit options: `--db`, `--snapshot`, `--project` (default `./project.yaml`, then the root recorded in
the snapshot), `--out DIR` (change set, default `./changes`), `--dry-run` (plan only), `--json`.
Exit codes of `edit`: 0 validated, 1 validation failed, 2 rejected by a precondition / bad usage.
A change set holds `change-plan.json`, `rtl-change.patch`, `validation.json`.

## Windows

**Install: run `SoCBuilder-Setup-<version>.exe`** (from the release) and click through: no Python, no internet and no admin
rights needed - everything is inside (its own Python 3.12 with SoC Builder and every dependency, GHDL for VHDL, the GUI, the
Linux runtime that [Connect to Server](#remote-linux-server-file--connect-to-server) copies to a server, a demo design). It
installs for the current user into `%LOCALAPPDATA%\Programs\SoC Builder`, adds **SoC Builder** to the Start menu (desktop icon:
a checkbox) and, optionally, the `socbuilder` command to PATH. The app starts with no project open; *File > Open Project* suggests the built-in demo. **Update**: run a newer Setup
(projects and settings are kept). **Uninstall**: *Settings > Apps > SoC Builder* (your projects' databases in
`%LOCALAPPDATA%\SoCBuilder` stay; delete that folder too for a clean slate). Silent install (IT / scripts):
`SoCBuilder-Setup-<version>.exe /VERYSILENT /TASKS=desktopicon`. **Portable** (no Setup): unzip
`SoCBuilder-<version>-portable.zip` anywhere and double-click `SoC Builder.cmd`. The app starts without a console window; its
log is `%LOCALAPPDATA%\SoCBuilder\logs\app.log` (a failure to open a project is also shown in a message box). The Setup
removes the Start menu entry of the older script install below.

For development (from the source folder, editable): double-click `Install SoC Builder.cmd` in the HDL_BOX folder (needs Python
3.12 / 3.13 and internet; 2-3 minutes; run it again to update), or
`powershell -ExecutionPolicy Bypass -File \\server\...\HDL_BOX\install_windows.ps1 -Demo %USERPROFILE%\SoCBuilder-demo`.

**Your own design**, in the app: **File > Open Project…** (a `project.yaml`; recent projects are listed) or **File > New Project from
Filelist…** (pick a VCS / xrun `.f` in the folder browser, type the top module: a `project.yaml` referencing the filelist is written next
to it). The design is compiled on first open (later opens are instant) and the window switches to it; *File > Recent* switches back.
While it compiles, the dialog shows the elapsed time, the current stage (loading, each compiler run with its file count and time,
normalizing, checks, saving) and the last log lines; the full log is written to `logs/compile_<YYYYmmdd_HHMMSS>.log` next to the
`project.yaml` (or in the app's per-project folder when that folder is read-only), and a failed compile names its log in the error.
A failed or interrupted compile never leaves an empty database behind: the next open compiles again.
Opening a project that already has a database checks (exactly, without compiling) whether the design changed since its last
build; if it did, the dialog lists the changed files with **Rebuild now** / **Open as is**. An unchanged design is never compiled
again (also not by *Build & Check*), and a rebuild reuses the compiler runs whose inputs are unchanged (see `compile` above).
**Missing RTL**: when files listed in the project are not on disk, or modules are instantiated but defined nowhere, the dialog
lists them (with where each module is used) and asks **Black-box and continue?** Yes adds them to `project.yaml` (`blackbox:`
`missing_files` / `modules`, a marked block at its end; the rest of the file is untouched): missing files are skipped and those
modules are kept as black boxes - ports from their instantiations (direction unknown, modelled as inout), widths from the
connected signals, no insides. Any other undefined module stays an error. The compile log lists every black box and skipped
file, and the Problems list has one CONN010 finding per black-box instance. `socbuilder compile` does the same from `project.yaml`.
**A build that failed** leaves the design empty (banner "No design to show"); its compile errors are in Problems as
`COMPILE` rows with file and line (*Show the errors* on the banner opens them; a click opens the RTL there).
**Activity log**: `logs/socbuilder.log` next to `project.yaml` records projects opened, compiles (with their log file), black boxes
added, change sets applied / reverted, Build & Check, files saved in the editor, recipe runs, exports and IO handoffs.
These menu entries exist only in the desktop app (`socbuilder app`: endpoints `/api/app/state`, `/api/app/browse`, `/api/app/open`,
`/api/app/new`, `/api/app/progress`, `/api/app/blackbox`, served on 127.0.0.1 to its own user); `socbuilder serve` does not expose them.

Double-click **SoC Builder** and the app opens in its own window (Edge app mode, no tabs / address bar) with no project open: a
welcome page with *Open Project…* (the built-in demo and the recent projects are listed there), *New Project from Filelist…* and
*Connect to Server…*. Nothing is compiled at start, so a big or broken last project never blocks the app. The server
starts behind it and stops when the window closes (the script install puts the icons too, `-NoShortcuts` to skip; its console
starts minimised = the log). To start with a project, drop its `project.yaml` on the icon, or run
`socbuilder app C:\path\project.yaml`: if it must be compiled first, the window opens at once and compiles it with progress. Each project keeps its database and outputs (change sets, kept source copies) next to its project.yaml, in `db/` (a read-only project folder: `%LOCALAPPDATA%\SoCBuilder\projects\<name>-<hash>`; a database an earlier version built there is copied to `db/` once, so it is not compiled again). The app server keeps running while a request is answered (a long first compile), and a handed-over window's server stops only after 30 min without a page; after a SoC Builder update the design is rebuilt on open (results made by the old version are never shown as current; `socbuilder serve` shows a banner with *Build & Check now* instead); *Build & Check*
recompiles. Uninstall of the script install: delete the venv folder, `%LOCALAPPDATA%\SoCBuilder` and the two shortcuts.

`install_windows.ps1` creates a venv on the local disk (`%USERPROFILE%\hdlbox-venv`, `-Venv` to change; Python 3.12 / 3.13 from the
`py` launcher or PATH, `-Python` to choose), installs socrtl from HDL_BOX in editable mode (HDL_BOX may stay on the share), installs the
GHDL 6.1.0 `win_amd64` wheel (`-PyghdlWheel FILE` offline, `-SkipVhdl`), runs `socbuilder doctor`, and with `-Demo DIR` copies the
showcase SoC and the demo IP catalog (uart, timer) there and compiles it (VHDL included), so the icon opens it.

* The app keeps `design.db` next to project.yaml (`db/`), also on a share: it is used by one SoC Builder at a time (no WAL). Add `db/` to the svn / git ignore list. `socbuilder compile` without `--db` still uses `<project dir>/.socrtl/design.db`.
* Designs on the Linux server are read and edited through the SMB share; edits keep each file's line endings. Projects must use
  relative paths or `$ENV` variables (set to the Windows path): absolute `/design03/...` paths do not resolve on Windows.
* Measured: fresh install + demo compile in about 2.5 minutes; the full test-suite and the browser tests pass on Windows.

## Findings: explanations, waivers and reports

Every check explains itself: **what** it detects, **why** it matters and **how to fix** it (`socbuilder check --explain`,
`check --list --explain`, `GET /api/checks`, the GUI finding details, the HTML report).

**Waivers** record findings that were reviewed and accepted, with the reason, in `waivers/waivers.yaml` next to `project.yaml` (an older `waivers.yaml` beside it is still read until the new file exists)
(or `--waivers FILE` / `$SOCBUILDER_WAIVERS`). They are applied whenever findings are shown and never stored in a snapshot, so
snapshots stay immutable and a new waiver needs no recompile. A waived finding no longer fails `socbuilder check` (CI) and no
longer colours the hierarchy / schematic, but it stays listable (`--show-waived`, the *show waived* toggle in Problems) with its reason.

```yaml
waivers:
  - check: CONN007                  # check id, or a glob / regex over ids (re:^CONN00[17]$)
    where: soc_top.u_cluster        # optional scope: this path and everything below; glob / regex allowed
    fingerprint: ff2260fe7c660423   # optional: exactly one finding (its id, stable across unrelated edits)
    reason: tie-offs are intended   # required
    by: reviewer                    # optional
    until: 2027-06-30               # optional expiry: after it the waiver is not applied (and reported)
```

Waivers that match nothing any more are reported as **stale** (CLI footer, a Problems banner, the report), expired ones are not
applied, and a malformed file is refused with the line at fault (`check` exits 2; the GUI shows the error and ignores the file) -
never silently. `socbuilder waive` and the GUI *Waive…* append to the file after validating the entry and checking that it
covers at least one finding of the snapshot that is not already waived (a duplicate is refused with "already waived").
In the GUI: hover a row in Problems and press its **Waive…** button, right-click a row → *Waive…*, or select it and use *Waive…* in
the details pane; choose the scope (this finding / every CHECK in an instance and below / every CHECK in the design), give the
reason (Enter submits). A confirmation names the file; *show waived (N)* lists waived findings with their reason. When waiving is not
possible the buttons are disabled and say why (older snapshot, no project file, malformed waivers file).

**Reports**: `socbuilder check --format html --out report.html` (or *Report* in the Problems bar, `GET /api/report?format=html`)
writes ONE self-contained HTML file: totals, a summary per check with the explanation, then every finding with its location,
the RTL lines around it (flagged when the file changed since the compile), evidence, suggested actions and the waiver, with a
filter box and a *show waived* switch; waivers to clean up are listed at the end. `--format csv` / `?format=csv` gives one row per
finding for spreadsheets, `json` everything. Code: `socrtl/services/{waiver_service,report_service}.py`,
`socrtl/services/check_service/explain.py`.

```bash
socbuilder check --summary                                # check / severity / active / waived per line
socbuilder waive CONN007 --where 'soc_top.**' --reason "tie-offs are intended" --dry-run   # what it would cover
socbuilder waive CONN007 --where 'soc_top.**' --reason "tie-offs are intended"
socbuilder check --format html --out findings.html
```

## Patterns (glob and regex)

One syntax everywhere a name or path is searched: Pattern Search (`name:`, `scope:`, `def:`, free words), the path finder
(`socbuilder path`, `GET /api/path` / `/api/paths`, Trace → *Find connection path*), and the GUI filter boxes (hierarchy,
schematic pins, port map, module table, problems).

| Form | Meaning | Example |
|---|---|---|
| plain text | the box's literal meaning: exact name, scope prefix, or substring for filters | `scan_en`, `scope:soc_top.u_cluster` |
| `*` | any characters inside ONE hierarchy level (never a `.`) | `soc_top.*.clk`, `name:scan_*` |
| `**` | any characters across levels | `soc_top.**.u_gpc.rs` |
| `?` | one character | `def:gp?_top` |
| `re:<expr>` or `/<expr>/` | regular expression, searched anywhere (anchor with `^` `$`) | `re:_(i\|o)$`, `/^irq/` |

Case-insensitive. `[` and `]` are literal, so `g_gpc[3]` names the generate copy itself (`g_gpc[*]` = all copies).
A scope pattern matches a path or any of its ancestors. A bad regular expression is refused with the reason (HTTP 422, CLI exit 2,
a red filter box in the GUI), never silently "no match". Code: `socrtl/services/pattern.py`, `gui/src/pattern.ts`.

```bash
socbuilder path soc_top.dft_en 'soc_top.u_cluster.**.scan*'      # 5 path(s), shortest first
socbuilder search 'kind:port name:re:^scan scope:soc_top.*.u_accel'
```

## Big designs

The schematic stays responsive on large designs. Measured with a generated SoC of 2,577 instances
(`python -m socrtl.tests.perf.gen_big OUT --subsystems 16 --cores 32`) and one scope of 300 sibling instances
(`--subsystems 2 --cores 300 --leaves 1`):

* **Server**: whole-design lookups are indexed once per snapshot, so a schematic request costs only its scope
  (1-7 ms per scope instead of ~90 ms; it no longer grows with the design).
* **Layout off the UI thread**: ELK runs in a Web Worker; a "laying out…" badge shows while it works. Laid-out scopes are cached:
  going back to a scope is instant.
* **Net flags for high-fanout nets**: a source driving more than 12 loads (clock, reset, config, scan...) keeps ONE routed wire;
  the others are drawn as short dashed stubs labelled with the net (`inputs ▸ 4 signals`, `▸ clk`) instead of hundreds of wires through
  every layer. This took a 300-instance scope from 149 s of layout to about 1 s. Small scopes are drawn exactly as before.
* **Long chains wrap** into rows (screen-shaped) instead of one endless strip.
* **Level of detail**: in a big scope (more than 80 nodes), far-zoomed nodes draw only their name; wire labels hide below 45% zoom (big scopes) and while
  panning; the pins view draws only what is on screen. Dragging one node no longer re-renders the others.
* **Search, hierarchy, validation & DB scale**: indexed/memoized pattern search (per-snapshot cache, prefix-max-end `drivers()`, zero-disk-read `template_members()`), server-side hierarchy search (`GET /api/hierarchy/search`), read-only DB open (`read_only=True`), single-pass Slang blackbox elaboration, `LogicService` cache pruning on snapshot clean/switch, single-pass `diff_snapshots()`, in-memory edit validation (`CompilationManager(None).compile_project(..., persist=False)` skipping throwaway SQLite writes), fast directory symlink/NTFS-junction validation workspace staging, and configurable compile worker timeout (`$SOCBUILDER_COMPILE_TIMEOUT`, default `900` s).

Pins view of hundreds of instances still works but is heavy; the banner suggests the grouped view, a pin filter or drilling in.

## GUI (`socbuilder serve`)

Every GUI feature is also explained in the app: **Help** menu (*What's where* = every menu and panel, *Getting started*,
*Exploring the design*, *Findings, checks and waivers*, *Tracing connections*, *Editing the design*, *Snapshots, history and
comparing*, *Export and filelists*, *Recipes*, *Working on a remote Linux server*, the project.yaml and IO Studio guides);
the guides are in `socrtl/guides/` and link to each other.

Header: **Compile PASS / FAIL** is the compiler result only (the RTL parsed and elaborated without compiler errors); design-check
findings (CONN, IF, ...) are counted separately in **Issues: N** and listed in Problems, so a design can be Compile PASS with errors.

Hierarchy tree with search and issue badges; trace; issues that jump to the RTL (Monaco, bundled
locally, no CDN). The schematic has two views (toolbar **Grouped | Pins**):

* **Grouped** (default): bounded overview; replicated instances folded, ports grouped, interfaces shown as
  one logical connection with a compatibility table.
* The ports of the module being viewed are **port terminals**, as in a schematic editor: inputs are arrow symbols in the
  first column at the left edge, outputs (and inouts) in the last column at the right edge, one terminal per port in the Pins view and
  an *inputs* / *outputs* column of port groups in the Grouped view. They are never drawn as one block.
* **Pins**: fine granularity. Every port of every instance is its own pin
  row, in declaration order, with its exact range (`[39:0]`), what it is bound to (`= scan_enable`) and
  `unconnected` in red. Every wire is drawn pin to pin, labelled with the net and the exact bits used
  (a 24-bit net into a 16-bit pin shows `[15:0]`); logical interfaces are not collapsed. A filter box finds
  pins by name or binding (plain text, glob or regex), and "unconnected only" shows what still needs a source. Double-click drills in.
  Each wire is coloured by the findings on its own pins; buses are drawn heavier.
  A partial binding shows only the bits that really connect (`mux_y[3:0] → [3:0] ⚠`, tooltip "4 of 8 bits; din[7:4] zero-extended").
  Double-click a pin or a wire label to open its RTL (the binding line) beside the schematic.
* Every instance carries a **language tag** - `SV`, `V` (Verilog `.v`) or `VHDL` - coloured for both themes; the Explorer uses the same tags.

**Connecting, three ways** (all end in the same reviewed plan: preview, validation, patch, a
"I reviewed this patch" tick, apply, the design reloads):

1. **Draw it**: in Pins view drag from a pin to another pin (direction does not matter). The tool says
   what that means (reuse the net the output already drives, or create `<inst>_<pin>`; connect to a
   boundary port; replace an existing binding, which it names) and asks for bits when widths differ.
2. **Drop on `+ new pin`** (last row of every node): creates a new port on that module (or on the module
   you are viewing) and connects it; a module with several instances warns that all get the port.
3. **Select an input port, press Connect…**: type to search every signal and port of the design (name or
   path); candidates are ranked with reasons, and ones that cannot be used are shown greyed with the
   reason instead of vanishing. If nothing fits, create a **new wire** in the parent module or a **new input
   port** on it, in the same atomic plan.

**IP catalog tab**: lists every IP in the catalogs (`ip: {catalogs}` of project.yaml, or `serve --catalog DIR`)
in the left dock; an IP opens in a large dialog (Esc closes) with its versions, the manifest (parameters with ranges, ports with roles, required / optional / tie), and
broken manifests listed instead of hidden. Pick an IP (or drag it onto the schematic: placed in the module being viewed),
choose the parent module and instance name, fill the parameters and whatever connections you know, then the same preview,
validation, review and apply as above. Inputs left empty are placed open (the GUI sends `leave_open: true` on the
`add_ip` operation) - connect them next on the schematic; without `leave_open` an unconnected required input is refused.

Candidates are advisory; nothing is ever connected by name. A brand-new undriven wire is reported
as a finding in the delta (expected, you still have to drive it), not hidden.
**Menu bar / toolbar / status bar** (File, View, Go, Design, Trace, Build, Tools, Help; Back, Build & Check; project / snapshot / build
status). Menu items for things that do not exist are disabled and say why in their tooltip.
**Design menu dialogs** (all preview-first: sandbox validation, patch, "I reviewed this patch", then Apply; also reachable from the
Properties panel buttons *Replace IP…*, *Remove…*, *Parameters…*):

* *Replace IP / Compare Versions…*: pick the IP and target version; the interface comparison (renamed / removed / newly tied ports, parameters, steps) comes from the plan.
* *Remove IP / Dependency Review…*: every dependent object is listed as KEEP / SAFE / REVIEW; a removal with REVIEW items is REJECTED and nothing changes.
* *Change Parameter…*: sandbox validation plus the instances added / removed and the findings before/after.
* *Interface Compatibility…*: the per-check table of an interface link (width, protocol, ...).

* *Restructure / Extract Hierarchy…*: group sibling instances into a NEW module (`extract_hierarchy`). Ports come from the connectivity cut;
  the plan shows the proposed hierarchy and the interface summary; concatenations (including constants like `{1'b0, sig}`, `{4{1'b0}}`), slice bus connections, operator expressions, multi-dim / indexed part-selects, and implicit `.sig` connections are supported; generate/array instances, different parents, a parent used twice, and hierarchical references into the moved instances are refused with the reason.
  Validation proves structure and per-port driver/load counts, NOT functional equivalence (for that: `socbuilder equiv`, below).
* *Pattern Search & Bulk Selection…*: `kind:port name:scan_* scope:... dir:input state:open width:1 def:module`; results grouped by hierarchy
  group, each with the RTL statement it comes from. Selecting only some objects of a shared statement is flagged ("2 selected / 4 affected");
  the selection is widened only when you press *Expand*. Selections can be saved (`/api/bulk_selections`).
  **? Syntax** lists every filter with clickable examples:

  | Filter | Values | Meaning |
  |---|---|---|
  | `kind:` | `port` `net` `variable` `signal` `instance` | what to find (`signal` = ports + nets + variables; default `port`) |
  | `name:` | text, glob, `re:`, or OR list (`clk,rst_n`) | object name (exact / glob / regex, case-insensitive) |
  | `scope:` | path, glob, `re:`, or OR list | where in the hierarchy (literal = prefix; `*` one level, `**` any) |
  | `dir:` | `input` `output` `inout` or OR list (`input,inout`) | port direction |
  | `state:` | `open` `connected` `driven` `undriven` or OR list | ports: bound in the parent or not; nets: fully driven or not |
  | `width:` | number, comparison (`>1`, `>=32`, `<8`, `<=16`), or range (`8..32`) | bit width or width range |
  | `def:` | module, glob, `re:`, or OR list | the module the object belongs to |
  | `driver:` | `ff` `comb` `latch` `always` `assign` `none` or OR list | what assigns it, from the compiled processes: `ff` = inside `always_ff`; `always` = plain `always` / VHDL process (clocked or not is NOT decided, never guessed) |
  | negation (`-` / `!`) | `-name:...`, `-scope:...`, `-def:...`, `-dir:...`, `-state:...`, `-driver:...`, `-unconnected` | exclude matching objects |
  | free words / `unconnected` | text | must match the name / same as `state:open` |

  **Presets** (flip-flops, latches, combinational, reset / clock signals by name, unconnected inputs, undriven, every instance) fill the query.
  **Export ▾** writes every match (never truncated) or only the selected objects to a file: csv / tsv (path, name, kind, direction,
  width, range, module, state, driver, declaration file:line, RTL statement), txt (one path per line) or json (`POST /api/search/export`).
  *Connect Selected…* applies one operation to the selection: connect ports to one source (`bulk_connect`), disconnect ports
  (`bulk_disconnect`) or set a parameter on instances (`bulk_set_parameter`). For `bulk_connect`: ports that are copies of ONE generate/array statement are
  changed by ONE text edit and only when you selected every copy (otherwise refused with the missing ones, never widened); several
  destinations across the hierarchy can be routed through new ports with the shared route built once.

**RTL editor** (an RTL tab of the editor area → *Edit*): edit a compiled, writable file as text; *Validate & Review…* recompiles a temporary copy
(compile/elaboration errors block it; new findings are reported), shows the diff and the hierarchy/findings delta, and writes only on Apply
(operation `edit_file`). **IDE sync**: files edited outside the GUI are detected (`GET /api/stale`, polled) and a banner offers Build & Check.
**Snapshot switcher** (toolbar): browse any earlier snapshot read-only; edits are disabled until you return to the latest.
Snapshots are listed by date and time (`2026-12-04 11:22:48 ✓ checkpoint`, `· auto`, `· working`). **Build & Check** makes a
*checkpoint* (`POST /api/recompile` with `{"checkpoint": true}`; the first compile is one too). The rebuild after an applied change
is an *auto* snapshot when the toolbar **Auto snapshot** box is ticked, otherwise the one *working* snapshot, replaced by the next
compile ([what is kept](#snapshots-what-is-kept-and-cleaning-up)). The **Snapshots** panel shows each one's kind and estimated
size, the database size, the auto snapshot switch and *Clean up…*. Snapshot ids stay content hashes (shown in the tooltip and
the panel); `GET /api/snapshots` returns `kind`, `checkpoint_at`, `protected`.
**RTL editor, VS Code-like**: every Monaco editor command (Ctrl+Shift+Enter / Ctrl+Enter insert a line above / below, Alt+Up/Down move
lines, Shift+Alt+Up/Down copy them, Ctrl+/ comment, Ctrl+D next match, Ctrl+Shift+K delete line, Ctrl+F / Ctrl+H, folding, bracket
matching, Alt+click multi-cursor). Completion while typing (`wir` → Tab → `wire`): keywords, snippets (`always_ff`, `module`, `process`,
...), the ports / signals / parameters of the module under the cursor and every compiled module as an instantiation with named
connections (`GET /api/completions?file=`). Inside an instantiation (`gpu_top u_g (` then `.`) only that module's ports not
connected yet are offered (parameters inside `#(`), plus *connect all open ports*. **Block library** (completion and the
*Insert block…* menu of the editor bar, edit mode): processes (`always_ff` async / sync / no reset, `always_comb`, latch), statements
(`case`, `unique_case`, `casez`, loops), generate (`forgen`, `ifgen`, `casegen`), common blocks (`fsm`, `counter`, `sync2`,
`edge_detect`, `shift_reg`, `pipe_reg`), declarations (`typedef_enum` / `struct`, `function`, `task`, `package`, `interface`),
assertions and preprocessor; VHDL processes, generate, FSM, declarations. Clocked blocks use the module's own clock / reset (its first
clock-like / reset-like input, polarity from the name: `rst_n` → `negedge rst_n` / `!rst_n`). **Hover** a name: port / signal /
parameter of the module (direction, width, value) or a module's port list. More blocks: memories and FIFOs (`sync_fifo`, `ram_sp`,
`ram_dp`, `rom_case`), CDC and reset (`reset_sync`, `pulse_sync`, `gray_counter`), handshake (`skid_buffer`, `rr_arbiter`, `req_ack`),
encoding (`prio_enc`, `onehot2bin`, `decoder`, `mux_param`, `sat_add`, `lfsr16`), timing (`tick_gen`, `debounce`, `timeout`),
`typedef_union`, `interface_clocking`, `module_header`, `cover_property`, `assume_property`, `assert_onehot`, `assert_known`; **Verilog-2001
files** (`.v` / `.vh`) get their own library (`always @(posedge ...)` / `always @(*)`, `reg` / `wire`, `genvar` generate, localparam
FSM, FIFO, RAM, synchronizers). Every block is parsed by the SystemVerilog parser in the tests of this repository. **IP from the
catalog** (Insert block… menu): an instance with the parameter defaults, clock / reset connected to the module's, manifest ties
(an IP whose files are not in the build is flagged: place it from the IP catalog instead). **Naming style**: the counterpart of a
register pair not declared yet (`x_d` ↔ `x_q`, `_nxt` ↔ `_r`, `_next` ↔ `_reg`, `_ns` ↔ `_cs`) and `name_` → the style the module uses.
**Closers on Enter**: after `begin`, `case (...)`, `fork`, a module / function / task / class / interface / package / generate header or
`` `ifdef `` the matching `end` / `endcase` / `join` / `endmodule` / ... / `` `endif `` is added below (Ctrl+Z removes it; not when the
block is already closed). **Live checking** while editing (chip in the editor bar; F8 / click: next problem): lint hints from the
compiler's syntax tree after a short pause - L001 blocking `=` in a clocked block, L002 `<=` in a combinational block, L003 case without
default (latch), L004 `always @*` → `always_comb`, L005 `always @(posedge)` → `always_ff` (SystemVerilog files) - each with a quick fix
(Ctrl+. or right-click → *Quick Fix (lint hint)*; *Fix All Lint Hints in This File*), and the design compiled in memory with the buffer after a longer pause: this file's compile / elaboration
errors as squiggles, errors it causes in other files counted (`POST /api/editor/lint`: `rel_path`, `text`, `compile`; nothing is
written). Editor colours follow the app theme (blue / pink accents for hover, suggestions, selection and find). **Right-click in the RTL**: *Show in Schematic* (Alt+S), *Properties*, *Trace Drivers*
(Alt+D), *Trace Loads* (Alt+L), *Trace Drivers and Loads*, *Connect…* (a symbol used by several instances asks which one).
**Editor navigation** (RTL source tab; `GET /api/symbol`): *Definition* (F12 / Ctrl+click), *References* (Shift+F12), *Back*, and *Rename…* (F2) come
from the compiled model, not from text matching: modules, instance names, signals and ports resolve per definition (the copies of a generate
statement are one symbol). Rename is offered for local signals only (operation `rename_local_signal`, validated, all references); renaming a
module, instance or port is refused with the reason. Navigation is disabled while the buffer has unsaved edits or the file changed on disk.
**Logo**: `gui/src/assets/logo.svg` (title bar, favicon / app-window icon from `logo-small.svg`); the Windows installer puts
`socrtl/assets/socbuilder.ico` on the desktop / Start-menu shortcut.
**Theme** (toolbar / View menu): dark (default) or light, remembered. The RTL editor (Monaco, ~2 MB) is loaded only when the RTL source tab is first opened, so the first screen loads lighter.
**Workbench** (VS Code style; every panel reads the real backend):

* *Activity bar*, top to bottom in the order of the work (separators between the groups; hover = what each does). Grey line
  icons in one style; the open panel's icon is pink with a pink bar on its left (light and dark theme):
  **Design overview** (chip) | **Hierarchy** (tree), **Explorer** (the project folder, see *Workspace* below), **Pattern search**
  (magnifier) | **Interfaces** (bus), **IP catalog** (package), **Selection sets** (export sets and saved search selections) |
  **Changes & snapshots** (camera), **Compare snapshots**, **Recipes**; at the bottom the export workspace. The panel entries switch the
  *left dock*; Design overview, Compare snapshots and Pattern search open a tab / dialog.
* *Editor area*: tabs for the Schematic, any number of RTL files, the Trace and the Connection composer; tabs close with ×; **Split editor**
  (button at the right of the tab strip, or View → Split editor) shows a second group.
* **Trace schematic**: the Trace tab draws the trace as a temporary schematic next to the table (*Schematic + table* / *Schematic* /
  *Table*): only the endpoints the trace reached and the connections between them, each endpoint inside the box of its instance,
  boxes nested like the hierarchy; the traced port is highlighted and the view opens on it; a partial connection is labelled with
  its bits (`[3:0]→[15:12]`). Click an endpoint for its properties; double-click it (or a box) to show that instance in the schematic.
  **Trace on from it** (Verdi-like, added to the same trace): hover a pin for ◂ drivers / ▸ loads; right-click a pin to trace to
  the end (no depth limit) or start a new trace there; right-click an instance box to trace any of its other ports. A truncated
  trace marks where it stopped with **+** (`frontier` in `GET /api/trace`): click it to continue that path to its end.
* **Pins view net names**: the net bound to a pin is written ON its wire, right next to the pin (at the driver pin, or at the load pin
  when the driver is a scope port terminal), not inside the instance box; a pin whose net has no wire in the view gets a short
  labelled stub outside the box.
* **Workspace (Explorer)**: the project folder like VS Code - every file and folder, each file marked with its role in the build
  (listed in project.yaml, compiled through a filelist, or *not in the build*), IP catalog / include folders tagged; it follows the
  disk (files added or removed outside the GUI show up). *+ File* / *+ Folder* (or right-click) create them in place; a new HDL file
  starts from a skeleton named after it, opens in the editor and is saved as is while it is not in the build. Everything that
  changes the BUILD edits project.yaml through a reviewed change set (diff, validated by a recompile of the copy, applied after
  review, revertable): **Add to project** (the `+ project` button, a folder's *Add N HDL files*, or *Add all to project*),
  **Remove from project** (the file stays on disk), **Register as IP catalog**. project.yaml keeps its comments and layout (new files
  are appended to the matching `sources` group, else a new group). A new source that does not compile is blocked, even with an
  override. When project.yaml changed since the last build a banner offers *Build & Check*. Operations: `create_file`,
  `add_sources` (language from the extension, or given; `.svh`/`.vh` are include files and refused), `remove_sources`,
  `add_catalog`; REST `GET /api/workspace` (listing, `manifest_changed`, `not_in_project`), `POST /api/workspace/folder`,
  `POST /api/workspace/file` (a file outside the build, never overwrites), `GET /api/workspace/text`, `POST /api/workspace/save`
  (files outside the build only; build files are saved with Validate & Review), `GET /api/workspace/skeleton`.
* *Bottom dock*: **Problems**, **Output** (what the GUI did: load, build, apply, trace), **Connections**; it can be minimised or dragged taller.
* *Right inspector*: **Properties**, **Outline** (ports of the selected instance), **Connectivity** (drivers, loads, driven bits of the selected port).
* **Quick Open** (Ctrl+P, or the search box in the title bar): fuzzy-find any instance of the elaborated hierarchy or any compiled file;
  type `>` (or Ctrl+Shift+P) for the **Command Palette** (every menu item plus view commands). Ctrl+B / Ctrl+J / Ctrl+Alt+B toggle the docks.
* **Design overview** (activity bar / View menu): instance, module, port/net, connection and finding counts; a sortable module table
  (kind, language, instance count, ports, issues, source; CSV) that jumps to an instance or its RTL; findings by check, which filter Problems; the **Errors** / **Warnings** tiles open
  Problems with only that severity (each finding: why, and a jump to the RTL). Backed by `GET /api/definitions`.
* **Port map** (Properties → *Port map*, Go menu): every port of an instance with direction, width, what it is connected to, driver / load
  counts and a status (unconnected / unloaded / partially driven); filter, sort, export CSV, trace any row, click to inspect.
* **Instance connectivity table** (right-click any instance in Schematic or Hierarchy → *Connectivity…*, or Properties / Command Palette; `GET /api/instance/connectivity`): every connected peer instance, top port, constant, or logic driver/load with clickable peer filter chips, bit-slice ranges, direction / peer-kind / search / *hide Clk/Rst* / *hide DFT* / *show unconnected* filters, **Resolved** vs **Direct** toggle, jump-to-peer, trace, Open RTL, and **Export CSV**. CLI: `socbuilder connectivity <instance>`.
* **Logic Detail View** (`GET /api/logic`, `GET /api/logic/stats`): operator-level combinational and sequential (`DFF`) RTL logic inspection for an instance (Abstract / Functional / Detailed levels), supporting SystemVerilog and mixed SV+VHDL designs (VHDL procedural blocks and unsupported SV constructs render as explicit opaque `PROCESS` nodes with their reason), in-view search (`Ctrl+F`), right-click trace overlays (*only traced*), 500-node warning / 1000-node expansion cap, and cancel support. CLI: `socbuilder logic <target>`.
* **Path finder** (Trace → *Find connection path*, Properties → *Path to…*): the shortest chain of connections between two ports / nets
  across the hierarchy, hop by hop with bit ranges (a **hop** = one connection step: a port binding, an assign or a pass through
  logic; the Trace table's *Hops* column counts the same, including pass-through levels hidden in the collapsed view).
  *Highlight on schematic* lights exactly the path: the blocks it crosses, the port terminals and instance pins on it, and in the
  Pins view only its own wire - not the other signals bundled with it, nor the other loads of a fanned-out net (a clock to
  many blocks); in the Grouped view the bundle that carries it (`GET /api/path`). Either side may be a glob or regex
  (`soc_top.u_cpu.m_*` → `soc_top.u_noc.**`): every matching pair is searched, the paths are listed shortest first with the count of pairs
  that are not connected, and clicking one shows its hops (`GET /api/paths`).
* **Compare snapshots** (activity bar / View menu): what changed between two builds - instances, modules, ports, connections, parameters,
  signals, files and findings - for ECO review (`GET /api/snapshots/diff?a=&b=`).
* **Schematic editing** (EDA style; every action opens the *Edit* tab with the operations it means, previews ONE plan
  validated in a temporary copy, and is applied after review - or *Add to Change set* to batch it with other edits):
  * **Properties panel, quick tie / float**: hover a port of the selected instance for `0` / `1` (tie; `'0` / `'1` on a
    vector) and `⌀` (float = leave it unconnected, `.port()`, the open port accepted on purpose); right-click it for *Tie to*
    1'b0 / 1'b1 / '0 / a constant…, *Float*, *Connect…*; a selected port has *Tie 0* / *Tie 1* / *Float* buttons; the
    "unconnected inputs" box has *Tie all to '0*. Same Edit tab: one plan, previewed and validated before it is applied.
  * **Right-click a pin** (Pins view): *Connect…* (ranked sources), *Disconnect (float)*, *Tie to* 1'b0 / 1'b1 / '0 / a constant,
    *Connect to a new wire…*, *Export as port of <module>…*, *Fan out to the selected pins* / *Bulk connect from here (Pattern Search)…*
    (output pins), *Find every open '<name>' input…*, trace, RTL, properties. On the scope's own ports: *Bulk connect from here…*,
    *Connect to the selected pins*, *Remove port*. A pin of a generate group (x4) acts on every copy (one statement edit).
  * **Ctrl+click** pins (or instances) to multi-select; the selection bar's *Actions* (or a right-click on a selected pin):
    disconnect all, tie all, connect all to a signal (routed through new ports when it lives elsewhere), connect all to a new
    wire, fan out from one of them.
  * **Fan out by dragging**: with several pins selected, drag a wire from a driver (an output pin, or an input port of the
    scope's module) onto any selected pin: ONE `bulk_connect` drives the whole selection (an unconnected output first gets a
    new wire). Dragging between two unselected pins is the single-wire proposal as before.
  * **Right-click a wire** (path or label): *Disconnect* (the instance-side pins of that wire), *Select its pins*, trace.
  * **Right-click an instance**: properties, drill in, RTL, port map, *Add port to <module>…*, *Disconnect all inputs…*,
    *Convert to named connections*, *Parameters…*, *Restructure ▸* (*Ungroup* = flatten one level into the scope,
    *Move out to <parent>* = move_instance_out, *Wrap in a new module…*), *Move into ▸ sibling*, *Replace IP…*, *Remove…*.
    With several instances selected: *Group into a new module…* (extract_hierarchy), *Move N instances into ▸ sibling*,
    *Move N instances out to <parent>*, *Set a parameter on all…*, *Remove all*.
  * **Regroup by `Alt+drag`**: hold **Alt** while dragging an instance (or the whole Ctrl+click selection) onto a sibling to move it into that
    sibling, or onto the parent's breadcrumb to move it out one level (normal drag repositions nodes without triggering a move). Every drop opens the reviewed edit panel first.
  * **Right-click the canvas**: *Add wire / Add port to <scope module>…*, *Add IP…*, *Ungroup this level* (flatten the
    current scope into its parent), view switch, up one level.
  * **Keyboard**: `Del` disconnects the selected pin(s) / wire (on an instance: the remove dialog), `Esc` clears the selection,
    `Ctrl+G` groups the selected instances, `Ctrl+Shift+G` ungroups (flattens) the selected instance,
    `Ctrl+Z` reverts the last applied change set (with confirmation).
  * Restructuring limits (refused with a message, never half-applied): flattening a module that has logic of its own,
    moving more than one level per step, and moving generate copies.
  * **Accept new findings**: an edit that is correct but leaves new error findings (e.g. disconnecting a driver leaves its net
    undriven) fails the diagnostics stage unless *accept new findings* is ticked; accepted findings are listed in the plan and
    recorded in the change set (`accept_new_findings` on `POST /api/edit/plan`). Every other validation stage still applies.
  * **Apply with override**: a FAILED plan (e.g. a semantic or diagnostics check said no) can still be applied after review
    when the patched design builds - `patch_consistency`, `workspace`, `parse`, `compile` and `elaborate` passed. The plan
    shows *Apply anyway?* with a "reviewed" tick and a required reason; the reason, the failed stages and the new errors are
    recorded in the change set's `applied.json` (`override`), and History can revert it. A patch that does not build is never
    applied (`GET /api/edit/plans/{id}/override` says why). CLI: `socbuilder apply CHANGES --yes --override "reason"`.
* **Change set** (Design menu, Properties → *Change set…*, command palette): queue ANY semantic edit - add / remove port or signal,
  rename, connect / reconnect / disconnect, set parameter, convert to named connections, flatten, move instance, extract filelist -
  then ONE preview: a single atomic plan validated in a temporary copy, reviewed and applied together.
* **Undo**: the *Changes & snapshots* panel lists every change set applied through the server with a *Revert* button
  (`POST /api/edit/revert`, history `GET /api/edit/history`); the revert is refused when a file was edited after the apply.
* **Bulk dialog** (Pattern Search → *Connect Selected…*; a signal's **Bulk connect from here…** opens the same dialog with
  only the source preset, the query and selection stay yours; the dialog reopens on the last query): **Group by** hierarchy / module / name /
  RTL statement, *Select all* / *Clear*, Route *auto* (through new ports when the source is a hierarchical path; the route
  is built once for all destinations and can feed ALL copies of a generate statement with one edit), per-copy mapping of
  generate copies (copy i ← `src[i]` / `src[i*W +: W]`, with the loop variable), promotion through shared modules with an
  explicit tie, and reconnect across the hierarchy. The plan lists the new ports of the route.
* **Problems** triage: severity toggles with counts, text filter (check, message, instance, file; glob / regex), grouping by check or instance.
  Clicking a finding shows its **details** next to the list: message, instance / endpoint / RTL location, what the check detects, why it
  matters and how to fix it, suggested actions, evidence, and buttons *Show in schematic & RTL*, *Trace*, *Copy* and **Waive…** (this
  finding only / this check under the instance / this check everywhere; a reason is required; optional expiry `until` and target waiver file; written to `waivers/waivers.yaml`, applied at once,
  no recompile). Click **Waivers (N)** in the Problems bar to open the **Waivers** drawer: edit or delete waivers, **Prune stale**, and attach external waiver YAML files via the in-app disk browser (**Browse file…** / **Attach file…**, works locally and over SSH). The *waived* toggle lists reviewed findings (struck through, with the reason); counts, tree badges and schematic colours
  ignore them. *Report* / *CSV* download the findings report; a banner names stale waivers or a malformed waivers file.
  **Going to an error**: clicking a finding moves the schematic to it (the parent scope of the instance, the node selected and
  zoomed, the pin selected) and opens the RTL at the exact line BESIDE it (second editor group), so both stay visible. The red/amber
  issue badges on schematic nodes and in Properties are clickable too: Problems is filtered to that instance and its worst finding is shown.
* Look: a dark theme (default) with layered surfaces - canvas, node, node header - pin directions in colour (inputs blue, outputs
  green, inouts amber), heavier buses, quiet wire-label pills and slim scrollbars; and a light theme (`gui/src/theme.css`), line icons instead
  of emoji, one compact title bar (menus, snapshot, Build & Check, theme).
* Docks are resizable; the title bar carries a snapshot chip (elaborated / read-only / files changed outside); the theme (dark default) is remembered.

The other edit operations (add/remove port or signal, rename, extract filelist, ...) are in the Change set (*Design → Change set…*); stored plans are CLI/REST only.
The built bundle is committed (`socrtl/apps/api/static`); Node is only needed to rebuild it
(`gui/build.sh`, see its header) and to run the Playwright tests (`gui/e2e`).

## REST API (OpenAPI at `/docs`)

Read: `/api/health`, `/api/snapshots`, `GET /api/snapshots/usage` (database size, per-snapshot estimate), `GET /api/snapshots/settings`, `POST /api/snapshots/settings` (`auto`), `POST /api/snapshots/clean` (`snapshot_ids` = exactly these, or the rules `keep_last`, `older_than_days`, `keep_auto`, `include_checkpoints`; `dry_run` = true by default, `compact`), `GET /api/snapshots/diff` (`a`, `b`, `limit`: instances, definitions, ports, connections, parameters, `instance_parameters_changed`, `endpoints_changed`, `edges_added`, `edges_removed`, files, findings with `instance` / `message`, `totals`, `truncated`), `/api/summary`, `hierarchy`, `children`, `instance`, `endpoint`, `graph`, `trace` (`bits`, `stop_at_ff`, `ignore_clk_rst`), `drivers`,
`loads`, `path` (`src_bits`, `dst_bits`; patterns: every matching pair), `paths`, `source`, `file`, `findings` (each with `waived` / `waiver`; `?waived=false` = active only),
`checks` (what / why / how to fix), `waivers` (`GET /api/waivers`: entries with `file` / `file_index`, findings covered, stale / expired, file error; `POST /api/waivers`: add one with optional `until` / `file`, reason required; `PUT /api/waivers/{index}`: edit; `DELETE /api/waivers/{index}`: remove; `POST /api/waivers/prune`: remove stale; `POST` / `DELETE /api/waivers/files`: list / unlist a waiver file in `project.yaml`),
`report?format=html|csv|json` (download), `interfaces`, `interface_links`, `references`, `ip`,
`ip/{name}`, `candidates` (`?q=` type-ahead), and `graph?detail=true` (pins and exact bits). Write (semantic operations only): `POST /api/connect/propose` (a drawn wire -> the semantic operations, changes nothing), `POST /api/edit/plan` (plan + validate; `accept_new_findings=true` lists new error findings instead of failing on them,
stores the change set), `GET /api/edit/plans/{id}`, `POST /api/edit/apply` (needs `confirm=true`;
VALIDATED sets, or a FAILED one with `override_reason` when it still builds), `GET /api/edit/plans/{id}/override` (can it be applied after review, and the blockers), `POST /api/recompile`. Export (`/api/export/plan` writes nothing, `/api/export/run` materialises into
`output_directory`, both accept optional `path_style`, `new_variables`, `apply_variables`, `/api/filelist`, `GET /api/export/explain`, `/api/selection_sets` (GET/POST, `DELETE /api/selection_sets/{name}`), `GET /api/export/plans`, `POST /api/export/validate` = build + validate in a temp folder). Also `GET /api/search`, `POST /api/search/export` (csv / tsv / txt / json file), `POST /api/search/impact`, `POST /api/group/nets` (`instances`: the nets of a group of siblings; the INTERNAL ones can be promoted to output ports with `extract_hierarchy` `expose`), `/api/bulk_selections` (GET/POST, `DELETE /api/bulk_selections/{name}`), `GET /api/stale`, `GET /api/files` (Explorer), `GET /api/symbol` (editor navigation), `GET /api/completions` (editor completion), `POST /api/editor/lint` (live checking of an editor buffer: lint hints with quick fixes, and with `compile` the in-memory compile of the design with it), recipes: `GET /api/recipes` (design recipes of `recipes/rtl/`, older ones of `recipes/` marked `legacy`, and `io`: the IO recipes), `GET /api/recipes/{name}` (with `text`: the file as it is), `PUT /api/recipes/{name}` (`text`: the edited file, validated before it is written), `POST /api/recipes/migrate`, review reports: `POST /api/review` (`equiv`: include the equivalence check; `ref`: only one ECR's changes), `GET /api/review/reports`, `GET /api/review/page`, equivalence: `POST /api/equiv` (synchronous), `POST /api/equiv/start`, `GET /api/equiv/progress`, `POST /api/equiv/cancel` (async non-blocking), traceability: `GET /api/ecr` (the change record; `ref`), `POST /api/ecr/report`, `POST /api/ecr/amend`, `POST /api/edit/apply` with `refs` / `reason`, `POST /api/recipes` (`plan_ids` or `steps`), `DELETE /api/recipes/{name}`, `POST /api/recipes/{name}/run` (`apply`, `from_step`, `to_step`, `variables`, `continue_on_error`, `skip_done`), `POST /api/recipes/{name}/settings` (`auto_apply`), `GET /api/project-recipes` (the recipes listed in project.yaml with their apply mode), `POST /api/project-recipes/run` (`dry_run`: replay them by apply mode), recipe files anywhere (clients on this machine only): `GET /api/recipe-files` (`path`), `GET /api/recipe-files/browse` (`path`, default the project folder: sub-folders and .yaml files), `POST /api/recipe-files/run` (`path` + the run fields), `POST /api/recipe-files/import` (`path`, `overwrite`), remote servers (answer only clients on this machine, else 403): `POST /api/remote/connect` (`host`, `user`, `project` = path on the server; `folder` = where SoC Builder is copied, default `~/.socbuilder-server`; `socbuilder` = an installed one instead: one click), `POST /api/remote/check` (`url`), `GET /api/remote/tunnels` (state / progress), `POST /api/remote/tunnels` (`host`, `user`, `remote_port`, `local_port`, `command`), `DELETE /api/remote/tunnels/{tid}`, shipped guides: `GET /api/help` (list), `GET /api/help/{name}` (Markdown: the GUI guides `gui-index`, `gui-start`, `gui-explore`, `gui-checks`, `gui-trace`, `gui-edit`, `gui-history`, `gui-export`, `gui-recipes`, `gui-remote`, and `project-yaml`, `io-studio`, `io-rulesets`, `io-rules`), IO Studio (`module` = the module name): `GET /api/io/rulesets`, `GET /api/io/module` (`instance`), `GET /api/io/states`, `GET` / `DELETE /api/io/state`, `POST /api/io/generate` (`instances`, `rulesets`, `connectivity`), `POST /api/io/load` (`instances`, `path` or `text`), `GET /api/io/compare`, `POST /api/io/resolve`, `POST /api/io/cell`, `POST /api/io/fill`, `POST /api/io/accept`, `POST /api/io/boundary`, `GET` / `POST /api/io/structure` (`structure`: `mode`, `levels`, `module_names`, `instances`), `GET /api/io/links` (`instance`), `POST /api/io/bulk` (`columns`, `template`, `ports`, `match`, `direction`, `only_empty`; no `ports` + `match` = chosen by the regex: recorded for IO recipes), `GET` / `POST /api/io/reach` (`ports` or `match` + `direction`, `level`), `POST /api/io/suffix`, `POST /api/io/columns`, `POST /api/io/rulesets`, `POST /api/io/connectivity`, `GET /api/io/validate`, `GET /api/io/text`, `POST /api/io/export` (`path`, `overwrite`, `dry_run`), `POST /api/io/handoff`, virtual systems: `GET /api/io/instances` (`q` = a regex on path / module), `GET` / `POST /api/io/vsys` (`spec`, `overwrite`, `rename_from`), `POST /api/io/vsys/check` (`spec`: chains, modules, connections), `GET` / `DELETE /api/io/vsys/{name}`, `POST /api/io/vsys/{name}/derive` (`spec`, `dry_run`, `overwrite`), `GET` / `POST /api/io/recipes`, `GET /api/io/recipes/{name}` (`text` = the file, `operations` in words), `PUT /api/io/recipes/{name}` (`text`: the edited file, validated first), `DELETE /api/io/recipes/{name}`, `POST /api/io/recipes/{name}/run` (`apply`); a file outside the project folder only for clients on this machine. Sets and plans live in the design database (schema v10, table `artifacts`). Also `GET /api/project-inputs` (waivers, IP catalogs and listed recipes loaded when a project opens), `GET /api/fs/browse` (local-only on-app disk browser: `mode=dir|file`, `exts`, `~` expansion, shallow catalog/project hints; works locally and over SSH), `GET /api/hierarchy/search` (server-side instance tree search), `GET /api/instance/connectivity` (connected instances/cells and per-port net/from/to table), and the logic view: `GET /api/logic` (the operator-level logic graph of one instance, extracted on demand and cached; `only` / `skip` continue after a boundary) and `GET /api/logic/stats` (cache hits).

## Changing connections in the GUI

Open an instance's **Connectivity** tab. Type a new source in **Net** (for an output: the net or parent port it drives), or use the scissors to disconnect. Only that `.port(...)` changes; the old net and its other readers stay. **By name** and **By interface** (`m_axi_*` to `s_axi_*`, also `ahb` / `apb`) propose wires for unconnected pins. The peer and port boxes take wildcards or `re:...`, and **Disconnect matching** marks every matching port. Everything is previewed, validated and shown as an RTL diff before it is applied.

**Split** divides a multi-bit input into bit ranges with their own sources (SystemVerilog, or VHDL-2008 where it is written with `&`; one concatenation, each part checked for width). On the command line the same is `--source "{8=cfg_hi, 8=status[7:0]}"`.

In a **Net** or split-range field, type an instance name or path to list all its pins with direction, width and net; picking a pin wires to it.

**Bulk connect** (the pink buttons under the filter): name the other instance (empty = siblings; a name, path or pattern may be at any level of the hierarchy), optionally which ports (a pattern matching either end, e.g. `s_axi_*` or `m_axi_*`; **Disconnect matching** uses this instance's ports only), then **By name** or **By interface**. Tick **Replace existing** to move pins that are already connected. Across levels the tool adds ports on the way (SystemVerilog, into input pins; the driving output needs a plain net, and a module with several instances on the route is refused).

## Export and selected-block filelists

`socbuilder filelist --select soc_top.u_gpu` prints the filelist of one block: the closure is derived from the
compiler (definitions the instances need, packages, included headers), in the project's compile order, with the
needed `+incdir+`/`+define+`; unrelated RTL is left out. `socbuilder export run OUT --mode SELECTION --select ...`
copies exactly those files plus a generated `project.yaml`, `filelists/export.f`, `export.yaml` (human) and
`export.lock.json` (every file, hash, origin). Modes: `FULL` (whole design), `SELECTION`, `STANDALONE`
(several roots under a generated wrapper; the boundary is derived from the connectivity cut and must be reviewed:
`--boundary-reviewed`, nothing is tied off automatically), `CHANGED` (files that differ from `--baseline-snapshot`,
status A/M, `changes.patch` with `--baseline-dir`; NOT standalone). Output is built in `.out.tmp.<id>` and renamed
atomically only after validation passed (exported tree recompiled and elaborated, selected hierarchy preserved,
no unresolved dependency, hashes match); a failed export is kept as `OUT.failed` with `validation.json`.
Bind files (`bind m chk u(...)`) that target a selected module are reported but NOT included unless `--include-binds` (then the bind file and its checker come along, reason BIND_REQUIRED). `SYMLINK`/`HYBRID` outputs warn that they are not portable. Nothing in the project is modified.
GUI: **File ▾ → Export Design… / Generate Filelist…** opens **Export & filelists** (plain words; design versions are shown by
build date / time, the id in the tooltip). It is a short wizard: each step appears only when the choices above it need it.
1. **What do you want to make?** *Files in a folder* / *A filelist* / *Design dossier (HTML)*.
2. **How much?** (files only) *Only changed files* (CHANGED: since a chosen earlier version, optional folder with the
   original files for a .patch; "Not standalone"), *Selected blocks* (SELECTION), *Selected blocks + new top*
   (STANDALONE), *Whole design* (FULL).
3. **Which blocks?** (selected blocks, new top, filelist) instance paths with Add / Remove and saved selections; one list,
   kept when you change the choices above.
4. **Options** for exactly that choice: *Only changed files* / *Selected blocks* (patch file, provenance, preview, Export);
   *Selected blocks + new top* (new top, signals at the edge, Review signals, Check it builds, Export); *Whole design*
   (copy mode, build check, Build settings, How it was made); *A filelist* (format, include, why is this file needed);
   *Design dossier* (scope, filelist, change record, Download: one self-contained, print-friendly HTML with KPI cards,
   charts, the scope's own boundary I/O, interfaces, findings, the change report, hierarchy, parameters, filelist).

Every output of one session goes into ONE run folder next to `project.yaml`: `out/out_<what>_<YYYY-MM-DD_HHMM>/` (`_2`, `_3` if the name exists; nothing is overwritten), with `export/`, `filelist/` and `dossier/` inside, a `README.txt` and a `run.yaml` listing what was written; `out/index.html` lists every run. The first export or dossier in the Export & filelists window creates the run; every later output of that window goes into it; *New run* starts another. `output_dir:` in project.yaml or the environment variable `SOCBUILDER_OUTPUT_DIR` changes the root (e.g. for a read-only project). `GET /api/outputs` lists the runs.
The checks build in a temporary folder and publish nothing. Not in the GUI (CLI/REST only): stored plans, `--include-binds` (extract filelist: in the Change set).

## Project folder: inputs, state, outputs

Everything lives next to `project.yaml`. Relative paths in project.yaml are relative to that folder.

```text
<project folder>/
  project.yaml            INPUT   the design: top, sources / filelists, include dirs, defines, ip catalogs, review / output settings
  rtl/ ...                INPUT   your RTL (any layout; listed by project.yaml or its filelists)
  recipes/rtl/            INPUT   design recipes (saved changes to replay on a new delivery), versionable
  recipes/io/             INPUT   IO Studio recipes
  waivers/                INPUT   waivers.yaml: reviewed waivers of check findings (re-applied; never in out/)
  io/                     INPUT / STATE  IO Studio working states (*.iostate.json) and virtual systems (*.vsys.yaml); a .io is written here only when no run is active
  db/                     STATE   design.db (snapshots), applied change sets (changes/), kept source copies
  logs/socbuilder.log     STATE   activity log (opened, compiled, applied, exported)
  out/                    OUTPUT  everything a designer produces, one folder per session (below)
    index.html            every run, newest first, with links
    out_<what>_<YYYY-MM-DD_HHMM>/
      README.txt  run.yaml   what is in the run; snapshot, tool version, scope, every output written
      export/<mode>/         copied RTL at its original relative paths, generated top / wrapper, filelists/export.f, export.yaml, export.lock.json
      filelist/              .f / project.yaml of the chosen blocks
      dossier/               dossier_<scope>.html
      changes/               change reports and change sets written with this run (incl. the validated set of generated RTL)
      equiv/  checks/        equivalence checks and check reports written with this run
      io/                    .io files and TOP handoff lists written with this run
      rtl/                   generated SystemVerilog (virtual-system wrappers): <module>.sv + rtl.f, in compile order; it reaches the project's rtl/ only through an applied change set
  reports/changes/        OUTPUT  change reports (not yet moved into the run folder)
  reports/equiv/          OUTPUT  equivalence checks (not yet moved into the run folder)
```

* **Inputs** are yours: SoC Builder reads them and never rewrites your RTL, except through a reviewed change set you apply.
* **State** is SoC Builder's own bookkeeping: keep `db/` and `logs/` out of version control.
* **Outputs** are always new: one run folder per Export & filelists window, `_2`, `_3` added when a name exists, nothing overwritten.
  Generated RTL (a new top, virtual-system wrappers) is written into the run folder (`export/`, `rtl/`), never straight into your `rtl/`: it joins the project only through a reviewed change set (*Add to the project*, `socbuilder apply`). Outputs land in the run only where a run is given (the GUI windows pass the current one); a CLI command given an explicit path writes there.
  Change the root with `output_dir:` in project.yaml or `SOCBUILDER_OUTPUT_DIR` (a read-only project, a shared disk); add `out/` to the ignore list.
* The REST API lists the runs: `GET /api/outputs`; `GET /api/summary` gives `project_dir` and `outputs_dir`.

## IP catalog

`ip.yaml` manifests (schema: `socrtl/schemas/ip-manifest.schema.json`) describe name, version, files,
parameters, ports, interfaces, required connections (with optional `tie` constants) and migrations.
Catalog directories come from `--catalog`, `$SOCBUILDER_IP_PATH`, or `ip: {catalogs: [...]}` in
`project.yaml` (registered manifests: `ip: {manifests: [...]}`, which also feed interface groups).
Samples: `socrtl/tests/ip_catalog` (uart 1.0.0 / 1.1.0 / 2.0.0, timer).
**New IP wizard** (IP catalog → *＋ New IP…*; click **＋ Catalog…** in the IP catalog dock to browse disk and register an existing catalog folder via a reviewed change set): an IP that is not in any catalog yet, from a module of this design (its file and those
of the modules below it, editable: add packages / includes), from RTL files (type paths or click **Browse…** in the in-app disk browser), or an empty template; the inferred `ip.yaml` is shown
verified against the RTL and can be edited (verified again; an IP that does not verify is refused, nothing written), then created as
`<catalog>/<name>/<version>/` (default: the project's first catalog, else `catalog/`; click **Browse…** to pick any folder on disk, locally or over remote SSH); a catalog not in project.yaml yet is registered
through a reviewed plan (`add_catalog`). REST: `GET /api/ip/new/context` (catalogs, default, modules), `GET /api/ip/new/module-files`
(`module`), `POST /api/ip/new/preview` (`files`, `module`, `name`, `version`, `vendor`, `description`, `manifest_text`: nothing
written), `POST /api/ip/new` (same + `catalog`; `registered`). VHDL IPs cannot be imported yet (refused with the reason).
`add_ip` with `leave_open: true` places the IP even when inputs have no connection (they stay open, listed as
`open_inputs` in the report; their undriven-input findings are expected by validation); a manifest `tie` still applies.

## Guidelines (what the tool enforces; each is a test)

* **No raw RTL, no guessing.** Names are never auto-connected; ranking is advisory. Clocks/resets are
  always explicit; other inputs are tied only to a constant the IP manifest itself declares.
* **Atomic and reviewed.** Any failing precondition rejects the whole plan. A plan is validated in a
  temporary workspace (recompile, requested change observable, nothing else changed, no new errors)
  before it can be applied. The validated snapshot id equals the real recompile's id.
* **Only `apply --yes` writes**, after hash checks that the files are unchanged (a FAILED set only with an explicit,
  recorded `--override` reason, and only if the patched design still compiles and elaborates). Files are never
  deleted by `remove-ip` / `replace-ip` (they are only unlisted from `project.yaml`).
* **Refused with a reason:** generated/vendor/macro/included/read-only/stale files; replicated or
  generate-scoped instances; ambiguous anchors; multi-instance modules where an edit would hit the others.
* **Immutable snapshots**, deterministic path-independent ids, checks stored inside the snapshot.
* **Architecture rules are tests** (`test_architecture.py`).

## VHDL (GHDL / libghdl)

VHDL goes through **GHDL's analysed tree** (`pyGHDL.libghdl`), never through text parsing. Install the `pyghdl` wheel of a GHDL release
for your platform (it brings `libghdl`) plus `pyTooling` and `pyVHDLModel`; without it a VHDL project fails with
`frontend 'ghdl' unavailable` (never silently). Only `frontends/ghdl/adapter.py` imports `pyGHDL`. libghdl keeps process-global state,
so every VHDL compile / dependency scan runs in its own worker process.

* **Model**: entities (generics = parameters), ports, architecture signals, entity and component instantiations with generic and port
  maps, concurrent and process signal assignments (a process or a conditional assignment is ONE driver), `for` and `if` generate
  statements (unrolled with the evaluated generics; instance paths like `top.g_arr[1].u_arr`). Widths and ranges are evaluated from the
  tree (literals, generics, package constants, `+ - * / mod rem **`, comparisons); anything else is a diagnostic, not a guess.
  The usual queries, trace, checks, interface detection and export work on it. The last analysed architecture of an entity is used
  (override with `compiler: {ghdl: {architecture: NAME}}`); `compiler.ghdl.std` selects the standard (default 08).
* **GHDL errors with a known fix** (e.g. *choice subtype is not locally static* under VHDL-93) get a suggestion: an option
  (`ghdl-option-hint`) and a VHDL-93-safe rewrite per case statement (`ghdl-rewrite-hint`; nothing is changed). They are printed
  right after the GHDL errors in the live progress (`fix: ...`) and again in the diagnostics at the end of the log. A unit GHDL
  rejects is not analysed, so a comment (`--lint ...`) cannot waive such an error: it is a compile error, not a lint finding.
  **Option 1**: the designer makes the suggested change in the RTL. **Option 2**, only if the designer agrees: project.yaml
  `compat: {vhdl_case_select_rewrite: true}` (File > Open Project asks and records who / when; it asks as soon as the VHDL
  step finds them - while the rest of the compile goes on - and also after a compile that failed; option 2 then stops that
  compile and starts it again with the rewrite) - SoC Builder compiles a
  rewritten copy of those files (a second GHDL run; line numbers unchanged, positions mapped back), the files on disk are
  unchanged, SoC Builder does not edit them, and each rewrite is a `ghdl-compat-rewrite` warning. `POST /api/app/compat`.
* **Libraries / order**: files are analysed in manifest order (VHDL needs dependency order); the build graph records
  `IMPORTS_PACKAGE` (`use` clauses), `VHDL_ENTITY` (architecture in another file) and `INSTANTIATES` edges, so exports order
  packages before their users and the generated `.f` lists libraries with `-makelib`.
* **"Cannot install VHDL: libgnat-13.so" - VHDL without root.** libghdl is compiled Ada and needs the GNAT runtime
  (`libgnat-<N>.so`), which the pyghdl wheels do not ship. Start with **`socbuilder doctor`**: it loads libghdl, names the missing
  library (or a too-old glibc), compiles a tiny VHDL entity through the real worker and prints the fix that applies. The options, in order:
  1. **Point at a GNAT runtime file, no install, no root**: put `libgnat-13.so` (and `libgnarl-13.so` if asked for) in
     `HDL_BOX/.tools/gnat/lib`, or `export SOCRTL_GHDL_LIBS=/some/folder` (folders or files, `:`-separated; `LIBGNAT_DIR` works too).
     The VHDL worker preloads them before libghdl (`socrtl/frontends/ghdl/runtime.py`), so `LD_LIBRARY_PATH` is not needed.
     Get the file from a machine that has it (`find / -name 'libgnat*' 2>/dev/null`) or unpack a distribution package without installing
     it (`rpm2cpio libgnat-13*.rpm | cpio -idm`, `dpkg-deb -x libgnat-13*.deb out/`). It must be built for this host's glibc or older.
  2. **glibc too old** (doctor says `needs glibc 2.38`; seen on RHEL / Alma 8, glibc 2.28, with the 6.x wheels): copying libgnat or any
     other library cannot fix that, doctor says so even when libgnat is missing too. `install.sh` drops such a wheel and tries the older ones;
     if none fits, use 3 or 4.
  3. **Run ONLY the VHDL worker in a container** (the host then needs no libghdl):
     `export SOCRTL_GHDL_WORKER_CMD="apptainer exec --bind /design03 ghdl-worker.sif /opt/venv/bin/python"` (recipe: `containers/ghdl-worker.def`, untested).
  4. **Run ONLY the VHDL worker on another host** where GHDL works: `export SOCRTL_GHDL_WORKER_CMD="ssh HOST /path/to/HDL_BOX/.tools/venv/bin/python"` and
     `export SOCRTL_WORKER_TMP=/shared/folder` (a folder both hosts see under the same path; the request and answer files go there).
     That Python must import `socrtl` (same HDL_BOX on the share) and the sources must have the same paths on both hosts.
  5. Or compile the VHDL project on a machine where it works and copy `design.db`.
  6. **Run SoC Builder on Windows** (simplest when the Linux host is too old): the Windows pyghdl wheel ships its own GNAT runtime,
     so VHDL works out of the box, and the GUI runs in the local browser (no X11 / tunnel lag). See [Windows](#windows).

  The worker command is used for every VHDL compile and dependency scan; `socbuilder doctor` tests it with a real compile. There is no
  VHDL fallback without GHDL: VHDL is never parsed by hand, so without a working libghdl a VHDL project fails with `frontend 'ghdl'
  unavailable` (and SystemVerilog projects are unaffected).
* **Mixed language: one elaborated design across the boundary.** With a **SystemVerilog top**, Slang first sees each VHDL entity
  as a ports-only declaration (from GHDL's analysis); then GHDL elaborates every VHDL entity that an SV instance uses **at that
  instance's path with its generics** (SV literals such as `32'sd8` are handed over), and the whole VHDL hierarchy (signals,
  processes, sub-entities) is merged under the SV instance: trace, schematic, checks (CONN001-003, ...) and `driver:` search go
  inside the VHDL. With a **VHDL top**, Slang elaborates every SV module that a VHDL instance uses as a top with the instance's
  generics as parameter overrides (integers / booleans) and the result is re-rooted at the VHDL instance's path. When the other
  compiler cannot elaborate one (an entity without architecture, a non-integer generic, a compile error), it stays a BLACKBOX
  (ports only, CONN010) and the build warning `mixed-vhdl-not-elaborated` / `mixed-sv-not-elaborated` says why. A VHDL entity
  under an SV module under a VHDL top (three levels of alternation) is not descended into.
* **VHDL port ranges that follow generics, seen from SystemVerilog.** The SV declaration of a VHDL entity keeps each port
  range as an SV expression over the entity's generics, so Slang sizes every instance's ports with that instance's
  overrides. `std_logic_vector(width-1 downto 0)` becomes `logic [(width - 1):0]`, even when `width` has no default. A
  VHDL function used in a range (`dpg_max(1, dpg_log2c(width))-1 downto 0`) becomes an SV constant function, translated
  from the body GHDL analysed (integers and booleans: variables, `if`, `while` / `for` loops, `exit` / `next`,
  `return`). GHDL evaluates the same functions when it elaborates the entity under each instance. Generics are untyped
  parameters, so `.hold_previous(1'b0)` on a `std_logic` generic works. A port that is an **array of vectors** (lanes,
  `array (natural range <>) of std_logic_vector(5 downto 0)`) is an unpacked array of packed elements,
  `logic [5:0] x_lsbs [(lanes - 1):0]`, so unpacked SV slices connect to it. Its width in the model is all its bits
  (4 lanes x 6 = 24, flagged unpacked). Named constrained array types (`lod_U4p8_x4`), arrays of arrays and
  multi-dimensional arrays keep every dimension: `logic [31:0] x [0:1] [0:3]` (256 bits). A range that cannot be translated (reals, attributes, a non-integer function)
  falls back to its width with the default generics. If that is unknown too, the SV side sees 1 bit, the instance is
  still bound to the entity, GHDL's per-instance elaboration gives the real width, and the warning `mixed-port-width`
  names the port. Such entities do not need `blackbox.modules`; if one is listed there, `blackbox-not-needed` says so.
  The bridge reads only fields that GHDL's field table lists for a node kind, and never examines a null node (libghdl
  ends the process on either; a null node met gives the note `ghdl-null-node` with the code location).
  A function reached through an instantiated VHDL-2008 package has no body of its own, so it is not translated, and
  VHDL-2008 type / function / package generics are not SV parameters. VHDL names are case-insensitive: the
  declaration uses the spellings the SV instances write (`#(.ADDRESS_W(10))`, `.CLK(clk)` for `address_w`, `clk`; the
  most used one if they differ), and those connections reach the VHDL ports. The entity name itself must still be
  written as GHDL gives it (lower case). Demo designs `mixed_generic_ports` (two widths of
  one entity in one build), `mixed_lane_arrays`, `mixed_vhdl2008_funcs` and `mixed_name_case`.
* **Demo designs** (`socrtl/tests/language_corpus/`): `mixed_soc` = SV top (`msoc_top`) with VHDL `uart_tx` / `fifo_sync` / `mux4`, a VHDL package, an SV generate array of 4 lanes and deliberate defects (open VHDL input, 4 bits into an 8-bit VHDL port, an undriven SV net); `mixed_vhdl_led` = VHDL top with a generate of `uart_tx` and an SV module; `vhdl_soc` = pure VHDL (packages, generics, `for` / `if` generate, case process). Try `socrtl compile socrtl/tests/language_corpus/mixed_soc/project.yaml` then `socrtl check`.
* **Editing VHDL**: `add_port` / `remove_port`, `add_signal` / `remove_signal` / `rename_local_signal`, `connect` / `reconnect` /
  `disconnect` (also `bulk_connect` / `bulk_disconnect`, e.g. all copies of a `for generate`) work on VHDL entities and port maps,
  from the Changes tab, the schematic and the connection composer. The anchors come from GHDL (extended locations + its scanner's
  tokens: the port clause and each declaration, the architecture's `begin`, each `p => x` association, every use of a port /
  signal), never from hand-written parsing; the result is re-compiled with GHDL and checked like any SV plan. VHDL is written as
  VHDL: `name : in std_logic_vector(7 downto 0) := (others => '0')` (an input gets a default so existing instances stay legal; a
  missing `library ieee; use ieee.std_logic_1164.all;` / `numeric_std` is added before the entity), `signal s : std_logic;`
  before `begin`, `p => x(3 downto 0)` / `p => '0'` / `p => "0101"` / `p => open` (SV constants such as `8'hA5` are converted).
  Types: std_logic / std_ulogic / bit (width > 1 = the vector), std_logic_vector, std_ulogic_vector, bit_vector, signed,
  unsigned, integer, natural, positive, boolean. Names follow VHDL rules (case-insensitive, reserved words refused). Refused
  with the reason: other types, removing one of `a, b : in ...`, positional or partial associations, an instantiation without a
  port map, `PROMOTE_THROUGH_PORTS` through VHDL, and every other operation on VHDL (generic maps / `set_parameter`, add / remove /
  replace IP, flatten, move, ...). A text edit of a `.vhd` file (`edit_file`, RTL editor) is validated by recompiling with GHDL
  like any other file.
  The RTL editor's go to declaration / find references / rename signal work on VHDL from the same anchors.
* **NOT IMPLEMENTED for VHDL**: `case` generate and `block` statements, configurations, unconstrained / multi-dimensional / record
  ports, partial (individual) port associations, selected signal assignments, expressions beyond names, slices, indexes, constants,
  `&`, type conversions and the operators listed above (they become UNKNOWN sources).

## NOT IMPLEMENTED (rejected with a message, never faked)

Export: boundary actions `KEEP_INTERFACE` / `BLACKBOX_BOUNDARY`; source-template (generate) based export; closure edges for macros, types and configurations; manifest restructuring other than `edit extract-filelist` (merge / flatten / move between filelists, project.yaml sources, conditionals, non-default libraries). VHDL features listed in the VHDL section; filelist options that change parsing beyond the table above (`+libext`/`-y` are supported; `-y` on VHDL is not); interface ports; promotion to output destinations or through generate scopes (a module with other instances on the route needs `shared_tie`); `add-ip` for IPs with include dirs/defines
or two new-source IPs in one plan; same-module `replace-ip` while another instance uses the module;
`remove-ip` of generate/array instances; positional `set-parameter`; flattening modules with logic of their own; conditional (parameter / generate-if) mapping of shared templates. Not in the GUI: stored export plans. Full list: [docs/SOC_BUILDER.md](docs/SOC_BUILDER.md).

## Linux: socbuilder -gui (like Verdi)

SoC Builder runs on the Linux machine itself and opens a **native window** (Qt, not a browser) on your display - ETX,
VNC, `ssh -X`, or an LSF job, exactly like Verdi. Big designs then use the farm's memory (`bs -M ...`) instead of a PC's.

**Install once, into a folder you choose** (`dist/SoCBuilder-<version>-linux-x86_64.tar`, ~330 MB; RHEL / Alma / Rocky 8
and newer). Everything is inside, nothing is installed with root or downloaded:

```sh
tar xf SoCBuilder-<version>-linux-x86_64.tar
sh SoCBuilder-<version>-linux-x86_64/install.sh /folder/you/choose      # ends with: socbuilder doctor --gui
```

**Start:**

```sh
/folder/you/choose/bin/socbuilder -gui                                   # the window; File > Open Project
/folder/you/choose/bin/socbuilder -gui -project /proj/soc/project.yaml   # opens (compiles when needed) that project
bs -os RHEL8 -M 64000 /folder/you/choose/bin/socbuilder -gui -project /proj/soc/project.yaml   # on the farm
/folder/you/choose/bin/socbuilder -batch compile /proj/soc/project.yaml  # no window (LSF jobs, regressions)
```

* **Verdi-style options**: `-gui` = `app`, `-batch` = an ordinary command, and any single-dash word that is an option of
  some command becomes `--word` (`-project`, `-rebuild`, `-force`, `-log=c.log`, `-version`, `-help`); short options
  (`-o DIR`, `-t TITLE`) are unchanged. `app --project P.yaml` is the same as `app P.yaml`.
* **The window** (`socrtl/apps/qtwindow.py`) is its own process on the system's C library, with the bundled Qt 6
  (PySide6) and every library it needs; the server and the compiles keep their own runtime (VHDL keeps working on RHEL 8).
  Closing the window stops SoC Builder. Links to tickets (Jira, Redmine) open in the system browser; downloads and
  *print / PDF* ask where to save. No GPU or OpenGL is assumed (Chromium and
  Qt Quick both draw in software: `QT_QUICK_BACKEND=software`), so remote displays work; a "C" locale is switched to
  C.UTF-8 for the window.
* **What is inside** the install: Python 3.12, the dependencies, GHDL (VHDL), `yowasp-yosys` (bundled in `runtime.tar` so equivalence checks work offline out-of-the-box with no separate Yosys install), Qt 6.9 with Qt WebEngine, and every
  library the window loads except glibc / libstdc++ (X11, xcb, xkbcommon, NSS, fontconfig, freetype, glib, dbus, EGL /
  GL, gbm, ALSA, krb5, ...) plus the DejaVu fonts - taken from Debian 10, which is built on glibc 2.28 like RHEL 8, and
  each one checked to need glibc 2.28 or older (`qt-packages.txt` lists them). `libgbm` comes from AlmaLinux 8
  (Mesa 23) instead, because Qt WebEngine needs `gbm_bo_get_fd_for_plane`, which Debian 10's Mesa 18 lacks. The list is
  computed from the Qt libraries' own dependencies when the release is built (`tools/build_linux.py`), not written by
  hand, and the build stops if any bundled library needs a symbol (function) that no library in the bundle or the
  system's glibc / libstdc++ provides - the check that catches errors like `undefined symbol: gbm_bo_get_fd_for_plane`.
  Only the X11 (xcb) display plugin is shipped; Wayland sessions use it through XWayland.
* **RHEL 8 for the window**: the window needs glibc 2.28 (RHEL 8 or newer); everything without a window (`-batch`,
  `compile`, `check`, ...) also runs on RHEL 7. In LSF use `bs -os RHEL8 ... socbuilder -gui` - with `-os "RHEL7 RHEL8"`
  the job may land on a RHEL 7 host, where `-gui` stops (exit code 6) and says to use `-os RHEL8`.
* **No display** (`DISPLAY` unset): `-gui` stops with exit code 6 and says how to start it (ETX / VNC terminal, `ssh -X`,
  LSF with the display forwarded). The window cannot start (a library missing on an unusual host): exit code 6, and
  `socbuilder doctor --gui` starts Qt offscreen (no display needed), names every library it cannot load and where to
  put a copy (no root). To serve without a window: `socbuilder app --no-window PROJECT` (prints the URL).
* **Updating**: install a newer tar into the same folder; the previous version is kept until the one after.
* Windows / macOS keep the Edge / Chrome app window; `SOCBUILDER_WINDOW=qt` uses the Qt window there too (if PySide6 is
  installed), `SOCBUILDER_WINDOW=browser` prefers a Chromium app window on Linux.

## Remote Linux server (File > Connect to Server)

The design stays on the Linux server; users run only the local app. **File > Connect to Server…** → *Linux server (SSH)*:
type the **server**, optionally the **user**, and the **project** (`/proj/my_soc/project.yaml`, the path on the server), then
**Connect**. The app starts SoC Builder on the server over SSH, forwards a local port to it and switches this window to the
remote design (progress shown meanwhile: the first open compiles the design there, into the server user's
`~/.cache/socbuilder`; later opens reuse it). The server side stops when you disconnect, close the app, or the network drops.

**Nothing has to be installed on the server** (like VS Code's remote server). On the first connection the app copies SoC
Builder into your home there, over the same SSH login (no root, no internet needed on the server):

* `~/.socbuilder-server/rt-<id>/` - the **runtime**: a self-contained Python 3.12 for Linux with SoC Builder's dependencies
  (pyslang, pydantic, FastAPI, ...), GHDL (libghdl + its GNAT runtime) for VHDL, `yowasp-yosys` for offline equivalence checks, and its **own C runtime** (glibc 2.41,
  libgcc_s, libstdc++ from Debian 13): Python is started through that glibc's loader, so nothing of the server's system
  libraries is used and the server's glibc version does not matter (it is never changed; if that loader cannot run on a
  server, the server's own glibc is used instead). ~60 MB to copy, ~350 MB unpacked; copied **once**, reused until the
  dependencies change.
* `~/.socbuilder-server/code-<id>/` - **this app's own version** of SoC Builder and its GUI (~3 MB), copied again only after
  an update of the local app, so the server always runs exactly the local version. Older copies are removed (the last 3
  versions / 2 runtimes are kept).

The dialog shows each step (checking the server, copying with a percentage, installing, starting, compiling). The runtime
comes from the release zip (`server/socbuilder-server-runtime-linux-x86_64.tar`); without it the app builds it once on
this computer (downloads ~70 MB; or set `SOCBUILDER_SERVER_RUNTIME` to that file). *Advanced*: **Folder on the server**
(another place than `~/.socbuilder-server`, e.g. a project disk when the home is small—free disk space is checked on this target folder `$B`, not `$HOME`) and **Installed SoC Builder** (use
an existing install there instead: its command, full path, or an LSF/grid wrapper such as `bs -os RHEL8 -M 64000 -R "rusage[mem=64000]" socbuilder`). For large SoCs or NFS/SMB projects, set `SOCBUILDER_COMPILE_TIMEOUT` (compile worker timeout in seconds, default `900`) and `SOCBUILDER_DB` (override the DB path, honored by both CLI and `socbuilder app`). To remove it from a server: delete that folder.

Once per user / server (the dialog says so if missing):

* **SSH key login** (a password cannot be typed in the app): `ssh-keygen -t rsa -b 4096` (an RSA key works with old and new
  servers), then `ssh-copy-id user@server` (Windows PowerShell:
  `type $env:USERPROFILE\.ssh\id_rsa.pub | ssh user@server "cat >> ~/.ssh/authorized_keys"`). On refusal the message says
  how to fix it. New host keys are accepted on first use. Older servers that only offer `ssh-rsa` (OpenSSH 5 / 6, e.g.
  RHEL 6 / 7) are accepted: the app allows `ssh-rsa` for its own connections (`HostKeyAlgorithms=+ssh-rsa`,
  `PubkeyAcceptedKeyTypes=+ssh-rsa`), which current clients such as Windows 11's OpenSSH disable by default. Needs `ssh` on PATH (built into Windows 10/11).
* The server: **any x86_64 Linux** (RHEL / Alma / Rocky 7, 8, 9, ...; Linux kernel 3.2 or newer - **not RHEL / CentOS 6**
  (kernel 2.6.32): the SystemVerilog compiler needs glibc 2.27+, which cannot run there in any form; the app says so after
  its first check) with ~400 MB free in the
  chosen folder, any login shell (sh, bash, csh, tcsh, zsh). Nothing else: no Python, GHDL, glibc version or package is
  needed there, and nothing outside that folder is touched.

What the app runs: `ssh -o BatchMode=yes user@server sh -s` (checks and installs, the script on stdin), `... "mkdir -p
~/.socbuilder-server/tmp && cat > ~/.socbuilder-server/tmp/<file>"` (copies), then `ssh -o BatchMode=yes -L
<local>:127.0.0.1:<port> user@server ~/.socbuilder-server/code-<id>/socbuilder-<rt> app PROJECT --no-window --port <port>
--exit-on-stdin-close` (`<port>` random; another one is tried if it is busy). `--exit-on-stdin-close` stops the server when the
SSH session ends; the server listens on 127.0.0.1 of the server only.

* **By URL**: a server you can already reach (a tunnel opened in a terminal, VS Code port forwarding, a reachable host).
  *Check* shows its version, project and top; a version different from the local one is flagged.
* A **remote: server** badge in the menu bar has **← back to local**. The dialog lists open connections (Open / Disconnect)
  and recent servers / projects (stored in the browser).
* Starting ssh and probing URLs are refused (403) for any browser not on this machine.

## Recipes: replay saved changes on a new design delivery

A **recipe** is a list of steps; each step is the semantic operations of one change set (connect, move_instances,
add_port, bulk_connect, ...), never a text patch. Make a restructuring once, save it, and replay it each time a new version of
the original design is delivered: every step is re-planned on the CURRENT design, validated in a temporary copy like any edit,
and applied only when it validates - so it survives unrelated changes in the new delivery.

Every recipe lives in `recipes/` next to project.yaml: design recipes in **`recipes/rtl/`**, IO Studio recipes in
**`recipes/io/`**. Recipes saved by older versions directly in `recipes/` are still found (marked *recipes/* in the panel);
*Move to recipes/rtl/* in the panel or `socbuilder recipe migrate` moves them.

```yaml
# recipes/rtl/hook_dft.yaml (next to project.yaml; reviewable, versionable)
name: hook_dft
description: scan_mode to the GPU
auto_apply: true                             # optional: 'socbuilder recipe run hook_dft' applies without --yes
variables: {SRC: soc_top.scan_mode}          # defaults; ${SRC} in any string of the operations, overridable per run
steps:
  - title: connect scan_mode
    operations:
      - {operation: connect, source: "${SRC}", destination: soc_top.u_cluster.u_accel.u_gpu.scan_mode, strategy: PROMOTE_THROUGH_PORTS}
```

* **Save**: GUI **Recipes** panel (activity bar) → *New recipe from History…* (tick applied changes, oldest first: one step each),
  or *Save as recipe…* in the Change set (the queued operations as one step); CLI `socbuilder recipe save NAME changes/<id> ...`.
  Edit the YAML afterwards to turn fixed names into `${VARIABLES}`.
* **The Recipes panel lists every recipe** of `recipes/`: *Design recipes* and *IO recipes* (module, cell decisions, actions
  replayed by regex, the file; *Preview in IO Studio…* opens IO Studio on its module, Recipe tab). Each recipe shows its steps
  in words **and the recipe file as it is** (*Recipe file*, with *copy*); CLI `recipe show NAME --text`.
* **Edit a recipe**: *Edit* on the *Recipe file* (Recipes panel, design and IO recipes; IO Studio → Recipe) opens the YAML
  in an editor; *Save* (Ctrl+S) checks it first - an invalid recipe (bad YAML, unknown operation or field, an IO recipe
  without `kind: io`, ...) is refused with the reason and nothing is written; comments and layout are kept as you wrote
  them; a different `name:` renames the recipe (refused when that name exists). CLI `socbuilder recipe edit NAME --from FILE`.
  A recipe opened from another folder is not edited here (copy it into the project first).
* **Replay**: open the recipe in the panel (its steps, the operations of each, the variables - required ones must be filled)
  → *Dry run* (plans and validates the first step, writes nothing; later steps need the earlier ones applied) or *Run (apply)*:
  each validated step is applied and the design rebuilt before the next; the run ends with a Build & Check checkpoint.
  CLI `socbuilder recipe run NAME --yes`.
* **Auto-apply for next runs**: `socbuilder recipe set NAME --auto-apply` (or `recipe save ... --auto-apply`, or the
  *auto-apply on later runs* checkbox in the panel) stores `auto_apply: true` in the recipe file; from then on
  `socbuilder recipe run NAME` applies each validated step without `--yes` (it says so; `--dry-run` only checks for one run;
  `--no-auto-apply` switches it back). The GUI always offers *Dry run* and *Run (apply)*. List and panel show *auto-apply*.
* **Recipes from another folder** (a team folder, another project): GUI **Open recipe file…** - type / paste the path of a
  .yaml (or a folder to browse), or browse from the project folder (folders and .yaml files; recipes show their name and
  steps), recent files are offered. The opened file can be dry-run / run from where it is, or **Copy into project**
  (`recipes/rtl/`, as it is; replacing a recipe of the same name asks first). CLI: a file path works wherever a recipe NAME does
  (`recipe show / run ../team/recipes/hook.yaml`), `recipe import FILE` copies it. These are files on the machine running
  SoC Builder (the server when connected to one), so this is answered only for a browser on that machine (or through the
  SSH tunnel of Connect to Server).
* **Per-step status**: APPLIED, VALIDATED (dry run), ALREADY_DONE (the engine says the result is already there, e.g. "already
  exists" - skipped), REJECTED (the plan is refused on this design; the reason says what changed), FAILED (validation failed),
  ERROR (cannot be planned), SKIPPED (after a stop). A refused / failing step stops the run unless *continue on error*.
* **Fix and continue**: *→ Change set* puts a step's operations into the Change set to adjust and apply by hand; then
  *continue from step N* / *skip it* (or `--from-step N`). Every applied step is an ordinary change set: History, Revert.
* **The run is recorded in the recipe file**: after a run that applied steps, a marked comment block at the end of the
  recipe (`# >>> last run ...` / `# <<< last run`) says when it ran, each step's status and change set, and the files each
  step edited with +/- lines. Comments only: a replay ignores it, each run replaces it (a recipe file of another folder is
  not written). Each applied step's change set also gets `origin.json` (recipe, step, title), so review reports name it.
* A replay proves structure and connectivity like every edit, NOT functional equivalence.

## Review reports: every change for DV and reviewers

**One change report** = one folder, one page: everything that changed in the design's files since the **baseline** (the
first build in the database; or any kept snapshot) **and** the change record (ECR: why / who / when), for designers, DV
and reviewers. GUI: **Changes & snapshots** panel > *Changes…* > *Change report* (or *Write the change report* on the
*By ECR* tab), or *Change report…* after a recipe run; CLI `socbuilder review [-t TITLE] [--since SNAPSHOT] [--ref ...]`
or `socbuilder ecr --write`.

```
<project>/reports/changes/changes_<title, ECR or files>_<YYYY-MM-DD_HHMM>/   (never overwritten: _2, _3, ...)
  README.txt      what it is, what to open first, the files
  report.html     ONE self-contained page (offline, print = PDF), in this order:
                    Summary        cards: files changed (+/- lines), change sets applied / reverted, ECRs, applied
                                   without an ECR (red), files edited outside SoC Builder (orange), modules equivalent
                    By ECR         per ECR: change sets, files (linked to their diff), who, first / last; + outside edits
                    Change log     every change set applied through SoC Builder in the project, oldest first (also older
                                   and reverted ones, struck through): when, ECR, what, reason, who, validated, files
                    Files & diffs  each changed file, side-by-side / unified, each change labelled with its ECR
                    Design structure, Equivalence, Notes
                  a sticky bar links the sections, switches side-by-side / unified, prints, and has the ECR filter:
                  click one or more ECR chips (no ECR, outside SoC Builder) to show only their rows and diffs;
                  report.html?ecr=ECR0001 opens it filtered. Each section is a panel; tables leave out columns that
                  are empty in every row; each file's diff is a box with its path, status and +/- lines
  changes.patch   unified diff baseline -> now (git apply); '#' comment lines say where each change came from
  before/ after/  only the changed files: vimdiff before/FILE after/FILE, git diff --no-index before after
  change-log.csv  the change log for spreadsheets
  report.yaml     all of it for scripts (files, by_ref, record: counts / by_ref / change_log, structure, equivalence)
```

* **Every file says where its changes came from**: *by SoC Builder* = an applied change set (Change set panel,
  schematic, RTL editor, CLI `edit` + `apply`, a recipe step: named with its step), validated by recompiling the design (or
  applied with a recorded override); *outside SoC Builder* = another editor, a script, a new delivery: not validated by
  SoC Builder. A file can have both, in order (e.g. a recipe step, then a fix by hand).
* **Changes by SoC Builder always have their diff** (from the change set's backup and patch). A file edited **outside**
  needs its earlier text: from a change set's backup, the project's **git** history, or the copies kept with
  `review: {keep_sources: true}` in project.yaml (`<database>.sources/`, one compressed copy per distinct file content: the
  first build stores the RTL once, later builds only new versions; `snapshots clean` removes copies no snapshot uses).
  Without one, the file is listed as changed with its current text only (*no earlier copy*).
* Where: `review.reports_dir` of project.yaml, else `reports/changes/` next to project.yaml; `-o DIR` (GUI: a folder outside
  the project only from this machine). REST: `POST /api/review` (`since`, `title`, `out`, `structure`, `equiv`, `ref`) and
  `POST /api/ecr/report` (`ref`; the same report), `GET /api/review/reports` (earlier ones, also the older
  `reports/review/` ones), `GET /api/review/page` (`folder`: its report.html). Each report is logged in `logs/socbuilder.log`.
* The structure part compares the baseline build with the last build (edits after the last build are in the file diffs
  only); `--no-structure` leaves it out on big designs. `--equiv` (GUI: *also check the equivalence*) adds the
  [equivalence check](#equivalence-check-of-the-changed-modules) of the changed modules. Nothing in the project is changed.
* Each change *by SoC Builder* carries its [ECR number](#traceability-ecr--rfq-numbers-of-every-change) (or *no ECR* and
  the reason); the report has a *By request (ECR)* table, and `--ref ECR0001` (GUI: *Only ECR*) writes a report of that
  ECR's changes only (folder `all-changes_ecr0001_<date_time>`), e.g. for the DV of one request.

## Traceability: ECR / RFQ numbers of every change

Every apply - the GUI's *Apply to RTL files*, `socbuilder apply`, `POST /api/edit/apply`, each step of a recipe run -
records the request it implements: one or more numbers as in Jira, Redmine or SPO (`ECR0001`, `RFQ0012`), or, when
there is none, the designer's reason (e.g. *lint cleanup*), and who applied it. They are stored with the change set
(`changes/<id>/applied.json`, `trace`), which is the unit of traceability: History shows them, the review report tags
each change with them, recipes carry them. project.yaml:

```yaml
trace:
  required: true                       # an apply needs an ECR number, or a reason (refused otherwise, nothing written)
  pattern: "^(ECR|RFQ)\\d{4}$"          # how a request number looks (this is the default): a typo like ECR001 is refused
  links:                               # optional: numbers become links; per prefix
    ECR: https://jira.example.com/browse/{id}             # {id} = the whole number: ECR0001
    RM: http://masl002.eda.renesas.com/issues/{n}         # {n} = what follows the prefix: RM304108 -> issues/304108
```

**An ECR is shown by its number and points to its ticket**: give the ticket's link with the number - the GUI's
*Link* field next to *ECR*, or `ECR0001=http://masl002.eda.renesas.com/issues/304108` (also `[ECR0001](http://...)`,
or the link right after the number) in `--ref`, REST `refs` and a recipe's `refs:`. Everywhere it reads **ECR0001**
and opens that ticket (Redmine, Jira, SPO: any URL). Given once, the link is used for every change of that ECR; a
recipe saved from such changes keeps `ECR0001=<link>`. Without a link of its own, an ECR uses the `links` template of
its prefix, else it is plain text.

A reference can also be another number (`RM304108` for a links prefix the pattern says nothing about) or just a
ticket link (accepted with or without `links`). A pasted link that matches a `links` template is recorded in its short form (`RM304108`); any other is kept as
the URL (shown short, e.g. `masl002/304108`, and clickable). `links` only makes numbers clickable: SoC Builder never
contacts the tracker, and a wrong URL breaks nothing.

* **GUI**: the apply box asks for the *ECR* (the last one typed is proposed again) and, without one, a *Reason (no
  ECR)*; with `required: true` Apply stays disabled until one of them is given. History shows each change's ECR tags and
  author; **ECR…** corrects a wrong or missing number later - recorded as an amendment (`trace-amend.json`: who, when),
  the change set itself is never rewritten. A recipe run has the same fields (they replace the recipe's own `refs:`).
* **Recipes**: `refs: ECR0001` (and `reason:`) at the top of a recipe applies to every step, or per step; the run
  checks every step up front, so a missing ECR stops it before anything is applied. The last-run block in the recipe
  file names each step's ECR.
* **Changes** (*Changes & snapshots* > **Changes…**, or the overview's *Changes* tile): one box with three tabs -
  **By ECR** (why / who / when, in the app), **Change report** (writes the ONE report: change log + diffs + structure +
  equivalence, see [review reports](#review-reports-every-change-for-dv-and-reviewers)) and **Equivalence**. An
  **ECR filter** (type `ECR0001, ECR0002`, or click the ECR chips; `(no ECR)` = the changes applied without one) is shared
  by both; **Report…** on an ECR row goes to the report of only that ECR. `--ref` / `ref` accept the same list
  (`socbuilder ecr --ref 'ECR0001,ECR0002'`, `socbuilder review --ref ...`); a filtered report gets its own folder
  (`changes_ecr0001-..._<date>`), never replacing another.
* **Change record** (*Changes* > *By ECR*, `socbuilder ecr`, `GET /api/ecr`): derived from the change sets each time, so
  it cannot drift from what was applied - per ECR the change sets, files, authors and dates; the changes without an ECR in
  red; the log of every change set (reverted ones struck through). *Write the change report* / `socbuilder ecr --write` /
  `POST /api/ecr/report` write it as part of the one change report (report.html + change-log.csv; there is no separate
  change-record file any more). `POST /api/ecr/amend` (`plan_id`, `refs`, `reason`) = **ECR…**.
* **Design overview**: a *Changes* tile (applied change sets, ECRs, how many without one; click = the change record)
  and an *ECR* column in the module table (the ECRs of the changes applied to each module's file).
* Edits made **outside SoC Builder** (another editor, a new delivery) cannot carry an ECR: the change report lists them
  as *outside SoC Builder* (filter chip *outside SoC Builder*); the change log covers changes applied by SoC Builder.

## Equivalence check of the changed modules

Proves that each module whose RTL changed since the **previous build** (what the last change did; `--since baseline`:
since the first build; or `--since` a kept snapshot) behaves the same as before, for all inputs. Inside a change report
(`review --equiv`) it compares with the report's own baseline, so the report's diffs and its equivalence cover the same
changes. GUI: the **Equivalence** button next to *Build & Check* (toolbar; also *Build* menu), or **Changes & snapshots**
panel > *Check equivalence…* (a *Scope*: the whole design or an
instance path); CLI `socbuilder equiv [--scope soc_top.u_cluster]`; REST `POST /api/equiv` (`scope`, `since`, `depth`).

* **Only the changed modules are compared**, each on its own: its sub-instances are **black boxes** (ports only), so a
  changed child gets its own check and an unchanged subtree costs nothing. A module is changed when its text changed
  (VHDL: its entity's or an architecture's file); when a package or include file changed, every module in the scope is
  compared. One check per distinct parameter set of its instances (up to 4).
* **SystemVerilog / Verilog**: read by `read_slang` (the slang parser SoC Builder uses) with the children black-boxed;
  their ports come from a stub written from the elaborated design (per-instance widths, chosen by the instance's
  parameters). **VHDL**: GHDL's synthesizer (in the bundled libghdl) writes the entity as a Verilog netlist (with the
  project's `compiler: ghdl` std / options); GHDL's generated net names are hidden so only real names are paired. Mixed
  designs work: the language of a black box does not matter.
* **The proof**: Yosys `equiv_make` / `equiv_simple` / `equiv_induct` (`--depth` clock cycles, default 8) on
  `yowasp-yosys` (Yosys as WebAssembly, bundled in both the Windows installer and the Linux installer's `runtime.tar` so it works offline out-of-the-box without a separate Yosys install; for source installs: `pip install yowasp-yosys` / the `equiv` extra).
  The two designs are copied into a local temporary folder first (Yosys cannot read network shares).
* **Verdicts** (never guessed): **EQUIVALENT** = every output, register and black-box input with the same name is proven
  equal; **NOT PROVEN** = the listed signals could not be proven equal: a real difference, or a change the check cannot
  see through (renamed / re-encoded registers; a sub-instance whose ports changed); **INTERFACE CHANGED** = the module's
  ports differ (listed; what a connect / add port does); **NOT CHECKED** = with the reason (no earlier copy of the file -
  see review reports, an interface / unpacked port on a black box, GHDL or slang refused it, added / removed module).
* Needs the design built from what is on disk (*Build & Check* first) and the earlier text of the changed files, like
  [review reports](#review-reports-every-change-for-dv-and-reviewers) (change sets, git, `review.keep_sources`).
* Result: `reports/equiv/equiv_<design or instance>_<YYYY-MM-DD_HHMM>/` with `README.txt`, `equiv.yaml` and `logs/` (each
  module's Yosys script, log and black-box stubs). Logged in `logs/socbuilder.log`.
* It proves the RTL before and after are the same; it is not a sign-off LEC of a netlist, and VHDL must synthesize with GHDL.

## IO Studio: .io definitions per module

One `.io` file describes the IO of one module (`!` title line naming the columns, one record per `PORT`, space-separated
fields). IO Studio builds and maintains it from the **elaborated design**, **rulesets** and an existing `.io`; it is a
separate, project-independent engine (`socrtl/iostudio/`) used by the GUI, the CLI (`socbuilder io ...`) and REST
(`/api/io/*`). Open it from an instance: Properties > **IO Studio**, the schematic node menu, or Design > IO Studio.

* **Nothing is guessed.** Generation fills `ATTR` (from the port direction) and `PORT` (bus ranges exactly as declared:
  `sig`, `sig[0]`, `sig[0:0]`, `bus[145:39]` stay as written) and what the rules say; every other cell is *unresolved*.
  `CLOCK`, `NET`, `ISO`, ... are never derived from a name (only `ATTR` of a clock port: `INCLK` / `OUTCLK`, see below). Export refuses while a cell is empty: writing `-` is an explicit
  action (*Fill empty* / *All empty → '-'*, `io fill`).
* **Every cell shows where it comes from**: rtl / loaded / rule (`ruleset:rule`) / connectivity / user, and its status: ok,
  *proposed* (review it), unresolved, conflict (rules of the same level disagree: pick one). Priority: your edit > instance >
  module / boundary > project > baseline rules. A loaded or edited value is never replaced by a rule; a disagreeing rule adds a
  note.
* **Open an existing .io**: kept byte-exact - unchanged records are written back as the original lines with their comments
  and order; only edited records are reformatted in place. *Compare* lists RTL vs .io vs edits: added, removed (orphan),
  rename? (same direction and width, similar name: a suggestion, never applied by itself), direction conflict, range / bit
  coverage (every bit exactly once, inside the declared range; slices such as `bus[145:39]` + `bus[38:0]` are fine), instance
  columns. Each item is accepted or kept.
* **Several instances** of the module: instance columns `NET_<suffix>`, `CONNECT_<suffix>` (the suffix is the instance name,
  or more of its path when names repeat, e.g. generate loops; rename it as an alias).
* **Structure** (Hierarchy tab, `io structure` / `io level`): the levels around the module, from its parent outward, each
  *none*, *ordinary*, *repeated*, *multi*, *layout* or *custom* (annotations; the RTL is not changed; by default the parent is the
  ordinary boundary). **From the RTL**: the real parents, plus **virtual levels** inserted anywhere for what is not in the RTL
  yet (a wrapper, a repeated group). **Fully virtual**: a structure of your own; only the ports come from the RTL. A repeated
  level lists its copies (`g0 g1 g2 g3`, or `4:g`): its columns are `HINET_<copy>` / `HICONNECT_<copy>` / `HIUPTO_<copy>`
  (a level without copy names: `HINET_<its name>`). **HI\* columns are used as far as they go**: once a repeated IO
  boundary is seen (the first boundary counts), the next IO boundaries of any kind get HINET, then HIHINET - no second
  repeated level is needed (ordinary → repeated → ordinary = NET, HINET, HIHINET); before any repeated one and beyond
  HIHINET: the TOP list. A **multi** level (an IO boundary with several instances that is *not* repeated) lists its
  instance names (`grp0 grp1`, `2:grp`): they multiply the module's instance columns - `NET_grp0` / `CONNECT_grp0`, ... (with
  several module instances `NET_<grp>_<instance>`) - instead of HI* per copy; it does not start the HI* columns. The module itself: one
  instance = `NET` / `CONNECT`, several (its real instances, copies of it, or virtual names) = `NET_<instance>`; values are
  kept when the structure changes. **Signal reach**: set how far a signal / group goes (level 1, 2, ...; or its reach in
  the RTL): UPTO / HIUPTO follow, HI* of boundaries not reached become `-`, TOP records beyond HIHINET, then a panel
  fills the columns that reach needs. One reach level per IO boundary of the applied structure (unapplied edits are flagged,
  with *Apply structure*); the signal list has the Table's filters plus a reach filter; the schematic numbers the boundaries,
  counts the signals inside each, draws the selected signals' reach and picks a level on click. A schematic shows the nested boundaries, the copies and which columns
  describe each one (NET / HINET / HIHINET / TOP list).
* **Virtual system** (*Design → Virtual Design Studio…*): several instances - **of any modules, anywhere in the design** - placed
  in a virtual hierarchy of your own (`+ level`, `+ outer level`, move an instance to another level; a repeated level's
  copies typed as `g0 g1 g2` or `4:g`; a *multi* level - several instances, not repeated - its instance names as
  `grp0 grp1` or `2:grp`, as in IO Studio). **IO boundaries** there: the level that directly holds an instance (its first
  hierarchy level), and every *layout*, *repeated* and *multi* level (drawn solid); the other levels are hierarchy only (dashed). The RTL is not changed. The **connections between them are those of the real design** (each port traced
  outward; a member met at any level, also one that contains another). The panel checks the tree as you edit it: each
  instance's chain of levels, the modules, the connections kept (pair, number of signals, the lowest level holding both).
  **Build IO** makes **one IO Studio working state per module**: its structure = its chain of virtual levels (fully
  virtual mode, one `NET_<instance>` per instance), and for each signal that meets another member the lowest level holding
  both gives its **reach** (UPTO / HIUPTO, `-` for HI* of boundaries not reached, TOP records beyond HIHINET - as *Set
  reach* does), **NET / HINET / HIHINET = the RTL net name**, CONNECT `-`; open outputs `FLT`, tied inputs their value - all
  *proposed* for review, with the reason. Signals that meet only instances **outside** the system keep the current approach:
  the RTL net is proposed, the reach is yours. Instances of one module must sit in **identically shaped chains** (one .io
  has one structure): otherwise that module is refused with the reason. Tick the modules to build (one at a time, or all); *Build IO (preview)* writes nothing; *Build IO* saves the virtual
  system first, and an existing working state is replaced only after you confirm; then *Open in IO Studio* to review,
  validate and export - **← Virtual system** there goes back to it as you left it (the work in progress is also kept in
  the browser until you start a new one). Stored in
  `io/<name>.vsys.yaml`; CLI `socbuilder io vsys`.
  **Generate SV wrappers…** writes REAL SystemVerilog from the same structure: one module per virtual level (`<system>_<level>`,
  files in `out/out_<system>_rtl_<time>/rtl/` with `rtl.f`) that instantiates its instances and its child levels. *Add to the project* copies them to `rtl/vsys_<system>/`. Signals directly connected in the real design
  share one wire, declared in the lowest level holding both ends and passed through the ports of the levels below it; inputs
  nobody inside drives, outputs and signals that also meet instances outside the system become ports (`<instance>_<port>`) of every
  level up to the root; tied inputs keep their constant, open ports stay open. The files and their listing in project.yaml are ONE
  change set (`create_file` + `add_sources`) validated by a recompile, then applied like any edit (*Add to the project*, History,
  revert). REST `POST /api/io/vsys/{name}/wrappers` (`plan`, `prefix`, `directory`, `expose_outputs`; without `plan` it only returns
  the text); CLI `socbuilder io vsys NAME --wrappers [--dry-run] [--prefix P] [--directory D] [--out DIR]`. Refused with the reason:
  an instance that contains another one of the system, interface ports, a module name that already exists. Connections through
  logic and slices of a bus are not merged (both ports are exposed, with a warning). Tested on SystemVerilog only.
* **Clocks**: a clock port (name with `clk` / `clock` as a word, not `clk_en` / `clk_sel` / ...) gets `ATTR` `INCLK` /
  `OUTCLK` (baseline ruleset; a project rule outranks it).
* **Table tools**: header filters (▾: tick several values of a column), **connected to** (a regex on the instances a port
  meets, in the parent or at any level), filter records by a port regex, direction, or their **connection in the real design** (to other
  instances, to the parent's port, tied, open, floating, undriven input, unused output, part of the bits, through logic -
  and **through every level outward**: meets instances further up, reaches a top-level pin, open / tied further up; click a
  port's connections for its trace level by level);
  select records and set **one or more columns at once** from a value or a template (`{name}`, `{msb}`, `{width}`,
  `{suffix}`, `{net}`, `{top_pin}`, regex groups `{1}` ...).
* **Connections**: *Propose connectivity* traces each port outward through the elaborated
  connections and proposes `NET` / `CONNECT` / `UPTO` and, at the HI* levels (the IO boundaries after a repeated one is
  seen), `HINET` / `HIUPTO` and `HIHINET` - all marked *proposed* with the reason. A crossing beyond that becomes one record per boundary per signal /
  instance in the **TOP manual-support list** (CSV / Markdown: MODULE, PORT, INSTANCE_PATH, SOURCE_NET, IO_BOUNDARY,
  BOUNDARY_LEVEL, DESTINATION_HIERARCHY, DESTINATION_NET, REQUIRED_CONNECTION, REASON, TOP_ACTION_STATUS). There is no
  HIHIHINET.
* **Rules** (`socrtl/iostudio/rulesets/`): YAML, strictly checked (an unknown key is an error). `baseline.yaml` (ATTR from the
  direction, allowed values, FLT not on inputs, constant widths, ...) is always loaded; examples in `rulesets/examples/`; add
  your own file (`--ruleset`, Rules tab). Actions: `set_if_empty`, `propose`, `derive`, `map`, `override` (needs a reason) and
  checks `allowed`, `forbid`, `required`, `check: constant_width`, `unverified`.
* **Validation** in six layers: syntax & cells, RTL coverage, column grammar, hierarchy & instances, TOP handoff, official
  checkers. Columns whose rule source is not available here (ISO, DFTWrap, ASYNR, COMM) and the official IO / IFCHK / TOP
  checkers are reported **Unverified** - never counted as passed.
* **Files**: working state `io/<module>.iostate.json` (a draft); export default `io/<module>.io` (diff first, an existing file
  needs the overwrite confirmed); IO recipes `recipes/io/<name>.yaml` (rulesets, columns, boundaries, suffixes, cell values -
  never RTL facts), re-applied to a new delivery as a preview: applied / already so / **stale** (a port or column that no
  longer exists: not applied). **Regexes are replayed**: a bulk set or a reach applied to *every* port a port regex (+
  direction) selects, and a column fill, are stored as `operations` (`{op: bulk, match: ^data, columns: [WLEN], template:
  "{width}"}`) and re-run by the regex on the next delivery - new ports that match get the same treatment; the panel says
  whether a selection is recorded by the regex or as cell values. The preview shows the recipe file as it is next to the
  per-decision result.
* **Guides** (also in the app: **Help** menu, and the *Guide* button / Rules tab in IO Studio; index in
  [docs/IO_STUDIO.md](docs/IO_STUDIO.md)): [IO Studio guide](socrtl/iostudio/docs/IO_STUDIO_GUIDE.md) (step by step, GUI and
  CLI), [Writing rulesets](socrtl/iostudio/docs/RULESET_FORMAT.md) (the YAML of your own rules: keys, conditions, actions,
  priority, a complete example), [Renesas IO rules](socrtl/iostudio/docs/RENESAS_IO_RULES.md) (the column rules this
  follows). Examples in `socrtl/iostudio/examples/`. **NOT IMPLEMENTED**: the official checkers themselves, ISO / DFTWrap / ASYNR grammar (their rule
  files are not available), Excel import.

## Releases

Versions `YYYY.MM.NN` (year, month, release number) (`socbuilder --version`, the GUI title bar, `GET /api/health`; the wheel uses the PEP 440 form
`2026.12.4`). `python tools/release.py` checks the version, `pyproject.toml`, the built GUI and the `CHANGELOG.md` entry, then writes
`dist/socbuilder-<version>.zip` (+ `.sha256`; with the Linux server runtime in `server/`, `--no-server-runtime` to leave it out)
and the wheel; `--set YYYY.MM.DD` bumps the version, `--no-wheel` skips the wheel. On Windows it also runs
`tools/build_windows.py` (`--no-windows` to skip): `dist/SoCBuilder-Setup-<version>.exe` (+ `.sha256`, Inno Setup, per-user, a
fixed AppId so a newer Setup updates in place) and `dist/SoCBuilder-<version>-portable.zip`, built in
`%TEMP%\socbuilder-build-windows` from python-build-standalone (checksum-verified), the socrtl wheel with `[api,vhdl,equiv]` and the GHDL
`win_amd64` wheel (the build fails if libghdl does not load); needs internet on the build machine only. It also runs
`tools/build_linux.py` (`--no-linux` to skip): `dist/SoCBuilder-<version>-linux-x86_64.tar` (+ `.sha256`), see
[Linux: socbuilder -gui](#linux-socbuilder--gui-like-verdi).

**How to build `dist/`** (on Windows, from this folder, in the Python environment that has SoC Builder installed):

```sh
bash gui/build.sh                          # 1. only when the GUI sources (gui/src) changed: rebuild the GUI (needs Node.js)
python tools/release.py --set 2026.12.18   # 2. a new version: bump it, then add "## 2026.12.18" at the top of CHANGELOG.md
python tools/release.py --no-wheel         # 3. build everything into dist/ (~20 min)
```

| Output in `dist/` | For |
|---|---|
| `SoCBuilder-Setup-<version>.exe` (+ `.sha256`) | PC install |
| `SoCBuilder-<version>-portable.zip` | PC, no install |
| `SoCBuilder-<version>-linux-x86_64.tar` (+ `.sha256`) | Linux install (`install.sh`) |
| `socbuilder-<version>.zip` (+ `.sha256`) | developer / source zip |

`--no-windows` / `--no-linux` skip a platform. The first build needs internet (Python, PySide6, the Debian libraries,
~600 MB); the downloads are cached in `dist/server/` and `dist/linux-cache/` - keep them, later builds reuse them. Then
delete the older versions in `dist/` and copy the new files where users install from (the shared drive).

Nothing that can be generated is committed (`.gitignore`): `dist/` (releases and the download caches `dist/server/`,
`dist/linux-cache/`), `build/`, `*.egg-info/`, `__pycache__/`, test output, `.socrtl/`, and what SoC Builder writes next to
a project (`db/`, `reports/`, `logs/`, `changes/`, databases, `*.log`). Committed: the sources, the docs (all `.md`) and the built
GUI (`socrtl/apps/api/static/`: the developer install runs from a checkout without Node.js). Publish releases by copying
the files from `dist/` (GitHub refuses files over 100 MB in git).

## Tests

```bash
python -m pytest -q              # ~10 min; REST/IP/acceptance tests need the [api] extra (install.sh adds it)
```
Some tests skip on old SQLite (< 3.35, e.g. RHEL 8). Browser tests: `gui/e2e` (Playwright, system
Edge/Chrome; the environment variables are listed in `gui/playwright.config.ts`).

## Layout (`socrtl/` is the Python package; `pyproject.toml` is at the repo root)

| Path | Role | Status |
|---|---|---|
| `services/project_service` | YAML manifest + JSON Schema, `.f` filelists, defines, includes, top, params; `workspace.py` (Explorer listing, new folder / file outside the build) | done |
| `frontends/base` | `HdlFrontend` ABC, request DTO, plain-data export DTOs | done |
| `frontends/slang` | Slang adapter, the **only** module importing `pyslang` | done |
| `frontends/ghdl` | GHDL adapter (libghdl), the **only** module importing `pyGHDL`; VHDL hierarchy, connectivity, VHDL elaborated at SV instance paths (`graft`), black-box stubs for Slang; `runtime.py` preloads the GNAT runtime (`SOCRTL_GHDL_LIBS`) | done (see VHDL section) |
| `model/schema` | Pydantic entities, enums, deterministic ID helpers | done |
| `model/normalizer` | raw export -> `DesignModel` (IDs, regions, origin policy, integrity) | done |
| `model/persistence` | SQLite schema, immutable snapshot store | done |
| `model/connectivity` | endpoints, range-based edges, summaries; hierarchical + resolved layers | done |
| `source/source_map` | object -> RTL text, edit-eligibility policy | done |
| `source/patch_engine` | byte-exact edits, new files, unified diff, patch replay (no HDL knowledge) | done |
| `services/compilation_service` | orchestration, in-process or isolated subprocess worker | done |
| `workers/compile_worker` | worker entry point (subprocess / container / other host: `SOCRTL_GHDL_WORKER_CMD`, `SOCRTL_WORKER_TMP`) | done |
| `services/doctor.py` | `socbuilder doctor`: installation checks with a real VHDL test compile and the fix | done |
| `services/{query,check,interface,connection,ip,transformation,validation}_service`, `apps/{cli,api}`, `gui/` | queries, checks, interfaces, candidates, IP catalog, edits, validation, CLI, REST, React GUI | done |
| `services/{waiver,report}_service`, `check_service/explain.py` | waivers (`waivers/waivers.yaml`), findings reports (HTML / CSV / JSON), per-check what / why / how to fix | done |
| `guides/` | user guides shipped in the package (`PROJECT_YAML.md`; registry of all guides for Help / `GET /api/help`) | done |
| `iostudio/` | IO Studio engine, project-independent: `iofile.py` (.io read / write, byte-exact round trip), `rules.py` (rulesets, priority, checks), `studio.py` (generate, compare, connectivity, TOP handoff, validation, export), `vsystem.py` (virtual systems: instances in a virtual hierarchy -> one .io state per module), `rulesets/`, `docs/`, `examples/`; `services/io_service.py` = files in a project (state, export, IO recipes, virtual systems) | done |
| `containers/compiler-worker` | Dockerfile | written, **untested** |

## Key decisions

* **Frontend -> Normalizer boundary is plain data** (`FrontendExport`). Slang objects never leave the
  adapter; the normalizer can be tested with hand-made exports (it is).
* **IDs are semantic paths**, not row ids or hashes of absolute paths: `def:sv:work:gpu_top/port:clk`,
  `inst:gpu_top.u_gpc0/conn:rst_n`, `file:rtl/gpu_top.sv`. A snapshot built from a temp copy of the
  workspace gets the same IDs (tested). Source regions are keyed by offsets and are per-snapshot.
* **Snapshot ID = hash of (tool version, code fingerprint, frontend versions, resolved config, file content hashes)**.
  Identical inputs reuse the stored snapshot; any change yields a new one. The code fingerprint (`socrtl/buildinfo.py`: the
  package's Python / SQL / schema files) makes a tool update under the same version rebuild instead of reusing a snapshot
  made by the older code (its findings would come back for unchanged design files). Reading those files is slow on a
  network install, so the result is cached per user (`code-fingerprint.json` in the app folder) under the files' sizes and
  modification times: they are read again only after a change; a server computes it in the background at start.
* **Immutability is enforced by SQLite triggers**, not convention: UPDATE/DELETE are rejected on every
  table, INSERT into a sealed snapshot is rejected, a snapshot is sealed in the same transaction that
  fills it (tested). The one exception is removing a WHOLE snapshot (cleanup, a superseded working
  snapshot) through `SnapshotStore.discard`, which lists it in `snapshot_discards` inside its transaction.
* **Failed compiles are recorded** as `status=failed` snapshots with located diagnostics and *no partial
  model*. Exit code 1.
* **Edit eligibility** (`SourceMap.check_editable`) returns reason codes: `ORIGIN_NOT_DIRECT:*`,
  `FILE_MISSING`, `FILE_NOT_WRITABLE`, `HASH_MISMATCH`, `COMPILER_TEXT_MISMATCH`, `AMBIGUOUS_LOCATION`,
  `NO_REGION`. Included files, macro expansions, and manifest-declared `origin: generated|vendor` are
  never editable; generate-loop / instance-array replicas are ambiguous.
* **Architecture rules are tests** (`tests/unit/test_architecture.py`): only the Slang adapter imports
  `pyslang`; the patch engine imports nothing HDL-aware; frontends know no services/API; the compile
  manager reaches `pyslang` only inside the worker/registry.

## Known limitations / behaviours (compiler front end)

* Each source file is its own compilation unit (Slang default); `verilog` files go through Slang's SV parser.
* Definition ports/params/signals come from a *representative* elaborated instance
  (`Definition.representative_instance`); per-instance parameter values are on `Instance`.
* Definitions unreachable from an explicit `top` are listed with `elaborated=false` and no members.
* `program` blocks and multi-ports are reported as warnings, not modeled.
* Filelists: unknown options outside the supported table above are an error, never ignored.
* `Port` regions cover the declarator (`clk`); the whole port item is exported separately as syntax anchors
  (`DefinitionSyntax`) for edits.
* VHDL projects need `pyghdl` (see the VHDL section); without it they fail with an explicit `frontend 'ghdl' unavailable` error.
