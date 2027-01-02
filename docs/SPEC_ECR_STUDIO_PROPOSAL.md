# Spec Studio Review & ECR Studio Proposal (Handoff to RICA)

**Date:** 2026-12-31  
**Baseline reviewed:** branch `HDL_BOX`, release `2026.12.35` (including current uncommitted Spec Studio files in the working tree)  
**Scope:** Read-only review + architecture proposal. No source files were modified and none of RICA's uncommitted Spec Studio files were touched.

This document consolidates:
1. **Concrete Spec Studio bugs & large-design fixes** (Priority 1)
2. **Spec Studio feature & UX recommendations** (Priority 2)
3. **ECR Studio design** — standardized, VCS-friendly, parallel-safe, replacing manual `.xlsx` without rebuilding 3DS or duplicating an existing ECR dashboard — built around a **Base + Delta Overlay** shared diagram/architecture model so Spec Studio and ECR Studio are linkable and reusable.

---

## Part 1 — Spec Studio Code Review: Bugs & Large-Design Fixes (Priority 1)

### 1.1 Concrete bugs in current source

| # | Location | Issue | Fix |
|---|---|---|---|
| 1 | `gui/src/components/SpecTables.tsx` (L237 vs L246) | `c === "direction"` (L237, renders `input`/`output`/`inout`) is evaluated **before** `c === "direction" && key === "outer_links"` (L246, renders `in`/`out`/`both`). The `outer_links` dropdown is dead code even though new rows default to `{ direction: "in" }`. | Check `key === "outer_links" && c === "direction"` **before** the generic `c === "direction"` branch. |
| 2 | `gui/src/components/SpecTables.tsx` (L233) | `Object.assign(x, { [column]: value })` mutates the existing React state row object `x` in place before calling `complete(...)`. | Replace with immutable copy `{ ...x, [column]: value }`. |
| 3 | `gui/src/components/SpecPanel.tsx` (L104–L105) | `written()` ignores every line starting with `\|` (`!/^(#|\|)/.test(l.trim())`). Fully populated `Registers`, `Features`, `Errors`, and `Verification points` tables falsely display as "not written" (grey dot) in the sidebar. | Treat non-empty Markdown table data rows (excluding header/separator rows or empty placeholder cells) as written. |
| 4 | `gui/src/components/SpecPanel.tsx` (L54–L58) | `useEffect(...)` for the `keydown` Escape listener has no dependency array, unsubscribing and resubscribing on every keystroke in the editor. | Add a proper dependency array (e.g., `[onClose]` or stable ref). |
| 5 | `socrtl/services/spec_export.py` (L195) & `socrtl/services/spec_shells.py` (L150) | `spec.yaml` is read with `encoding="utf-8"` instead of `encoding="utf-8-sig"` (unlike `spec_service.py` and `spec_routes.py`), breaking on Windows UTF-8 BOM files. | Use `encoding="utf-8-sig"` consistently whenever reading user-editable YAML/Markdown. |
| 6 | `socrtl/services/spec_interfaces.py` (L156–L161) | Checks `addr` width equality even for `AXI4-Stream` (which has no address channel), and `signals()` forces `data % 8 == 0` globally for every protocol. | Gate `addr` width checks on protocols that carry an address signal, and validate `data` alignment per protocol. |
| 7 | `socrtl/services/spec_draft.py` (L51) | `draft_problems` only validates `block.pin` names when `b.get("source") == "rtl"`, skipping validation for user-typed planned block pins (`SpecBlockPins`). | Validate `block.pin` against `pins` for planned/IP blocks whenever the block defines pins. |
| 8 | `socrtl/services/spec_context.py` (L20) | Bus prefix regex `r"(.*?_)[a-z]+"` requires an underscore prefix and letters only, missing unprefixed standard buses (`awaddr`/`paddr`) and signals containing digits. | Support optional prefix (`r"(.*?_)?[a-z0-9]+"` with explicit protocol signal suffix matching). |
| 9 | `socrtl/services/spec_service.py` (L80–L85) | `_write_sections()` strips `sections:` via regex `re.sub(r"(?m)^sections:.*\n(?:[ \t-].*\n)*", "", text)`, which can corrupt or miss entries if there are blank lines or indented comments inside `sections:`. | Use structured YAML update (e.g., AST/token-preserving or explicit block bounds parsing) instead of regex stripping. |
| 10 | `socrtl/services/spec_export.py` (L131–L145) | `_io_table()` regex-parses its own generated HTML table (`re.findall(r"<th[^>]*>...")`) to splice in a `Description` column. Fragile if markup changes or cells contain nested tags. | Pass descriptions directly into the table builder instead of post-parsing HTML with regex. |

### 1.2 Critical large-design & performance fixes

1. **Decouple `spec_routes.py` from full `model_of()` (defeats level-by-level loading):**
   - `socrtl/apps/api/spec_routes.py` (L111–L135): `run()` and `GET /api/spec` trigger full `DesignModel` deserialization (**330 s / 205 GB** on the 130k-instance GPU design) even for operations that only need `project.root_dir`:
     - `GET /api/spec`, `sections`, `save`, `image`, `lists`, `preview-section`, `external`, and **all draft specs** (which explicitly pass `None` instead of `model`).
   - Also holds the server's global write `lock` during read-only endpoints (`spec_preview`, `spec_registers`, `spec_sections`, `spec_for`, `spec_rtl_modules`), stalling other API requests while `suggest_registers` reads RTL files from disk.
   - Redundant work in `spec_routes.py`:
     - `GET /api/spec` (L122–L135) parses every `spec.yaml` twice (`details` loop + `is_draft(...)` comprehension).
     - `GET /api/spec/sections` (L161) constructs `SpecIn(ip=ip)` repeatedly inside the loop.
   - **Action:** Split route helpers into `project_root_only()` vs `model_required()` (and drop the global write lock for pure reads). Ensure Spec Studio respects RICA's level-by-level loading (`persistence/blocks.py`, `query_service/light.py`).
2. **Replace O(N) scans on `DesignModel` with `QueryService` indexes:**
   - `socrtl/services/spec_service.py` (L117–L128, `_facts()`) and `socrtl/services/spec_interfaces.py` (L77–L82, `rtl_buses()`) linearly scan `model.instances` and `model.endpoints` instead of using `QueryService` indexes (`inst_by_path`, `ep_by_inst_map`).
3. **Replace fragile regex RTL register scraping over time:**
   - `socrtl/services/spec_registers.py` reads raw `.sv`/`.v`/`.vhd` files from disk and matches `case (*addr*)` + literal `wdata`/`rdata`. It misses `if/else` decoders, macros/generated CSRs, bitfields, and `WO`/`W1C` semantics (labels any `wdata` write as `RW`), and takes the first `name <= CONST;` anywhere in the module as the reset value.
   - **Action:** Keep current helper as a fallback hint, move RTL extraction toward compiler-backed IR (`process_trees` / `expressions`), and add **SystemRDL / IP-XACT / CSV** import.

---

## Part 2 — Spec Studio Feature & UX Recommendations (Priority 2)

1. **Close the Draft ↔ RTL loop:**
   - Let engineers bind/promote a draft or imported copy (`New editable copy of design`) to a real RTL instance with an in-GUI **Spec vs. RTL diff** (missing/extra ports, width mismatches, unimplemented planned blocks), transitioning items from `planned` → `real` incrementally.
   - Expose existing `socrtl/services/spec_shells.py` (SV and VHDL module shell generation, currently CLI-only) as a GUI button, alongside **"Push draft ports to IO Studio"**.
   - Auto-append a revision history entry when `Update from RTL` detects added, removed, or resized ports, parameters, or blocks.
2. **Real register & memory-map support:**
   - Bitfield-level register tables + inline SVG `[31:0]` bit-field diagrams (`RW`/`RO`/`WO`/`W1C`/`RC`, reset values).
   - Import/export **SystemRDL, IP-XACT (XML), or CSV** as reliable register sources.
   - Address-map overlap detection, alignment checks, and reserved-gap visualization.
   - One-click collateral generation (to `out/`): C header (`.h`), SV register package (`_regs_pkg.sv`), and UVM RAL stub.
3. **Hardware-specific spec sections:**
   - **Clock, Reset & Power-Domain Summary** (reusing RTL + IO Studio metadata) + CDC/RDC crossing table.
   - **Interrupt & DMA Map** (source, trigger type, polarity, target ID).
   - **Requirements ↔ Verification Traceability IDs** (`FEAT-01` ↔ `VP-03` + test/assertion link).
   - **SoC / Subsystem Roll-up Page** composing child `spec/<ip>/` specs (combined address map, top clock/reset summary, child IP links, `review: ok / needs_review` status).
4. **Editor, review & workspace UX polish:**
   - Convert the single-scroll light-only modal (`SpecPanel.tsx`, hardcoded `background: "#fff"`) into a **themed tabbed workspace** (*Write* / *Architecture & Tables* / *Full Preview*) plus a Spec Library start view.
   - Replace the stacked `36vh` live preview iframe (above textarea, POST every 500 ms) with a toggleable **side-by-side split pane**; add `Ctrl+S` save shortcut and unsaved-changes guard on switch/close.
   - Replace `window.prompt` / `window.confirm` with inline popovers (better in desktop Qt WebEngine).
   - **Click-to-navigate SVG diagrams** (clicking a block/wire jumps to its description or table row — high value without needing full drag-and-drop editing yet).
   - **Spec Health / Sign-off Gate** summary bar + `socbuilder spec check --strict` for CI (unwritten required sections, `needs_review` drift, broken `[@...]` cross-refs, missing port descriptions, draft wiring warnings).
   - **DOCX / print-ready PDF export** (cover page, TOC, headers/footers) for teams/customers requiring non-HTML review artifacts.
   - Visually inspect and browser-test the currently uncommitted Spec Studio batch (requirements #6, #7, #8, #12, #18, #23, #24, #30, #31, #32, #37) before committing/releasing.

---

## Part 3 — ECR Studio Proposal

### 3.1 Goals & explicit boundaries

- **Goal:** Standardize how engineers author, visualize, review, and trace engineering changes across RTL, IO, Target Spec, and all non-RTL collaterals — replacing ad-hoc multi-sheet `.xlsx` workbooks with fast, VCS-friendly tooling integrated into HDL_BOX.
- **Explicit non-goals (keep scope lean):**
  - **Do NOT rebuild 3DS requirements management.** 3DS remains the requirements system; TS and ECRs store lightweight external reference IDs/links only (e.g., `SRD-4120`).
  - **Do NOT duplicate an existing project-level ECR dashboard.** If the team already tracks ECR lists in an existing dashboard / Redmine, focus HDL_BOX on (a) fast, standardized ECR authoring from scratch and (b) **automatic reflection into existing Target Specs, Change Record, Change Report, and Design Dossier**.
- **Reuse existing foundations:** `trace_service.py` already records `refs` (e.g., `ECR0001`, `RM304108`) on every applied change set (`changes/<plan-id>/applied.json` + `trace-amend.json`), and `review_service.py` / Dossier already filter diffs and logs by ECR. Today `ECR0001` is only a string label — ECR Studio provides the upstream structured record `spec/ecr/<ECR-ID>/` behind it.

### 3.2 Folder layout & VCS concurrency

Keep the established HDL_BOX rule: `spec/` = Git/SVN source of truth, `out/` = generated review deliverables (never overwritten).

```text
spec/
  ecr_template.yaml           # Project-standard rationale headings & collateral checklist
  <ip>/                       # Existing Target Specs (TS) — Spec Studio
    spec.yaml
    sections/*.md
  ecr/
    ECR0001/                  # One folder per ECR -> zero merge conflicts across parallel engineers
      ecr.yaml                # Metadata, status, owner, Redmine, 3DS refs, base ref, delta, collaterals
      rationale.md            # Background, purpose, proposed approach, trade-offs
      implementation.md       # Freeform notes, timing/FSM/drawing blocks, images
      images/                 # Pasted screenshots / figures
out/
  out_ECR0001_<date>/
    ecr/
      ECR0001_review.html     # Self-contained standardized review pack (attach/link to Redmine)
      ECR0001_summary.csv     # Optional spreadsheet export
```

- **Sibling to `spec/<ip>/`:** One ECR frequently impacts multiple IPs plus non-RTL collaterals (UPF, SDC, DFT, DV, FW). Keeping ECRs at `spec/ecr/` avoids duplicating an ECR across multiple IP folders.
- **Conflict-free IDs in parallel branches:** Validate IDs against `project.yaml` `trace.pattern`, or tie IDs directly to the Redmine ticket number (e.g., `ECR-304108` / `RM304108`) so two engineers on parallel branches never pick the same sequence number.

### 3.3 Core architectural rule: Shared, linkable, reusable diagrams (**Base + Delta Overlay**)

**Do NOT copy a full `spec/<ip>/` into an ECR.** Copies immediately drift under parallel ECRs and overwrite each other on merge.

Instead, **Spec Studio and ECR Studio share one architecture model** (`ports`, `blocks`, `interfaces`, `connections`, `outer`, `registers`, `parameters`) **and one freeform diagram layer** (`SpecDrawingEditor`, `timing`, `fsm` blocks with optional semantic `ref:` links to IPs/blocks), using a **Base + Delta Overlay**:

| Mode | `base:` field | How it works | Reusability |
|---|---|---|---|
| **1. Inherit & Modify from Target Spec** | `spec:<ip>` (plus pinned `base_sha` for stable reviews) | References `spec/<ip>/` and stores **only the delta overlay** (`add` / `modify` / `remove` rows + added/overlaid diagram notes, timing, FSM). | Parallel ECRs compose cleanly on the same IP; exact port/block/wire collisions are detected automatically; **1-click Promote → Target Spec** merges cleanly with `state: planned, origin_ecr: ECR0001` (zero redrawing). |
| **2. Inherit & Modify from Compiled RTL** | `rtl:<inst>` | Snapshots baseline via `spec_import.py`, stores delta overlay only. | Can later bootstrap a new `spec/<ip>/` or verify directly via `ecr check`. |
| **3. Create Freely from Scratch** | `none` | Full Spec Studio authoring (`SpecTables`, `SpecDrawingEditor`, `SpecFigureEditor` timing/FSM, images) for greenfield blocks or concept diagrams. | **1-click Promote → New Target Spec** creates `spec/<new_ip>/` directly from the ECR without re-entering tables or diagrams. |

**Shared renderer (`spec_diagram.py`) outputs both views from the same data:**
- **Unified Color-Coded Delta SVG:** green = `+ Added`, amber = `~ Modified`, dashed red = `- Removed`, neutral = unchanged.
- **Side-by-Side Before vs. After SVGs:** rendered dynamically from `base` and `apply(base, delta)`.

**Two-way cross-links:**
- ECR text/diagrams can reference spec anchors (`[@spec:dma_core#sec-design]`) and attach semantic `ref: <ip>.<block>` links on freeform drawing nodes.
- Promoted elements in `spec/<ip>/` keep `origin_ecr: ECR0001`, so Target Spec HTML displays clickable provenance badges back to the originating ECR.

### 3.4 How an engineer creates an ECR from scratch (5-step flow)

```mermaid
flowchart TD
    S1["1. Launch & Auto-Capture Baseline\nHierarchy/Schematic right-click -> New ECR\nor Spec Studio -> + New ECR"] --> S2["2. Rationale & Idea\nrationale.md with shared SpecToolbar\n(text, tables, images, timing, FSM, sketches)"]
    S2 --> S3["3. Edit Only What Changes\nToggle categories (Ports/IF/Regs/Diagrams/Params)\nStore Delta Overlay -> Auto Before/After Diff"]
    S3 --> S4["4. All-Collateral Impact Matrix\nAuto-hinted from Step 3 + manual UPF/SDC/DFT/DV/FW"]
    S4 --> S5["5. Export Review Pack -> Redmine Approval\nECR0001_review.html + Redmine summary snippet"]
    S5 --> S6["6. Parallel Implementation\nContext-ranked multi-select ECR picker on Apply\n+ Git/SVN [ECR0001] commit pickup"]
    S6 --> S7["7. Auto-Reflect Everywhere\nSpec HTML + Change Report + Design Dossier + ecr check"]
```

1. **Launch & Auto-Snapshot Baseline:**
   - Entry points: right-click instance in Hierarchy / Schematic / Properties → **`New ECR for this block...`**, or **Spec Studio → ECR tab → `+ New ECR`**, or CLI `socbuilder ecr new ECR0001`.
   - Minimal creation dialog: **ECR ID**, **Title**, **Redmine link** (optional while drafting), **Target IPs / Mode** (`spec:<ip>` / `rtl:<inst>` / scratch), and **Template**.
   - Auto-snapshots `Before` state (ports, bus interfaces, parameters, sub-blocks/connections, registers) with zero manual retyping.
2. **Write Rationale & Idea:**
   - Standardized headings from `spec/ecr_template.yaml` (*Background / Problem*, *Purpose / Goal*, *Proposed Approach & Trade-offs*).
   - Reuses `SpecToolbar` (formatting, tables, images, symbols, cross-refs, timing waveform editor, FSM editor, freeform drawing).
3. **Edit Only What Changes → Compact Before/After Diff:**
   - Engineer ticks only impacted categories: `Ports / IO`, `Interfaces / Wiring`, `Registers`, `Diagrams / Timing / FSM`, `Parameters`, `Other Collaterals`.
   - Opens pre-filled with baseline using shared `SpecTables` / `SpecDrawingEditor` / `SpecFigureEditor`.
   - Stores **only the delta**; even on a 300-port block, the review output highlights only the changed rows (`+ ADD`, `~ MOD 8→16`, `- DEL`) and side-by-side / unified delta SVGs.
4. **Fill All-Collateral Impact Matrix:**
   - Template-driven rows (`Target Spec`, `RTL`, `IO / Pinout`, `Registers`, `Clocks / CDC`, `UPF / Power`, `SDC / Timing`, `DFT`, `Synthesis / Floorplan`, `DV`, `FW / SW`, `Validation`).
   - Categories edited in Step 3 are auto-marked `Impacted: YES` with a draft summary (e.g., `"+3 ports, ~1 width, +2 regs"`). Engineer completes remaining rows with owners, ticket links, and statuses.
5. **Export Standardized Review Pack for Redmine:**
   - One click writes `out/out_ECR0001_<date>/ecr/ECR0001_review.html` and copies a concise **Redmine summary snippet** to clipboard.
   - After leader approval on Redmine (e.g., `RM304108`), set `redmine: RM304108` and `status: approved`.

### 3.5 Parallel-safe attribution & automatic reflection

**Do NOT use a global sticky `Active ECR = ECR0001` auto-fill mode.** In a large project with 20+ engineers and dozens of approved ECRs running in parallel, a forgotten sticky selection silently corrupts the audit trail.

Instead:
- **Context-ranked multi-select ECR picker on Apply:** When applying a change in Change Set, Connectivity, Schematic, RTL Editor, IO Studio, or Recipe, prompt explicitly for ECR attribution with smart ranking:
  1. `★ Matches this IP` — Approved/Implementing ECRs whose `ips` / `base` / `delta` touch the edited module/instance.
  2. `Assigned to me` — Other open ECRs where the user is owner or collateral owner.
  3. All open ECRs (searchable by ID, title, or Redmine `#`).
  - Supports **multi-ECR selection** (one edit can satisfy two overlapping ECRs) and `"No ECR (cleanup/bugfix) + mandatory reason"`.
  - Optional **per-Change-Set / per-Recipe ECR binding** lets engineers keep separate named drafts for `ECR0001` and `ECR0007` side-by-side without global state.
- **External Git/SVN commit pickup:** Scan commit messages matching `[ECR0001]` or `RM304108` so edits made outside HDL_BOX also appear in the ECR's implementation record.
- **Parallel overlap detection:** Automatically warn during review and export when two open ECRs modify the same `ip.port`, `ip.block`, `ip.wire`, or `ip.register`.
- **Live `ecr check`:** Evaluate each ECR's resolved planned `After` state against the latest compiled RTL snapshot independently (e.g., `4/4 planned port changes match`).

**Automatic reflection into existing outputs (single join key = `ECR0001`):**

| Existing Output | What Automatically Reflects `ECR0001` |
|---|---|
| **Target Spec HTML** (`spec/<ip>/`) | Auto-generated **ECR History** section listing all ECRs touching `<ip>` (title, status, Redmine link, summary, link to ECR review pack) + `origin_ecr` provenance badges on promoted items + 1-click **Promote ECR → Target Spec**. |
| **Change Report** (`review_service` → `report.html`) | Under **By ECR → ECR0001**, displays ECR title, Redmine link, rationale summary, Collateral Impact Matrix status, overlap warnings, and Planned-vs-Actual RTL check right above the real RTL diffs and equivalence results. |
| **Design Dossier** (`dossier.html`) | Enriches the existing Change Record table with the same ECR metadata, rationale snippet, and collateral closure summary. |
| **Change History UI** (`trace_service`) | Clicking `ECR0001` navigates directly to `spec/ecr/ECR0001/` in ECR Studio. |

### 3.6 Bidirectional ECR ↔ Spec Sync (Promote, Update from ECRs, Governance & Rollback)

Both push (ECR author) and pull (IP owner) operate over the same **delta + `origin_ecr` provenance tags**, so parallel ECRs compose cleanly and never blindly overwrite manual prose or another ECR's edits.

1. **Push — `Promote ECR → Target Spec` (from ECR Studio):**
   - **Greenfield (`base: none`) → bootstrap new `spec/<new_ip>/`:** generates `spec.yaml` + `sections/*.md` directly from the ECR's ports, blocks, interfaces, connections, registers, parameters, and timing/FSM/drawing figures, tagging created elements with `state: planned, origin_ecr: ECR0001` and recording `promoted_to: spec:<new_ip>` on the ECR.
   - **Existing IP (`base: spec:<ip>`) → 3-way merge preview:**
     - `add`: inserts row with `state: planned, origin_ecr: ECR0001`.
     - `modify`: compares `before` against current `spec/<ip>/`. If it matches, applies cleanly with `origin_ecr: ECR0001`. If a parallel ECR already modified that exact item, flags a **field-level conflict** for explicit resolution instead of clobbering the other ECR.
     - `remove`: marks the row `state: removing, origin_ecr: ECR0001` (dropped cleanly once RTL removes it).
     - Prose & figures (`rationale`, `timing`, `fsm`, `drawing`): never overwrites existing hand-written text; lets the user pick a target section and appends a tagged block (`origin_ecr: ECR0001 (RM304108)`).

2. **Pull — `Update Spec from ECRs` (IP-owner batch sync inside Spec Studio):**
   - When opening `spec/<ip>/`, Spec Studio scans `spec/ecr/*/` for ECRs targeting `<ip>` that are unsynced or revised since the last sync, surfacing a top banner:
     `3 ECRs pending sync: ECR0001 (Approved) · ECR0008 (Verified) · ECR0012 (Revised)  [Review & Update Spec from ECRs...]`
   - Opens a **batch merge preview** (ordered by approval date) where the IP owner ticks which ECRs to pull in (skipping `Draft` by default), resolves any cross-ECR field conflict once in place, and selects target sections for appended diagrams/notes.
   - Tracks sync state in `spec/<ip>/spec.yaml`:
     ```yaml
     synced_ecrs:
       - {id: ECR0001, rev: "f83a19", at: "2026-12-31"}
       - {id: ECR0008, rev: "9c21b0", at: "2026-12-31"}
     ```
     If `ECR0008` is edited later, its `rev` hash changes and Spec Studio automatically flags it as updated since last sync. Auto-refreshes the spec's ECR History chapter.

3. **3-State Governance (`Update from ECRs` + `Update from RTL`):**

   | Synced from ECR? | Matches Compiled RTL? | Spec State | Meaning |
   |---|---|---|---|
   | **Yes (`ECR0001`)** | **Yes** | `real` (green) | Approved ECR is implemented in RTL and reflected in Spec (`origin_ecr` retained). |
   | **Yes (`ECR0001`)** | **No** | `planned` (amber) | Approved ECR is in Spec, waiting for RTL; auto-graduates to `real` once `Update from RTL` sees a match. |
   | **No** | **Changed in RTL** | `needs_review` (red) | **Untracked RTL drift** — RTL changed without a matching synced ECR. |

4. **Clean Rollback (`Revert ECR from Spec`):**
   - If an ECR is cancelled or deferred after promotion/sync, `origin_ecr: ECR0001` lets Spec Studio cleanly locate and revert only `ECR0001`'s rows and appended blocks without disturbing parallel ECRs (`ECR0002`) or unrelated prose.

### 3.7 Minimal `spec/ecr/ECR0001/ecr.yaml` schema

```yaml
id: ECR0001
title: Add Q-Channel Low-Power Handshake to dma_core
status: implementing          # draft | review | approved | implementing | verified | closed | rejected
owner: baophan
redmine: RM304108             # expands via project.yaml trace.links.RM
external_refs: [SRD-4120]     # optional 3DS ref IDs (links only; 3DS remains source of truth)
ips: [dma_core, pmu_ctrl]
created: "2026-12-31"
approved_by: leader_name
approved_at: "2026-12-31"

# Base + Delta Overlay (shared architecture model; never duplicates full target spec)
targets:
  - ip: dma_core
    base: spec:dma_core       # spec:<ip> | rtl:<inst> | none (greenfield scratch)
    base_sha: "a1b2c3d4"      # pinned for stable review snapshots
    delta:
      ports:
        - {op: add, name: qreqn, direction: input, width: 1, note: "2FF sync inside dma_core"}
        - {op: add, name: qacceptn, direction: output, width: 1}
        - {op: add, name: qdeny, direction: output, width: 1}
        - {op: modify, name: dma_cfg, before: {width: 8}, after: {width: 16}, note: "bit[8] = lp_enable"}
      blocks:
        - {op: add, name: icg_dma, source: planned, note: "gates dma_clk when idle"}
      registers:
        - {op: add, offset: "0x24", name: LP_CTRL, bits: "[0]", access: RW, reset: "0", desc: "lp_en"}
        - {op: add, offset: "0x28", name: LP_STAT, bits: "[1:0]", access: RO, reset: "0", desc: "qstate"}
      figures:
        - {id: qch_timing, kind: timing, mode: add, ref: dma_core}

collaterals:
  - {kind: Target Spec,     impacted: true,  owner: baophan, summary: "Add Q-ch section & regs", ref: "spec/dma_core", status: done}
  - {kind: RTL,             impacted: true,  owner: baophan, summary: "Q-ch FSM + ICG + wiring", ref: "ECR0001",       status: done}
  - {kind: IO / Pinout,     impacted: true,  owner: baophan, summary: "+3 ports, widen dma_cfg", ref: "io:dma_core",   status: done}
  - {kind: Registers / CSR, impacted: true,  owner: baophan, summary: "+LP_CTRL, +LP_STAT",      ref: "dma.rdl",       status: done}
  - {kind: UPF / Power,     impacted: true,  owner: minh,    summary: "Retention on LP_CTRL",    ref: "upf/dma.upf",   status: in_review}
  - {kind: SDC / Timing,    impacted: true,  owner: minh,    summary: "False path async qreqn",  ref: "sdc/dma.sdc",   status: open}
  - {kind: DV,              impacted: true,  owner: linh,    summary: "Q-ch deny/CDC tests",     ref: "RM304512",      status: open}
  - {kind: FW / Driver,     impacted: true,  owner: tuan,    summary: "Enable LP_CTRL[0]",       ref: "RM304520",      status: open}
  - {kind: DFT,             impacted: false, owner: "",      summary: "No scan impact",          ref: "",              status: na}
```

### 3.8 Suggested phased rollout

1. **Phase 1 — Spec Studio Stability & Large-Design Decoupling:** Fix the 10 bugs in Part 1.1, decouple `spec_routes.py` from full `model_of()` and global `lock`, replace linear scans with `QueryService` indexes, and visually verify/commit pending Spec Studio work.
2. **Phase 2 — ECR Studio Core (`spec/ecr/<ID>/`) + Base/Delta Diagrams:** Implement `ecr_template.yaml`, `New ECR` launcher (3 base modes: `spec:<ip>`, `rtl:<inst>`, `none`), shared `SpecToolbar`/`SpecTables`/`SpecDrawingEditor` delta overlay, unified color-coded Delta SVG + side-by-side Before/After SVG, All-Collateral Impact Matrix, and `ECR<ID>_review.html` export + Redmine snippet.
3. **Phase 3 — Parallel-Safe Integration, Spec Sync & Reflection:** Context-ranked multi-select ECR picker on Apply, per-change-set ECR binding, parallel overlap warnings, `ecr check` vs compiled RTL, Git/SVN `[ECR...]` commit pickup, bidirectional **Promote ECR → Spec** & **`Update Spec from ECRs`** (with `synced_ecrs`, `origin_ecr`, 3-state governance, and rollback), and automatic enrichment of **Target Spec HTML**, **Change Report**, and **Design Dossier**.
4. **Phase 4 — Spec Studio Depth & UX Polish:** Tabbed dark-themed workspace, side-by-side live preview, bitfield registers + SystemRDL/IP-XACT/CSV, Clock/Reset/Power/CDC summary, Draft→RTL bind + GUI shells button, SoC roll-up page, and DOCX/PDF export.

---

## Part 4 — Live-Trial Findings & Next Additions (2027-01-01, post-`3564194`)

After RICA shipped commit `3564194` (ECR GUI screen, `EcrPick` on Apply, dossier fallback ECR table, draft preview without write lock, review fixes), a live browser trial and code review surfaced the concrete fixes and next feature requests below.

### 4.1 Immediate bug fixes from `3564194` & live browser trial

1. **3-way case-sensitivity fix (Windows NTFS vs. GUI vs. ECR):**
   - Today NTFS treats `spec\rgx` and `spec\RGX` as the same folder (backend refuses `RGX` as *"already exists"*), while `SpecPanel.tsx` (`specs.includes(ip)`) and `ecr_service.records_of()` (`ip in r["ips"]`) are both case-sensitive — silently breaking `ECR0001` (`IPs: RGX`) → `spec/rgx` linking and confusing the `New ...` buttons.
   - **Fix:** Match spec names case-insensitively in `SpecPanel.tsx` (`s.toLowerCase() === ip.toLowerCase()`) and `ecr_service.records_of()` (plus match a spec's `module` / `instance` and planned sub-blocks). Reject case-colliding spec names in `new_spec` / `copy_in` on **all OSes** so Linux never creates `spec/rgx` + `spec/RGX`.
2. **Remove sticky `localStorage` prefill in `useEcrInput()` (`gui/src/components/Ecr.tsx` L61–76):**
   - Pre-filling `refs` from `socbuilder.lastEcr` causes `EcrPick.toggle()` to append a second ECR (silently stamping `"ECR0001 ECR0007"`) or silently reuse a stale ECR on Apply. Toggling a checkbox also resets `link: ""` unconditionally, erasing a manually typed link.
   - **Fix:** Default `refs` to `""` when open ECRs exist in `EcrPick` (require explicit selection for parallel safety), and preserve manual links for non-toggled entries.
3. **Timing editor `422` in `EcrPanel` (`EcrPanel.tsx` L103 + `SpecFigureEditor.tsx` L47):**
   - `EcrPanel` passes `ip="ecr/ECR0001"` to `SpecFigureEditor`, which calls `GET /api/spec/signals?ip=ecr/ECR0001` → rejected with `422 "not a spec name"`.
   - **Fix:** Extend `/api/spec/signals` to accept `ecr/<ID>` (returning ports/pins from the ECR's listed `ips`), or skip the request cleanly when `ips` is empty.
4. **`design_dossier` temp-dir ECR bug (`socrtl/services/spec_export.py` L345–352):**
   - When generating a fallback dossier for a block with no written `spec/<ip>/`, `design_dossier` creates a temporary spec in `Path(tmp)` and calls `render_spec(..., Path(tmp), ip)`. `records_of(Path(tmp), ip)` scans the empty temp folder instead of `project.root_dir`, dropping all ECRs from `ECR history`.
   - **Fix:** Pass real `project.root_dir` for `records_of()` regardless of where the temp spec files live.
5. **Visual & form bugs observed in screenshots:**
   - **Sticky preview header overlap:** the dark-navy `<ip> Docs` sticky bar inside the preview iframe covers scrolled table headers (`Offset | Name | Bits | Access | Reset | Description`).
   - **Light/dark theme clash:** `SpecPanel.tsx` hardcodes `background: "#fff"` while inheriting dark-theme `<input>` / `<button>` colors from app CSS, making form rows/impact tables look like heavy dark bars on bright white.
   - **Collateral `Status` UX:** change `Status` in `EcrPanel.tsx` from a free-text `<input>` to a `<select>` (`open | in_review | done | n/a`) and auto-set `n/a` when `Impacted` changes to `no`.
   - **Unsaved guard on `New ECR`:** `create()` (`EcrPanel.tsx` L40) creates the new folder on disk before checking `dirty` on the currently open ECR — confirm discard first.
   - **Redmine input guidance:** `#12345` won't link unless `project.yaml` `trace.links` defines `#`; show the project's configured prefix (e.g., `RM12345` or full `http://...` URL) in the placeholder/tooltip.

### 4.2 Navigation, delete, & ECR browser

1. **2-way clickable ECR ↔ Spec links + IP picker:**
   - Replace/augment the bare `IPs` text input in `EcrPanel.tsx` with a searchable dropdown/checklist of existing specs and design blocks (warning gently if a typed IP has no spec yet).
   - Under `Open: <ip>` in `SpecPanel.tsx`, show clickable `Linked ECRs: [ECR0001: ...]` chips (opening that ECR directly).
   - Inside `EcrPanel.tsx`, show clickable `[Open spec: rgx]` chips for each linked IP.
2. **Delete Spec & Delete ECR buttons:**
   - Add explicit **Delete spec** and **Delete ECR** buttons with confirmation naming the exact folder (`spec/<ip>/` or `spec/ecr/<ID>/`).
   - Before deleting an ECR, warn if applied change sets in `changes/` reference it (and never delete `changes/` history).
   - Backend: `DELETE /api/spec/{ip}` and `DELETE /api/spec/ecr/{id}` under the write lock, rejecting traversal and non-matching folders.
3. **ECR `Browse...` + search/filter + quick-edit diagrams:**
   - Mirror Spec Studio's `Browse...` (`PathBrowser` picking an external `ecr.yaml` → read-only preview → **Copy into this project** or **Edit original**).
   - Add a quick search/filter box + `"hide closed/rejected"` toggle on the ECR list so it stays usable at 20+ ECRs.
   - Add the `"Diagrams in this section"` quick-edit buttons (already in `SpecPanel.tsx`) to `EcrPanel.tsx`.

### 4.3 Universal cross-document reuse & cloning (Spec ↔ Spec, ECR ↔ ECR, Spec ↔ ECR)

Any Spec or ECR should be able to extract, reference, include, or clone **tables, figures, diagrams (`drawing`/`fsm`/`timing`), register tables, or sections** from **any other Spec or ECR** — always keyed by stable anchor IDs (`{#tbl-...}`, `{#fig-...}`, `{#sec-...}`), never fragile display numbers (`Table 1-1`).

1. **`Insert from Spec / ECR...` button in `SpecToolbar` (shared by both studios):**
   - Pick any source Spec or ECR → list its anchored Tables, Figures, Diagrams, and Sections → choose one of 3 modes:
     - **Link:** `[@spec:spec2#tbl-prio]` or `[@ecr:ECR0001#fig-qchan]` → resolves to live numbering with a clickable link.
     - **Live Include (transclusion):** `{{include: spec/spec2#tbl-prio}}` or `{{include: ecr/ECR0001#fig-qchan}}` → embeds the rendered item at preview/export time, auto-numbered in the host document (e.g., `Table 4-2`) with a subtle `from ECR0001` note. Edit once, always in sync.
     - **Clone / Copy snapshot:** copies the Markdown source (and copies any referenced `images/*` into the destination folder) so the engineer can edit it independently (e.g., copying `Table 3-1` from a Spec into an ECR to author the "After" version).
2. **`Clone Spec` and `Clone ECR` actions:**
   - Create a new Spec or ECR initialized from an existing one (copying structure/text/images under a new validated name/ID, never overwriting).

### 4.4 Code & diff snippets in `SpecToolbar` (Tcl, Perl, SV, VHDL, SDC, UPF, ...)

Engineers often need to document script, constraint, or RTL changes (`tcl`, `perl`, `sdc`, `upf`, `sv`, `vhdl`, `python`, `bash`, `yaml`, `diff`) directly inside Spec Studio or ECR Studio.

1. **`Code / Diff` button in `SpecToolbar`:**
   - Choose language (`tcl`, `perl`, `sv`, `vhdl`, `sdc`, `upf`, `python`, `bash`, `yaml`, `diff`, or custom) plus optional caption/anchor (e.g., `Code: SDC clock-group update {#code-sdc}`).
   - **Before / After Diff mode:** two side-by-side paste boxes (*Before* vs. *After*) that automatically generate a unified ```` ```diff ```` fenced block.
2. **Self-contained offline HTML rendering (zero external JS/CDN):**
   - Render ```` ```diff ```` blocks with green (`+`), red (`-`), and blue (`@@`) highlighting, line numbers, language badge, and a copy button.
   - Lightweight server-side syntax highlighting (keywords / comments / strings) for `tcl`, `perl`, `sv`, `vhdl`, `sdc`, `upf`, `python`, and `bash`.

### 4.5 Scope-filtered export (Spec & Design Dossier)

When exporting a scope `S` (e.g., `soc_top.u_dma`):
1. **Collect all In-Scope ECRs** (union of):
   - ECRs whose `ips` match `S`'s spec name, module name, **or any sub-instance/sub-block inside `S`** (including uncompiled/planned sub-blocks in draft specs).
   - ECRs tagged on applied change sets whose modified files belong to `S`'s RTL closure / filelist.
   - Always read `spec/ecr/` from the real `project.root_dir` (fixing the `Path(tmp)` bug in §4.1.4).
2. **Display cleanly in two linked places:**
   - **`ECR history` chapter:** columns `ECR | Title | Status | Scope (This block / Sub-block u_fifo / Applied in RTL / Planned) | Redmine | Why | Impact`, linking each applied ECR to its diff in Appendix B.
   - **`Appendix B: Changes and review`:** default the ECR filter chips to **In-Scope ECRs** (with a `"Show all project ECRs"` toggle) so reviewers see only relevant ECR records, RTL diffs, and equivalence checks.
   - *(Optional)* Bundle/link each in-scope `ECRxxxx_review.html` inside `out/out_<scope>_<date>/` so offline reviewers can click straight into the full ECR page.

---

## Part 5 — Diagram, Waveform, FSM & Editor Enhancements + `a143c64` Cleanups (2027-01-02)

### 5.1 Small edge-case cleanups from commits `aef69c1`–`a143c64`

1. **4-backtick code fences (` ```` `) in `socrtl/services/spec_export.py` `markdown()` (L59–69):**
   - `SpecToolbar.tsx` outputs ```` ````tcl ```` when code contains ```` ``` ````, but `markdown()` checks `startswith("```")` and `line.strip()[3:]`, misreading the language as ``"`tcl"`` and closing early on inner triple backticks. Match opening/closing fence length via `re.match(r"\s*(`{3,})(.*)", line)` (as `spec_reuse.py` already does).
2. **`_only_ecrs` & redundant recompute in `socrtl/services/spec_export.py` (L291–300):**
   - Reuse `ecrs` from line 294 instead of calling `scoped_records(..., _scope_names(...), _applied_in(...))` a second time, and pass `sorted({r["id"] for r in ecrs} | applied)` so RTL-applied ECRs without a `spec/ecr/` folder aren't hidden in Appendix B.
3. **Reserve `"ecr"` in `socrtl/services/spec_service.py` (`new_spec`, L193–197) & `spec_external.py` (`copy_in`):**
   - `delete_spec()` already rejects `ip.lower() == "ecr"`, but `new_spec()` and `copy_in()` still allow creating a spec named `ecr`, colliding with `spec/ecr/<ID>/`.
4. **`GET /api/spec/ecr/external` in `socrtl/apps/api/spec_routes.py` (L450–458):**
   - Pass `needs_root=False` to `read_files` so it never triggers full `model_of()`, and compare `ecr` / `spec` / `ecr.yaml` names case-insensitively on Windows.
5. **Minor hygiene:**
   - Skip fenced code blocks in `spec_reuse.expand()` (L109) so literal documentation examples stay untouched.
   - Number captioned code blocks as `Code` / `Listing` instead of `Table` (e.g., support `Code:` caption in `spec_format.py` + `spec_reuse.py`).
   - Reset `SPEC_DIR` `ContextVar` in a `try/finally` block inside `render_spec`, `preview_section`, and `render_ecr`.

### 5.2 Block & flow diagrams (` ```drawing ` — `spec_drawing.py` + `SpecDrawingEditor.tsx`)

- **Wire stroke styles, color & bidirectional arrows:**
  - e.g., `wire a b arrow dashed red "async req"`, `wire a b both bus green "AXI4"`, supporting `solid | dashed | dotted`, color palette, and `arrow | both | line | bus`.
- **Shape border styles:**
  - e.g., `shape u_icg box green dashed "icg_dma (planned)"` (`solid | dashed | dotted`) for planned, optional, power-gated, or ECR-added blocks.
- **Domain / subsystem grouping containers:**
  - e.g., `group pd_gpu blue dashed "PD_GPU (0.75V)" : u_core u_l2` — tinted dashed frame for Power Domains (UPF), Clock Domains (CDC), or subsystems.
- **Parent / child (nested) blocks:**
  - In ` ```drawing ` (`spec_drawing.py` + `SpecDrawingEditor.tsx`): optional `Parent` column (`shape u_fifo box blue "FIFO" in u_dma`). The parent automatically expands as a labeled container around its children (supporting multi-level nesting), with wires routing between sibling children, from outside blocks into a child, or to the parent boundary.
  - In draft Architecture (`SpecTables.tsx` + `spec_draft.py`): optional `parent` column on the `blocks` table so engineers can sketch 2-level hierarchy right inside a draft spec without creating separate specs for tiny sub-blocks.
- **Notes / comments on both blocks and wires:**
  - **Block notes:** yellow callout box with a dashed leader line (`note u_icg "Added in ECR0001: gates clk when idle"`), or floating `note "..."`, plus compact subtitle / SVG `<title>` hover text.
  - **Wire notes:** optional `Note` column on wire rows (`wire a b arrow dashed red "qreqn" note "2-FF sync (CDC)"`, and `note` column on `SpecTables` `connections`). Long notes render as numbered badges (`①`, `②`) on the wire (with hover tooltip) and list full note text in a clean Notes legend below the SVG so wires stay uncluttered.
- **Multi-line labels (`\n`), auto box width & legend:**
  - Allow `\n` inside `"..."`, size boxes to fit long IP/block names cleanly, and support optional `legend` lines (e.g., `dashed = planned / control`).
- **Minimal layout hints (without drag-and-drop):**
  - `same u_cpu u_dma` — keep two blocks aligned in the same column/row.
  - Optional wire port side `top` / `bottom` so `clk`, `rst_n`, and power lines enter from the top or bottom while data buses flow left → right.
- Expose all new options in `SpecDrawingEditor.tsx` with hover tooltips and document them in `socrtl/guides/GUI_SPEC.md`.

### 5.3 Timing waveforms (` ```timing ` — `spec_figures.py` + `SpecFigureEditor.tsx`)

- **Causal / latency arrows between signal edges:**
  - e.g., `arrow qreqn@2 -> qacceptn@4 dashed red "T_resp <= 2 cyc"`.
- **High-Z (`z` / `Z`) & time-gap breaks:**
  - Render `z` / `Z` as a mid-level dashed line (instead of a bus value `"z"`).
  - Add `gap 4 "N cycles"` to draw a vertical zigzag break across all signals.
- **Phase brackets, vertical event lines & numbered notes:**
  - `span 1..3 blue "Write burst"` — bracket above cycle numbers.
  - `mark 2 red dashed "T0: req"` — vertical colored dashed/solid reference line across all rows.
  - `note 2 "Master drives qreqn=0"` — renders `①`, `②` badges on the timeline with a clean notes list below (no overlap with waves).
- **Multi-clock / divider & inverted clock support:**
  - e.g., `clock 8 /2`, `clock_inv` for CDC diagrams showing fast/divided or inverted clocks together.
- Expose controls in `SpecFigureEditor.tsx` with hover tooltips and update `socrtl/guides/GUI_SPEC.md`.

### 5.4 State machines (` ```fsm ` — `spec_figures.py` + `SpecFigureEditor.tsx`)

- **State colors, dashed borders & outputs:**
  - e.g., `state QUIESCE yellow dashed "drain=1"` (highlight error states red, low-power green, planned/ECR-added dashed).
- **Transition stroke styles & colors:**
  - e.g., `RUN -> ERR : timeout [red dashed]` for error, reset, or ECR-added paths.
- **Explicit reset entry arrow:**
  - Short incoming `rst_n` arrow pointing into the reset state.
- **Register bitfield diagram (` ```bits ` — `spec_figures.py`):**
  - Pure-SVG 32-bit / 64-bit datasheet bitfield box diagram (e.g., `31:16 Reserved RO 0`, `15:8 BURST RW 0`, `0 EN RW 0`) showing bit indices across the top, colored field boxes inside, and access/reset values underneath (with optional auto-generation straight from a Register table row).

### 5.5 Shared editor convenience (`SpecToolbar.tsx` + `spec_export.py`)

- **Undo / Redo (`Ctrl+Z` / `Ctrl+Y`), `Ctrl+S` save & crash recovery:**
  - Lightweight 30-step undo/redo stack in `SpecToolbar.tsx` (because programmatic `setDraft(...)` updates wipe the browser textarea's native undo history), plus `Ctrl+S` save shortcut and `localStorage` crash-recovery draft cleared on Save.
- **`Ctrl+V` clipboard screenshot paste** directly into Spec and ECR textareas (auto-uploads via `POST /api/spec/image` and inserts `![screenshot](images/...)`).
- **Callout / admonition boxes** (`Note:`, `Warning:`, `Important:`) rendered as tinted left-border reference-manual boxes, with a toolbar insert button.
- **Download / Copy diagram as `.svg` / `.png`** button on rendered diagrams, waveforms, and FSMs (hidden in `@media print`).

### 5.6 Rich tables: format, merge, split & Excel paste (`spec_export.py` + `SpecToolbar.tsx`)

- **Plain-text, Git/SVN-diffable Markdown conventions (no raw HTML):**
  - **Horizontal merge (`colspan`):** `>` merges the cell with the cell to its left.
  - **Vertical merge (`rowspan`):** `^` merges the cell with the cell above it.
  - **Column alignment:** honor standard separator-row alignment (`:---` left, `:---:` center, `---:` right) in `spec_export.py` instead of discarding it.
  - **Cell / row shading:** optional `{bg:green|red|yellow|blue|gray}` prefix reusing the diagram/waveform soft palette (ideal for ECR `+ Added` / `~ Modified` / `- Removed` rows and grouped headers).
  - **Multi-line cells:** `\\` renders as `<br>` inside the cell without breaking the Markdown table row.
  - **Multi-row headers:** allow 2+ header rows above the `|---|` separator (e.g., grouped `Before` spanning `Width | Domain` and `After` spanning `Width | Domain`).
  ```markdown
  | Signal  | Before | >      | After          | >      |
  | ^       | Width  | Domain | Width          | Domain |
  |---------|:------:|:------:|:--------------:|:------:|
  | dma_cfg | 8      | clk_a  | {bg:yellow} 16 | clk_a  |
  | qreqn   | -      | -      | {bg:green} 1   | clk_a  |
  ```
- **Visual Table Grid controls in `SpecToolbar.tsx`:**
  - **Merge & Split:** `Merge →` (`colspan`), `Merge ↓` (`rowspan`), and `Split` (unmerges back to normal cells), with live `colSpan`/`rowSpan` preview inside the grid.
  - **Row & column editing anywhere:** `+ Row above / below`, `+ Col left / right`, `Delete row / col`, and `Move row ↑ / ↓` (replacing append-only / delete-last-column limits).
  - **Formatting:** per-column `Align (L / C / R)`, per-cell `Fill colour` (`none | green | yellow | red | blue | gray`), `Header rows` toggle (1 or 2+), and `Shift+Enter` for cell line breaks (`\\`).
  - **Paste from Excel / TSV:** paste tab-separated spreadsheet cells directly into the grid to populate rows and columns in one step.
  - **`copy CSV` button on rendered HTML tables** (like `copy` on code blocks, hidden in `@media print`).

### 5.7 Headings, font size & text formatting (`spec_format.py` + `SpecToolbar.tsx`)

- **`Heading...` dropdown on `SpecToolbar` (shared by Spec Studio & ECR Studio):**
  - `Paragraph`, `Heading 2 (##)`, `Heading 3 (###)`, `Heading 4 (####)` with optional `{#sec-name}` anchor (auto-numbered in Spec HTML and reusable via `Insert from Spec / ECR...`).
- **Semantic font sizes (avoiding messy arbitrary pixel overrides):**
  - `Size...` dropdown: `Small` (`{small:...}` for footnotes/annotations), `Normal`, and `Large` (`{large:...}` for callout titles).
  - Optional document-wide print/export scale (`Compact 12px` / `Standard 14px` / `Large 16px`) via `spec_template.yaml` or preview bar.
- **Missing hardware-spec formatting buttons:**
  - **Strikethrough** (`~~removed~~` — great for ECR inline removals).
  - **Inline code** (`` `sig_name` `` — already rendered in `spec_format.py`, just needs a toolbar button).
  - **Numbered list** (`1. ` — for reset/programming sequences).
  - **Subscript / Superscript** (`~sub~`, `^sup^` — for `V_DD`, `t_su`, `t_hold`, `2^32`).
  - **Active-low signal overbar** (`!rst_n!` → `rst_n` with CSS overbar).
  - **Horizontal divider** (`---`) to separate sections or Before/After blocks.

### 5.8 Recommended 3-batch execution order for Part 5

1. **Batch A (Stability & Everyday Editor):** §5.1 `a143c64` cleanups + Undo/Redo, `Ctrl+S`, crash recovery, `Ctrl+V` screenshot paste, callouts, `Heading`/`Size`/formatting/overbar (§5.5, §5.7).
2. **Batch B (Visual Diagrams, Waveforms & Register Bits):** ` ```drawing ` (dashed/colors/groups/parent-child/notes/`same`/top-bottom), ` ```timing ` (arrows/z/gap/span/mark/notes/multi-clk), ` ```fsm ` styles, ` ```bits ` register bitfield diagram, and `.svg`/`.png` export (§5.2–5.4).
3. **Batch C (Rich Tables):** `>`/`^` merge/split, alignment, `{bg:...}` shading, multi-line, multi-row headers, full grid controls, Excel/TSV paste, and `copy CSV` (§5.6).
