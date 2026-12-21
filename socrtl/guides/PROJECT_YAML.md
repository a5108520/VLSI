# project.yaml guide

`project.yaml` tells SoC Builder what your design is: its top, its source files (directly or through simulator filelists),
include directories, defines and the rest. It sits in the project folder; every relative path in it is relative to that
folder. The file is checked against a schema when it is loaded: a misspelled or unknown key is an error that names it,
never ignored.

You rarely write it from nothing:

* `socbuilder project new my_soc --top soc_top`: a new project folder with a starter `project.yaml`;
* `socbuilder project init sim.f --top soc_top`, or **File > New Project from Filelist** in the app: a `project.yaml` that
  references your existing simulator filelist (nothing is copied).

After editing it, rebuild (**Build & Check**, or `socbuilder compile`).

## 1. The smallest project

```yaml
schema_version: "1.0"
project:
  name: my_soc
  top: soc_top
sources:
  - language: systemverilog
    filelist: filelists/rtl.f
```

Three keys are required: `schema_version` (always `"1.0"`), `project` (`name`, and `top` = the top module or entity) and
`sources` (at least one group).

## 2. Sources

`sources` is a list of groups. Each group has a `language` and either `files` or a `filelist` (or both):

```yaml
sources:
  - language: systemverilog          # systemverilog | verilog | vhdl
    filelist: filelists/rtl.f        # a VCS / xrun / Questa style .f (section 3)
  - language: systemverilog
    files: [rtl/soc_top.sv, rtl/cpu.sv]
  - language: vhdl
    library: uart_lib                # VHDL library of these files (default work)
    files: [rtl/uart_pkg.vhd, rtl/uart_tx.vhd]
  - language: verilog
    origin: vendor                   # direct (default) | generated | vendor
    files: [vendor/pll_model.v]
```

| Key | Meaning |
|---|---|
| `language` | `systemverilog`, `verilog` or `vhdl` (required) |
| `files` | a list of source files |
| `filelist` | a `.f` file; its sources, include directories, defines and library options are used |
| `library` | the library of the group's files (VHDL; default `work`) |
| `origin` | `direct`: your RTL (editable). `generated` / `vendor`: can be queried and shown, but SoC Builder never edits them |

Files of other languages can be mixed in one design (for example a SystemVerilog top instantiating VHDL entities).

## 3. Filelists (.f)

Filelists are read like a simulator reads them:

| In the `.f` | Meaning |
|---|---|
| `file.sv`, `"dir with space/f.sv"` | a source file |
| `$VAR/f.sv`, `${VAR}/f.sv`, `$(VAR)/f.sv` | variables (section 5) |
| `+incdir+a+b`, `-incdir a`, `-I a` | include directories |
| `+define+A=1+B`, `-define A=1`, `-D A=1` | defines |
| `-f other.f` / `-F other.f` | a nested list; relative paths from the project folder / from that list |
| `-y dir`, `+libext+.v+.sv`, `-v file` | library search (section 6) |
| `-makelib NAME` ... `-endlib`, `-work NAME` | library assignment |
| `//`, `#`, `/* ... */` | comments (a line starting with `//host/share` is a UNC path, not a comment; `//${VAR}/f.v` is a commented-out file) |

Simulator-only options (`-sv`, `-full64`, `-timescale`, `-access`, `-l`, `-top`, `+vcs+...`, ...) are ignored and listed as
notes by the build. Any other unknown option is an error with the file and line, so a filelist is never half-understood.

## 4. Include directories, defines, parameters

```yaml
include_dirs: [rtl/include, "${IP_ROOT}/common/inc"]
defines:
  SYNTHESIS: ""                      # "" = defined without a value (like +define+SYNTHESIS)
  NUM_GPC: "4"
parameters:                          # overrides of the TOP's parameters (SV) / generics (VHDL), as text
  ADDR_W: "40"
  MODE: '"FAST"'                     # a string value keeps its quotes inside the YAML string
```

Values are strings: write `"4"`, not `4`. `defines` here win over the same define in a filelist.

## 5. Variables (env)

`$VAR`, `${VAR}` and `$(VAR)` are expanded in filelists and in the paths of `project.yaml` (`files`, `filelist`,
`include_dirs`, `library_dirs`, `library_files`, `vhdl` libraries). They come from the environment; `env` gives defaults for
the ones the environment does not set. That matters for the desktop app, which does not inherit a terminal's variables:

```yaml
env:
  IP_ROOT: /proj/ip                  # a variable set in the environment wins over this default
  GPUBASE: ${IP_ROOT}/gpu/v3         # may use variables defined above it; relative = from the project folder
```

A variable set nowhere is an error that names it and says how to define it. Inside a YAML flow list (`[ ... ]`), quote
values that contain `${...}`.

The Export & filelists window (and `socbuilder filelist --path-style VARIABLE`) can write a filelist with these variables: a file inside the
folder of an `env:` variable is written `${NAME}/rest`. For files no variable contains it suggests a new variable; it is added to `env:` only
when you ask (*Keep it in project.yaml*, `--apply-vars`), as a text edit that leaves the rest of the file untouched.

## 6. Library search (-y / -v)

For modules that are instantiated but not listed as sources (typical for cell or model libraries):

```yaml
library_dirs: [lib/cells]            # like -y: a missing module M is looked up as lib/cells/M.v, M.sv
library_exts: [.v, .sv]              # like +libext+ (default .v and .sv)
library_files: [lib/models.v]        # like -v: compiled only when one of its modules is needed
```

Only the files that are needed are compiled, transitively. They are read-only for edits.

### Missing RTL: black boxes

RTL that is not there can be compiled around - only when it is listed here (the desktop app asks, then writes this block
for you at the end of the file):

```yaml
blackbox:
  modules: [ip_missing, pll_wrap]    # instantiated but defined nowhere: kept as black boxes
  missing_files: [rtl/old_core.sv]   # listed (here or in a filelist) but not on disk: skipped
```

A black box has no insides: its ports come from its instantiations (named connections, or `p0`, `p1`, ... for positional
ones), their direction is unknown (modelled as inout, so nets it drives are not reported as undriven) and their widths are
those of the connected signals. Only SystemVerilog / Verilog modules. Any undefined module that is NOT listed is still an
error, and a listed module that is defined (or no longer used) gives a `blackbox-not-needed` warning. Every black box is
named in the compile log and as a CONN010 finding.

## 7. VHDL libraries

Another way to put VHDL files into named libraries, next to `library:` in a source group:

```yaml
vhdl:
  libraries:
    uart_lib: [rtl/uart_pkg.vhd, rtl/uart_tx.vhd]
compiler:
  ghdl: {std: "08"}                  # VHDL standard: 87, 93, 93c, 00, 02, 08, 19
  slang: {language_version: 1800-2017}   # SystemVerilog: 1364-2005, 1800-2017, 1800-2023
```

`compiler.slang.timescale` (default `1ns/1ps`): the time scale of a design element without `` `timescale `` - what
`-timescale=` gives VCS. Without it, a design that sets `` `timescale `` in only some files (e.g. generated packages)
fails with *MissingTimeScale*. Time units do not change the structure; `none` keeps slang's check.

Legacy VHDL written for commercial simulators often needs GHDL options, as `vcs` / `xrun` accept it by default:

```yaml
compiler:
  ghdl:
    std: "93c"
    ghdl_options: [-fsynopsys, -fexplicit]   # Synopsys std_logic_arith/unsigned; explicit operators hide implicit ones
```

With `-fsynopsys`, `library synopsys; use synopsys.attributes.all;` also works (SoC Builder's stub of that package:
synthesis attribute declarations). The compile log suggests these options when GHDL's messages call for them
(`ghdl-option-hint` notes). VHDL-93 rejects `case x(6 downto 0) is` when `x` is unconstrained (VHDL-2008 and
commercial simulators accept it): for each such statement the log shows the rewrite any standard accepts
(`ghdl-rewrite-hint`: copy the selector into a constrained variable, then `case` on it) - a suggestion, nothing is
changed. If libghdl itself fails on a construct, the build says which file and what GHDL could not
handle (`ghdl-internal-error`) instead of crashing.

### VHDL-93 case statements GHDL rejects (option 1 / option 2)

Under `std: "93c"` (or 87 / 93) GHDL rejects `case x(6 downto 0) is` on an unconstrained `x` with *choice subtype is not
locally static*; VCS / Xcelium accept it. Such a unit is not compiled, so the design does not elaborate. A comment in the
RTL (e.g. `--lint ...`) cannot waive it: it is a compile error, not a lint finding.

1. **Option 1 - the designer fixes the RTL** (preferred): copy the selector into a constrained variable. The compile log
   prints the exact change for each case statement (`fix:` lines, and `ghdl-rewrite-hint` in the diagnostics).
2. **Option 2 - only if the designer agrees**: SoC Builder makes that same change in a copy, for its own compile only. The
   files on disk are not changed, SoC Builder does not edit those files, and every rewrite is listed (`ghdl-compat-rewrite`
   in the log and in Problems). File > Open Project asks; agreeing writes this block (who and when are recorded):

```yaml
compat:
  vhdl_case_select_rewrite: true
  agreed_by: "<user>"
  agreed_at: "2026-12-11T19:42:05"
```

Remove the block when the RTL is fixed (option 1).

## 8. IP

```yaml
ip:
  catalogs: [catalog, /proj/shared/ip_catalog]     # where Add IP / Replace IP look for IP
  manifests: [ip/uart/1.0.0]                        # IP used in this design (a folder with ip.yaml, or the file)
```

`socbuilder ip register-catalog DIR` adds a catalog for you (comments and layout of `project.yaml` are kept). An IP added
with *Add IP* is listed under `manifests` automatically; its interface declarations then apply.

## 9. Interfaces

SoC Builder recognises buses (AXI, APB, ...), clocks, resets, interrupts and DFT signals from port names. When the names do
not follow a recognisable pattern, declare the interface; a declaration wins over the name-based guess:

```yaml
interfaces:
  - definition: dma_ctrl             # the module / entity (applies to every instance)
    name: m_axi
    kind: bus                        # bus (default) | clock | reset | interrupt | dft
    protocol: AXI4                   # AXI4, AXI4-Lite, AHB, APB, CHI, or your own name
    role: master                     # master | slave | source | sink
    prefix: m_axi_                   # members found by prefix + protocol member name (m_axi_awaddr, ...)
  - definition: dma_ctrl
    name: cfg
    protocol: APB
    role: slave
    ports: {paddr: cfg_addr, psel: cfg_sel, penable: cfg_en, pwrite: cfg_wr, pwdata: cfg_wdata, prdata: cfg_rdata, pready: cfg_rdy}
  - definition: dma_ctrl
    name: rst
    kind: reset
    polarity: active_low             # active_high | active_low
    ports: {reset: rst_n}
```

Use `prefix` when the ports are `prefix` + the protocol's member names, or `ports` (member name -> port name) for any
other naming.

## 10. A complete example

```yaml
schema_version: "1.0"
project:
  name: my_soc
  top: soc_top
env:
  IP_ROOT: /proj/ip
sources:
  - language: systemverilog
    filelist: filelists/rtl.f
  - language: vhdl
    library: uart_lib
    files: [rtl/uart_pkg.vhd, rtl/uart_tx.vhd]
  - language: verilog
    origin: vendor
    files: ["${IP_ROOT}/pll/pll_model.v"]
include_dirs: [rtl/include]
defines:
  SYNTHESIS: ""
parameters:
  NUM_GPC: "4"
library_dirs: [lib/cells]
ip:
  catalogs: [catalog]
compiler:
  ghdl: {std: "08"}
interfaces:
  - definition: dma_ctrl
    name: m_axi
    protocol: AXI4
    role: master
    prefix: m_axi_
```

## 11. When something is wrong

The build stops with a message that says what to fix, for example:

```
/proj/my_soc/project.yaml: manifest failed schema validation:
  - sources/0: Additional properties are not allowed ('langauge' was unexpected)
  - sources/0: 'language' is a required property
source files not found:
  - /proj/my_soc/rtl/b.sv              (skip it: blackbox: missing_files: [rtl/b.sv])
/proj/my_soc/filelists/rtl.f:1: environment variable 'GPUBASE' is not set (set it in the environment, or give a default in project.yaml: env: {GPUBASE: <path>})
/proj/my_soc/filelists/rtl.f:2: unsupported filelist option '-foo'
```

Other files next to `project.yaml` that SoC Builder uses: `filelists/` (your `.f` files), `catalog/` (the project's IP
catalog), `ip/` (IP copied in by Add IP; do not edit by hand), `recipes/` (saved recipes: `rtl/` design changes, `io/` IO Studio), `io/` (IO Studio files),
`waivers/` (accepted findings) and `.socrtl/` (the design database).

## 12. Review reports and traceability (ECR)

```yaml
trace:
  required: true                       # an apply needs an ECR number (e.g. ECR0001) or a reason
  pattern: "^(ECR|RFQ)\\d{4}$"          # how a request number looks (default)
  links:                                         # optional, per prefix: numbers become links
    ECR: https://jira.example.com/browse/{id}     # {id} = the whole number (ECR0001)
    RM: http://masl002.eda.renesas.com/issues/{n} # {n} = what follows the prefix (RM304108 -> issues/304108)
```

An ECR is shown by its number and points to its ticket: give the link with it (GUI: the *Link* field; elsewhere
`ECR0001=http://masl002.eda.renesas.com/issues/304108`). Once given, every change of ECR0001 links to it; `links`
templates are only the fallback for numbers without a link of their own.

Instead of a number you can also paste the ticket's full link (Redmine, Jira, an SPO list item): it is accepted as
it is, and made short (`RM304108`) when it matches one of the `links` templates. `links` never contacts the tracker.

Every apply records the ECR / RFQ number(s) it implements, or the designer's reason when there is none, and who applied
it (in the change set). With `required: true` an apply without either is refused (GUI: Apply stays disabled). History >
**ECR…** corrects a number later (an amendment); History > **Changes…** (or `socbuilder ecr`) sums it up per ECR,
and the change report (`socbuilder ecr --write` / `review`) puts the change log and the diffs in one `report.html`. In a recipe: `refs: ECR0001` at the top or per step.

### Review reports

```yaml
review:
  keep_sources: true                 # keep a copy of each compiled file version (for diffs of edits made outside SoC Builder)
  reports_dir: ${PROJ}/review        # where change reports go (default: reports/changes next to project.yaml)
```

A change report (*Changes & snapshots* > *Changes…* > *Change report*, `socbuilder review`) shows every change since the
baseline build and the change log by ECR, in one page.
Changes made by SoC Builder always have their diff; a file edited in another editor needs its earlier text, which SoC
Builder takes from the change sets, the git history or, with `keep_sources`, from its own copies next to the database
(`<database>.sources/`: compressed, one per distinct file content, so later builds only add the files that changed; a
snapshot cleanup removes unused ones). These settings do not change the snapshot (no rebuild when you set them).
