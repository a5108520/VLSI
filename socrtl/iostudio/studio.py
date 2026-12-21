"""IO Studio engine: one ``.io`` definition for a module, from the elaborated design (project-independent).

State (a JSON-serialisable dict, saved as working state - never claimed validated):

* ``module`` and ``instances`` (selected instance paths of that module, each with an ``suffix`` used by instance
  columns such as ``NET_<suffix>``; collisions must be resolved by the user);
* ``columns`` (export order) and ``rows`` - one per PORT record: ``port`` (as written), the RTL facts (``direction``,
  ``msb``/``lsb``/``width``/``form``, ``in_rtl``) and ``cells``: ``{column: {value, source, status, rule, note,
  candidates}}``. ``source``: rtl / loaded / user / rule / connectivity; ``status``: ok / proposed (review) /
  unresolved / conflict;
* ``baseline`` (a loaded ``.io``: path + text, kept byte-exact for round trips) and ``rulesets`` (files or inline);
* ``boundaries`` (``{instance path: {kind: ordinary|repeated|multi|layout|custom, name, copies}}``: RTL hierarchy, IO propagation
  boundary and layout grouping are separate annotations - marking never changes the RTL);
* ``handoff`` (TOP-team records for crossings beyond HIHINET, one per boundary per signal / instance).

Nothing is guessed: generation fills ATTR / PORT from the RTL and what rules say; connectivity proposals are explicit
(``propose_connectivity``) and marked for review; unknown grammar is reported as Unverified.
"""

from __future__ import annotations

import copy
import csv
import difflib
import io
import re
import time
from typing import Any

from socrtl.iostudio import iofile as F
from socrtl.iostudio import rules as R

STATE_VERSION = 1
INSTANCE_COLS = ("NET", "CONNECT")                      # become NET_<suffix> / CONNECT_<suffix> for several instances
HI_COLS = ("HINET", "HICONNECT", "HIUPTO", "HIHINET", "HIHICONNECT")
ATTR_DIR = {"IN": "input", "INCLK": "input", "OUT": "output", "OUTCLK": "output", "INOUT": "inout"}
HANDOFF_FIELDS = ["MODULE", "PORT", "INSTANCE_PATH", "SOURCE_NET", "IO_BOUNDARY", "BOUNDARY_LEVEL",
                  "DESTINATION_HIERARCHY", "DESTINATION_NET", "REQUIRED_CONNECTION", "REASON", "TOP_ACTION_STATUS"]


class StudioError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ RTL facts
def rtl_ports(model: Any, instance_path: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """The ports of one elaborated instance (declared order) and the ones an .io cannot describe (with the reason)."""
    inst = next((i for i in model.instances if i.path == instance_path), None)
    if inst is None:
        raise StudioError(f"no instance {instance_path} in this snapshot")
    ports = sorted((p for p in model.ports if p.definition_id == inst.definition_id), key=lambda p: p.index)
    eps = {e.id: e for e in model.endpoints}
    out, skipped = [], []
    for p in ports:
        d = str(p.direction.value if hasattr(p.direction, "value") else p.direction)
        if d not in ("input", "output", "inout"):
            skipped.append({"port": p.name, "reason": f"{d} port: not representable as an .io record"})
            continue
        ep = eps.get(f"ep:{instance_path}.{p.name}")
        msb = ep.msb if ep else None
        lsb = ep.lsb if ep else None
        ranged = bool(re.search(r"\[|downto|\bto\b", p.type_text or ""))
        form = "range" if ranged and msb is not None else "scalar"
        if form == "scalar" and (p.width or 1) > 1:
            msb, lsb, form = (p.width or 1) - 1, 0, "range"      # a vector type without a visible range: [w-1:0]
        out.append({"name": p.name, "direction": d, "width": p.width, "msb": msb if form == "range" else None,
                    "lsb": lsb if form == "range" else None, "form": form, "type": p.type_text,
                    "endpoint": f"ep:{instance_path}.{p.name}"})
    return out, skipped


def _spec_of(p: dict[str, Any]) -> F.PortSpec:
    return F.PortSpec(p["name"]) if p["form"] == "scalar" else F.PortSpec(p["name"], p["msb"], p["lsb"], "range")


# ------------------------------------------------------------------------------------------------ state
def _cell(value: str | None, source: str, status: str, rule: str | None = None, note: str = "",
          candidates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"value": value, "source": source, "status": status, "rule": rule, "note": note,
            "candidates": candidates or []}


def _suffixes(paths: list[str]) -> list[dict[str, str]]:
    """Column suffix per instance: its leaf name, or more of its path when leaf names repeat (generate loops)."""
    def tail(p: str, n: int) -> str:
        t = re.sub(r"[^\w]+", "_", ".".join(p.split(".")[-n:]))
        return t.strip("_")
    out = []
    for p in paths:
        n = 1
        while n < len(p.split(".")) and sum(1 for q in paths if tail(q, n) == tail(p, n)) > 1:
            n += 1
        out.append({"path": p, "suffix": tail(p, n)})
    return out


def set_suffix(state: dict[str, Any], path: str, suffix: str) -> None:
    """A user alias for an instance's column suffix (renames its NET_/CONNECT_/HI* columns)."""
    if not re.fullmatch(r"\w+", suffix or ""):
        raise StudioError("a suffix is letters, digits and _")
    inst = next((i for i in state["instances"] if i["path"] == path), None)
    if inst is None:
        raise StudioError(f"{path} is not selected")
    if any(i["suffix"] == suffix for i in state["instances"] if i is not inst):
        raise StudioError(f"suffix {suffix} is already used")
    old = inst["suffix"]
    ren = {c: c[: -len(old)] + suffix for c in state["columns"] if c.endswith("_" + old) and _known_column(c)}
    state["columns"] = [ren.get(c, c) for c in state["columns"]]
    for r in state["rows"]:
        r["cells"] = {ren.get(c, c): v for c, v in r["cells"].items()}
    inst["suffix"] = suffix
    state.setdefault("aliases", {})[path] = suffix


def suffix_collisions(state: dict[str, Any]) -> list[str]:
    s = [i["suffix"] for i in state["instances"]]
    return sorted({x for x in s if s.count(x) > 1})


def instance_columns(state: dict[str, Any], base: list[str]) -> list[str]:
    """NET / CONNECT become NET_<suffix> / CONNECT_<suffix> when the definition covers several instances."""
    if len(state["instances"]) <= 1:
        return list(base)
    out = []
    for c in base:
        if c in INSTANCE_COLS:
            out += [f"{c}_{i['suffix']}" for i in state["instances"]]
        else:
            out.append(c)
    return out


def new_state(model: Any, instances: list[str]) -> dict[str, Any]:
    if not instances:
        raise StudioError("select at least one module instance")
    by_path = {i.path: i for i in model.instances}
    missing = [p for p in instances if p not in by_path]
    if missing:
        raise StudioError(f"not in this snapshot: {', '.join(missing)}")
    mods = {by_path[p].definition_name for p in instances}
    if len(mods) > 1:
        raise StudioError(f"one .io describes one module; the selection has {', '.join(sorted(mods))} - open IO Studio "
                          "for each module")
    module = mods.pop()
    parents: dict[str, str] = {}
    for p in instances:
        cur = by_path[p]
        while cur.parent_id:
            parents[cur.path] = cur.parent_id[5:]
            cur = by_path.get(cur.parent_id[5:])
            if cur is None:
                break
    insts = [{**x, "real": x["path"], "copies": {}} for x in _suffixes(list(instances))]
    return {"parents": parents, "version": STATE_VERSION, "module": module, "instances": insts, "structure": None,
            "prototype": instances[0], "selected": list(instances),
            "aliases": {},
            "snapshot": model.snapshot_id, "columns": [], "rows": [], "baseline": None,
            "rulesets": [{"builtin": "baseline.yaml"}], "boundaries": {}, "handoff": [], "skipped": [],
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "mode": "ordinary"}


def load_rulesets(state: dict[str, Any]) -> list[R.Ruleset]:
    out = []
    for spec in state.get("rulesets", []):
        if "builtin" in spec:
            out.append(R.read_ruleset(R.builtin_dir() / spec["builtin"]))
        elif "path" in spec:
            out.append(R.read_ruleset(spec["path"]))
        elif "inline" in spec:
            out.append(R.load_ruleset(spec["inline"], spec.get("name", "inline")))
        else:
            raise StudioError(f"unknown ruleset entry {spec}")
    return out


def _facts(state: dict[str, Any], row: dict[str, Any], inst: dict[str, str] | None = None) -> R.Facts:
    spec = F.PortSpec.parse(row["port"])
    width = spec.width if spec.form != "scalar" else row.get("width") or (1 if row.get("in_rtl") else None)
    bnds = io_boundaries(state)
    kind = bnds[0][1] if bnds else "ordinary"
    return R.Facts(port=spec.name, direction=row.get("direction"), width=width, msb=spec.msb, lsb=spec.lsb,
                   form=spec.form, module=state["module"], instance=(inst or state["instances"][0])["path"],
                   instance_suffix=(inst or state["instances"][0])["suffix"], boundary=kind)


def generate(model: Any, instances: list[str], rulesets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Ordinary IO for the selection: one row per RTL port (bus ranges as declared), ATTR / PORT from the RTL, the rest
    from rules or unresolved."""
    st = new_state(model, instances)
    if rulesets is not None:
        st["rulesets"] = rulesets
    ports, skipped = rtl_ports(model, instances[0])
    st["skipped"] = skipped
    rs = load_rulesets(st)
    cols = next((r.columns for r in reversed(rs) if r.columns), None) or ["ATTR", "PORT"]
    st["columns"] = instance_columns(st, cols)
    for p in ports:
        row = {"port": _spec_of(p).text(), "direction": p["direction"], "width": p["width"], "msb": p["msb"],
               "lsb": p["lsb"], "form": p["form"], "in_rtl": True, "cells": {}}
        row["cells"]["PORT"] = _cell(row["port"], "rtl", "ok", note=f"{p['direction']} {p['type']}")
        st["rows"].append(row)
    apply_rules(st)
    return st


def _row_names(state: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for r in state["rows"]:
        try:
            names.add(F.PortSpec.parse(r["port"]).name)
        except F.IoFormatError:
            names.add(r["port"])
    return names


def missing_ports(model: Any, state: dict[str, Any], instance: str | None = None) -> list[dict[str, Any]]:
    """The ports of the CURRENT design that the state has no record for (a port added after the state was made)."""
    try:
        ports, _ = rtl_ports(model, instance or proto(state))
    except StudioError:
        return []
    have = _row_names(state)
    return [p for p in ports if p["name"] not in have]


def sync_new_ports(model: Any, state: dict[str, Any], instance: str | None = None) -> list[str]:
    """Add a record (flagged ``new_in_rtl`` until you edit it) for every RTL port the state is missing, so an outdated
    state can never hide a port. Done in memory on every read; saved with the next edit. Returns the ports added."""
    added: list[str] = []
    for p in missing_ports(model, state, instance):
        row = {"port": _spec_of(p).text(), "direction": p["direction"], "width": p["width"], "msb": p["msb"],
               "lsb": p["lsb"], "form": p["form"], "in_rtl": True, "new_in_rtl": True, "cells": {}}
        row["cells"]["PORT"] = _cell(row["port"], "rtl", "ok", note="new in the RTL: not reviewed yet")
        state["rows"].append(row)
        added.append(row["port"])
    if added:
        apply_rules(state)
    return added


def apply_rules(state: dict[str, Any], reapply: bool = False, columns: list[str] | None = None) -> dict[str, int]:
    """Fill cells from the rules. A user edit, a loaded value or a connectivity proposal is never overwritten (a rule
    that disagrees adds a note) unless ``reapply`` (then only rule / unresolved / conflict cells and, with ``reapply``,
    loaded ones too - user edits stay). Returns counts per status."""
    rs = load_rulesets(state)
    counts: dict[str, int] = {}
    for row in state["rows"]:
        for col in state["columns"]:
            if col == "PORT" or (columns and col not in columns):
                continue
            inst = _instance_of_column(state, col)
            f = _facts(state, row, inst)
            vals = {c: (row["cells"].get(c) or {}).get("value") for c in state["columns"]}
            cands = R.candidates(rs, col, f, vals)
            value, status, top = R.decide(cands)
            cur = row["cells"].get(col)
            keep = cur and cur["source"] in ("user",) or (cur and cur["source"] in ("loaded", "connectivity") and not reapply)
            if keep:
                if value is not None and value != cur["value"]:
                    cur["note"] = f"rule {top[0].rule.ruleset}:{top[0].rule.id} suggests {value}"
                elif cur["note"].startswith("rule "):
                    cur["note"] = ""
                counts[cur["status"]] = counts.get(cur["status"], 0) + 1
                continue
            if status == "conflict":
                row["cells"][col] = _cell(None, "rule", "conflict", note="rules disagree: choose one",
                                          candidates=[c.public() for c in top])
            elif value is None:
                row["cells"][col] = _cell(None, "rule", "unresolved")
            else:
                c = top[0]
                row["cells"][col] = _cell(value, "rule", status, f"{c.rule.ruleset}:{c.rule.id}", c.rule.reason,
                                          [x.public() for x in top])
            counts[row["cells"][col]["status"]] = counts.get(row["cells"][col]["status"], 0) + 1
    return counts


def _instance_of_column(state: dict[str, Any], col: str) -> dict[str, str] | None:
    m = re.match(r"^(NET|CONNECT|HINET|HICONNECT|HIUPTO|HIHINET|HIHICONNECT)_(.+)$", col)
    if not m:
        return None
    if m.group(1) in INSTANCE_COLS:
        return next((i for i in state["instances"] if i["suffix"] == m.group(2)), None)
    return {**state["instances"][0], "suffix": m.group(2), "hi": True}       # HI* columns: one per repeated copy


def set_cell(state: dict[str, Any], port: str, column: str, value: str | None, reason: str = "") -> dict[str, Any]:
    row = _row(state, port)
    row.pop("new_in_rtl", None)                 # edited by you: reviewed
    if column not in state["columns"]:
        raise StudioError(f"no column {column}")
    if column == "PORT":
        spec = F.PortSpec.parse(value or "")
        if any(r is not row and r["port"] == spec.text() for r in state["rows"]):
            raise StudioError(f"another record already has PORT {spec.text()}")
        row["port"] = spec.text()
    v = None if value is None or value == "" else str(value).strip()
    if v is not None and re.search(r"\s", v):
        raise StudioError(f"{column}: a value cannot contain spaces (fields are space-separated)")
    row["cells"][column] = _cell(v, "user", "ok" if v is not None else "unresolved", note=reason)
    return row


def fill_column(state: dict[str, Any], column: str, value: str, only_unresolved: bool = True,
                tag: str | None = None) -> int:
    """An explicit user action, e.g. '-' for every unresolved WLEN (never done implicitly). ``tag``: the id of the
    recorded operation (see run_op) the cells come from."""
    if column not in state["columns"] or column == "PORT":
        raise StudioError(f"not a fillable column: {column}")
    if value is None or str(value).strip() == "":
        raise StudioError("a value is needed (use '-' explicitly for 'none')")
    n = 0
    for row in state["rows"]:
        c = row["cells"].get(column)
        if not only_unresolved or c is None or c["status"] in ("unresolved", "conflict"):
            row["cells"][column] = _tagged(_cell(value, "user", "ok", note="filled for the column"), tag)
            n += 1
    return n


def _tagged(cell: dict[str, Any], tag: str | None) -> dict[str, Any]:
    if tag:
        cell["op"] = tag
    return cell


def select_ports(state: dict[str, Any], match: str | None, direction: str | None = None) -> list[str]:
    """The records (PORT) whose port name matches the regular expression ``match`` (search) and, when given, whose
    direction is ``direction``."""
    try:
        rx = re.compile(match or "")
    except re.error as exc:
        raise StudioError(f"regular expression: {exc}") from None
    if direction and direction not in ("input", "output", "inout"):
        raise StudioError("direction: input, output or inout")
    out = []
    for r in state["rows"]:
        try:
            name = F.PortSpec.parse(r["port"]).name
        except F.IoFormatError:
            continue
        if rx.search(name) and (not direction or r.get("direction") == direction):
            out.append(r["port"])
    return out


# ------------------------------------------------------------------------------------------------ recorded operations
# An operation chosen by a SELECTOR (a port regex, a direction, a whole column) rather than by a list of records is kept
# in state["ops"]: an IO recipe stores it and replays it on the next delivery, so new / renamed ports that match get the
# same treatment. Cells it sets carry its id (cell["op"]); a later edit of such a cell is an ordinary edit.
OPS = {"bulk": ("columns", "template"), "reach": ("level",), "fill": ("column", "value")}


def _op_key(op: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in op.items() if k not in ("id", "at")}


def check_op(op: Any) -> dict[str, Any]:
    if not isinstance(op, dict) or op.get("op") not in OPS:
        raise StudioError(f"operation {op!r}: 'op' is one of {', '.join(OPS)}")
    miss = [k for k in OPS[op["op"]] if op.get(k) in (None, "", [])]
    if miss:
        raise StudioError(f"operation {op['op']}: needs {', '.join(miss)}")
    if op["op"] in ("bulk", "reach") and not op.get("match"):
        raise StudioError(f"operation {op['op']}: needs 'match' (a port regex; '.' = every port)")
    known = {"op", "id", "at", "match", "direction", "columns", "template", "only_empty", "level", "column", "value",
             "only_unresolved"}
    extra = set(op) - known
    if extra:
        raise StudioError(f"operation {op['op']}: unknown key(s) {sorted(extra)}")
    return op


def describe_op(op: dict[str, Any]) -> str:
    sel = f"ports matching /{op.get('match')}/" + (f" ({op['direction']})" if op.get("direction") else "")
    if op["op"] == "bulk":
        return f"{', '.join(op['columns'])} := '{op['template']}' for {sel}" + (" (only empty cells)" if op.get("only_empty") else "")
    if op["op"] == "reach":
        return f"reach level {op['level']} for {sel}"
    return f"{op['column']} := '{op['value']}' for " + ("every unresolved cell" if op.get("only_unresolved", True) else "every cell")


def run_op(state: dict[str, Any], op: dict[str, Any], links: list[dict[str, Any]] | None = None,
           record: bool = True) -> Any:
    """Run an operation chosen by a selector (see OPS) and record it in state["ops"] (an identical earlier one is
    replaced, keeping its id). Returns what the underlying action returns."""
    op = check_op(dict(op))
    key = _op_key(op)
    ops = state.setdefault("ops", [])
    old = next((o for o in ops if _op_key(o) == key), None)
    if old is not None:
        oid = old["id"]
    else:
        state["op_seq"] = int(state.get("op_seq") or 0) + 1
        oid = f"op{state['op_seq']}"
    if op["op"] in ("bulk", "reach") and not select_ports(state, op["match"], op.get("direction")):
        raise StudioError(f"no port matches /{op['match']}/" + (f" ({op['direction']})" if op.get("direction") else ""))
    if op["op"] == "bulk":
        res = bulk_set(state, list(op["columns"]), op["template"], None, op["match"], bool(op.get("only_empty")),
                       links, direction=op.get("direction"), tag=oid)
    elif op["op"] == "reach":
        res = set_reach(state, None, int(op["level"]), match=op["match"], direction=op.get("direction"), tag=oid)
    else:
        res = fill_column(state, op["column"], op["value"], bool(op.get("only_unresolved", True)), tag=oid)
    if record:
        if old is not None:
            ops.remove(old)
        ops.append({**key, "id": oid})
    return res


def op_needs_links(op: dict[str, Any]) -> bool:
    return op.get("op") == "bulk" and any(f in str(op.get("template")) for f in ("{net}", "{parent_port}", "{top_pin}"))


def accept_proposed(state: dict[str, Any], column: str | None = None) -> int:
    n = 0
    for row in state["rows"]:
        for col, c in row["cells"].items():
            if c["status"] == "proposed" and (column is None or col == column):
                c["status"], c["note"] = "ok", (c["note"] + " (reviewed)").strip()
                n += 1
    return n


def _row(state: dict[str, Any], port: str) -> dict[str, Any]:
    r = next((r for r in state["rows"] if r["port"] == port), None)
    if r is None:
        raise StudioError(f"no record for PORT {port}")
    return r


def set_columns(state: dict[str, Any], columns: list[str]) -> None:
    if "ATTR" not in columns or "PORT" not in columns:
        raise StudioError("ATTR and PORT are required columns")
    if len(set(columns)) != len(columns):
        raise StudioError("duplicate column names")
    bad = [c for c in columns if not re.fullmatch(r"[A-Za-z][\w]*", c)]
    if bad:
        raise StudioError(f"bad column name(s): {', '.join(bad)}")
    state["columns"] = list(columns)


# ------------------------------------------------------------------------------------------------ load + compare
def load_io(model: Any, instances: list[str], text: str, path: str = "") -> dict[str, Any]:
    """Open an existing .io: rows as written (values ``loaded``), the file kept byte-exact; then compare with the RTL."""
    st = new_state(model, instances)
    doc = F.parse(text)
    st["baseline"] = {"path": path, "text": text, "problems": doc.problems}
    st["columns"] = list(doc.columns)
    ports, skipped = rtl_ports(model, instances[0])
    st["skipped"] = skipped
    rtl = {p["name"]: p for p in ports}
    for i, rec in enumerate(doc.records):
        try:
            spec = rec.port()
            name = spec.name
        except F.IoFormatError:
            spec, name = None, rec.cells.get("PORT", "?")
        p = rtl.get(name)
        row = {"port": rec.cells.get("PORT", ""), "direction": p["direction"] if p else None,
               "width": p["width"] if p else None, "msb": p["msb"] if p else None, "lsb": p["lsb"] if p else None,
               "form": spec.form if spec else "scalar", "in_rtl": p is not None, "orig_index": i, "cells": {}}
        for c in doc.columns:
            v = rec.cells.get(c)
            row["cells"][c] = _cell(v, "loaded", "ok" if v not in (None, "") else "unresolved")
        st["rows"].append(row)
    apply_rules(st)            # fills only empty cells; disagreements become notes
    return st


def compare(model: Any, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Differences between the current RTL (a), the loaded .io (b) and the edits (c), per canonical port identity
    (name + bit coverage). Kinds: added, removed, direction, range, rename?, instance, attribute, unchanged."""
    ports, _ = rtl_ports(model, proto(state))
    rtl = {p["name"]: p for p in ports}
    rows_by_name: dict[str, list[dict[str, Any]]] = {}
    for r in state["rows"]:
        try:
            rows_by_name.setdefault(F.PortSpec.parse(r["port"]).name, []).append(r)
        except F.IoFormatError:
            rows_by_name.setdefault(r["port"], []).append(r)
    out: list[dict[str, Any]] = []
    added = [n for n in rtl if n not in rows_by_name]
    removed = [n for n in rows_by_name if n not in rtl]
    for n in added:
        out.append({"kind": "added", "port": _spec_of(rtl[n]).text(), "rtl": rtl[n],
                    "message": f"{n} ({rtl[n]['direction']}, {rtl[n]['width']} bit) exists only in the RTL: a new record "
                               "with unresolved attributes is proposed"})
    for n in removed:
        for r in rows_by_name[n]:
            out.append({"kind": "removed", "port": r["port"],
                        "message": f"{r['port']} is in the .io but not in the RTL: orphan, kept until you decide"})
    # rename suggestions: same direction and width and similar names - a suggestion only, never applied silently
    for a in added:
        for rm in removed:
            rr = rows_by_name[rm][0]
            ratio = difflib.SequenceMatcher(None, a, rm).ratio()
            attr_dir = ATTR_DIR.get((rr["cells"].get("ATTR") or {}).get("value") or "")
            spec = F.PortSpec.parse(rr["port"]) if F.PORT_RE.match(rr["port"]) else None
            w = spec.width if spec and spec.form != "scalar" else 1
            if ratio >= 0.6 and attr_dir == rtl[a]["direction"] and w == (rtl[a]["width"] or 1):
                out.append({"kind": "rename?", "port": rr["port"], "to": _spec_of(rtl[a]).text(),
                            "message": f"{rm} -> {a}? same direction and width, similar name ({ratio:.0%}): confirm "
                                       "to keep its attributes (never applied without you)"})
    for n, rows in rows_by_name.items():
        p = rtl.get(n)
        if p is None:
            continue
        for r in rows:
            attr = (r["cells"].get("ATTR") or {}).get("value")
            if attr in ATTR_DIR and ATTR_DIR[attr] != p["direction"]:
                out.append({"kind": "direction", "port": r["port"], "message": f"{r['port']}: ATTR {attr} but the RTL "
                            f"port is {p['direction']} (conflict: not overwritten)"})
        cov = _coverage(rows, p)
        if cov["problems"]:
            out.append({"kind": "range", "port": n, "message": f"{n}: " + "; ".join(cov["problems"]),
                        "rtl_range": _spec_of(p).text()})
        elif not any(o["port"] in [r["port"] for r in rows] and o["kind"] == "direction" for o in out):
            out.append({"kind": "unchanged", "port": n, "message": f"{n}: matches the RTL"})
    # instance columns that name instances no longer selected / instances without their column
    sfx = {i["suffix"] for i in state["instances"]}
    his = set(hi_columns(state))
    for c in state["columns"]:
        m = re.match(r"^(NET|CONNECT)_(.+)$", c)
        if m and m.group(2) not in sfx:
            out.append({"kind": "instance", "port": None, "column": c,
                        "message": f"column {c}: no module instance with suffix {m.group(2)} (instance removed or "
                                   "renamed? reconcile the instance-specific columns)"})
        elif c.startswith(HI_COLS) and c not in his:
            out.append({"kind": "instance", "port": None, "column": c,
                        "message": f"column {c}: the structure has no HI* IO boundary (level / copy) that gives it"})
    if len(state["instances"]) > 1:
        for i in state["instances"]:
            for base in INSTANCE_COLS:
                if f"{base}_{i['suffix']}" not in state["columns"] and base not in state["columns"]:
                    out.append({"kind": "instance", "port": None, "column": f"{base}_{i['suffix']}",
                                "message": f"instance {i['path']} has no {base}_{i['suffix']} column"})
    # (c) edits vs the loaded file
    if state.get("baseline"):
        for r in state["rows"]:
            for col, c in r["cells"].items():
                if c["source"] == "user" and r.get("orig_index") is not None:
                    out.append({"kind": "attribute", "port": r["port"], "column": col,
                                "message": f"{r['port']} {col}: edited to {c['value']}"})
    return out


def _coverage(rows: list[dict[str, Any]], p: dict[str, Any]) -> dict[str, Any]:
    """Bit coverage of an RTL port by its records: every bit exactly once, inside the declared range."""
    problems = []
    if p["form"] == "scalar":
        for r in rows:
            s = F.PortSpec.parse(r["port"]) if F.PORT_RE.match(r["port"]) else None
            if s and s.form != "scalar" and not (s.msb == 0 and s.lsb == 0):
                problems.append(f"record {r['port']} has a range but the RTL port is scalar")
        if len(rows) > 1:
            problems.append(f"{len(rows)} records for a scalar port")
        return {"problems": problems}
    lo, hi = sorted((p["msb"], p["lsb"]))
    want = set(range(lo, hi + 1))
    seen: dict[int, int] = {}
    for r in rows:
        s = F.PortSpec.parse(r["port"]) if F.PORT_RE.match(r["port"]) else None
        if s is None:
            continue
        bits = want if s.form == "scalar" else s.bits()
        for b in bits:
            seen[b] = seen.get(b, 0) + 1
        out_of = sorted(b for b in bits if b not in want)
        if out_of:
            problems.append(f"{r['port']} is outside the RTL range [{p['msb']}:{p['lsb']}]")
        if s.form == "range" and p["msb"] is not None and (s.msb >= s.lsb) != (p["msb"] >= p["lsb"]) and s.msb != s.lsb:
            problems.append(f"{r['port']}: range direction differs from the RTL [{p['msb']}:{p['lsb']}]")
    missing = sorted(want - set(seen))
    dup = sorted(b for b, n in seen.items() if n > 1)
    if missing:
        problems.append(f"bits not described: {_ranges(missing)} (RTL [{p['msb']}:{p['lsb']}])")
    if dup:
        problems.append(f"bits described twice: {_ranges(dup)}")
    return {"problems": problems}


def _ranges(bits: list[int]) -> str:
    out, start = [], None
    for i, b in enumerate(bits):
        if start is None:
            start = b
        if i == len(bits) - 1 or bits[i + 1] != b + 1:
            out.append(f"{b}:{start}" if b != start else str(b))
            start = None
    return ",".join(reversed(out))


def resolve(model: Any, state: dict[str, Any], diff: dict[str, Any], accept: bool) -> str:
    """Accept / reject one comparison item (reject = keep as is)."""
    if not accept:
        return "kept as is"
    kind = diff["kind"]
    current = [d for d in compare(model, state) if d["kind"] == kind and d.get("port") == diff.get("port")
               and d.get("to") == diff.get("to") and d.get("column") == diff.get("column")]
    if not current:
        raise StudioError(f"{kind} {diff.get('port') or diff.get('column')}: no longer applies (compare again)")
    if kind == "added":
        p = diff["rtl"]
        row = {"port": _spec_of(p).text(), "direction": p["direction"], "width": p["width"], "msb": p["msb"],
               "lsb": p["lsb"], "form": p["form"], "in_rtl": True, "cells": {}}
        row["cells"]["PORT"] = _cell(row["port"], "rtl", "ok", note="added from the RTL")
        state["rows"].append(row)
        apply_rules(state)
        return f"added {row['port']}"
    if kind == "removed":
        state["rows"] = [r for r in state["rows"] if r["port"] != diff["port"]]
        return f"removed {diff['port']}"
    if kind == "rename?":
        row = _row(state, diff["port"])
        ports, _ = rtl_ports(model, proto(state))
        p = next(x for x in ports if _spec_of(x).text() == diff["to"])
        row.update(port=diff["to"], direction=p["direction"], width=p["width"], msb=p["msb"], lsb=p["lsb"],
                   form=p["form"], in_rtl=True)
        row["cells"]["PORT"] = _cell(diff["to"], "user", "ok", note=f"renamed from {diff['port']}")
        return f"renamed {diff['port']} -> {diff['to']} (attributes kept)"
    if kind == "range":
        ports, _ = rtl_ports(model, proto(state))
        p = next(x for x in ports if x["name"] == diff["port"])
        rows = [r for r in state["rows"] if F.PORT_RE.match(r["port"]) and F.PortSpec.parse(r["port"]).name == p["name"]]
        if len(rows) != 1:
            raise StudioError(f"{p['name']} has {len(rows)} records (slices): edit them by hand")
        rows[0].update(port=_spec_of(p).text(), width=p["width"], msb=p["msb"], lsb=p["lsb"], form=p["form"])
        rows[0]["cells"]["PORT"] = _cell(rows[0]["port"], "user", "ok", note="range updated to the RTL")
        for col in ("BBOX", "CONNECT"):
            c = rows[0]["cells"].get(col)
            if c and R.constant_width(c["value"] or "") not in (None, p["width"]):
                c["status"], c["note"] = "proposed", f"width changed to {p['width']}: check this constant"
        return f"{p['name']} now {rows[0]['port']}"
    raise StudioError(f"{kind}: nothing to apply automatically (edit the cells)")


# ------------------------------------------------------------------------------------------------ hierarchy / structure
# The IO structure around the module: levels from the innermost (the module's parent) outward.
#   rtl mode     - the real parents, in RTL order (never removed: a level that is not an IO boundary has kind 'none'),
#                  plus virtual levels you insert anywhere (a wrapper or a repeated group that is not in the RTL yet)
#   virtual mode - a structure of your own; only the module's ports come from the RTL
# Kinds: none (plain hierarchy), ordinary / repeated / custom / multi (IO boundaries), layout (a layout unit: an
# annotation, never an IO boundary). multi = an IO boundary with several instances that is NOT a repeated one (several
# instances alone do not make a repeated IO boundary): its instance names multiply the module's NET_<instance> /
# CONNECT_<instance> columns (NET_grp0, NET_grp1; with several module instances NET_<grp>_<instance>) instead of giving
# HI* columns per copy; it does not start the HI* columns either (for the HI* rule below it counts like an ordinary one). Columns: one module instance = NET / CONNECT, several (the real selection, copies of it, or
# virtual names) = NET_<instance>. HI* columns are used as far as they go once a repeated IO boundary is seen (the first
# boundary counts): from there the next IO boundary outward - of any kind - gives HINET / HICONNECT / HIUPTO and the one
# after it HIHINET / HIHICONNECT (a second repeated level is NOT needed for HIHI), suffixed with that level's copy names
# (HINET_g0, HINET_g1), or its own name when it has none. Beyond HIHI: the TOP list.
LEVEL_KINDS = ("none", "ordinary", "repeated", "multi", "layout", "custom")
IO_KINDS = ("ordinary", "repeated", "multi", "custom")
COPY_KINDS = ("repeated", "multi")                  # levels that list copies / instance names
_LEVEL_NAME = re.compile(r"^[A-Za-z_][\w$\[\].]*$")
_COPY_NAME = re.compile(r"^\w+$")
MAX_COPIES = 512


def proto(state: dict[str, Any]) -> str:
    """The real instance whose ports (and RTL connections) the .io describes."""
    i = state["instances"][0]
    return state.get("prototype") or i.get("real") or i["path"]


def real_of(inst: dict[str, Any]) -> str | None:
    return inst.get("real", inst["path"]) if "real" in inst else inst["path"]


def ancestors(state: dict[str, Any], instance_path: str) -> list[str]:
    """Enclosing RTL instances, innermost first (generate blocks are not instances)."""
    out, cur = [], instance_path
    par = state.get("parents") or {}
    while cur in par:
        cur = par[cur]
        out.append(cur)
    return out


def default_structure(state: dict[str, Any]) -> dict[str, Any]:
    """RTL mode from the real parents and the marked boundaries. The parent is the ordinary boundary unless it is marked
    itself, or the first marked boundary is already ordinary."""
    anc = ancestors(state, proto(state))
    marks = state.get("boundaries") or {}
    levels = [{"id": a, "name": a.rsplit(".", 1)[-1], "kind": (marks.get(a) or {}).get("kind", "none"),
               "copies": list((marks.get(a) or {}).get("copies") or []), "rtl": a} for a in anc]
    first = next((lv for lv in levels if lv["kind"] in IO_KINDS), None)
    if levels and levels[0]["kind"] == "none" and (first is None or first["kind"] != "ordinary"):
        levels[0]["kind"] = "ordinary"
    return {"mode": "rtl", "levels": levels, "module_names": []}


def structure(state: dict[str, Any]) -> dict[str, Any]:
    if not state.get("structure"):
        state["structure"] = default_structure(state)
    return state["structure"]


def _real_bases(state: dict[str, Any]) -> list[str]:
    """The real instances of the module the .io covers (the selection; back from a virtual structure: the same)."""
    sel = list(state.get("selected") or [])
    if sel:
        return sel
    seen: list[str] = []
    for i in state["instances"]:
        r = real_of(i)
        if r and r not in seen:
            seen.append(r)
    return seen or [proto(state)]


def _names(raw: Any, what: str) -> list[str]:
    out = [str(n).strip() for n in (raw or []) if str(n).strip()]
    if any(not _COPY_NAME.match(n) for n in out) or len(set(out)) != len(out):
        raise StudioError(f"{what}: different names of letters, digits and _")
    return out


def check_structure(state: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    """A cleaned copy of ``s`` or StudioError saying what is wrong."""
    mode = s.get("mode") or "rtl"
    if mode not in ("rtl", "virtual"):
        raise StudioError("structure mode: rtl or virtual")
    levels, ids = [], set()
    for i, lv in enumerate(s.get("levels") or []):
        name = str(lv.get("name") or "").strip()
        kind = lv.get("kind") or "none"
        rtl = (lv.get("rtl") or None) if mode == "rtl" else None
        if kind not in LEVEL_KINDS:
            raise StudioError(f"level {i + 1}: kind is one of {', '.join(LEVEL_KINDS)}")
        if not _LEVEL_NAME.match(name):
            raise StudioError(f"level {i + 1}: '{name}' is not a valid name (letters, digits, _ [ ] .)")
        copies = [str(c).strip() for c in (lv.get("copies") or []) if str(c).strip()]
        if kind == "repeated":
            if not copies and not rtl:
                raise StudioError(f"level {name}: a virtual repeated level needs its copies (e.g. g0 g1 g2 g3)")
            copies = _names(copies, f"level {name}: copy names")
            if len(copies) > MAX_COPIES:
                raise StudioError(f"level {name}: {len(copies)} copies (at most {MAX_COPIES})")
        elif kind == "multi":
            if not copies:
                raise StudioError(f"level {name}: a multi-instance level needs its instance names (e.g. grp0 grp1, or 2:grp)")
            copies = _names(copies, f"level {name}: instance names")
            if len(copies) > MAX_COPIES:
                raise StudioError(f"level {name}: {len(copies)} copies (at most {MAX_COPIES})")
        else:
            copies = []
        lid = rtl or f"v:{name}"
        if lid in ids:
            raise StudioError(f"level {name} appears twice")
        ids.add(lid)
        levels.append({"id": lid, "name": name, "kind": kind, "copies": copies, "rtl": rtl})
    if mode == "rtl":
        real = [lv["rtl"] for lv in levels if lv["rtl"]]
        if real != ancestors(state, proto(state)):
            raise StudioError("RTL mode keeps every real parent level, in RTL order (set a level's kind to 'none' "
                              "instead of removing it; switch to virtual mode for a structure of your own)")
    mn = _names(s.get("module_names"), "module instance names")
    if mode == "virtual" and not mn:
        raise StudioError("virtual mode: name the module's instance(s) in its parent (e.g. inst1)")
    n = len(mn) or len(_real_bases(state))
    for lv in levels:
        if lv["kind"] == "multi":
            n *= len(lv["copies"])
    if n > MAX_COPIES:
        raise StudioError(f"{n} module instances (at most {MAX_COPIES} in one .io)")
    return {"mode": mode, "levels": levels, "module_names": mn}


def set_structure(state: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    """Store a (checked) structure; the .io instances and columns follow it (values are kept by column)."""
    new = check_structure(state, s)
    state["prototype"] = proto(state)              # the ports stay those of this real instance, whatever the structure
    state["structure"] = new
    state["boundaries"] = {lv["rtl"]: {"kind": lv["kind"], "name": lv["name"],
                                       **({"copies": lv["copies"]} if lv["copies"] else {})}
                           for lv in new["levels"] if lv["rtl"] and lv["kind"] != "none"}
    _rebuild_instances(state)
    ensure_columns(state)
    return new


def set_real_instances(model: Any, state: dict[str, Any], paths: list[str]) -> None:
    """Which real instances of the module the .io covers (several = NET_<suffix> columns). The prototype (where the ports
    come from) stays when it is still selected."""
    if not paths:
        raise StudioError("select at least one instance of the module")
    fresh = new_state(model, list(paths))
    if fresh["module"] != state["module"]:
        raise StudioError(f"these are instances of {fresh['module']}, not {state['module']}")
    state["parents"] = {**(state.get("parents") or {}), **fresh["parents"]}
    keep_proto = proto(state) in paths
    state["selected"] = list(paths)
    if not keep_proto:
        state["prototype"] = paths[0]
    s = structure(state)
    if s["mode"] == "rtl" and [lv["rtl"] for lv in s["levels"] if lv["rtl"]] != ancestors(state, proto(state)):
        state["structure"] = None                  # another prototype with other parents: its RTL structure
        set_structure(state, structure(state))
        return
    _rebuild_instances(state)
    ensure_columns(state)


def _rebuild_instances(state: dict[str, Any]) -> None:
    """The module instances the .io describes: the real selection, its copies (``module_names`` in RTL mode: copies of
    the prototype that are not in the RTL yet), or the virtual names, times the instances of each multi-instance level
    (suffix <instance of the level>_<module instance>, or just the level's instance name when the module has one).
    Repeated parents do not multiply them: they get their own HI* columns (one per copy)."""
    s = structure(state)
    old = state["instances"]
    aliases = state.setdefault("aliases", {})
    if s["mode"] == "virtual":
        out = [{"path": n, "suffix": aliases.get(n, n), "real": None, "copies": {}} for n in s["module_names"]]
    elif s["module_names"]:
        p = proto(state)
        out = [{"path": f"{p}@{n}", "suffix": aliases.get(f"{p}@{n}", n), "real": p, "copies": {}}
               for n in s["module_names"]]
    else:
        reals = _real_bases(state)
        auto = {x["path"]: x["suffix"] for x in _suffixes(reals)}       # your renames are kept in ``aliases``
        out = [{"path": r, "suffix": aliases.get(r) or auto[r], "real": r, "copies": {}} for r in reals]
    for lv in s["levels"]:                          # innermost first: an outer level's name goes in front
        if lv["kind"] != "multi":
            continue
        one = len(out) == 1
        out = [{"path": f"{i['path']}@{lv['name']}.{c}",
                "suffix": aliases.get(f"{i['path']}@{lv['name']}.{c}") or (c if one else f"{c}_{i['suffix']}"),
                "real": i["real"], "copies": {**i["copies"], lv["name"]: c}} for c in lv["copies"] for i in out]
    if not out:
        raise StudioError("the structure has no module instance")
    state["instances"] = out
    _carry_columns(state, [i["suffix"] for i in old], [i["suffix"] for i in out])


def _carry_columns(state: dict[str, Any], old: list[str], new: list[str]) -> None:
    """NET / CONNECT: one instance = no suffix, several = NET_<suffix> (values kept: one -> several copies the value).
    Columns of instances that are gone are dropped, except those holding your own or loaded values (Compare / Validate
    list them until you remove them)."""
    cols = state["columns"]
    if len(old) == 1 and len(new) > 1:
        for base in INSTANCE_COLS:
            if base in cols:
                i = cols.index(base)
                cols[i:i + 1] = [f"{base}_{x}" for x in new]
                for r in state["rows"]:
                    v = r["cells"].pop(base, None)
                    if v is not None:
                        for x in new:
                            r["cells"][f"{base}_{x}"] = copy.deepcopy(v)
    elif len(new) == 1 and len(old) >= 1:
        for base in INSTANCE_COLS:
            col = f"{base}_{new[0]}"
            src = col if col in cols else next((f"{base}_{x}" for x in old if f"{base}_{x}" in cols), None)
            if src and base not in cols:
                cols[cols.index(src)] = base
                for r in state["rows"]:
                    v = r["cells"].pop(src, None)
                    if v is not None:
                        r["cells"][base] = v
                # the other instances' columns with the very same values add nothing: dropped
                val = lambda r, c: (r["cells"].get(c) or {}).get("value")  # noqa: E731
                for x in old:
                    oc = f"{base}_{x}"
                    if oc in cols and all(val(r, oc) == val(r, base) for r in state["rows"]):
                        cols.remove(oc)
                        for r in state["rows"]:
                            r["cells"].pop(oc, None)
    if len(new) > 1:
        for base in INSTANCE_COLS:
            want = [f"{base}_{x}" for x in new]
            missing = [c for c in want if c not in cols]
            if missing:
                have = [c for c in cols if c.startswith(base + "_")]
                at = (cols.index(have[-1]) + 1) if have else (cols.index(base) + 1 if base in cols else len(cols))
                cols[at:at] = missing
    gone = set(old) - set(new)
    for c in list(cols):
        mm = re.match(r"^(NET|CONNECT)_(.+)$", c)
        if mm and mm.group(2) in gone and not _written(state, c):
            _drop(state, c)


def _written(state: dict[str, Any], col: str) -> bool:
    return any((r["cells"].get(col) or {}).get("source") in ("user", "loaded") for r in state["rows"])


def _drop(state: dict[str, Any], col: str) -> None:
    state["columns"].remove(col)
    for r in state["rows"]:
        r["cells"].pop(col, None)


def io_boundaries(state: dict[str, Any], instance_path: str | None = None) -> list[tuple[str, str]]:
    """IO boundaries from inside out: [(level id, kind)] - RTL paths for real levels (for ``instance_path``: its own
    ancestors at the same depth), 'v:<name>' for virtual ones. Layout units and plain levels are not IO boundaries."""
    return [(b["id"], b["kind"]) for b in _bnd_plan(state, instance_path)]


def _bnd_plan(state: dict[str, Any], instance_path: str | None = None) -> list[dict[str, Any]]:
    """The IO boundaries with what describes them: ``cols`` = NET (the first), HI / HIHI (the next IO boundaries once a
    repeated one is seen - itself included when it is not the first; ``sfx`` = the column suffixes: its copy names, or its
    own name) or TOP (beyond HIHINET, or before any repeated boundary)."""
    s = structure(state)
    trans: dict[str, str] = {}
    if instance_path and s["mode"] == "rtl":
        trans = {a: b for a, b in zip(ancestors(state, proto(state)), ancestors(state, instance_path))}
    out: list[dict[str, Any]] = []
    slots, seen = ["HI", "HIHI"], False             # HI* slots, used as far as they go once a repeated boundary is seen
    for lv in s["levels"]:
        if lv["kind"] not in IO_KINDS:
            continue
        rep = lv["kind"] == "repeated"
        if not out:
            cols = "NET"
        elif (seen or rep) and slots:
            cols = slots.pop(0)
        else:
            cols = "TOP"
        seen = seen or rep
        sfx = lv["copies"] or [re.sub(r"\W+", "_", lv["name"]).strip("_")]
        out.append({"id": trans.get(lv["id"], lv["id"]), "level": lv["id"], "kind": lv["kind"], "cols": cols,
                    "sfx": sfx if cols in ("HI", "HIHI") else [], "name": lv["name"], "depth": len(out) + 1})
    return out


def first_boundary(state: dict[str, Any], instance_path: str | None = None) -> str | None:
    b = io_boundaries(state, instance_path)
    return b[0][0] if b else None


_PLAN_TEXT = {"NET": "NET / CONNECT / UPTO", "HI": "HINET / HICONNECT / HIUPTO", "HIHI": "HIHINET / HIHICONNECT",
              "TOP": "TOP list (beyond HIHINET)"}


def column_plan(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Which columns describe each IO boundary: the first = NET / CONNECT / UPTO (NET_<instance> for several module
    instances); once a repeated boundary is seen, the next ones = HINET / HICONNECT / HIUPTO, then HIHINET / HIHICONNECT
    (suffixed with that level's copy names, or its name; no second repeated level needed); anything further = the TOP list."""
    return [{"id": b["id"], "kind": b["kind"], "columns": _PLAN_TEXT[b["cols"]], "depth": b["depth"],
             "names": hi_columns_of(b)} for b in _bnd_plan(state)]


def hi_columns_of(b: dict[str, Any]) -> list[str]:
    if b["cols"] == "HI":
        return [f"{c}_{x}" for x in b["sfx"] for c in ("HINET", "HICONNECT", "HIUPTO")]
    if b["cols"] == "HIHI":
        return [f"{c}_{x}" for x in b["sfx"] for c in ("HIHINET", "HIHICONNECT")]
    return []


def hi_columns(state: dict[str, Any]) -> list[str]:
    return [c for b in _bnd_plan(state) for c in hi_columns_of(b)]


def ensure_columns(state: dict[str, Any]) -> None:
    """The HI* columns the structure needs (added), and HI* columns it no longer gives (dropped unless they hold your
    own or loaded values)."""
    want = hi_columns(state)
    cols = state["columns"]
    for c in list(cols):
        if c.startswith(HI_COLS) and c not in want and not _written(state, c):
            _drop(state, c)
    for c in want:
        if c not in cols:
            cols.append(c)


def set_boundary(state: dict[str, Any], path: str, kind: str | None, name: str = "") -> None:
    """Set the kind of one level (an RTL parent path or a virtual level id 'v:<name>')."""
    kind = kind or "none"
    if kind not in LEVEL_KINDS:
        raise StudioError(f"boundary kind: {', '.join(LEVEL_KINDS)}")
    new = copy.deepcopy(structure(state))
    lv = next((x for x in new["levels"] if x["id"] == path), None)
    if lv is None:
        raise StudioError(f"{path} is not a level of this structure")
    lv["kind"] = kind
    set_structure(state, new)


def structure_view(state: dict[str, Any]) -> dict[str, Any]:
    """The structure for the GUI: levels with their column mapping, the module instances and the module."""
    s = structure(state)
    plan = {p["id"]: p for p in column_plan(state)}
    lv = [{**x, "columns": (plan.get(x["id"]) or {}).get("columns", "layout annotation" if x["kind"] == "layout"
                                                                     else "not an IO boundary"),
           "column_names": (plan.get(x["id"]) or {}).get("names", []),
           "depth": (plan.get(x["id"]) or {}).get("depth")} for x in s["levels"]]
    return {"mode": s["mode"], "levels": lv, "module_names": s["module_names"], "module": state["module"],
            "prototype": proto(state), "instances": state["instances"], "selected": _real_bases(state),
            "rtl_parents": ancestors(state, proto(state))}


# ------------------------------------------------------------------------------------------------ real-design links
_SCOPE_KINDS = ("CONTINUOUS_ASSIGNMENT", "ALIAS", "BIDIRECTIONAL", "CONSTANT_DRIVE")
MAX_TRACE_HOPS = 64


def _dir(e: Any) -> str:
    return str(e.direction.value if hasattr(e.direction, "value") else e.direction or "")


def _link_ctx(model: Any) -> dict[str, Any]:
    idx = _index(model)
    nsrc: dict[tuple[Any, str], int] = {}               # sources per assignment target: 1 = a plain copy (a = b)
    for lst in idx["into"].values():
        for x in lst:
            nsrc[(x.binding_id or x.id, x.target_id)] = nsrc.get((x.binding_id or x.id, x.target_id), 0) + 1
    idx["identity"] = lambda x: (str(getattr(x.mapping, "value", x.mapping)) == "DIRECT"
                                 and nsrc.get((x.binding_id or x.id, x.target_id)) == 1)
    return idx


def _scope(idx: dict[str, Any], ep: str, here: str, direction: str, width: int | None) -> dict[str, Any]:
    """One level: what the port endpoint ``ep`` of instance ``here`` meets in the parent of ``here``."""
    eps, identity = idx["eps"], idx["identity"]
    par = idx["parent"].get(here)
    rec: dict[str, Any] = {"instance": here[5:], "port": eps[ep].name if ep in eps else ep.rsplit(".", 1)[-1],
                           "scope": par[5:] if par else None, "net": None, "peers": [], "parent_port": None,
                           "parent_eps": [], "tied": None, "bound_bits": 0, "logic": {"drives": False, "reads": False},
                           "status": []}
    if par is None:
        rec["status"] = ["top"]                          # a port of the top module: a chip-level pin
        return rec
    binds = [(x, x.source_id if x.target_id == ep else x.target_id)
             for x in idx["into"].get(ep, []) + idx["outof"].get(ep, []) if x.kind.value in ("PORT_BINDING",
                                                                                             "CONSTANT_DRIVE")]
    outside = [(x, o) for x, o in binds if o in eps and eps[o].instance_id == par]
    if not outside:
        rec["status"] = ["open"]
        return rec
    rec["bound_bits"] = sum((x.width or eps[o].width or 1) for x, o in outside)
    nets = [o for _, o in outside if eps[o].kind.value != "CONSTANT"]
    consts = [eps[o].constant_value for _, o in outside if eps[o].kind.value == "CONSTANT"]
    rec["net"] = ", ".join(sorted({_slice_name(idx, x, o, "input" if x.target_id == ep else "output")
                                   for x, o in outside if eps[o].kind.value != "CONSTANT"})) or None
    seen, todo, pports = set(nets), list(nets), {}
    logic = rec["logic"]
    scope_consts: list[Any] = []
    peers: dict[str, dict[str, Any]] = {}
    while todo:
        n = todo.pop()
        ne = eps[n]
        if ne.kind.value == "PORT" and ne.instance_id == par and ne.port_id is not None:
            pports[n] = ne.name
        for x in idx["into"].get(n, []) + idx["outof"].get(n, []):
            o = x.source_id if x.target_id == n else x.target_id
            oe = eps.get(o)
            if oe is None or o == ep:
                continue
            if x.kind.value in ("CONTINUOUS_ASSIGNMENT", "PROCEDURAL_ASSIGNMENT") and oe.kind.value != "CONSTANT" \
                    and not identity(x):
                logic["drives" if x.target_id == n else "reads"] = True    # through an expression / process
            if oe.kind.value == "CONSTANT":
                if x.target_id == n and identity(x) and x.kind.value != "PROCEDURAL_ASSIGNMENT":
                    scope_consts.append(oe.constant_value)    # n = <constant>
            elif x.kind.value == "PORT_BINDING" and oe.instance_id != par and idx["parent"].get(oe.instance_id) == par:
                ip = oe.instance_id[5:]
                rel = ip[len(par) - 4:] if ip.startswith(par[5:] + ".") else ip
                peers[o] = {"instance": ip, "rel": rel, "port": oe.name, "direction": _dir(oe), "direct": identity(x)}
            elif x.kind.value in _SCOPE_KINDS and oe.instance_id == par and o not in seen and identity(x):
                seen.add(o)
                todo.append(o)
    rec["parent_port"] = ", ".join(sorted(pports.values())) or None
    rec["parent_eps"] = sorted(pports)
    rec["peers"] = sorted(peers.values(), key=lambda q: (q["instance"], q["port"]))
    drivers = logic["drives"] or (direction == "input" and (pports or any(
        q["direction"] in ("output", "inout") for q in peers.values())))
    if not drivers:                      # a constant on the net counts only when nothing else drives it (not a reset)
        consts += scope_consts
    rec["tied"] = ", ".join(sorted({str(c) for c in consts if c is not None})) or None
    st = []
    if rec["peers"]:
        st.append("peers")
    if rec["parent_port"]:
        st.append("parent")
    if rec["tied"]:
        st.append("tied")
    if logic["drives"] or logic["reads"]:
        st.append("logic")
    if not st:
        st.append("floating")
    elif direction == "input" and not rec["tied"] and not rec["parent_port"] and not logic["drives"] and \
            not any(q["direction"] in ("output", "inout") for q in rec["peers"]):
        st.append("undriven")
    elif direction == "output" and not rec["parent_port"] and not logic["reads"] and \
            not any(q["direction"] in ("input", "inout") for q in rec["peers"]):
        st.append("unloaded")
    if width and rec["bound_bits"] < width:
        st.append("partial")
    if len(outside) > 1:
        st.append("slices")
    rec["status"] = st
    return rec


def _trace(idx: dict[str, Any], first: dict[str, Any]) -> list[dict[str, Any]]:
    """Every level outward from ``first``: through each parent port it reaches, up to where the signal ends (a net that
    stays inside a level, a constant, an open port, or a top-level pin). Branches (a port reaching two parent ports)
    are all followed; at most MAX_TRACE_HOPS levels in total."""
    hops = [{**first, "level": 1}]
    todo = [(pe, 2) for pe in first["parent_eps"]]
    seen: set[str] = set()
    while todo and len(hops) < MAX_TRACE_HOPS:
        pe, lvl = todo.pop(0)
        if pe in seen:
            continue
        seen.add(pe)
        e = idx["eps"][pe]
        h = _scope(idx, pe, e.instance_id, _dir(e), e.width)
        hops.append({**h, "level": lvl})
        todo += [(x, lvl + 1) for x in h["parent_eps"]]
    for h in hops:
        h.pop("parent_eps", None)
    return hops


def port_links(model: Any, inst_path: str, full: bool = True) -> list[dict[str, Any]]:
    """What each port of a real instance is connected to (the RTL as written, net level). The first level = in its
    parent: other instances' ports (peers), the parent's own port, a constant (tied), nothing (open), a net nobody else
    uses (floating; undriven input / unused output), only part of the bits (partial), several nets (slices), through
    logic. Assignments / aliases inside a level are followed; bit slices are not separated (a net counts as one).
    ``full``: ``trace`` = the same for every level outward through the parent ports, to where the signal ends; the
    status then also says peers-up (instances met at an outer level), top (reaches a top-level pin), open-up / tied-up
    (open / tied at an outer level); ``levels``, ``ends`` (where each branch ends) and ``top_pin``."""
    idx = _link_ctx(model)
    here = f"inst:{inst_path}"
    ports, _ = rtl_ports(model, inst_path)
    out = []
    for p in ports:
        first = _scope(idx, p["endpoint"], here, p["direction"], p["width"])
        rec = {"port": _spec_of(p).text(), "name": p["name"], "direction": p["direction"], "width": p["width"],
               **{k: first[k] for k in ("net", "peers", "parent_port", "tied", "bound_bits", "logic")},
               "status": list(first["status"])}
        if full:
            hops = _trace(idx, first)
            rec["trace"] = hops
            rec["levels"] = max(h["level"] for h in hops)
            outer = [h for h in hops if h["level"] > 1]
            if any(h["peers"] for h in outer):
                rec["status"].append("peers-up")          # connected to other blocks at a higher level
            if any("top" in h["status"] for h in outer):
                rec["status"].append("top")
            if any("open" in h["status"] for h in outer):
                rec["status"].append("open-up")
            if any(h["tied"] for h in outer):
                rec["status"].append("tied-up")
            rec["top_pin"] = ", ".join(h["port"] for h in outer if "top" in h["status"]) or None
            ends = []
            for h in hops:
                if h["parent_port"]:
                    continue
                if "top" in h["status"]:
                    ends.append(f"top pin {h['port']}")
                elif h["tied"] and not h["peers"]:
                    ends.append(f"tied {h['tied']} in {h['scope']}")
                elif "open" in h["status"]:
                    ends.append(f"open at {h['instance']}.{h['port']}")
                elif h["net"]:
                    ends.append(f"net {h['net']} in {h['scope']}")
            rec["ends"] = ends
        out.append(rec)
    return out


def peer_match(link: dict[str, Any], rx: Any, any_level: bool = False) -> bool:
    """A port connected to an instance / port matching ``rx`` (searched in 'instance.port', relative and full path):
    in the parent, or at any level outward."""
    hops = (link.get("trace") or []) if any_level else [link]
    for h in hops:
        for p in h.get("peers") or []:
            for t in (f"{p.get('rel', p['instance'])}.{p['port']}", f"{p['instance']}.{p['port']}"):
                if rx.search(t):
                    return True
    return False


# ------------------------------------------------------------------------------------------------ signal reach
def reach_levels(state: dict[str, Any]) -> list[dict[str, Any]]:
    """How far a signal can reach, by the IO boundaries of the structure: level k = it is inside the k-th IO boundary
    (it crossed the k-1 inner ones); the last choice = it leaves the outermost one too."""
    plan = _bnd_plan(state)
    out = []
    for k, b in enumerate(plan, start=1):
        need = ["NET", "CONNECT"] + [c for p in plan[:k] for c in hi_columns_of(p) if c.split("_", 1)[0] in
                                     ("HINET", "HICONNECT", "HIHINET", "HIHICONNECT")]
        top = [p["name"] for p in plan[:k] if p["cols"] == "TOP"]
        out.append({"level": k, "id": b["id"], "name": b["name"], "kind": b["kind"], "cols": b["cols"],
                    "label": f"{k}: inside {b['name']}" + (" (stays in the first boundary)" if k == 1 else ""),
                    "fill": need, "top": top})
    if plan:
        k = len(plan) + 1
        out.append({"level": k, "id": None, "name": "beyond", "kind": "", "cols": "", "label": f"{k}: leaves {plan[-1]['name']} too",
                    "fill": out[-1]["fill"], "top": out[-1]["top"]})
    return out


def _fill_cols(state: dict[str, Any], base: list[str]) -> list[str]:
    """Columns of this .io for the base names (NET -> NET or NET_<instance> ...)."""
    out = []
    for c in base:
        if c in INSTANCE_COLS:
            out += [c] if c in state["columns"] else [x for x in state["columns"] if x.startswith(c + "_")]
        elif c in state["columns"]:
            out.append(c)
    return out


def set_reach(state: dict[str, Any], ports: list[str] | None, level: int, match: str | None = None,
              direction: str | None = None, tag: str | None = None) -> dict[str, Any]:
    """The signals ``ports`` reach IO level ``level`` (see reach_levels): UPTO / HIUPTO follow (your explicit decision,
    source user), HI* columns of boundaries they do not reach become '-', each IO boundary beyond HIHINET they reach
    becomes a TOP record per module instance. Returns the columns left for you to fill (``fill``)."""
    plan = _bnd_plan(state)
    if not plan:
        raise StudioError("the structure has no IO boundary")
    if not 1 <= level <= len(plan) + 1:
        raise StudioError(f"reach level: 1 .. {len(plan) + 1}")
    if ports is None:
        if not match:
            raise StudioError("select the signals (ports) or give a regular expression")
        ports = select_ports(state, match, direction)
        if not ports:
            raise StudioError(f"no port matches /{match}/" + (f" ({direction})" if direction else ""))
    want = set(ports)
    rows = [r for r in state["rows"] if r["port"] in want]
    if not rows:
        raise StudioError("select the signals (ports)")
    note = f"reach: level {level}"

    def put(row: dict[str, Any], col: str, val: str) -> None:
        if col in state["columns"]:
            row["cells"][col] = _tagged(_cell(val, "user", "ok", note=note), tag)
    keep = [h for h in state.get("handoff", []) if h["PORT"] not in want]
    new_h = []
    for row in rows:
        row["reach"] = level
        put(row, "UPTO", "1" if level == 1 else "2")
        for j, b in enumerate(plan):
            inside = level >= j + 1                 # the signal is inside boundary j (0-based)
            leaves = level > j + 1
            if b["cols"] in ("HI", "HIHI"):
                for x in b["sfx"]:
                    if b["cols"] == "HI":
                        put(row, f"HIUPTO_{x}", ("2" if leaves else "1") if inside else "-")
                    if not inside:
                        put(row, f"{b['cols']}NET_{x}", "-")
                        put(row, f"{b['cols']}CONNECT_{x}", "-")
            elif b["cols"] == "TOP" and inside:
                for inst in state["instances"]:
                    nv = (row["cells"].get("NET" if len(state["instances"]) == 1 else f"NET_{inst['suffix']}") or {}).get("value")
                    new_h.append({"MODULE": state["module"], "PORT": row["port"], "INSTANCE_PATH": inst["path"],
                                  "SOURCE_NET": nv or F.PortSpec.parse(row["port"]).name, "IO_BOUNDARY": b["id"],
                                  "BOUNDARY_LEVEL": str(j + 1), "DESTINATION_HIERARCHY": "TBD", "DESTINATION_NET": "TBD",
                                  "REQUIRED_CONNECTION": "propagate", "REASON": "BEYOND_HIHINET",
                                  "TOP_ACTION_STATUS": "Pending",
                                  "WHY": f"set by you: reaches {b['kind']} IO boundary {b['name']} (beyond HIHINET)"})
    state["handoff"] = keep + _merge_handoff([h for h in state.get("handoff", []) if h["PORT"] in want], new_h)
    lv = next(x for x in reach_levels(state) if x["level"] == level)
    return {"set": len(rows), "fill": _fill_cols(state, lv["fill"]), "top": len(new_h)}


def rtl_reach(model: Any, state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """How far each port reaches in the real design, in the same levels: crossing an IO boundary = the signal is a port
    of that level's instance. ``exact`` False = a virtual level is in the way (beyond it: unknown)."""
    real = next((real_of(i) for i in state["instances"] if real_of(i)), None) or proto(state)
    plan = _bnd_plan(state, real)
    idx = _index(model)
    ports, _ = rtl_ports(model, proto(state))
    out: dict[str, dict[str, Any]] = {}
    for p in ports:
        chain = trace_up(model, f"ep:{real}.{p['name']}", p["direction"], idx)
        named = {c["level"]: c for c in chain}
        k, exact = 1, True
        for b in plan:
            if b["id"].startswith("v:"):
                exact = False
                break
            if named.get(b["id"], {}).get("kind") == "port":
                k += 1
            else:
                break
        out[p["name"]] = {"level": k, "exact": exact,
                                   "how": "open" if chain and chain[0]["kind"] == "open" else
                                   "tied" if chain and chain[0]["kind"] == "const" else
                                   "slices / logic: not followed" if chain and chain[0]["kind"] == "multi" else "net"}
    return out


# ------------------------------------------------------------------------------------------------ bulk fill
_FIELD = re.compile(r"\{(\w+)\}")


def bulk_set(state: dict[str, Any], columns: list[str], template: str, ports: list[str] | None = None,
             match: str | None = None, only_empty: bool = False, links: list[dict[str, Any]] | None = None,
             direction: str | None = None, tag: str | None = None) -> int:
    """Set one or more columns of the selected records (``ports``, or every PORT whose name matches the regular
    expression ``match``) from ``template``: plain text, or fields {port} {name} {msb} {lsb} {width} {dir} {suffix}
    {inst} {copies} {net} {parent_port} {top_pin} and the regex groups {1} {2} ... An explicit user action (source
    user)."""
    if not columns:
        raise StudioError("choose at least one column")
    bad = [c for c in columns if c not in state["columns"] or c == "PORT"]
    if bad:
        raise StudioError(f"not a fillable column: {', '.join(bad)}")
    if template is None or str(template).strip() == "":
        raise StudioError("a value or template is needed (use '-' explicitly for 'none')")
    try:
        rx = re.compile(match) if match else None
    except re.error as exc:
        raise StudioError(f"regular expression: {exc}") from None
    if ports is None and rx is None:
        raise StudioError("select records (ports) or give a regular expression")
    if direction and direction not in ("input", "output", "inout"):
        raise StudioError("direction: input, output or inout")
    want = set(ports or [])
    lk = {x["port"]: x for x in links or []}
    n = 0
    for row in state["rows"]:
        if ports is not None and row["port"] not in want:
            continue
        if direction and row.get("direction") != direction:
            continue
        try:
            spec = F.PortSpec.parse(row["port"])
        except F.IoFormatError:
            continue
        m = rx.search(spec.name) if rx else None
        if rx and not m:
            continue
        for col in columns:
            cur = row["cells"].get(col)
            if only_empty and cur and cur.get("value"):
                continue
            inst = _instance_of_column(state, col) or state["instances"][0]
            info = lk.get(row["port"]) or {}
            vals = {"port": row["port"], "name": spec.name, "msb": "" if spec.msb is None else str(spec.msb),
                    "lsb": "" if spec.lsb is None else str(spec.lsb), "width": str(spec.width if spec.form != "scalar"
                                                                                else row.get("width") or 1),
                    "dir": row.get("direction") or "", "suffix": inst["suffix"],
                    "inst": (inst.get("real") or inst["path"]).rsplit(".", 1)[-1].split("@")[0],
                    "copies": inst["suffix"] if inst.get("hi") else "",
                    "net": info.get("net") or "", "parent_port": info.get("parent_port") or "",
                    "top_pin": info.get("top_pin") or ""}
            if m:
                vals.update({str(i): g or "" for i, g in enumerate(m.groups(), start=1)})

            def sub(mm: re.Match) -> str:
                k = mm.group(1)
                if k not in vals:
                    raise StudioError(f"unknown field {{{k}}} (fields: {', '.join(sorted(vals))})")
                return vals[k]
            v = _FIELD.sub(sub, str(template)).strip()
            if not v or re.search(r"\s", v):
                raise StudioError(f"{row['port']} {col}: '{v}' is empty or has spaces")
            row["cells"][col] = _tagged(_cell(v, "user", "ok", note=f"bulk: {template}"), tag)
            n += 1
    return n


def trace_up(model: Any, port_endpoint: str, direction: str, idx: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Follow a port outward through PORT_BINDING edges: [{level, net, kind: net|port|const|open|multi, ...}]. Each
    entry is the object the signal is called at the next level up; ``port`` = it is a port of that level's instance, so
    it continues further out."""
    idx = idx or _index(model)
    chain: list[dict[str, Any]] = []
    cur = port_endpoint
    for _ in range(64):
        e = idx["eps"].get(cur)
        if e is None:
            break
        if direction == "input":
            edges = [x for x in idx["into"].get(cur, []) if x.kind.value in ("PORT_BINDING", "CONSTANT_DRIVE")]
            others = [x.source_id for x in edges]
        else:
            edges = [x for x in idx["outof"].get(cur, []) if x.kind.value == "PORT_BINDING"]
            others = [x.target_id for x in edges]
        # only the binding at the instance boundary (the parent's side), not edges inside the instance
        here = idx["eps"][cur].instance_id
        ups = [(x, o) for x, o in zip(edges, others) if o in idx["eps"] and idx["eps"][o].instance_id != here
               and _is_parent(idx, idx["eps"][o].instance_id, here)]
        if not ups:
            if not chain:
                chain.append({"level": (idx["parent"].get(here) or here)[5:], "kind": "open", "net": None})
            break
        if len(ups) > 1:
            chain.append({"level": idx["eps"][ups[0][1]].instance_id[5:], "kind": "multi",
                          "net": ", ".join(sorted({_slice_name(idx, x, o, direction) for x, o in ups}))})
            break
        x, o = ups[0]
        oe = idx["eps"][o]
        level = oe.instance_id[5:]
        if oe.kind.value == "CONSTANT":
            chain.append({"level": level, "kind": "const", "net": oe.constant_value})
            break
        name = _slice_name(idx, x, o, direction)
        is_port = oe.kind.value == "PORT" and oe.port_id is not None
        chain.append({"level": level, "kind": "port" if is_port else "net", "net": name, "endpoint": o})
        if not is_port:
            break
        cur = o
    return chain


def _is_parent(idx: dict[str, Any], parent_iid: str, child_iid: str) -> bool:
    return idx["parent"].get(child_iid) == parent_iid


def _slice_name(idx: dict[str, Any], edge: Any, other: str, direction: str) -> str:
    oe = idx["eps"][other]
    lsb_off = edge.source_lsb if direction == "input" else edge.target_lsb
    w = edge.width
    if oe.width in (None, 1) or w is None or (lsb_off == 0 and w == oe.width):
        return oe.name
    base = oe.lsb or 0
    lo, hi = base + (lsb_off or 0), base + (lsb_off or 0) + w - 1
    return f"{oe.name}[{hi}]" if lo == hi else f"{oe.name}[{hi}:{lo}]"


def _index(model: Any) -> dict[str, Any]:
    into: dict[str, list[Any]] = {}
    outof: dict[str, list[Any]] = {}
    for e in model.edges:
        if str(getattr(getattr(e, "layer", None), "value", getattr(e, "layer", "")) or "") == "RESOLVED":
            continue
        into.setdefault(e.target_id, []).append(e)
        outof.setdefault(e.source_id, []).append(e)
    return {"eps": {e.id: e for e in model.endpoints}, "into": into, "outof": outof,
            "parent": {i.id: i.parent_id for i in model.instances}}


def propose_connectivity(model: Any, state: dict[str, Any]) -> dict[str, Any]:
    """NET / CONNECT / UPTO (+ HINET / HIUPTO / HIHINET at the IO boundaries that get HI* columns) from the actual connectivity, and
    one TOP handoff record per IO boundary crossed beyond the supported depth. Every value: source connectivity,
    status proposed (review), with its explanation. User edits are never replaced."""
    idx = _index(model)
    ports, _ = rtl_ports(model, proto(state))
    by_name = {p["name"]: p for p in ports}
    handoff: list[dict[str, Any]] = []
    paths: dict[str, Any] = {}
    multi = len(state["instances"]) > 1
    ensure_columns(state)
    shared: dict[tuple[int, str], list[tuple[str, str, str]]] = {}   # UPTO / HI*: one column for every module instance
    for inst in state["instances"]:
        real = real_of(inst)
        if not real:
            continue                                   # a virtual instance: nothing in the RTL to trace
        plan = _bnd_plan(state, real)
        for ri, row in enumerate(state["rows"]):
            try:
                name = F.PortSpec.parse(row["port"]).name
            except F.IoFormatError:
                continue
            p = by_name.get(name)
            if p is None:
                continue
            chain = trace_up(model, f"ep:{real}.{name}", p["direction"], idx)
            paths.setdefault(row["port"], {})[inst["path"]] = chain
            sfx = f"_{inst['suffix']}" if multi else ""
            prop = _mapping(state, inst, row, p, chain, plan)
            for col, (val, why) in prop["cells"].items():
                if col in INSTANCE_COLS:
                    _propose(row, col + sfx, val, why, state)
                else:
                    shared.setdefault((ri, col), []).append((val, why, inst["suffix"]))
            handoff += prop["handoff"]
    for (ri, col), props in shared.items():
        row = state["rows"][ri]
        vals = sorted({v for v, _, _ in props})
        if len(vals) == 1:
            _propose(row, col, vals[0], props[0][1], state)
        elif col in state["columns"] and (row["cells"].get(col) or {}).get("source") != "user":
            row["cells"][col] = _cell(None, "connectivity", "conflict", note="the instances differ: choose one",
                                      candidates=[{"value": v, "rule": f"connectivity ({x})", "reason": w}
                                                  for v, w, x in props])
    state["handoff"] = _merge_handoff(state.get("handoff", []), handoff)
    return {"paths": paths, "handoff": state["handoff"]}


def _propose(row: dict[str, Any], col: str, val: str, why: str, state: dict[str, Any]) -> None:
    if col not in state["columns"]:
        return
    cur = row["cells"].get(col)
    if cur and cur["source"] == "user":
        if cur["value"] != val:
            cur["note"] = f"connectivity suggests {val}: {why}"
        return
    row["cells"][col] = _cell(val, "connectivity", "proposed", note=why)


def _mapping(state, inst, row, p, chain, plan) -> dict[str, Any]:
    """The column values for one port of one instance from its outward chain and the IO boundaries (``plan``)."""
    bnds = [(b["id"], b["kind"]) for b in plan]
    his = {b["id"]: b for b in plan if b["cols"] in ("HI", "HIHI")}
    cells: dict[str, tuple[str, str]] = {}
    handoff: list[dict[str, Any]] = []
    name = F.PortSpec.parse(row["port"]).name
    if not chain or chain[0]["kind"] == "open":
        if p["direction"] == "output":
            cells["CONNECT"] = ("FLT", "the output is not connected in the RTL (intentional floating?)")
        else:
            cells["CONNECT"] = (None, "the input is not driven in the RTL: decide the tie value")  # type: ignore
        cells["UPTO"] = ("1", "not connected outside the instance")
        cells = {k: v for k, v in cells.items() if v[0] is not None}
        return {"cells": cells, "handoff": handoff}
    if chain[0]["kind"] == "const":
        cells["CONNECT"] = (chain[0]["net"], f"tied to {chain[0]['net']} in {chain[0]['level']}")
        cells["UPTO"] = ("1", "tied inside the hierarchy")
        return {"cells": cells, "handoff": handoff}
    if chain[0]["kind"] == "multi":
        cells["NET"] = (None, "")  # type: ignore
        return {"cells": {"CONNECT": ("-", "connected (several nets: split the record per slice)")}, "handoff": handoff}
    levels = [c["level"] for c in chain]
    named = {c["level"]: c for c in chain}

    def crosses(b: str) -> bool:     # the signal is a port of boundary instance b -> leaves it
        return named.get(b, {}).get("kind") == "port"

    def net_in(b: str) -> str | None:
        return named.get(b, {}).get("net")

    b0 = bnds[0][0] if bnds else None
    cells["CONNECT"] = ("-", "connected in the RTL: no fixed / open override")
    if b0 and b0.startswith("v:"):
        return {"cells": cells, "handoff": handoff}   # a virtual first boundary: NET / UPTO are yours to fill
    if b0 and b0 in named:
        cells["NET"] = (net_in(b0), f"net {net_in(b0)} in {b0}")
    elif chain:
        cells["NET"] = (chain[0]["net"], f"net {chain[0]['net']} in {chain[0]['level']}")
    if b0 is None or not crosses(b0):
        cells["UPTO"] = ("1", f"stays inside {b0 or 'the parent'}")
        return {"cells": cells, "handoff": handoff}
    cells["UPTO"] = ("2", f"leaves {b0} (it is its port {net_in(b0)})")
    for depth, (b, kind) in enumerate(bnds[1:], start=2):
        hl = his.get(b)
        if b.startswith("v:"):                      # virtual: not in the RTL - its columns are yours to fill
            if hl:
                continue
            handoff.append({"MODULE": state["module"], "PORT": row["port"], "INSTANCE_PATH": inst["path"],
                            "SOURCE_NET": name, "IO_BOUNDARY": b[2:], "BOUNDARY_LEVEL": str(depth),
                            "DESTINATION_HIERARCHY": "TBD", "DESTINATION_NET": "TBD", "REQUIRED_CONNECTION": "propagate",
                            "REASON": "BEYOND_HIHINET", "TOP_ACTION_STATUS": "Pending",
                            "WHY": f"virtual {kind} IO boundary {b[2:]}: beyond the NET / HINET / HIHINET mapping depth"})
            continue
        if hl:                                      # HINET_<copy> / HIHINET_<copy>: the same RTL net for each copy
            n = net_in(b)
            emu = " (copies emulated: the RTL has one)" if hl["sfx"] != [re.sub(r"\W+", "_", hl["name"]).strip("_")] else ""
            what = "repeated group" if kind == "repeated" else f"{kind} IO boundary"
            for x in hl["sfx"]:
                cells[f"{hl['cols']}NET_{x}"] = (n, f"net {n} inside {what} {b}{emu}")
                if hl["cols"] == "HI":
                    cells[f"HIUPTO_{x}"] = ("2" if crosses(b) else "1",
                                            f"{'leaves' if crosses(b) else 'stays inside'} {what} {b}")
            if not crosses(b):
                break
            continue
        # an IO boundary beyond what NET / HINET / HIHINET can describe: one TOP record per boundary
        if b in levels or crosses(_prev(bnds, b)):
            outer = named.get(_outer_level(state, b, levels))
            handoff.append({"MODULE": state["module"], "PORT": row["port"], "INSTANCE_PATH": inst["path"],
                            "SOURCE_NET": net_in(b) or name, "IO_BOUNDARY": b, "BOUNDARY_LEVEL": str(depth),
                            "DESTINATION_HIERARCHY": outer["level"] if outer else "TBD",
                            "DESTINATION_NET": outer["net"] if outer else "TBD",
                            "REQUIRED_CONNECTION": "propagate", "REASON": "BEYOND_HIHINET",
                            "TOP_ACTION_STATUS": "Pending",
                            "WHY": f"{kind} IO boundary {b}: beyond the NET / HINET / HIHINET mapping depth"})
        if not crosses(b):
            break
    return {"cells": {k: v for k, v in cells.items() if v[0] is not None}, "handoff": handoff}


def _prev(bnds: list[tuple[str, str]], b: str) -> str:
    i = [x for x, _ in bnds].index(b)
    return bnds[i - 1][0] if i else b


def _outer_level(state: dict[str, Any], b: str, levels: list[str]) -> str | None:
    parent = (state.get("parents") or {}).get(b)
    return parent if parent in levels else None


def _merge_handoff(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the user's disposition (TOP_ACTION_STATUS, DESTINATION_*) of records that still exist."""
    key = lambda r: (r["INSTANCE_PATH"], r["PORT"], r["IO_BOUNDARY"])  # noqa: E731
    prev = {key(r): r for r in old}
    out = []
    for r in new:
        o = prev.get(key(r))
        if o:
            for k in ("TOP_ACTION_STATUS", "DESTINATION_NET", "DESTINATION_HIERARCHY", "REQUIRED_CONNECTION"):
                if o.get(k) and o[k] not in ("TBD", "Pending"):
                    r[k] = o[k]
        out.append(r)
    return out


def handoff_csv(state: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HANDOFF_FIELDS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in state.get("handoff", []):
        w.writerow(r)
    return buf.getvalue()


def handoff_markdown(state: dict[str, Any]) -> str:
    rows = state.get("handoff", [])
    out = [f"# TOP manual-support list: {state['module']}", "",
           "Connections beyond the NET / HINET / HIHINET mapping depth (there is no HIHIHINET): one record per IO "
           "boundary per signal / instance. The .io alone does not describe them.", "",
           "| " + " | ".join(HANDOFF_FIELDS) + " |", "|" + "---|" * len(HANDOFF_FIELDS)]
    out += ["| " + " | ".join(str(r.get(k, "")) for k in HANDOFF_FIELDS) + " |" for r in rows]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------------ validation
def validate(model: Any | None, state: dict[str, Any]) -> dict[str, Any]:
    """The six layers; unknown grammar is Unverified, never passed. ``ok`` = no error (warnings / unverified listed)."""
    fs: list[R.Finding] = []
    cols = state["columns"]
    # 1 syntax / columns
    for need in ("ATTR", "PORT"):
        if need not in cols:
            fs.append(R.Finding(1, "error", None, need, f"no {need} column"))
    if state.get("baseline"):
        fs += [R.Finding(1, "warning", None, None, f"loaded file: {p}") for p in state["baseline"].get("problems", [])]
    ports_seen: dict[str, int] = {}
    for row in state["rows"]:
        ports_seen[row["port"]] = ports_seen.get(row["port"], 0) + 1
        if not F.PORT_RE.match(row["port"] or ""):
            fs.append(R.Finding(1, "error", row["port"], "PORT", f"PORT '{row['port']}' is not name / name[i] / name[m:l]"))
        for c in cols:
            cell = row["cells"].get(c)
            if cell is None or cell["status"] == "unresolved":
                fs.append(R.Finding(1, "error", row["port"], c, f"{c} is unresolved (set it, fill the column, or load a "
                                    "ruleset)"))
            elif cell["status"] == "conflict":
                fs.append(R.Finding(1, "error", row["port"], c, f"{c}: rules disagree - choose a value"))
            elif cell["status"] == "proposed":
                fs.append(R.Finding(1, "warning", row["port"], c, f"{c}={cell['value']} is proposed: review it"))
            elif cell["value"] and re.search(r"\s", cell["value"]):
                fs.append(R.Finding(1, "error", row["port"], c, f"{c}: value contains a space"))
    fs += [R.Finding(1, "error", p, "PORT", f"PORT {p} appears {n} times") for p, n in ports_seen.items() if n > 1]
    # 2 RTL coverage
    if model is not None:
        for d in compare(model, state):
            if d["kind"] in ("added", "removed", "direction", "range"):
                fs.append(R.Finding(2, "error", d.get("port"), None, d["message"]))
            elif d["kind"] == "rename?":
                fs.append(R.Finding(2, "warning", d.get("port"), None, d["message"]))
        for s in state.get("skipped", []):
            fs.append(R.Finding(2, "warning", s["port"], None, f"{s['port']}: {s['reason']}"))
    else:
        fs.append(R.Finding(2, "unverified", None, None, "no elaborated design: RTL coverage not checked"))
    # 3 column grammar (rules)
    try:
        rs = load_rulesets(state)
    except R.RuleError as exc:
        rs = []
        fs.append(R.Finding(3, "error", None, None, f"ruleset: {exc}"))
    for row in state["rows"]:
        vals = {c: (row["cells"].get(c) or {}).get("value") for c in cols}
        for c in cols:
            inst = _instance_of_column(state, c)
            fs += R.check_cell(rs, c, vals.get(c), _facts(state, row, inst), vals, row["port"])
    unknown = [c for c in cols if not _known_column(c)]
    for c in unknown:
        fs.append(R.Finding(3, "unverified", None, c, f"column {c}: not in the baseline column set - kept, not checked"))
    # 4 hierarchy / instances
    for c in suffix_collisions(state):
        fs.append(R.Finding(4, "error", None, None, f"two selected instances share the suffix {c}: rename one"))
    if model is not None:
        for d in compare(model, state):
            if d["kind"] == "instance":
                fs.append(R.Finding(4, "error", None, d.get("column"), d["message"]))
    for c in sorted(set(hi_columns(state)) - set(cols)):
        fs.append(R.Finding(4, "warning", None, c, f"the structure gives {c} but it is not a column (add it)"))
    if any(c.startswith("HIHIHI") for c in cols):
        fs.append(R.Finding(4, "error", None, None, "there is no HIHIHINET: list such crossings for the TOP team"))
    # 5 TOP handoff completeness
    for h in state.get("handoff", []):
        miss = [k for k in HANDOFF_FIELDS if not h.get(k)]
        if miss:
            fs.append(R.Finding(5, "error", h.get("PORT"), None, f"TOP record {h.get('IO_BOUNDARY')}: missing {miss}"))
        elif h.get("TOP_ACTION_STATUS") == "Pending":
            fs.append(R.Finding(5, "warning", h.get("PORT"), None, f"{h['PORT']} beyond HIHINET at {h['IO_BOUNDARY']}: "
                                "pending manual TOP support"))
    # 6 official checkers
    fs.append(R.Finding(6, "unverified", None, None, "official IO / IFCHK / TOP checkers were not run here: compatibility "
                        "with them is not claimed"))
    n = {s: sum(1 for f in fs if f.severity == s) for s in ("error", "warning", "unverified")}
    return {"ok": n["error"] == 0, "counts": n, "findings": [f.public() for f in fs],
            "layers": {i: {s: sum(1 for f in fs if f.layer == i and f.severity == s) for s in ("error", "warning", "unverified")}
                       for i in range(1, 7)}}


_KNOWN = {"ATTR", "PORT", "WLEN", "WLOAD", "PCAP", "CLOCK", "PHASE", "ACTIV", "SPECT", "SYNT", "NET", "CONNECT", "UPTO",
          "UPMOD", "ISO", "DFTWrap", "ASYNR", "BBOX", "COMM"}


def _known_column(c: str) -> bool:
    return c in _KNOWN or bool(re.match(r"^(NET|CONNECT|HINET|HICONNECT|HIUPTO|HIHINET|HIHICONNECT)_\w+$", c))


# ------------------------------------------------------------------------------------------------ export
def unresolved_cells(state: dict[str, Any]) -> list[tuple[str, str]]:
    return [(r["port"], c) for r in state["rows"] for c in state["columns"]
            if c != "PORT" and not (r["cells"].get(c) or {}).get("value")]


def export_text(state: dict[str, Any]) -> str:
    """The .io text. With a loaded baseline: unchanged records keep their exact original line, comments and order.
    Every cell needs a value: nothing (not even '-') is written implicitly - resolve or fill the column first."""
    cols = state["columns"]
    missing = unresolved_cells(state)
    if missing:
        by_col: dict[str, int] = {}
        for _, c in missing:
            by_col[c] = by_col.get(c, 0) + 1
        raise StudioError(f"{len(missing)} cell(s) have no value ({', '.join(f'{c}: {n}' for c, n in by_col.items())}): "
                          "set them, apply a ruleset, or fill a column explicitly (e.g. with '-')")
    rows = [{c: (r["cells"].get(c) or {}).get("value") or "" for c in cols} for r in state["rows"]]
    for r, d in zip(state["rows"], rows):
        d["PORT"] = r["port"]
    b = state.get("baseline")
    if not b:
        head = f"{state['module']}.io - generated by SoC Builder IO Studio from snapshot {state.get('snapshot', '?')}"
        return F.new_document(cols, rows, head)
    doc = F.parse(b["text"])
    recs = []
    for r, d in zip(state["rows"], rows):
        oi = r.get("orig_index")
        if oi is not None and oi < len(doc.records):
            orig = doc.records[oi]
            if cols == doc.columns and all((orig.cells.get(c) or "") == (d.get(c) or "") for c in cols):
                recs.append(orig)                          # untouched: the exact original line
                continue
            edited = F.IoRecord(cells=d, line_no=orig.line_no, extra=orig.extra)
            doc.records[oi] = edited                       # reformatted, in its original place
            recs.append(edited)
        else:
            recs.append(F.IoRecord(cells=d))
    return F.write(doc, recs, cols)


def export_diff(state: dict[str, Any], current: str | None) -> str:
    new = export_text(state)
    if current is None:
        return "(new file)\n" + new
    return "".join(difflib.unified_diff(current.splitlines(True), new.splitlines(True), "on disk", "to write")) or "(no change)\n"


def summary(state: dict[str, Any]) -> dict[str, Any]:
    st: dict[str, int] = {}
    for r in state["rows"]:
        for c in state["columns"]:
            s = (r["cells"].get(c) or {"status": "unresolved"})["status"]
            st[s] = st.get(s, 0) + 1
    return {"module": state["module"], "instances": state["instances"], "rows": len(state["rows"]),
            "columns": len(state["columns"]), "cells": st, "handoff": len(state.get("handoff", [])),
            "pending_handoff": sum(1 for h in state.get("handoff", []) if h.get("TOP_ACTION_STATUS") == "Pending"),
            "baseline": (state.get("baseline") or {}).get("path")}


def clone(state: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(state)
