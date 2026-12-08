"""Declarative, versioned rules for every ``.io`` column (data, never hardcoded UI behaviour; no eval / Python / shell).

A ruleset (YAML / JSON)::

    ruleset: {id: gpu_io_custom, version: 1, level: project, project: example, description: ...}
    rules:
      - id: classify_input_port
        column: ATTR                       # exact name, or a prefix glob such as NET_* (also matches NET)
        when: {direction: input}           # all conditions must hold (fields below)
        action: {set_if_empty: IN}         # exactly one action
        requires_review: false
        reason: ...

``level`` (priority, highest first): ``instance`` > ``module`` (module / boundary scoped) > ``project`` > ``baseline``.
A rule may set its own ``level``. An explicit user edit outranks every rule; a value read from a loaded ``.io`` is kept
(a rule that disagrees only adds a note). Two different values at the same top level are a CONFLICT shown to the user.

Conditions (``when``): ``direction`` (input / output / inout, or a list), ``attr`` (current ATTR value[s]),
``port_regex``, ``not_port_regex`` (the port name does NOT match), ``module_regex``, ``instance_regex``, ``width`` (an int or ``{min, max}``), ``form`` (scalar / bit /
range), ``columns`` (``{COLUMN: value}``: other cells equal - e.g. ``{UPTO: "2"}``), ``upto`` (shorthand for
``columns: {UPTO: ...}``), ``boundary`` (the kind of the first IO boundary: ordinary / repeated / custom).

Actions: ``set_if_empty`` (default), ``propose`` (mapping; status proposed), ``derive`` (a template over verified design
facts: ``{width}``, ``{msb}``, ``{lsb}``, ``{port}``, ``{module}``, ``{instance}``, ``{instance_suffix}``), ``map``
(``{from: direction|form|attr, values: {input: IN, ...}}``), ``allowed`` (list or ``{regex: ...}``), ``forbid``,
``required: true``, ``check: constant_width`` (width-qualified constants must match the port slice width),
``unverified: "why"`` (no authoritative grammar: reported as Unverified, never passed), ``override`` (with ``reason``,
an engineer-approved value for this scope). Constraint actions carry ``severity``: error (default) / warning.

Unknown keys, actions or conditions are rejected with a clear error (never silently ignored).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

LEVELS = {"instance": 2, "module": 3, "boundary": 3, "project": 4, "baseline": 5}   # 1 = explicit user edit
VALUE_ACTIONS = {"set_if_empty", "propose", "derive", "map", "override"}
CHECK_ACTIONS = {"allowed", "forbid", "required", "check", "unverified"}
CONDITIONS = {"direction", "attr", "port_regex", "not_port_regex", "module_regex", "instance_regex", "width", "form",
              "columns", "upto",
              "boundary"}
RULE_KEYS = {"id", "column", "when", "action", "requires_review", "reason", "level", "severity", "description"}
TEMPLATE_FIELDS = {"width", "msb", "lsb", "port", "module", "instance", "instance_suffix"}
CONST_RE = re.compile(r"^(?P<w>\d+)'(?P<s>s?)(?P<b>[bBhHdDoO])(?P<v>[0-9a-fA-FxXzZ_?]+)$")


class RuleError(ValueError):
    pass


@dataclass
class Rule:
    id: str
    column: str
    when: dict[str, Any]
    action: str
    arg: Any
    level: str
    ruleset: str
    version: str
    requires_review: bool = False
    reason: str = ""
    severity: str = "error"

    def matches_column(self, col: str) -> bool:
        if not self.column.endswith("*"):
            return col == self.column
        prefix = self.column[:-1]                   # NET_* = NET_<suffix> and the plain NET (one instance)
        return col.startswith(prefix) or (prefix.endswith("_") and col == prefix[:-1])


@dataclass
class Ruleset:
    id: str
    version: str
    level: str
    rules: list[Rule]
    description: str = ""
    project: str = ""
    columns: list[str] | None = None        # optional: the column order this profile exports
    source: str = ""                        # file it came from

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "version": self.version, "level": self.level, "project": self.project,
                "description": self.description, "rules": len(self.rules), "source": self.source,
                "columns": self.columns}


def _re(where: str, pattern: Any) -> re.Pattern[str]:
    if not isinstance(pattern, str):
        raise RuleError(f"{where}: a regex must be a string")
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise RuleError(f"{where}: bad regex {pattern!r}: {exc}") from None


def load_ruleset(data: Any, source: str = "") -> Ruleset:
    where = source or "ruleset"
    if not isinstance(data, dict) or not isinstance(data.get("ruleset"), dict) or not isinstance(data.get("rules"), list):
        raise RuleError(f"{where}: expected 'ruleset: {{id, version, ...}}' and 'rules: [...]'")
    unknown = set(data) - {"ruleset", "rules"}
    if unknown:
        raise RuleError(f"{where}: unknown top-level key(s) {sorted(unknown)}")
    head = data["ruleset"]
    unknown = set(head) - {"id", "version", "level", "project", "description", "columns"}
    if unknown:
        raise RuleError(f"{where}: unknown ruleset key(s) {sorted(unknown)}")
    if not head.get("id") or head.get("version") in (None, ""):
        raise RuleError(f"{where}: ruleset needs 'id' and 'version'")
    level = str(head.get("level", "project"))
    if level not in LEVELS:
        raise RuleError(f"{where}: level must be one of {sorted(LEVELS)}")
    cols = head.get("columns")
    if cols is not None and (not isinstance(cols, list) or not all(isinstance(c, str) for c in cols)):
        raise RuleError(f"{where}: 'columns' must be a list of column names")
    rules, seen = [], set()
    for i, r in enumerate(data["rules"]):
        w = f"{where}: rule {i + 1}"
        if not isinstance(r, dict):
            raise RuleError(f"{w}: a mapping")
        unknown = set(r) - RULE_KEYS
        if unknown:
            raise RuleError(f"{w}: unknown key(s) {sorted(unknown)}")
        rid = r.get("id")
        if not rid or not isinstance(rid, str):
            raise RuleError(f"{w}: needs an 'id'")
        if rid in seen:
            raise RuleError(f"{w}: duplicate id {rid}")
        seen.add(rid)
        w = f"{where}: rule {rid}"
        col = r.get("column")
        if not col or not isinstance(col, str):
            raise RuleError(f"{w}: needs a 'column'")
        when = r.get("when") or {}
        if not isinstance(when, dict):
            raise RuleError(f"{w}: 'when' must be a mapping")
        bad = set(when) - CONDITIONS
        if bad:
            raise RuleError(f"{w}: unknown condition(s) {sorted(bad)} (allowed: {sorted(CONDITIONS)})")
        for k in ("port_regex", "not_port_regex", "module_regex", "instance_regex"):
            if k in when:
                _re(f"{w}: {k}", when[k])
        act = r.get("action")
        if not isinstance(act, dict) or len(act) != 1:
            raise RuleError(f"{w}: 'action' must have exactly one of {sorted(VALUE_ACTIONS | CHECK_ACTIONS)}")
        (kind, arg), = act.items()
        if kind not in VALUE_ACTIONS | CHECK_ACTIONS:
            raise RuleError(f"{w}: unknown action {kind!r}")
        if kind == "derive":
            names = set(re.findall(r"\{(\w+)\}", str(arg)))
            if names - TEMPLATE_FIELDS:
                raise RuleError(f"{w}: derive template uses unknown field(s) {sorted(names - TEMPLATE_FIELDS)}")
        if kind == "map" and not (isinstance(arg, dict) and arg.get("from") in ("direction", "form", "attr")
                                  and isinstance(arg.get("values"), dict)):
            raise RuleError(f"{w}: map needs {{from: direction|form|attr, values: {{...}}}}")
        if kind == "allowed" and not (isinstance(arg, list) or (isinstance(arg, dict) and set(arg) == {"regex"})):
            raise RuleError(f"{w}: allowed is a list of values or {{regex: ...}}")
        if kind == "allowed" and isinstance(arg, dict):
            _re(f"{w}: allowed regex", arg["regex"])
        if kind == "forbid":
            if isinstance(arg, (str, int, float)):
                arg = [arg]                               # a single value = a one-item list
            if not isinstance(arg, list) or not arg:
                raise RuleError(f"{w}: forbid is a value or a list of values")
        if kind == "required" and arg is not True:
            raise RuleError(f"{w}: write 'required: true'")
        if kind in ("set_if_empty", "propose", "override", "derive") and (arg is None or isinstance(arg, (dict, list))):
            raise RuleError(f"{w}: {kind} needs one value (a string, e.g. '-' or \"8'h00\")")
        if kind == "check" and arg != "constant_width":
            raise RuleError(f"{w}: check supports only constant_width")
        if kind == "override" and not r.get("reason"):
            raise RuleError(f"{w}: an override needs a 'reason'")
        lv = str(r.get("level", level))
        if lv not in LEVELS:
            raise RuleError(f"{w}: level must be one of {sorted(LEVELS)}")
        sev = str(r.get("severity", "error"))
        if sev not in ("error", "warning"):
            raise RuleError(f"{w}: severity is error or warning")
        rules.append(Rule(rid, col, when, kind, arg, lv, str(head["id"]), str(head["version"]),
                          bool(r.get("requires_review", False)), str(r.get("reason") or ""), sev))
    return Ruleset(str(head["id"]), str(head["version"]), level, rules, str(head.get("description") or ""),
                   str(head.get("project") or ""), cols, source)


def read_ruleset(path: str | Path) -> Ruleset:
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text("utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RuleError(f"{p}: {exc}") from None
    return load_ruleset(data, p.as_posix())


def builtin_dir() -> Path:
    return Path(__file__).resolve().parent / "rulesets"


def baseline() -> Ruleset:
    return read_ruleset(builtin_dir() / "baseline.yaml")


# ------------------------------------------------------------------------------------------------ evaluation
@dataclass
class Facts:
    """Verified facts about one row, for conditions and templates."""

    port: str
    direction: str | None       # input / output / inout (RTL) or None (orphan row)
    width: int | None
    msb: int | None
    lsb: int | None
    form: str
    module: str
    instance: str = ""
    instance_suffix: str = ""
    boundary: str = "ordinary"


def _cond(rule: Rule, f: Facts, cells: dict[str, str]) -> bool:
    w = rule.when
    if "direction" in w:
        want = w["direction"] if isinstance(w["direction"], list) else [w["direction"]]
        if f.direction not in want:
            return False
    if "attr" in w:
        want = w["attr"] if isinstance(w["attr"], list) else [w["attr"]]
        if cells.get("ATTR") not in want:
            return False
    for key, val in (("port_regex", f.port), ("module_regex", f.module), ("instance_regex", f.instance)):
        if key in w and not re.search(w[key], val or ""):
            return False
    if "not_port_regex" in w and re.search(w["not_port_regex"], f.port or ""):
        return False
    if "width" in w:
        if f.width is None:
            return False
        ww = w["width"]
        if isinstance(ww, dict):
            if ("min" in ww and f.width < int(ww["min"])) or ("max" in ww and f.width > int(ww["max"])):
                return False
        elif f.width != int(ww):
            return False
    if "form" in w and f.form != w["form"]:
        return False
    if "upto" in w and str(cells.get("UPTO", "")) != str(w["upto"]):
        return False
    for c, v in (w.get("columns") or {}).items():
        if str(cells.get(c, "")) != str(v):
            return False
    if "boundary" in w and f.boundary != w["boundary"]:
        return False
    return True


def _template(text: str, f: Facts) -> str:
    vals = {"width": f.width, "msb": f.msb, "lsb": f.lsb, "port": f.port, "module": f.module, "instance": f.instance,
            "instance_suffix": f.instance_suffix}
    return re.sub(r"\{(\w+)\}", lambda m: "" if vals.get(m.group(1)) is None else str(vals[m.group(1)]), str(text))


def value_of(rule: Rule, f: Facts, cells: dict[str, str]) -> str | None:
    if rule.action in ("set_if_empty", "propose", "override"):
        return _template(str(rule.arg), f)
    if rule.action == "derive":
        if "{width}" in str(rule.arg) and f.width is None:
            return None
        return _template(str(rule.arg), f)
    if rule.action == "map":
        key = {"direction": f.direction, "form": f.form, "attr": cells.get("ATTR")}[rule.arg["from"]]
        v = rule.arg["values"].get(key)
        return None if v is None else str(v)
    return None


@dataclass
class Candidate:
    value: str
    rule: Rule

    def public(self) -> dict[str, Any]:
        r = self.rule
        return {"value": self.value, "rule": r.id, "ruleset": r.ruleset, "version": r.version, "level": r.level,
                "action": r.action, "requires_review": r.requires_review, "reason": r.reason}


def candidates(rulesets: list[Ruleset], col: str, f: Facts, cells: dict[str, str]) -> list[Candidate]:
    out = []
    for rs in rulesets:
        for r in rs.rules:
            if r.action in VALUE_ACTIONS and r.matches_column(col) and _cond(r, f, cells):
                v = value_of(r, f, cells)
                if v is not None:
                    out.append(Candidate(v, r))
    return out


def decide(cands: list[Candidate]) -> tuple[str | None, str, list[Candidate]]:
    """(value, status, competing) from the candidates of the best level: ok / proposed / conflict / unresolved."""
    if not cands:
        return None, "unresolved", []
    best = min(LEVELS[c.rule.level] for c in cands)
    top = [c for c in cands if LEVELS[c.rule.level] == best]
    overrides = [c for c in top if c.rule.action == "override"]
    top = overrides or top
    values = {c.value for c in top}
    if len(values) > 1:
        return None, "conflict", top
    c = top[0]
    status = "proposed" if (c.rule.requires_review or c.rule.action == "propose") else "ok"
    return c.value, status, top


def constant_width(text: str) -> int | None:
    m = CONST_RE.match(text or "")
    return int(m.group("w")) if m else None


@dataclass
class Finding:
    layer: int
    severity: str                   # error / warning / unverified / info
    row: str | None
    column: str | None
    message: str
    rule: str | None = None

    def public(self) -> dict[str, Any]:
        return {"layer": self.layer, "severity": self.severity, "row": self.row, "column": self.column,
                "message": self.message, "rule": self.rule}


def check_cell(rulesets: list[Ruleset], col: str, value: str | None, f: Facts, cells: dict[str, str],
               row: str) -> list[Finding]:
    out: list[Finding] = []
    for rs in rulesets:
        for r in rs.rules:
            if r.action not in CHECK_ACTIONS or not r.matches_column(col) or not _cond(r, f, cells):
                continue
            tag = f"{r.ruleset}:{r.id}"
            if r.action == "unverified":
                if value not in (None, ""):
                    out.append(Finding(3, "unverified", row, col, f"{col}={value}: {r.arg}", tag))
                continue
            if r.action == "required":
                if value in (None, ""):
                    out.append(Finding(3, r.severity, row, col, f"{col} is required here ({r.reason or r.id})", tag))
                continue
            if value in (None, ""):
                continue
            if r.action == "allowed":
                ok = (re.fullmatch(r.arg["regex"], value) is not None) if isinstance(r.arg, dict) else value in [str(a) for a in r.arg]
                if not ok:
                    allowed = r.arg["regex"] if isinstance(r.arg, dict) else ", ".join(map(str, r.arg))
                    out.append(Finding(3, r.severity, row, col, f"{col}={value} is not allowed here (allowed: {allowed})"
                                       + (f" - {r.reason}" if r.reason else ""), tag))
            elif r.action == "forbid":
                if value in [str(a) for a in r.arg]:
                    out.append(Finding(3, r.severity, row, col, f"{col}={value} is not allowed here"
                                       + (f" - {r.reason}" if r.reason else ""), tag))
            elif r.action == "check":
                w = constant_width(value)
                if w is not None and f.width is not None and w != f.width:
                    out.append(Finding(3, r.severity, row, col, f"{col}={value}: a {w}-bit constant on a {f.width}-bit "
                                       "port slice", tag))
    return out


def dump_ruleset(rs_data: dict[str, Any]) -> str:
    return yaml.safe_dump(rs_data, sort_keys=False, allow_unicode=True, width=120)


_ = field
