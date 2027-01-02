"""Summary and pages of finding rows (the dicts of ``GET /api/findings``) for the GUI.

The Problems list used to download every finding and filter it in the browser; the same rules are applied here.
"""

from __future__ import annotations

from typing import Any, Iterable

from socrtl.services.pattern import compile_pattern

_RANK = {"fatal": 3, "error": 2, "warning": 1, "note": 0}
_FIELDS = ("check_id", "category", "title", "message", "instance_path", "endpoint_path", "file")


def _severity(row: dict[str, Any]) -> str:
    return "error" if row["severity"] == "fatal" else row["severity"]


def _under(path: str | None, root: str) -> bool:
    return bool(path) and (path == root or path.startswith(root + "."))


def display_order(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Worst first, then check, then instance (the order of the Problems list)."""
    return sorted(rows, key=lambda r: (-_RANK.get(r["severity"], 0), r["check_id"].lower(),
                                       (r.get("instance_path") or "").lower()))


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts of the whole list. ``issues`` and ``inst_issues`` (an instance with everything below it) count
    active findings only."""
    issues = {"error": 0, "warning": 0, "note": 0}
    checks: dict[str, dict[str, Any]] = {}
    inst: dict[str, dict[str, int]] = {}
    waived = 0
    for r in rows:
        c = checks.setdefault(r["check_id"], {"check_id": r["check_id"], "title": r["title"], "severity": r["severity"],
                                              "category": r.get("category"), "active": 0, "waived": 0})
        if r.get("waived"):
            waived += 1
            c["waived"] += 1
            continue
        c["active"] += 1
        sev = _severity(r)
        issues[sev] = issues.get(sev, 0) + 1
        path = r.get("instance_path")
        if path:
            parts = path.split(".")
            for k in range(1, len(parts) + 1):
                bucket = inst.setdefault(".".join(parts[:k]), {})
                bucket[r["severity"]] = bucket.get(r["severity"], 0) + 1
    return {"total": len(rows), "active": len(rows) - waived, "waived": waived, "issues": issues,
            "by_check": sorted(checks.values(), key=lambda c: (-c["active"], c["check_id"])), "inst_issues": inst}


def page(rows: list[dict[str, Any]], *, offset: int = 0, limit: int = 200, severity: str | None = None,
         instance: str | None = None, scope: str | None = None, check: str | None = None,
         category: str | None = None, q: str = "", waived: bool = False, group: str | None = None,
         fid: str | None = None) -> dict[str, Any]:
    """One page of ``rows`` (already in display order).

    ``severity`` is a comma list of the severities to show (empty text shows none). ``instance`` matches the finding's
    instance path; ``scope`` also its endpoint path. ``waived`` adds the waived findings. ``group`` (check | instance)
    keeps the rows of a group together across pages and returns the size of each group on the page.
    Raises ``PatternError`` for a bad ``q``.
    """
    wanted = None if severity is None else {s.strip().lower() for s in severity.split(",") if s.strip()}
    match = compile_pattern(q.strip(), "substring") if q.strip() else None
    found = [r for r in rows
             if (waived or not r.get("waived"))
             and (fid is None or r.get("id") == fid)
             and (wanted is None or _severity(r) in wanted)
             and (check is None or r["check_id"] == check)
             and (category is None or r.get("category") == category)
             and (instance is None or _under(r.get("instance_path"), instance))
             and (scope is None or _under(r.get("instance_path"), scope) or _under(r.get("endpoint_path"), scope))
             and (match is None or any(r.get(f) is not None and match(r[f]) for f in _FIELDS))]

    def group_of(r: dict[str, Any]) -> str:
        if group == "check":
            return f"{r['check_id']} \u00b7 {r['title']}"
        return r.get("instance_path") or "(design)"

    sizes: dict[str, int] = {}
    if group in ("check", "instance"):
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in found:
            groups.setdefault(group_of(r), []).append(r)
        sizes = {k: len(v) for k, v in groups.items()}
        found = [r for v in groups.values() for r in v]
    items = found[offset:offset + limit]
    waivable = [r for r in found if not r.get("waived") and r["check_id"] != "COMPILE"]
    n_waived = sum(1 for r in rows if r.get("waived"))
    return {"total": len(rows), "filtered": len(found), "active_total": len(rows) - n_waived, "waived_total": n_waived,
            "offset": offset, "limit": limit, "items": items,
            "waivable": len(waivable), "waivable_checks": sorted({r["check_id"] for r in waivable}),
            "groups": {group_of(r): sizes[group_of(r)] for r in items} if sizes else {}}