# Spec Studio: step 1 design (draft for review, not implemented)

## 1. Scope
**In:** a spec for one IP of an existing, compiled design: create, edit, check against RTL, export.

**Out (later steps):** drafting without RTL (step 2), module shells and full spec-vs-RTL comparison (step 3), diagram editor for planned blocks (step 4), human-style auto diagrams, SoC level, logic / gate views, AI-drafted text, Word output.

## 2. Folder layout
```text
spec/
  spec_template.yaml       project template (optional; a built-in default otherwise)
  <ip>/
    spec.yaml              module, level, template version, status, blocks, ports, ECR history
    sections/<id>.md       one file per written or table section
out/out_<what>_<date_time>/spec/spec_<ip>.html
```
`spec/` is source and goes into SVN / Git. `out/` is generated.

## 3. Template
The spec is an **implementation specification**: it says how the design works, in enough detail to implement and verify it. The built-in template is `DEFAULT_TEMPLATE` in `socrtl/services/spec_service.py`; `spec/spec_template.yaml` replaces it.

| Kind | Sections |
|---|---|
| Written | overview, functional description, operation, detailed design, performance and timing, low power and DFT, limitations and open issues |
| Table | features and requirements, registers, interrupts and errors, verification points |
| Generated | block diagram, interfaces and I/O, clocks and resets, parameters |

Detailed design has one block per direct sub-block: function, operation, state machine, datapath and buffers, control and handshake, timing and latency, corner cases and errors. `required: true` marks sections `spec check` will insist on (not implemented yet).

- IDs are stable; titles and order may change.
- A section removed from the template keeps its file and is reported as unused.
- A `generated` section accepts hand-written content when there is no RTL.

## 4. Spec data
```yaml
module: dma_top
level: ip
template_version: 1
status: draft            # draft | reviewed
blocks:
  - {name: arbiter, state: real, rtl: dma_top.u_arb, review: ok}
ports:
  - {name: clk, state: real, direction: input, width: "1", description: System clock}
history:
  - {rev: "1.1", ecr: ECR0012, blocks: [arbiter], summary: Add priority option}
```
`state` is `real` or `planned`. `review` is `ok` or `needs_review`. Regeneration updates facts and never overwrites descriptions or section files. A port or block gone from the RTL is reported, not deleted.

## 5. Commands (proposed)
| Command | Does |
|---|---|
| `spec new IP --instance PATH` | create `spec/<ip>/` from the template and the snapshot |
| `spec refresh IP` | update facts, mark affected blocks `needs_review` |
| `spec check IP` | report missing required sections, port differences, blocks to review (exit 1 if any) |
| `spec export IP [--mode spec\|dossier] [-o FILE]` | write the HTML |

Each command must be added to `README.md` (`test_readme.py` checks this).

## 6. Export
- Reuse the dossier renderer. `render_dossier` builds a fixed section list and needs a compiled model, so move the sections into providers selected by the template.
- The current dossier output stays unchanged.
- Add `spec` to `KINDS` in `socrtl/services/outputs.py`.
- Block diagram: the dossier takes its layout from the GUI. In step 1 a CLI export shows "no diagram".

## 7. ECR history
- `spec refresh` reads the change record (`ecr`) and adds history rows for changes affecting the IP.
- Mapping changed files to blocks needs checking in `review_service.py`.
- Edits made outside SoC Builder: the engineer adds the history row by hand in step 1.

## 8. GUI
A Spec panel: create, list sections, edit text and tables, show check results, export. The export shows the full output folder and where the default comes from, with an override for this export only. Existing files are not overwritten.

## 9. Tests
- `spec new` on `soc_v1` lists the same ports as the snapshot.
- `spec refresh` keeps descriptions and section text.
- A changed port width is reported by `spec check`.
- A removed template section keeps its file.
- A spec with only `planned` blocks loads and checks without a snapshot.
- The existing dossier tests still pass.

## 10. Questions for review
1. Are these sections right for designers, RTL and DV?
2. Is HTML enough, or is Word required?
3. Where does register data come from today (IP-XACT, sheet, RTL only)?
4. Which IP is the pilot?
5. Is GUI editing needed in the first release, or is editing Markdown files enough?