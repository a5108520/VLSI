# IO Studio examples

Illustrations taken from `../docs/RENESAS_IO_RULES.md`; they are **examples, not official Renesas files**.

| File | What it shows |
|---|---|
| `bus_subrange_example.io` | Section 5.3: one bus split into two slices with different `CONNECT` / `UPTO` / `UPMOD` / `BBOX` (bus ranges are legal; one record per bit is not required) |
| `top_handoff_example.csv` | Section 5.4: one signal crossing two IO boundaries beyond HIHINET = two TOP-team records (there is no `HIHIHINET`) |
| `../rulesets/baseline.yaml` | the built-in, project-independent baseline IO Studio always applies |
| `../rulesets/examples/x5h_gpu_example.yaml` | X5H GPU example values (sections 4, 6-10) as a project ruleset - review every value |
| `../rulesets/examples/shura_gpu_example.yaml` | SHURA differences (interrupt BBOX `8'h00`, ISO `L`) as a module-level ruleset on top of the X5H one |
| `../rulesets/examples/custom_example.yaml` | the FR-043 illustrative ruleset: a template for your own rules |

The `.io` example uses the baseline column set; real headers vary by generation / project (columns are always read by name).
