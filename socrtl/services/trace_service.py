"""Traceability of applied changes: which request (ECR / RFQ number, as in Jira, Redmine or SPO) each change set
implements, and the accumulated change record.

Every apply (GUI, ``socbuilder apply``, REST, a recipe run) can carry ``refs`` (request numbers such as ``ECR0001``),
a ``reason`` and is stamped with the author; they are stored in the change set's ``applied.json`` (``trace``) - the
change set is the unit of traceability. project.yaml::

    trace:
      required: true                    # an apply needs an ECR number, or a reason written by the designer
      pattern: "^(ECR|RFQ)\\d{4}$"      # how a request number looks (default); a typo is refused, not recorded
      links:                            # optional: request numbers become links in reports / the GUI
        ECR: "https://jira.example.com/browse/{id}"            # {id} = the whole number (ECR0001)
        RM: "http://redmine.example.com/issues/{n}"            # {n} = what follows the prefix (RM304108 -> 304108)

A number whose prefix is a ``links`` key (``RM304108``) is accepted when ``pattern`` says nothing about that prefix
(``ECR001`` is still refused by the default pattern). A full URL
(``http://.../issues/304108``) is always accepted as a reference: when it matches a ``links`` template it is recorded
in the short form (``RM304108``), otherwise as the URL itself (its own link).

Change sets are never rewritten: correcting a request number later appends an amendment (``trace-amend.json``,
who / when / what), and the latest one is what reports show. The change record (``change_record``) is derived from
the change sets every time - one row per change set and a summary per request - so it cannot drift from what was
applied. Written as ``reports/trace/change-record.{html,csv,yaml}`` (replaced: it is a view, not a source).
"""

from __future__ import annotations

import csv
import getpass
import html
import io
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

AMEND = "trace-amend.json"
DEFAULT_PATTERN = r"^(ECR|RFQ)\d{4}$"
URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
NO_REF = "(no ECR)"


class TraceError(Exception):
    pass


@dataclass
class TraceSettings:
    required: bool = False
    pattern: str = DEFAULT_PATTERN
    links: dict[str, str] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {"required": self.required, "pattern": self.pattern, "links": dict(self.links)}

    def _prefix(self, ref: str) -> str | None:
        return next((p for p in sorted(self.links, key=len, reverse=True)
                     if ref.upper().startswith(p.upper()) and len(ref) > len(p)), None)

    def link(self, ref: str) -> str | None:
        if URL.match(ref):
            return ref
        p = self._prefix(ref)
        return self.links[p].replace("{id}", ref).replace("{n}", ref[len(p):]) if p else None

    def valid(self, ref: str, pat: re.Pattern[str]) -> bool:
        """A URL; a number matching ``pattern``; or prefix + number for a links prefix that ``pattern`` does not
        govern (``RM304108``; ``ECR001`` stays a typo when the pattern defines what an ECR number looks like)."""
        if URL.match(ref) or pat.search(ref):
            return True
        p = self._prefix(ref)
        if not p or not re.fullmatch(r"[A-Za-z0-9_-]+", ref[len(p):]):
            return False
        governed = any(pat.search(p.upper() + "0" * k) or pat.search(p.upper() + "1" * k) for k in range(1, 13))
        return not governed

    def short(self, url: str) -> str:
        """A pasted URL in the short form when a links template produces it (``.../issues/304108`` -> RM304108)."""
        for p, tpl in self.links.items():
            rx = "^" + re.escape(tpl).replace(re.escape("{n}"), r"(?P<n>[^/?#\s]+)").replace(
                re.escape("{id}"), r"(?P<id>[^/?#\s]+)") + "/?$"
            m = re.match(rx, url, re.IGNORECASE)
            if m:
                return (m.groupdict().get("id") or p + m.group("n")).upper()
        return url


def settings(project: Any | None) -> TraceSettings:
    """The project's trace settings (defaults without a project / a trace: section)."""
    t = getattr(project, "trace", None) or {}
    return TraceSettings(required=bool(t.get("required", False)), pattern=str(t.get("pattern") or DEFAULT_PATTERN),
                         links={str(k): str(v) for k, v in (t.get("links") or {}).items()})


_MD = re.compile(r"^\[([^\]]+)\]\((https?://[^)\s]+)\)$", re.IGNORECASE)    # [ECR0001](http://...)
_EQ = re.compile(r"^([^=\s]+)=(https?://\S+)$", re.IGNORECASE)               # ECR0001=http://...


def parse_refs_urls(refs: Any, st: TraceSettings | None = None) -> tuple[list[str], dict[str, str]]:
    """The references and the link of each that has one. A reference is shown by its number and points to its ticket:
    ``ECR0001=http://.../issues/304108``, ``[ECR0001](http://...)``, ``ECR0001 http://...`` (a link right after a
    number is that number's, unless a ``links`` template makes it a number of its own), or a mapping ``{ECR0001: http://...}``. A link on its own is the reference itself
    (made short when a ``links`` template produces it). Numbers are upper case; no duplicates; in order."""
    if refs is None:
        return [], {}
    if isinstance(refs, dict):
        refs = [f"{k}={v}" if v else str(k) for k, v in refs.items()]
    items = refs if isinstance(refs, (list, tuple)) else [refs]
    ids: list[str] = []
    urls: dict[str, str] = {}
    last: str | None = None                  # the number just before (a link after it is its link)
    for x in items:
        if isinstance(x, dict):
            sub, su = parse_refs_urls(x, st)
            ids += [r for r in sub if r not in ids]
            urls.update(su)
            last = None
            continue
        for tok in re.split(r"[\s,;]+", str(x).strip()):
            if not tok:
                continue
            m = _MD.match(tok) or _EQ.match(tok)
            if m:
                r, u = m.group(1).upper(), m.group(2)
            elif URL.match(tok):
                short = st.short(tok) if st else tok
                if short == tok and last is not None and last not in urls:   # the link of the number before it
                    urls[last] = tok
                    last = None
                    continue
                r, u = short, None                  # a reference of its own (a links template names it)
            else:
                r, u = tok.upper(), None
            if r not in ids:
                ids.append(r)
            if u:
                urls[r] = u
            last = r if not URL.match(r) and not u else None
    return ids, urls


def parse_refs(refs: Any, st: TraceSettings | None = None) -> list[str]:
    """``"ECR0001, ECR0002=http://..."`` -> ``["ECR0001", "ECR0002"]`` (the numbers only; see parse_refs_urls)."""
    return parse_refs_urls(refs, st)[0]


def format_refs(refs: list[str], urls: dict[str, str] | None = None) -> list[str]:
    """Back to the written form (``ECR0001=http://...``), e.g. for a recipe's ``refs:``."""
    urls = urls or {}
    return [f"{r}={urls[r]}" if urls.get(r) else r for r in refs]


def label(ref: str) -> str:
    """How a reference is shown: a URL short (host / last part), a number as it is."""
    if not URL.match(ref):
        return ref
    m = re.match(r"https?://([^/.:]+)[^/]*(?:/.*?)?/?([^/]*)$", ref)
    return (f"{m.group(1)}/{m.group(2)}" if m else ref)[:40]


def author() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return "unknown"


def check(st: TraceSettings, refs: Any, reason: str | None, *, what: str = "apply") -> dict[str, Any] | None:
    """The ``trace`` record of an apply, or TraceError naming what is missing / wrong. None when there is nothing to
    record and nothing is required."""
    rs, urls = parse_refs_urls(refs, st)
    why = (reason or "").strip()
    try:
        pat = re.compile(st.pattern, re.IGNORECASE)
    except re.error as exc:
        raise TraceError(f"project.yaml trace.pattern is not a valid regular expression: {exc}") from None
    bad = [r for r in rs if not st.valid(r, pat)]
    if bad:
        known = ", ".join(sorted(st.links)) if st.links else ""
        raise TraceError(f"not {what}: {', '.join(bad)} is not a request number like ECR0001 "
                         f"(project.yaml trace.pattern {st.pattern}" + (f"; or a number with prefix {known}" if known else "")
                         + "), nor a link (http://...)")
    if st.required and not rs and not why:
        raise TraceError(f"not {what}: give the ECR number this change implements (e.g. ECR0001), or a reason why it "
                         "has none (project.yaml trace.required)")
    if not rs and not why:
        return None
    return {"refs": rs, **({"urls": urls} if urls else {}), "reason": why, "by": author(),
            "at": datetime.now(UTC).isoformat(timespec="seconds")}


# ------------------------------------------------------------------------------------------ per change set
def amendments(record_dir: Path) -> list[dict[str, Any]]:
    f = record_dir / AMEND
    if not f.is_file():
        return []
    try:
        d = json.loads(f.read_text("utf-8"))
        return d if isinstance(d, list) else []
    except ValueError:
        return []


def effective(record_dir: Path, info: dict[str, Any]) -> dict[str, Any]:
    """The change set's trace as reports show it: the apply's, replaced by the latest amendment."""
    base = dict(info.get("trace") or {})
    am = amendments(record_dir)
    if am:
        last = am[-1]
        base = {**base, "refs": last.get("refs", []), "reason": last.get("reason", base.get("reason", "")),
                "urls": {**(base.get("urls") or {}), **(last.get("urls") or {})},
                "amended": {"by": last.get("by"), "at": last.get("at"), "count": len(am)}}
    base.setdefault("refs", [])
    base.setdefault("reason", "")
    base["urls"] = {k: v for k, v in (base.get("urls") or {}).items() if k in base["refs"]}
    return base


def amend(st: TraceSettings, record_dir: Path, refs: Any, reason: str | None) -> dict[str, Any]:
    """Correct the request numbers / reason of an applied (or reverted) change set: appended, never rewritten."""
    if not ((record_dir / "applied.json").is_file() or (record_dir / "reverted.json").is_file()):
        raise TraceError(f"change set {record_dir.name} was never applied: give the ECR number when you apply it")
    t = check(st, refs, reason, what="amended")
    if t is None:
        raise TraceError("not amended: give the ECR number(s) or a reason")
    am = amendments(record_dir) + [t]
    tmp = record_dir / (AMEND + ".tmp")
    tmp.write_text(json.dumps(am, indent=2), encoding="utf-8")
    tmp.replace(record_dir / AMEND)
    return t


# ------------------------------------------------------------------------------------------ change record
def ref_filter(ref: str | list[str] | None) -> tuple[set[str], bool]:
    """A filter of one or more requests: ``"ECR0001, ECR0002"``, a list, and ``(no ECR)`` / ``none`` for the changes
    without one. Returns (the request numbers, whether the changes without one are wanted)."""
    text = ", ".join(ref) if isinstance(ref, (list, tuple)) else str(ref or "")
    none = False
    for tok in (NO_REF, "(none)", "no ecr", "none"):
        if tok.lower() in text.lower():
            none = True
            i = text.lower().index(tok.lower())
            text = text[:i] + " " + text[i + len(tok):]
    return set(parse_refs(text)), none


def matches(refs: list[str], want: set[str], none: bool) -> bool:
    return bool(set(refs) & want) if refs else none


def change_record(changes_root: Path | None, st: TraceSettings | None = None,
                  ref: str | list[str] | None = None) -> dict[str, Any]:
    """Every applied / reverted change set (oldest first) with its request numbers, and a summary per request.
    ``ref``: only the change sets of those requests (``ref_filter``: one or more, ``(no ECR)`` = those without one)."""
    st = st or TraceSettings()
    rows: list[dict[str, Any]] = []
    if changes_root is not None and changes_root.is_dir():
        for d in changes_root.iterdir():
            if not d.is_dir():
                continue
            for name, state in (("applied.json", "applied"), ("reverted.json", "reverted")):
                f = d / name
                if not f.is_file():
                    continue
                try:
                    info = json.loads(f.read_text("utf-8"))
                except ValueError:
                    continue
                t = effective(d, info)
                origin = {}
                if (d / "origin.json").is_file():
                    try:
                        origin = json.loads((d / "origin.json").read_text("utf-8"))
                    except ValueError:
                        origin = {}
                rows.append({
                    "change_set": d.name, "state": state, "applied_at": info.get("applied_at", ""),
                    "reverted_at": info.get("reverted_at", ""), "refs": t["refs"], "urls": t["urls"], "reason": t["reason"],
                    "by": t.get("by", ""), "amended": t.get("amended"),
                    "summary": "; ".join(info.get("summary") or []) or ", ".join(info.get("operations") or []),
                    "files": list(info.get("files") or []), "validated": "override" not in info,
                    "override": (info.get("override") or {}).get("reason", ""),
                    "recipe": origin.get("recipe", ""), "step": origin.get("step"),
                })
    rows.sort(key=lambda r: (r["applied_at"], r["change_set"]))
    known = known_links(rows)
    if ref:
        want, none = ref_filter(ref)
        rows = [r for r in rows if matches(r["refs"], want, none)]
    by_ref: dict[str, dict[str, Any]] = {}
    for r in rows:
        for k in r["refs"] or [NO_REF]:
            g = by_ref.setdefault(k, {"ref": k, "link": (known.get(k) or st.link(k)) if k != NO_REF else None, "change_sets": [],
                                      "applied": 0, "reverted": 0, "files": [], "first": r["applied_at"],
                                      "last": r["applied_at"], "by": []})
            g["change_sets"].append(r["change_set"])
            g[r["state"]] += 1
            g["files"] = sorted(set(g["files"]) | set(r["files"]))
            g["last"] = max(g["last"], r["applied_at"])
            if r["by"] and r["by"] not in g["by"]:
                g["by"].append(r["by"])
    refs = sorted(by_ref.values(), key=lambda g: (g["ref"] == NO_REF, g["ref"]))
    applied = [r for r in rows if r["state"] == "applied"]
    return {"settings": st.public(), "rows": rows, "by_ref": refs, "links": known,
            **({"filter": ", ".join(ref) if isinstance(ref, (list, tuple)) else ref} if ref else {}),
            "counts": {"change_sets": len(applied), "reverted": len(rows) - len(applied),
                       "refs": len([g for g in refs if g["ref"] != NO_REF]),
                       "without_ref": len([r for r in applied if not r["refs"]])}}


def known_links(rows: list[dict[str, Any]]) -> dict[str, str]:
    """The link of each reference as last given with an apply (or amendment): given once, it is used everywhere."""
    out: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: r.get("applied_at") or ""):
        out.update(r.get("urls") or {})
    return out


def files_by_ref(rec: dict[str, Any]) -> dict[str, list[str]]:
    """rel_path -> the request numbers of the applied change sets that wrote it (for the Overview's module table)."""
    out: dict[str, list[str]] = {}
    for r in rec["rows"]:
        if r["state"] != "applied":
            continue
        for f in r["files"]:
            for k in r["refs"] or [NO_REF]:
                if k not in out.setdefault(f, []):
                    out[f].append(k)
    return out


def _local(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def write_record(rec: dict[str, Any], out_dir: Path, project: str = "") -> dict[str, str]:
    """change-record.html / .csv / .yaml in ``out_dir`` (replaced); ``change-record_<filter>.*`` for a filtered one."""
    out_dir.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["change_set", "state", "applied_at", "reverted_at", "refs", "reason", "by", "summary", "files",
                "validated", "override", "recipe", "amended"])
    for r in rec["rows"]:
        w.writerow([r["change_set"], r["state"], r["applied_at"], r["reverted_at"], " ".join(r["refs"]), r["reason"],
                    r["by"], r["summary"], " ".join(r["files"]), "yes" if r["validated"] else "no", r["override"],
                    r["recipe"], "yes" if r["amended"] else ""])
    # a filtered record (some ECRs) never replaces the whole one: change-record_ecr0001-ecr0002.*
    stem = "change-record"
    if rec.get("filter"):
        import re as _re
        stem += "_" + (_re.sub(r"[^a-z0-9]+", "-", str(rec["filter"]).lower()).strip("-")[:60] or "filtered")
    paths = {"csv": out_dir / f"{stem}.csv", "yaml": out_dir / f"{stem}.yaml", "html": out_dir / f"{stem}.html"}
    paths["csv"].write_text(buf.getvalue(), encoding="utf-8-sig", newline="")
    paths["yaml"].write_text("# SoC Builder change record: derived from the change sets (regenerated, do not edit)\n"
                             + yaml.safe_dump({"project": project, "created": datetime.now().isoformat(timespec="seconds"),
                                               **rec}, sort_keys=False, allow_unicode=True, width=120),
                             encoding="utf-8")
    paths["html"].write_text(_html(rec, project), encoding="utf-8")
    return {k: v.as_posix() for k, v in paths.items()}


def _html(rec: dict[str, Any], project: str) -> str:
    e = html.escape

    def ref_html(k: str) -> str:
        if k == NO_REF:
            return "<span class='noref'>no ECR</span>"
        g = next((x for x in rec["by_ref"] if x["ref"] == k), None)
        u = (rec.get("links") or {}).get(k) or (g or {}).get("link")
        return f"<a href='{e(u)}' title='{e(u)}'>{e(label(k))}</a>" if u else f"<b>{e(k)}</b>"

    c = rec["counts"]
    h = ["<!doctype html><html><head><meta charset='utf-8'><title>Change record</title><style>",
         "body{font:13px system-ui,sans-serif;margin:24px;color:#222}table{border-collapse:collapse;margin:8px 0 20px}",
         "th,td{border:1px solid #ddd;padding:4px 8px;text-align:left;vertical-align:top}th{background:#f4f4f4}",
         ".noref{color:#b00;font-weight:600}.muted{color:#777}.rev{color:#888;text-decoration:line-through}",
         "code{font-size:12px}</style></head><body>",
         f"<h1>Change record{(' - ' + e(project)) if project else ''}</h1>",
         *([f"<p><b>Only:</b> {e(str(rec['filter']))}</p>"] if rec.get("filter") else []),
         f"<p class='muted'>Derived from the change sets on {datetime.now().strftime('%Y-%m-%d %H:%M')}: "
         f"{c['change_sets']} applied change set(s), {c['reverted']} reverted, {c['refs']} request(s), "
         f"<span class='noref'>{c['without_ref']} without an ECR</span>. Edits made outside SoC Builder are not here "
         "(see the review report).</p>",
         "<h2>By request</h2><table><tr><th>Request</th><th>Change sets</th><th>Files</th><th>By</th><th>First</th>"
         "<th>Last</th></tr>"]
    for g in rec["by_ref"]:
        h.append(f"<tr><td>{ref_html(g['ref'])}</td><td>{g['applied']} applied"
                 + (f", {g['reverted']} reverted" if g["reverted"] else "")
                 + f"</td><td>{'<br>'.join('<code>' + e(f) + '</code>' for f in g['files'])}</td>"
                 f"<td>{e(', '.join(g['by']))}</td><td>{_local(g['first'])}</td><td>{_local(g['last'])}</td></tr>")
    h.append("</table><h2>Log</h2><table><tr><th>When</th><th>Request</th><th>Change</th><th>Reason</th><th>Files</th>"
             "<th>By</th><th>Validated</th><th>Change set</th></tr>")
    for r in rec["rows"]:
        cls = " class='rev'" if r["state"] == "reverted" else ""
        state = f"<div class='muted'>reverted {_local(r['reverted_at'])}</div>" if r["state"] == "reverted" else ""
        am = f"<div class='muted'>amended by {e(r['amended'].get('by') or '?')}</div>" if r["amended"] else ""
        rc = f"<div class='muted'>recipe {e(r['recipe'])}</div>" if r["recipe"] else ""
        h.append(f"<tr><td>{_local(r['applied_at'])}{state}</td><td>{' '.join(ref_html(k) for k in r['refs'] or [NO_REF])}{am}</td>"
                 f"<td{cls}>{e(r['summary'])}{rc}</td><td>{e(r['reason'])}</td>"
                 f"<td>{'<br>'.join('<code>' + e(f) + '</code>' for f in r['files'])}</td><td>{e(r['by'])}</td>"
                 f"<td>{'yes' if r['validated'] else 'override: ' + e(r['override'])}</td>"
                 f"<td><code>{e(r['change_set'])}</code></td></tr>")
    h.append("</table></body></html>")
    return "".join(h)


def default_out(project_root: Path, reports_dir: Path | None = None) -> Path:
    base = reports_dir.parent if reports_dir else project_root / "reports"
    return base / "trace"
