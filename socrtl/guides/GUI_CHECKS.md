# Findings, checks and waivers

Every build runs the design checks and lists their findings in **Problems**. Each check explains itself: what it detects, why it matters and how to fix it. Reviewed findings can be waived with a reason.

## What Build & Check runs

**Build & Check** (title bar or Build menu):

1. Compiles and elaborates the project (SystemVerilog / Verilog through Slang, VHDL through GHDL).
2. Runs the design checks: connectivity checks `CONN001`-`CONN012` and interface checks `IF001`-`IF007`.
3. Stores the findings with the new snapshot (a *checkpoint*).

The title bar shows two separate results:

- **Compile PASS / FAIL**: the compiler result only. On FAIL the compiler errors are in the **Output** tab and the model may be incomplete.
- **Issues: N**: the active (not waived) findings. Click it to open Problems.

The CLI equivalent is `socbuilder check` (`--explain`, `--list`).

## The Problems view

Bottom dock > **Problems (N)**, View > *Problems*, or click **Issues: N**.

- **Severity toggles** with counts (errors, warnings, notes).
- **Filter** box: check, message, instance, file; plain, glob or `re:` (for example `re:^CONN00[15]`).
- **Grouping**: group by check, group by instance, or no grouping.
- **show waived (N)**: lists waived findings struck through, with their reason.
- **Waivers (N)**: opens the collapsible **Waivers** panel inside Problems to manage all waiver rules and waiver files (see below).
- **Report** downloads a self-contained HTML report; **CSV** one row per finding.
- A long list (a big design can have ~100k findings) shows **500 rows at a time**: *Show 500 more* / *+5000* at the
  end, or narrow it with the filter / grouping. Report and CSV always contain every finding.
- A banner names stale waivers or a malformed waivers file.
- **A build that failed** has no design checks (they need an elaborated design). Problems then lists its **compile
  errors** as `COMPILE` rows with their file and line, and clicking one opens the RTL there. **Show the errors** on the
  "No design to show" banner opens this list. Compile errors cannot be waived: fix them and build again.

## Going to a finding

Click a finding:

1. The schematic moves to it: the parent scope of the instance, the node selected and zoomed, the pin selected.
2. The RTL opens at the exact line beside the schematic (second editor group), so both stay visible.
3. The **details** pane shows the message, instance / endpoint / RTL location, **What:** the check detects, **Why it matters:**, **How to fix:**, suggested actions and the evidence.
4. Buttons: **Show in schematic & RTL**, **Trace**, **Copy** (a one-line description), **Waive…**.

The red / amber issue badges on schematic nodes and in Properties are clickable: Problems is filtered to that instance and its worst finding is shown. The Design overview's *Findings by check* also filters Problems.

## Waive a finding

A waiver records that a finding was reviewed and accepted. Waivers are written to `waivers/waivers.yaml` next to `project.yaml`, applied at once, and need no recompile.

1. Open the waive form: hover a row and press its **Waive…** button, right-click a row > *Waive…*, or select it and use *Waive…* in the details pane.
2. Choose the scope: **this finding only**, every finding of this check in the instance and below, or every finding of this check in the design.
3. Type the **reason** (required); *Reviewed by*, optional expiry (**until** `YYYY-MM-DD`), and target waiver file (when multiple waiver files are configured) are optional. Enter submits.
4. A confirmation names the file.

### Managing waivers and waiver files (Problems > Waivers)

Click **Waivers (N)** in the Problems toolbar to open the Waivers drawer:

- **Edit / delete**: update a waiver's reason, scope, or expiry, or remove it outright (`PUT`/`DELETE /api/waivers/{index}`).
- **Prune stale**: remove all stale waivers that no longer match any current finding in one click (`POST /api/waivers/prune`).
- **Attach / browse waiver files**: click **Browse file…** or **Attach file…** to open the in-app disk browser (`GET /api/fs/browse`, works both locally and over a remote SSH connection), pick any existing `.yaml`/`.yml` waiver file on disk, and register it under `waivers:` in `project.yaml` (or detach an attached file).

CLI: `socbuilder waive CHECK --reason TEXT [--where SCOPE]`, `socbuilder waivers` (`add-file`, `remove-file`, `remove`, `prune`).

A waived finding:

- no longer counts in **Issues**, the hierarchy badges or the schematic colours;
- no longer fails `socbuilder check` in CI;
- stays listable with *show waived*.

Waiving is refused (the buttons are disabled and say why) when you view an older snapshot, when there is no project file, or when `waivers/waivers.yaml` is malformed. A waiver that covers nothing new is refused ("already waived").

## waivers/waivers.yaml

You can also edit the file by hand:

```yaml
waivers:
  - check: CONN007                  # check id, or a glob / regex over ids (re:^CONN00[17]$)
    where: soc_top.u_cluster        # optional scope: this path and everything below
    fingerprint: ff2260fe7c660423   # optional: exactly one finding
    reason: tie-offs are intended   # required
    by: reviewer                    # optional
    until: 2027-06-30               # optional expiry
```

- Waivers that match nothing any more are reported as **stale** (Problems banner, report).
- Expired waivers (`until` passed) are not applied, and reported.
- A malformed file is shown as an error with the line at fault; the GUI ignores the file until it is fixed.

CLI: `socbuilder waive CHECK --reason TEXT [--where SCOPE]`, `socbuilder waivers add-file <path>` (`--idempotent`), `waivers remove-file <path>`, `waivers remove <index>`, `waivers prune [--dry-run]`.

## Reports

**Report** in the Problems bar writes ONE self-contained HTML file: totals, a summary per check with the explanation, then every finding with its location, the RTL lines around it (flagged when the file changed since the compile), evidence, suggested actions and the waiver, with a filter box and a *show waived* switch. Waivers to clean up are listed at the end.

**CSV** gives one row per finding for spreadsheets. CLI: `socbuilder check --format html --out report.html`.

## New findings from an edit

When you preview an edit, the plan lists the findings it adds or removes. An edit that leaves new error findings fails unless you tick *accept new findings*. See [Editing the design](help:gui-edit).
