# IO Studio rulesets: writing your own rules

A ruleset is a YAML file that tells IO Studio how to **fill** and how to **check** the columns of an `.io` file. It is data
only: there is no Python, no `eval` and no shell. A misspelled key, action or condition is an error with a message; it is
never silently ignored.

`baseline.yaml` (in `socrtl/iostudio/rulesets/`) is always loaded. Your rulesets are added on top of it:

* **GUI**: IO Studio > **Rules** tab > *add a shipped ruleset…*, or type the path of your file and press *Add file*;
* **CLI**: `socbuilder io generate gpc_top --ruleset my_rules.yaml` (repeat `--ruleset` for more than one file);
* **IO recipe**: the rulesets you used are saved with the recipe and loaded again when it is re-applied.

Start from [`../rulesets/examples/custom_example.yaml`](../rulesets/examples/custom_example.yaml) (a small template) or
[`../rulesets/examples/x5h_gpu_example.yaml`](../rulesets/examples/x5h_gpu_example.yaml) (a larger project example).

## 1. File layout

```yaml
ruleset:
  id: my_gpu_rules              # required: the name shown in the GUI and in each cell's provenance (my_gpu_rules:rule_id)
  version: 3                    # required: your own version number or text
  level: project                # optional, default project: instance | module | boundary | project | baseline
  project: x5h                  # optional, informational
  description: GPU IO rules     # optional, shown in the Rules tab
  columns: [ATTR, PORT, WLEN, WLOAD, PCAP, CLOCK, PHASE, ACTIV, SPECT, SYNT, NET, CONNECT, UPTO, UPMOD, ISO, DFTWrap, ASYNR, BBOX]
                                # optional: the column set / order of a NEW .io (the last loaded ruleset that has one wins)
rules:
  - id: inputs_are_IN           # required, unique in the file
    column: ATTR                # required: a column name, or a prefix ending in * (NET_*, HIUPTO_*)
    when: {direction: input}    # optional: all conditions must hold (section 3)
    action: {set_if_empty: IN}  # required: exactly ONE action (section 4)
    level: module               # optional: overrides the ruleset's level for this rule
    requires_review: false      # optional: true = the value is shown as "proposed" until someone reviews it
    reason: why this rule exists  # optional (required for override): shown in the cell's note and in findings
    severity: error             # optional, for checks only: error (default) | warning
    description: free text      # optional
```

Only the keys above are accepted, at both levels.

## 2. Who wins: priority

Highest first:

1. a value **you** typed in the table (or `io set`): never replaced by any rule;
2. rules of level `instance`;
3. rules of level `module` or `boundary` (same priority);
4. rules of level `project`;
5. rules of level `baseline`.

Within the highest level that has a matching rule:

* if one of the matching rules is an `override`, the overrides win at that level;
* if all matching rules give the same value, that value is used;
* if they give different values, the cell is a **conflict**: it stays empty and the GUI lists the candidates for you to pick
  one. Nothing is chosen for you.

A value read from an existing `.io` is kept as it is. A rule that disagrees with it only adds a note (*rule X suggests Y*).
Tick *re-apply to loaded values too* in the Rules tab if you really want the rules to re-evaluate loaded cells.

## 3. Conditions (`when`)

Every condition listed must hold. No `when` means the rule applies to every record.

| Condition | Matches when | Example |
|---|---|---|
| `direction` | the RTL direction is this one (or one of a list) | `direction: input` / `direction: [output, inout]` |
| `attr` | the record's current ATTR value is this one (or one of a list) | `attr: INCLK` |
| `port_regex` | the port name (without the bus range) matches the regex (anywhere: anchor with `^...$`) | `port_regex: '^irq_'` |
| `not_port_regex` | the port name does NOT match the regex (e.g. the baseline excludes clocks from the IN / OUT rule) | `not_port_regex: '_n$'` |
| `module_regex` | the module name matches | `module_regex: '^gpc_top$'` |
| `instance_regex` | the instance path matches | `instance_regex: 'g_gpc\[0\]'` |
| `width` | the width of the record's bit range is this number, or within `{min, max}` | `width: 1` / `width: {min: 2}` |
| `form` | how PORT is written: `scalar` (`sig`), `bit` (`sig[3]`), `range` (`sig[7:0]`) | `form: range` |
| `columns` | other cells of the record have exactly these values | `columns: {UPTO: "2", CONNECT: "-"}` |
| `upto` | shorthand for `columns: {UPTO: ...}` | `upto: "2"` |
| `boundary` | the kind of the first IO boundary around the instance: `ordinary`, `repeated` or `custom` (Hierarchy tab) | `boundary: repeated` |

Notes:

* Regexes use Python syntax. In YAML, put them in **single quotes** so a backslash stays one backslash (`'^data_\d+$'`).
* Values in `columns` / `upto` are compared as text: write `"2"`, not `2`, to make that clear.
* A condition on a cell (`attr`, `columns`, `upto`) sees the cell values as they are at that moment, including values from
  other rules and your edits.

## 4. Actions

Exactly one action per rule. **Value actions** fill a cell; **check actions** only report findings in *Validate*.

### Value actions

| Action | Result | Status of the cell |
|---|---|---|
| `set_if_empty: VALUE` | VALUE when the cell has no value from you or from a loaded file | ok (proposed if `requires_review: true`) |
| `propose: VALUE` | VALUE, to be reviewed | proposed |
| `derive: TEMPLATE` | the template filled with facts of this record (below) | ok / proposed |
| `map: {from: direction\|form\|attr, values: {...}}` | the value listed for this record's direction / form / ATTR; no entry = no value | ok / proposed |
| `override: VALUE` + `reason:` | VALUE, winning over the other rules of the same level (an engineer-approved exception) | ok / proposed |

`derive` fields: `{width}`, `{msb}`, `{lsb}`, `{port}`, `{module}`, `{instance}`, `{instance_suffix}`. For example
`derive: "{width}'h0"` gives `8'h0` on an 8-bit record and `107'h0` on `bus[145:39]`. If `{width}` is unknown, no value is
produced.

A value is one word: an `.io` field cannot contain a space. Quote values that YAML could misread:
`"-"`, `"8'h00"`, `"2"`, `"N"`, `"Y"`, `"on"`, `"off"`.

### Check actions

| Action | Reports |
|---|---|
| `allowed: [A, B, ...]` or `allowed: {regex: '...'}` | a value that is not in the list / does not match the whole regex |
| `forbid: VALUE` or `forbid: [A, B]` | a value that is one of these |
| `required: true` | an empty cell |
| `check: constant_width` | a width-qualified constant (`8'h00`) whose width differs from the record's bit range |
| `unverified: "why"` | every value of the column as **Unverified** (no authoritative grammar available: never counted as passed) |

Checks skip empty cells, except `required`. `severity: warning` reports a warning instead of an error.

## 5. Columns with an instance suffix

When an `.io` covers several instances, NET / CONNECT become `NET_<suffix>` / `CONNECT_<suffix>`, and the hierarchy
columns are `HINET_<suffix>`, `HIUPTO_<suffix>`, `HIHINET_<suffix>`, ... Write `column: NET_*` to cover all of them
**and** the plain `NET` column of a single-instance `.io`; write the full name (`NET_gpc0`) for one instance only, or `NET`
for the plain column only. `{instance_suffix}` in a `derive` gives the suffix of the column's instance.

## 6. A complete example

```yaml
ruleset:
  id: my_gpu_rules
  version: 1
  level: project
  description: example of every kind of rule
rules:
  # fill
  - id: clock_inputs
    column: ATTR
    when: {direction: input, port_regex: '^(clk|aclk)$'}
    action: {set_if_empty: INCLK}
    reason: clock ports are INCLK in this project

  - id: default_wlen
    column: WLEN
    action: {set_if_empty: "-"}

  - id: reset_active_low
    column: ACTIV
    when: {port_regex: '_n$', direction: input}
    action: {propose: N}
    reason: names ending in _n are active-low (check each one)

  - id: tie_value_from_width
    column: BBOX
    when: {direction: output}
    action: {derive: "{width}'h0"}
    requires_review: true

  - id: upmod_by_form
    column: UPMOD
    when: {upto: "2"}
    action: {map: {from: form, values: {range: bus, scalar: "-", bit: "-"}}}

  - id: irq_exception
    column: BBOX
    level: module
    when: {module_regex: '^gpc_top$', port_regex: '^irq$'}
    action: {override: "8'h00"}
    reason: approved by the TOP team, ticket 1234

  # check
  - id: phase_values
    column: PHASE
    action: {allowed: [P, N, "-"]}

  - id: no_float_on_inputs
    column: CONNECT_*
    when: {direction: input}
    action: {forbid: FLT}
    reason: an input cannot be left floating

  - id: net_needed_when_leaving
    column: NET
    when: {upto: "2"}
    action: {required: true}
    severity: warning

  - id: constants_match_width
    column: CONNECT
    action: {check: constant_width}

  - id: iso_grammar_unknown
    column: ISO
    action: {unverified: "ISO grammar needs IOFILE_ISO_column_rule.xlsx (not available)"}
```

## 7. When the file is wrong

The ruleset is checked completely when it is loaded. The GUI and the CLI show the first problem with the file name and
the rule id, for example:

```
my_rules.yaml: rule reset_active_low: unknown condition(s) ['port'] (allowed: ['attr', 'boundary', ...])
my_rules.yaml: rule irq_exception: an override needs a 'reason'
my_rules.yaml: rule default_wlen: set_if_empty needs one value (a string, e.g. '-' or "8'h00")
```

Fix the file and add it again; nothing from a broken ruleset is used.
