"""IO Studio engine: one ``.io`` definition for a module, from the elaborated design (project-independent).

State (a JSON-serialisable dict, saved as working state - never claimed validated):

* ``module`` and ``instances`` (selected instance paths of that module, each with an ``suffix`` used by instance
  columns such as ``NET_<suffix>``; collisions must be resolved by the user);
* ``columns`` (export order) and ``rows`` - one per PORT record: ``port`` (as written), the RTL facts (``direction``,
  ``msb``/``lsb``/``width``/``form``, ``in_rtl``) and ``cells``: ``{column: {value, source, status, rule, note,
  candidates}}``. ``source``: rtl / loaded / user / rule / connectivity; ``status``: ok / proposed (review) /
  unresolved / conflict;
* ``baseline`` (a loaded ``.io``: path + text, kept byte-exact for round trips) and ``rulesets`` (files or inline);
* ``boundaries`` (``{instance path: {kind: ordinary|repeated|layout|custom, name}}``: RTL hierarchy, IO propagation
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
    return {"parents": parents, "version": STATE_VERSION, "module": module, "instances": _suffixes(list(instances)),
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
    kind = "ordinary"
    first = first_boundary(state, (inst or state["instances"][0])["path"])
    if first:
        kind = state["boundaries"].get(first, {}).get("kind", "ordinary")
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
    for i in state["instances"]:
        if col.endswith("_" + i["suffix"]):
            return i
    return None


def set_cell(state: dict[str, Any], port: str, column: str, value: str | None, reason: str = "") -> dict[str, Any]:
    row = _row(state, port)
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


def fill_column(state: dict[str, Any], column: str, value: str, only_unresolved: bool = True) -> int:
    """An explicit user action, e.g. '-' for every unresolved WLEN (never done implicitly)."""
    n = 0
    for row in state["rows"]:
        c = row["cells"].get(column)
        if not only_unresolved or c is None or c["status"] in ("unresolved", "conflict"):
            row["cells"][column] = _cell(value, "user", "ok", note="filled for the column")
            n += 1
    return n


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
    ports, _ = rtl_ports(model, state["instances"][0]["path"])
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
    for c in state["columns"]:
        m = re.match(r"^(NET|CONNECT|HINET|HICONNECT|HIUPTO|HIHINET|HIHICONNECT)_(.+)$", c)
        if m and m.group(2) not in sfx:
            out.append({"kind": "instance", "port": None, "column": c,
                        "message": f"column {c}: no selected instance with suffix {m.group(2)} (instance removed or "
                                   "renamed? reconcile the instance-specific columns)"})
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
        ports, _ = rtl_ports(model, state["instances"][0]["path"])
        p = next(x for x in ports if _spec_of(x).text() == diff["to"])
        row.update(port=diff["to"], direction=p["direction"], width=p["width"], msb=p["msb"], lsb=p["lsb"],
                   form=p["form"], in_rtl=True)
        row["cells"]["PORT"] = _cell(diff["to"], "user", "ok", note=f"renamed from {diff['port']}")
        return f"renamed {diff['port']} -> {diff['to']} (attributes kept)"
    if kind == "range":
        ports, _ = rtl_ports(model, state["instances"][0]["path"])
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


# ------------------------------------------------------------------------------------------------ hierarchy / boundaries
def ancestors(state: dict[str, Any], instance_path: str) -> list[str]:
    """Enclosing instances, innermost first (generate blocks are not instances)."""
    out, cur = [], instance_path
    par = state.get("parents") or {}
    while cur in par:
        cur = par[cur]
        out.append(cur)
    return out


def first_boundary(state: dict[str, Any], instance_path: str) -> str | None:
    """The innermost IO boundary around the instance (an ancestor marked ordinary / repeated / custom); none marked =
    the parent (the ordinary default)."""
    for a in ancestors(state, instance_path):
        if state["boundaries"].get(a, {}).get("kind") in ("ordinary", "repeated", "custom"):
            return a
    anc = ancestors(state, instance_path)
    return anc[0] if anc else None


def io_boundaries(state: dict[str, Any], instance_path: str) -> list[tuple[str, str]]:
    """IO boundaries from inside out: [(path, kind)]; layout units are annotations, not IO boundaries."""
    out = []
    for a in ancestors(state, instance_path):
        k = state["boundaries"].get(a, {}).get("kind")
        if k in ("ordinary", "repeated", "custom"):
            out.append((a, k))
    if not out or out[0][1] != "ordinary":
        anc = ancestors(state, instance_path)
        if anc and not any(p == anc[0] for p, _ in out):
            out.insert(0, (anc[0], "ordinary"))       # the default first boundary: the parent
    return out


def set_boundary(state: dict[str, Any], path: str, kind: str | None, name: str = "") -> None:
    if kind in (None, "", "none"):
        state["boundaries"].pop(path, None)
        return
    if kind not in ("ordinary", "repeated", "layout", "custom"):
        raise StudioError("boundary kind: ordinary, repeated, layout or custom")
    state["boundaries"][path] = {"kind": kind, "name": name or path.rsplit(".", 1)[-1]}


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
        into.setdefault(e.target_id, []).append(e)
        outof.setdefault(e.source_id, []).append(e)
    return {"eps": {e.id: e for e in model.endpoints}, "into": into, "outof": outof,
            "parent": {i.id: i.parent_id for i in model.instances}}


def propose_connectivity(model: Any, state: dict[str, Any]) -> dict[str, Any]:
    """NET / CONNECT / UPTO (+ HINET / HIUPTO / HIHINET at boundaries marked repeated) from the actual connectivity, and
    one TOP handoff record per IO boundary crossed beyond the supported depth. Every value: source connectivity,
    status proposed (review), with its explanation. User edits are never replaced."""
    idx = _index(model)
    ports, _ = rtl_ports(model, state["instances"][0]["path"])
    by_name = {p["name"]: p for p in ports}
    handoff: list[dict[str, Any]] = []
    paths: dict[str, Any] = {}
    multi = len(state["instances"]) > 1
    for inst in state["instances"]:
        bnds = io_boundaries(state, inst["path"])
        rep = [b for b in bnds[1:] if b[1] == "repeated"]
        if rep:
            for base in HI_COLS:
                col = f"{base}_{inst['suffix']}"
                if base.startswith("HIHI") and len(rep) < 2:
                    continue
                if col not in state["columns"]:
                    state["columns"].append(col)
        for row in state["rows"]:
            try:
                name = F.PortSpec.parse(row["port"]).name
            except F.IoFormatError:
                continue
            p = by_name.get(name)
            if p is None:
                continue
            chain = trace_up(model, f"ep:{inst['path']}.{name}", p["direction"], idx)
            paths.setdefault(row["port"], {})[inst["path"]] = chain
            sfx = f"_{inst['suffix']}" if multi else ""
            prop = _mapping(state, inst, row, p, chain, bnds)
            for col, (val, why) in prop["cells"].items():
                col = col + sfx if col in INSTANCE_COLS else col
                if col not in state["columns"]:
                    if col.startswith(HI_COLS):
                        continue
                    continue
                cur = row["cells"].get(col)
                if cur and cur["source"] == "user":
                    if cur["value"] != val:
                        cur["note"] = f"connectivity suggests {val}: {why}"
                    continue
                row["cells"][col] = _cell(val, "connectivity", "proposed", note=why)
            handoff += prop["handoff"]
    state["handoff"] = _merge_handoff(state.get("handoff", []), handoff)
    return {"paths": paths, "handoff": state["handoff"]}


def _mapping(state, inst, row, p, chain, bnds) -> dict[str, Any]:
    """The column values for one port of one instance from its outward chain and the IO boundaries."""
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
    if b0 and b0 in named:
        cells["NET"] = (net_in(b0), f"net {net_in(b0)} in {b0}")
    elif chain:
        cells["NET"] = (chain[0]["net"], f"net {chain[0]['net']} in {chain[0]['level']}")
    if b0 is None or not crosses(b0):
        cells["UPTO"] = ("1", f"stays inside {b0 or 'the parent'}")
        return {"cells": cells, "handoff": handoff}
    cells["UPTO"] = ("2", f"leaves {b0} (it is its port {net_in(b0)})")
    supported = 0
    for depth, (b, kind) in enumerate(bnds[1:], start=2):
        if kind == "repeated" and supported < 2:
            supported += 1
            pre = "HI" if supported == 1 else "HIHI"
            sfx = inst["suffix"]
            n = net_in(b)
            cells[f"{pre}NET_{sfx}"] = (n, f"net {n} inside repeated group {b}")
            if supported == 1:
                cells[f"HIUPTO_{sfx}"] = ("2" if crosses(b) else "1",
                                          f"{'leaves' if crosses(b) else 'stays inside'} repeated group {b}")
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
    for c in cols:
        if c.startswith(HI_COLS):
            inst = _instance_of_column(state, c)
            if inst and not any(k == "repeated" for _, k in io_boundaries(state, inst["path"])):
                fs.append(R.Finding(4, "warning", None, c, f"{c}: no repeated boundary is marked around {inst['path']}"))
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
