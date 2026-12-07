# Renesas R-Car `.io` Rules and IO Studio Requirements

**Combined reference, revision 1.2 (2026-12-07).** This file contains the standalone Renesas `.io` rule reference followed by the IO Studio functional requirements. It is intended for Claude without SharePoint access. **No IP/SoC split-and-merge.**

# Part I. Renesas `.io` File Rules

## 1. Authority and qualification

- **Baseline:** `R-CarGen4_IO file specification_ASOC.doc`, ASOC_1.09.
- **Repeated hierarchy:** `[R-CarV3U]Group_Hier_for_Repeat(J).pptx`, especially slides 4–6.
- **Project guidance:** `Auto-IO-Guidance.xlsx` (X5H/GPU), `Auto-IO-Guidance_SHURA.xlsx` (SHURA/GPU).
- **Checker evidence:** X5Hv2 IFCHK/TOP reports and `vlogiocheck.tcl` references.
- **User-confirmed corrections:** bus ranges are supported; there is no `HIHIHINET`; each unsupported IO boundary beyond the supported HIHINET mapping requires a separate TOP-team handoff entry.

The rules below distinguish **baseline**, **project-specific examples**, and **unverified grammar**. Do not silently turn a project example into a universal rule. Controlled project rules and official checkers take precedence.

## 2. File structure

| ID | Rule |
|---|---|
| F01 | Conventional filename: `<module_name>.io`. |
| F02 | A single title line begins with `!` and specifies column names and order. |
| F03 | Fields are separated by spaces/tabs; each port record occupies one line. |
| F04 | `#` and `//` comment forms are described in the baseline; inline behavior depends on the actual format profile. |
| F05 | `-` denotes unused/not applicable **only where permitted by the field**. |
| F06 | Both `data[7:0]` and individual `data[7]` / `data[0]` are supported. **Do not require one record per bit.** |
| F07 | Subranges may represent different attributes on different slices of one bus. |
| F08 | Actual headers vary by generation/project/instance count. Resolve fields by header name, not a hardcoded index. |
| F09 | A Gen5 checker example reported 23 title columns plus `COMM`; this is not a universal fixed column count. |

**Single-bit naming caution:** IFCHK reports floating mismatches involving `[0:0]` naming. `sig[0:0]`, `sig[0]`, and scalar `sig` are not necessarily interchangeable in downstream naming. The X5H/SHURA guidance records seven output and one input floating errors and a workaround of removing `[0:0]` in affected signal names. This is a flow-specific workaround, **not a prohibition on `[0:0]` bus ranges**. Verify actual RTL connectivity before dismissing a floating report.

## 3. Column reference

| Column | Meaning / recorded values |
|---|---|
| `ATTR` | Direction/type: `IN`, `OUT`, `INOUT`, `INCLK`, `OUTCLK`. |
| `PORT` | Port name; scalar, indexed bit, or supported range. |
| `WLEN` | Optional external wire length, um. |
| `WLOAD` | Optional external wire capacitance, pF. |
| `PCAP` | Optional external pin capacitance, pF. |
| `CLOCK` | Clock group/association; project clock, `async`, or special `DC` cases. |
| `PHASE` | `r` rising, `f` falling; project guidance uses `-` for async. |
| `ACTIV` | `P` positive, `N` negative; project guidance uses `-` for input clock. |
| `SPECT` | Timing target percentage; depends on SDC/project. |
| `SYNT` | Synthesis timing percentage; depends on SDC/project. |
| `NET`, `NET_<instance>` | Net mapping, possibly instance-specific. `-` may mean same-name net. |
| `CONNECT`, `CONNECT_<instance>` | Fixed/open connection override; `-`, `FLT`, constants, and project-specific tie conventions. |
| `UPTO` | Ordinary hierarchy propagation: `1` inside, `2` beyond; baseline `-` interpreted as `1`. |
| `UPMOD` | Destination category/hierarchy classification when `UPTO=2`. |
| `HINET_<instance>` | Instance-specific mapping at a repeated boundary. |
| `HICONNECT_<instance>` | Fixed/open connection at a repeated boundary. |
| `HIUPTO_<instance>` | Propagation relative to repeated group: `1` inside, `2` beyond. |
| `HIHINET_<instance>` | Higher-level mapping for nested repeated hierarchy. |
| `HIHICONNECT_<instance>` | Higher-level fixed/open connection for nested repeated hierarchy. |
| `ISO` | Isolation attributes; detailed grammar requires dedicated ISO specification. |
| `DFTWrap` | DFT wrapper attributes; detailed grammar requires dedicated DFT specification. |
| `ASYNR` | Static/async/gray-code timing attributes; detailed grammar requires STAcheck guide. |
| `BBOX` | Black-box output constant or loopback behavior. |
| `COMM` | Observed in some Gen5 headers; full grammar unverified. |

**ASYNR ambiguity:** ASOC_1.09 table of contents calls it optional while its body calls it required. Treat requiredness as unresolved until the active project profile is confirmed.

## 4. NET / CONNECT / UPTO / UPMOD

- `NET` names the connected net; `NET_<instance>` may distinguish connections for different instances. Width/range must match the intended slice.
- `CONNECT` **overrides** `NET` for a specified fixed/open connection. `-` means no override. Inputs may use width-qualified Verilog constants such as `2'b01` or `4'b0`; outputs may use `FLT` for intentional floating. Some X5H examples use `GND` as a project convention, not a guaranteed universal token.
- `UPTO=1` keeps the connection within the current hierarchy; `UPTO=2` propagates outside the current hierarchy; `-` is treated as `1` in the documented baseline. The current boundary is not necessarily SoC TOP.
- `UPMOD` supplies a destination category when `UPTO=2`. Documented examples: `bus`, `mbs`, `mstp`, `reset`, `fuse`, `secure`, `pad`, `io`, `int`, `safety`, `rs`, `clock`, `osc`, `mode`, `sync`, `fbist`, `cpu`, `dfi`, `register`. This list is not necessarily exhaustive.

**X5H connection examples, not global defaults:** unused SOCIF/XPU AxBURST may be `2'b01` or `FLT`; AxLEN `4'b0` or `FLT`; AxCACHE `4'b0010` or `FLT`; MEMIF ARPROT/AWPROT `FLT`; SOCIF/XPU ARPROT/AWPROT `GND` or `FLT`; `rgx_ctrl` feedback reset `apresetst_cl` may be `FLT`.

**X5H boundary examples:** AXI, interrupts, EDC, system control and timers may use `UPTO=2`; local feedback reset, handshake and other local signals may use `UPTO=1`. MSTP behavior changed between DF1.0 and DF1.5; do not infer boundary rules from signal class alone.

## 5. Repeated hierarchy and HI* semantics

Repeated module/group instances should preserve identical **internal** net and terminal naming for cloning while allowing distinct **external** nets. The official V3U repeated-hierarchy comparison introduces HIHINET and HIUPTO to solve differing internal names in repeated clones.

```text
TOP
  repeat_group_0  (same module type as repeat_group_1)
    child_module: port_a -> internal_net_a
  repeat_group_1
    child_module: port_a -> internal_net_a

External nets: repeat_group_0 -> net_a_0; repeat_group_1 -> net_a_1
```

- `HINET_<instance>` maps an instance to a net at a repeated boundary.
- `HIHINET_<instance>` maps at a further nested repeated level; it does not imply that every physical hierarchy level requires another HI* field.
- `HICONNECT_<instance>` and `HIHICONNECT_<instance>` are fixed/open connection mappings at respective repeated levels. The V3U presentation illustrates `HIHICONNECT_<instance>=FLT`.
- **Exact precedence** among NET/HINET/HIHINET and CONNECT/HICONNECT/HIHICONNECT for arbitrary nesting is not fully verified from the available formal sources.

### 5.1 UPTO and HIUPTO

| UPTO | HIUPTO | X5H interpretation |
|---|---|---|
| `1` | `-` | Stays within current ordinary hierarchy; no repeated-boundary propagation needed. |
| `2` | `1` | Crosses current hierarchy but stays within repeated group. |
| `2` | `2` | Crosses current hierarchy and propagates beyond repeated group. |

Do not interpret `HIUPTO=2` as automatically reaching SoC TOP.

### 5.2 Repeat-boundary exceptions

- X5H GPU guidance says `gpc_spu_grp*` and `gpc_core_grp*` are **not treated as repeated cores for IO generation at those boundaries**; use `NET_*` instead of HI* there.
- SHURA has one GPU core per die, so `gpc_core_grp` is not an IO repeat boundary in that design; gc0/gc1-specific assumptions were removed.
- Multiple RTL instances alone do not establish a repeated IO boundary. Actual module/hierarchy grouping governs.
- X5H guidance warns that floating only part of a bus using `HICONNECT` while `UPTO=2` can break TOP sub-IO generation. Its workaround is to use module-level `CONNECT=FLT`, `UPTO=1` for that portion. This is a documented flow limitation, not a general syntactic ban.

### 5.3 Bus subrange example

```text
PORT=rtla_axi_aruser_memif[145:39]  ATTR=OUT CONNECT=FLT UPTO=1 UPMOD=-   BBOX=107'h0
PORT=rtla_axi_aruser_memif[38:0]    ATTR=OUT CONNECT=-   UPTO=2 UPMOD=bus BBOX=39'h0
```

These are **column-value illustrations**, not full positional `.io` records. The same treatment is documented for `rtla_axi_awuser_memif` slices. They demonstrate supported bus ranges and differing slice attributes.

### 5.4 Connections beyond HIHINET: mandatory TOP handoff

**User-confirmed:** There is **no `HIHIHINET`**. If a signal crosses IO boundaries beyond the currently supported NET/HINET/HIHINET mapping depth, list the signal **separately for every unsupported IO boundary**, for manual TOP-team support. Do not silently truncate the connection or invent another IO column.

Required handoff data per crossing: `MODULE`, `PORT` (or bus slice), `INSTANCE_PATH`, `SOURCE_NET`, `IO_BOUNDARY`, `BOUNDARY_LEVEL`, `DESTINATION_HIERARCHY`, `DESTINATION_NET` (or TBD), `REQUIRED_CONNECTION`, `REASON=BEYOND_HIHINET`, `TOP_ACTION_STATUS`.

Illustrative handoff CSV (not `.io` syntax):

```csv
MODULE,PORT,INSTANCE_PATH,SOURCE_NET,IO_BOUNDARY,BOUNDARY_LEVEL,DESTINATION_HIERARCHY,DESTINATION_NET,REQUIRED_CONNECTION,REASON,TOP_ACTION_STATUS
mercer,irq,gpu.gpc0.spu0.mercer0,irq_spu0,gpc0_to_gpu,4,gpu,irq_gpc0,propagate,BEYOND_HIHINET,Pending
mercer,irq,gpu.gpc0.spu0.mercer0,irq_gpc0,gpu_to_soc,5,soc_top,gpu_irq,propagate,BEYOND_HIHINET,Pending
```

**One signal crossing two unsupported boundaries requires two records.** A populated HIHINET does not mean the full connection is covered. X5H GPU guidance also records manual TOP configuration files `upto2_gpc_core_grp_configuration.csv` and `upto2_gpc_spu_configuration.csv` for deeper grouping limitations.

## 6. CLOCK / PHASE / ACTIV / SPECT / SYNT

X5H GPU examples:

| Signal class | CLOCK |
|---|---|
| Core/memory clock and related signals | `zgd1_gpc_${module_inst}_grp` |
| SOCIF/XPU/system clock | `zgd2` or `zgd2_gpc_other` |
| `LB_TT` | `tt` |
| Async reset, input CPG handshake, MSTP, DFT, RS/SDM/DSLP/RSChain, timer | `async` |

- `PHASE=r` rising (X5H default); `f` falling; X5H uses `-` for async.
- `ACTIV=P` positive (X5H default); `N` negative; X5H uses `-` for input clock.
- X5H GPU source cites an IMG SDC-based calculation `SYNT = 100 - 60 = 40 (%)`, and uses 40 as a starting value for certain paths.
- X5Hv2 AXI exceptions include 60 for selected inputs and 50 for selected outputs; do **not** assume SPECT and SYNT are always equal or universal constants.

## 7. BBOX

`BBOX` specifies generated black-box output values or loopback to an input. Baseline output cases include `H`, `L`, `-`, width-qualified constants, and input-port references; input ports generally use `-`.

| Signal class | X5H example |
|---|---|
| General output | Zero, with appropriate width |
| General input | `-` |
| Feedback reset | Referenced async reset input |
| Handshake acknowledge | Referenced request |
| AXI ready | `1'b1` |
| Interrupt `[7:0]` | `8'hFF` |

**SHURA difference:** Interrupt `[7:0]` uses `8'h00`, not X5H's `8'hFF`. Confirm width and referenced input existence.

## 8. ISO examples (formal grammar unverified)

The ISO column describes isolation behavior and related classification. These are actual X5H/SHURA examples, **not a complete allowed-value grammar**:

| Signal class | ISO example |
|---|---|
| Ready, handshake acknowledge | `H` |
| Interrupt | X5H negative interrupt `H`; SHURA positive interrupt `L` |
| Handshake request | `LN:NSR_nsrmodule` |
| Module stop | `HN:NSR_nsrmodule` |
| Clock/test clock, async reset | `-` |
| Feedback reset | `H` |
| AXI VALID | `L` |
| RS chain, SDM/RS/DSLP/DS, GPU ID/config | `LN:NSR_nsrmodule` |

Other real tables include `LN:NSR_dft`, `HN:NSR_dft`, `LN:scan`, `HN:scan`, and plain `H`/`L`. Team guidance distinguishes `H/L` from `HN/LN` by FuSa targeting, but full safety implications and suffix grammar require `IOFILE_ISO_column_rule.xlsx`.

## 9. DFTWrap examples (formal grammar unverified)

| Signal class | DFTWrap example |
|---|---|
| Ready / handshake acknowledge | `Y1` |
| Handshake request | `B0` |
| Module stop | `B1:mstp` |
| Clock | `P:clk` |
| Async reset | `P0:aprst` or `P1:aprst` by deasserted value |
| Feedback reset | `Y0` |
| TPIEN | `P1:M:test` |
| SKBR / SKBR_TT | `P:skbr:<clock>` / `P:skbr:tt` |
| SENBR | `P1:senbr` |
| ac_brmode | `P0:test` |
| ACBIST / test_mode / scan_mode | `P1:test` |
| AXI VALID | `Y0:axi` |
| RS chain | `B0:rsc` |
| SDM/RS/DSLP/DS | `B0` |
| GPU count/core ID / mc_cfg | `Y0` |
| fuse_rgx_disable | `B0` |

Some KSEN monitor outputs use `Y0` despite differing INITVAL as a documented project exception. Full grammar and meanings of all P/B/Y variants require `R-CarGen5_DFT-Wrapper_rule.xlsx`.

## 10. ASYNR examples (formal grammar unverified)

| Signal class | ASYNR example |
|---|---|
| TPIEN, scan_mode, lbist_mode, mbist_mode, test_mode, SENBR, SKBR, ac_brmode | `DC0(s:user_mode)` |
| ACBIST | `DC1(s:user_mode)` |
| MSTP | `DC1(s:mstp_disable)` |
| Reset by polarity | `DC0(s:POWERON_sig)` or `DC1(s:POWERON_sig)` |
| Synchronous reset; handshake; feedback reset; interrupt; EDC | `GR({})` |
| RS chain | `DC(u:rs_chain)` |
| RS/SDM/DSLP/DS | `DC0(s:user_mode)` |
| GPU count/core ID / mc_cfg | `DC(u:gpu_mc)` |
| GCNT_CNTVALUEG timer | `GR({Gray:gcvalue})` |

`DC0`, `DC1`, `DC`, and `GR` are distinct attributes, not arbitrary interchangeable strings. Full semantics, `s:`/`u:` conditions and syntax require `STAcheck_ASYNR_flow_UserGuide.pptx`.

## 11. Project-specific differences

| Topic | X5H | SHURA |
|---|---|---|
| Core grouping | Multiple repeat-related groups | One GPU core per die; `gpc_core_grp` not an IO repeat boundary |
| `rgx_ctrl` | Present | Removed |
| Interrupt BBOX `[7:0]` | `8'hFF` | `8'h00` |
| Interrupt polarity/ISO example | Negative / `H` | Positive / `L` |
| Instance suffixes | gc0/gc1 and spu0/spu1 | Some gc0/gc1 options removed |

## 12. Unresolved formal rules

1. Full ISO grammar, power-domain and FuSa requirements.
2. Full DFTWrap grammar and test/reset/clock classifications.
3. Full ASYNR grammar and timing semantics.
4. Nested precedence among NET/HINET/HIHINET and CONNECT/HICONNECT/HIHICONNECT.
5. All Gen5 column header variants and `COMM` semantics.
6. Bus overlap, duplicate record, and `[0:0]` checker compatibility.
7. All legal CONNECT/BBOX constant expressions.
8. ASYNR optional/required discrepancy.
9. PHASE/ACTIV `-` and CLOCK `DC` conditions across projects.

**Do not fabricate missing grammar or infer sign-off compliance from example values.**

## 13. Source inventory

- `R-CarGen4_IO file specification_ASOC.doc`, ASOC_1.09.
- `[R-CarV3U]Group_Hier_for_Repeat(J).pptx`, slides 1–6.
- `Auto-IO-Guidance.xlsx`, sheets ENV, CLOCK, BBOX, PHASE, SPECT SYNT, ACTIV, CONNECT, NET, HI_COLUMN, UPTO_UPMOD, ASYNR, ISO_DFT, IFCHK.
- `Auto-IO-Guidance_SHURA.xlsx`, corresponding sheets and SHURA-specific changes.
- `TOP_improvement.pptx`, reference to `vlogiocheck.tcl`.
- Missing controlled details: `IOFILE_ISO_column_rule.xlsx`, `R-CarGen5_DFT-Wrapper_rule.xlsx`, `STAcheck_ASYNR_flow_UserGuide.pptx`.

---

# Part II. IO Studio Functional Requirements

The following requirements are product behavior and **not** additional `.io` syntax. They are included so Claude can implement the complete workflow using the rules above.

# Renesas IO Studio: Functional Requirements for Implementation

**Revision:** 1.0 | **Status:** Proposed implementation specification | **Date:** 2026-12-07

> This section is intended to be added after the Renesas `.io` rules in `RENESAS_IO_RULES_STANDALONE.md`. The existing IO format, column, repeated-hierarchy, and TOP handoff rules remain authoritative. This section defines product behavior, not new Renesas IO syntax.
>
> **Scope exclusion:** Do **not** implement IP/SoC split-and-merge.

## 1. Goal and entry point

Provide an **IO Studio** for generating, loading, reviewing, editing, validating, exporting, and reusing Renesas `.io` definitions for **any selected RTL module instance or set of instances**.

**FR-001: Launch from selection**
- In the hierarchy explorer or schematic, user selects one or multiple module instances and chooses **Open IO Studio** from a button or context menu.
- The selected instance paths, module types, elaboration configuration, source files, parameters, defines, and filelist are carried into IO Studio.
- User can switch selection or add/remove instances without losing unsaved work; prompt on destructive context changes.
- A module *definition* and its individual *instances* must remain distinguishable. A repeated module definition can have different instance-level net mappings.

**FR-002: Two starting paths**
1. **Generate new IO** (default): ordinary/non-repeated IO for selected instance(s).
2. **Load existing IO**: open `.io` from local or remote Linux workspace, then compare it against the current elaborated design.

After either path, user can edit, validate, save/export, and optionally save the final configuration as a reusable recipe.

## 2. Default ordinary IO generation

**FR-010: Generate from the current elaborated design**
- Extract actual port names, directions, widths, ranges, and instance hierarchy from the compiler/elaborator, not regex alone.
- Preserve legal bus ranges such as `data[7:0]`, `data[0:0]`, and bit-level notation. Do not expand all buses by default.
- Populate only facts determinable from elaborated RTL and validated project metadata.
- Start in **Ordinary IO** mode, without HI* mapping unless the user explicitly configures a repeated boundary or a trusted existing IO provides that information.
- Do **not** guess CLOCK, PHASE, ACTIV, SPECT, SYNT, NET destinations, ISO, DFTWrap, ASYNR, BBOX, or UPTO/UPMOD. Apply explicit approved defaults when configured; otherwise mark unresolved values.
- Allow one IO definition per selected module or an explicitly chosen multi-instance context; prevent collisions where multiple selected instances share the same module name.

**FR-011: Ordinary IO editing**
- Spreadsheet-like rows and columns, with dropdowns for known enums, editable text where legal, per-cell provenance, undo/redo, multi-row edit, filters, search, and bus-aware edits.
- Allow adding/removing IO rows only with explicit confirmation and clear RTL mismatch status.
- Show unresolved mandatory attributes and rule violations before export.

## 3. Load existing IO and compare against current design

**FR-020: Import**
- Read the actual title/header to determine column names and order. Support Gen4 and project-specific Gen5 headers and instance-suffixed fields.
- Preserve existing bus notation, comments, unknown columns, column order, and original file bytes where practical.
- Do not silently rewrite an imported file when opening it.

**FR-021: Three-way comparison**
Compare (a) **current elaborated RTL**, (b) **loaded IO**, and (c) **user's proposed edits**. At minimum report:

| Difference | Example | Handling |
|---|---|---|
| Added RTL port | `new_irq` exists only in RTL | Propose new IO row with unresolved attributes |
| Removed RTL port | `old_req` exists only in IO | Flag orphan; retain until user decides |
| Direction change | `IN` to `OUT` | Conflict; do not silently overwrite |
| Width/range change | `[7:0]` to `[15:0]` | Highlight impacted bits and attributes |
| Renamed port | `req_n` to `request_n` | Suggest possible rename, require confirmation |
| Parameter/config change | Different elaborated interface | Identify design configuration and compare only like-for-like |
| Instance change | Instance added/removed/renamed | Reconcile instance-specific NET/HI* columns |
| IO attribute change | CLOCK, ISO, NET, UPTO, DFTWrap etc. | Show before/after, provenance and affected rule |
| Unsupported connection | Crosses boundary beyond HIHINET | Generate per-boundary TOP handoff entry |

- Matching must use canonical elaborated port identity and bit coverage, not only string equality. `sig[0:0]`, `sig[0]`, and scalar `sig` may be related but are **not automatically interchangeable** in every Renesas downstream flow.
- Never infer a port rename solely from equal width or position.
- Provide filters for added, removed, changed, unchanged, and unresolved; support accepting/rejecting individual proposed changes.
- Keep the loaded IO as a recoverable baseline; show a diff before saving.

## 4. Complex IO and repeated hierarchy configuration

**FR-030: Visual hierarchy specification**
- User can build or adjust a hierarchy diagram representing module definitions, concrete instances, parent-child relationships, groupings, and connection paths.
- Import actual elaborated hierarchy as the initial diagram. User can **annotate** it; adding a virtual group must not silently modify RTL.
- Explicitly support marking boundaries as:
  - ordinary/first hierarchy IO boundary;
  - repeated-core/group boundary;
  - layout-unit boundary;
  - another named project-specific IO boundary.
- Multiple instances of the same module can be grouped as repeated, or explicitly classified as non-repeated despite sharing a module type.
- User can mark where each port/net starts, where it must terminate, and which boundaries it crosses.
- Distinguish **physical/layout grouping**, **RTL hierarchy**, and **IO propagation boundary**. They need not coincide.

**FR-031: Proposed IO from annotated hierarchy**
- Given the selected instances, actual connectivity, user boundary annotations, and approved rules, propose `NET`, `CONNECT`, `UPTO`, `UPMOD`, `HINET`, `HICONNECT`, `HIUPTO`, `HIHINET`, and `HIHICONNECT` as applicable.
- Only generate HI* mapping for boundaries explicitly classified as supported repeated boundaries; multiple instances alone do not prove a repeated IO boundary.
- Explain each proposed value: origin, target, traversed boundary, matched rule, and confidence/status.
- Show signal paths from module port through each hierarchy boundary. Flag missing destination information instead of guessing.
- Permit direct edits after generation and show which downstream proposed connections are affected.
- Permit loading an existing complex IO, comparing it with the current hierarchy and annotation model, and editing it with the same diff workflow as ordinary IO.

**FR-032: Beyond HIHINET**
- There is **no `HIHIHINET` column**.
- If a connection crosses beyond the supported NET/HINET/HIHINET mapping depth, create a **separate TOP-team handoff list**.
- **One record per unsupported IO boundary per signal/instance**. If the same signal crosses two unsupported boundaries, output two records, not one.
- Minimum fields: module, port or bus slice, instance path, source net, exact IO boundary, boundary order, destination hierarchy/net if known, required connection intent, reason (`BEYOND_HIHINET`), and TOP action status.
- Never pretend the `.io` alone fully describes those unsupported crossings; mark them pending manual TOP support until disposition is recorded.
- This handoff list is separate from the `.io` file and is **not** an IP/SoC split/merge feature.

## 5. User-defined rules for every column

**FR-040: Rules must be data, not hardcoded UI behavior**
Use a **declarative, versioned ruleset** (YAML or JSON). Rules can be scoped to:
- global Renesas baseline;
- project/design profile (e.g., X5H vs SHURA);
- module type;
- instance path pattern;
- boundary type or repeated group;
- port name/pattern, direction, width, clock/reset role;
- individual column.

**FR-041: Rule types**
1. **Default:** set a value only when unset and supported by the rule's conditions.
2. **Derivation:** compute a value from verified design metadata, e.g. `ATTR` from elaborated port direction.
3. **Mapping:** map signal class/instance/boundary to `CLOCK`, `UPMOD`, `NET_*`, etc.
4. **Constraint:** legal values, required-if conditions, dependencies and exclusions.
5. **Validation:** cross-column checks, bus width, boundary propagation, repeated hierarchy, source provenance.
6. **Override:** an explicit engineer-approved exception with reason and scope.

**FR-042: Rule priority and conflict handling**
Suggested precedence, highest first:
1. **Explicit user cell edit**, preserved unless the user chooses to reapply rules.
2. **Explicit instance-scoped override**.
3. **Module- or boundary-scoped custom rule**.
4. **Project ruleset**.
5. **Renesas baseline rule**.
6. **Unresolved**, if no applicable rule exists.

A lower-priority rule must not silently overwrite a higher-priority value. Two conflicting rules at the same priority produce a visible conflict requiring user choice. **Mandatory format/safety validation cannot be disabled by a value override**; an approved waiver is recorded separately with its rationale.

**FR-043: Example ruleset (illustrative, NOT an official Renesas rule)**

```yaml
ruleset:
  id: gpu_io_custom
  version: 1
  project: example_project
rules:
  - id: classify_input_port
    column: ATTR
    when:
      direction: input
    action:
      set_if_empty: IN

  - id: local_reset_polarity
    column: ACTIV
    when:
      port_regex: '^rst_n$'
      module_regex: '^example_.*$'
    action:
      propose: N
    requires_review: true

  - id: axi_bus_upmod
    column: UPMOD
    when:
      port_regex: '^axi_.*'
      upto: '2'
    action:
      propose: bus
    requires_review: true
```

- This YAML is a **proposed application schema**, not `.io` syntax.
- Regex and conditions operate on a restricted documented set of fields; no arbitrary Python, shell, or `eval` expressions.
- Rule changes must be previewable against current IO: matched ports, proposed values, conflicts, and validation results.
- Store rule provenance (`rule_id`, version, scope, reason) on every derived cell.
- Offer a rule editor that allows choosing a column, conditions, action, priority/scope, test cases, and preview without hand-writing YAML. Advanced users may edit YAML directly.
- Rulesets are exportable/importable and version controlled. Unknown rules must be rejected with a clear error, not silently ignored.

## 6. Recipe capture and reuse

**FR-050: Save as recipe**
After creating or modifying IO, provide **Save to Recipe**. A recipe captures reusable *decisions and configuration*, not merely a frozen copy of an `.io` file.

Recipe contents:
- recipe name, description, owner, version, created/updated timestamps;
- applicable project/profile, module types, and match conditions;
- source elaboration assumptions (top, filelist, parameters, defines, optional tool/version fingerprint);
- hierarchy and IO-boundary annotations, including repeat groups and layout units;
- rule sets and explicit user overrides;
- any manually confirmed port-to-net or boundary mappings;
- known TOP handoff requirements and their boundary-identification rules;
- optional baseline `.io` snapshot and expected validation outcomes.

**FR-051: Apply recipe**
- On a later selected instance/design revision, allow choosing an applicable recipe.
- Match by stable module/port identity and verified hierarchy mapping; never blindly reuse old instance paths or net names.
- Preview all proposed changes and show incompatible, missing, renamed, or changed ports.
- Re-evaluate rules on the **current** elaborated design; do not replay stale generated rows as authoritative facts.
- User chooses **Apply**, **Apply selected changes**, or **Cancel**.
- Preserve manual overrides and track whether they came from the recipe or a later edit.
- Version recipes; provide clone, diff, rollback, import/export, and project-level sharing where permitted.

**FR-052: Reproducibility**
A saved run should identify the exact recipe version, rule versions, elaboration configuration, selected instance paths, source IO revision, resulting IO revision, validation results, and TOP handoff list.

## 7. Export and validation

**FR-060: Save and export**
- Save editable working state without claiming the IO is validated.
- Export `.io` in the selected project's correct header/column ordering and legal notation, preserving imported unknown fields where possible.
- Provide diff preview and explicit confirmation before overwriting an existing remote file.
- Generate the **TOP manual-support list** as a separate CSV/Markdown file when unsupported boundaries exist.
- Record pending/waived TOP handoff items in the export summary.

**FR-061: Validation layers**
1. File syntax and column count/order.
2. RTL-to-IO port coverage, direction, width and bus-range coverage.
3. Column grammar and cross-field constraints (`CONNECT`/`NET`, `UPTO`/`UPMOD`, timing, ISO/DFT/ASYNR where authoritative rules are available).
4. Hierarchy boundary and repeated-instance mapping consistency.
5. Detection of all crossings beyond HIHINET and completeness of TOP handoff records.
6. Compatibility with official project IO/IFCHK/TOP checkers when available.

Unknown or unverified formal grammar must be reported as **Unverified**, never silently passed. Existing IO may contain valid project-specific extensions not yet understood by the application; preserve them and flag validation coverage accurately.

## 8. Main user flows

### Flow A: New ordinary IO

```text
Select instance(s) -> Open IO Studio -> Generate New (Ordinary default)
-> Review generated ports and unresolved attributes -> Edit / apply rules
-> Validate -> Export .io -> Save Recipe (optional)
```

### Flow B: Existing ordinary IO

```text
Select instance(s) -> Open IO Studio -> Load .io
-> Compare with current elaborated RTL -> Review added/removed/changed ports
-> Accept/reject changes -> Edit -> Validate -> Export -> Save Recipe
```

### Flow C: Repeated / complex hierarchy

```text
Select instance(s) -> Open IO Studio -> Configure hierarchy diagram
-> Mark ordinary, repeated, layout-unit and IO boundaries
-> Mark signal destinations and repeated instances
-> Propose NET/HI* and UPTO/HIUPTO mappings -> Review / edit
-> List each unsupported boundary beyond HIHINET for TOP
-> Validate -> Export .io + TOP handoff list -> Save Recipe
```

### Flow D: Reuse recipe

```text
Select new/revised instance(s) -> Choose Recipe -> Re-evaluate on current RTL
-> Preview differences and rule conflicts -> Apply selected changes
-> Validate -> Export updated .io and handoff list
```

## 9. Acceptance criteria (must demonstrate with real RTL and IO)

| ID | Test | Expected result |
|---|---|---|
| AC-01 | Select arbitrary elaborated module instance and open IO Studio | Correct module/instance context; ordinary IO generation available |
| AC-02 | Generate IO for scalar and `[7:0]` bus ports | Correct ports/directions; bus ranges preserved |
| AC-03 | Load existing `.io` against modified RTL | Accurate added/removed/changed report; original preserved |
| AC-04 | Edit loaded/generated IO and save | Diff, validation and reproducible output |
| AC-05 | Draw/annotate multiple-instance hierarchy with repeat groups | Correct separation of module definition and instance-specific nets |
| AC-06 | Mark layout unit and first IO boundary separately | Distinct annotations; no implicit equivalence |
| AC-07 | Generate complex IO from annotated boundaries | Explainable NET/HI*/UPTO/HIUPTO proposals; editable |
| AC-08 | Signal crosses two unsupported boundaries beyond HIHINET | Two distinct TOP handoff records; no fabricated HIHIHINET |
| AC-09 | Add custom per-column rule, then manual edit | Rule preview; user edit preserved; conflict surfaced |
| AC-10 | Save recipe and apply after RTL port width change | Changes re-evaluated, stale mapping flagged, no silent overwrite |
| AC-11 | Reopen and round-trip existing Gen5 IO with unknown column | Unknown data preserved, validation coverage accurately labeled |
| AC-12 | Compare generated output against actual TOP/IFCHK flow | Discrepancies reported; no unsupported compatibility claim |

## 10. Implementation boundaries and phased delivery

The following order reduces risk while keeping all requirements in scope:

1. **Core:** instance selection, ordinary generation, existing IO import, RTL diff, editor, export, basic validation.
2. **Hierarchy:** boundary diagram/annotations, repeat-group model, HI* proposals, per-boundary TOP handoff.
3. **Rules:** declarative per-column rules, conflict preview, provenance, versioning.
4. **Recipes:** capture/reapply/reconcile across revisions, import/export and audit trail.
5. **Qualification:** test against approved X5H/SHURA examples and official TOP/IFCHK tools.

**Definition of done:** A feature is not complete because its screen exists. It must work on real elaborated RTL and `.io` files, preserve existing data, explain proposed changes, and produce validated or explicitly qualified outputs.
