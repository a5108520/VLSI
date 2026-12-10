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
`waivers.yaml` (accepted findings) and `.socrtl/` (the design database).
