"""ECR Studio (small first version): ``spec/ecr/<ID>/`` with ecr.yaml and rationale.md, exported as one HTML page.

The ID is the request number used when a change is applied, so the applied change sets of that ECR are listed."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from socrtl.services import outputs as OUT
from socrtl.services import spec_format as F
from socrtl.services import trace_service as T
from socrtl.services.export_service import dossier as D
from socrtl.services.spec_export import _DOC_CSS, _SAVE_JS, SPEC_DIR, _table, markdown

ID = re.compile(r"[A-Z][A-Z0-9_-]*\d")
COLLATERALS = ("Target Spec", "RTL", "IO / Pinout", "Registers", "Clocks / CDC", "UPF / Power", "SDC / Timing", "DFT",
               "Synthesis / Floorplan", "DV", "FW / SW", "Validation")
RATIONALE = """# Rationale

## Background / Problem

## Purpose / Goal

## Proposed approach and trade-offs
"""


class EcrError(Exception):
    pass


def _project(root: Path) -> dict[str, Any]:
    manifest = root / "project.yaml"
    if not manifest.is_file():
        return {}
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8-sig")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise EcrError(f"cannot read {manifest}: {exc}") from exc
    if not isinstance(data, dict):
        raise EcrError(f"{manifest}: expected keys")
    return data


def _trace(root: Path) -> T.TraceSettings:
    return T.settings(SimpleNamespace(trace=_project(root).get("trace")))


def folder_of(root: Path, ecr: str) -> Path:
    ecr = ecr.upper()
    if not ID.fullmatch(ecr):   # a folder name: never a path or a URL
        raise EcrError(f"'{ecr}' is not an ECR number (e.g. ECR0001)")
    return root / "spec" / "ecr" / ecr


def new_ecr(root: Path, ecr: str, title: str = "") -> Path:
    folder, st = folder_of(root, ecr), _trace(root)
    if not st.valid(folder.name, re.compile(st.pattern, re.IGNORECASE)):
        raise EcrError(f"'{folder.name}' is not an ECR number (project.yaml trace.pattern {st.pattern})")
    if folder.exists():
        raise EcrError(f"{folder} already exists: nothing written")
    folder.mkdir(parents=True)
    data = {"id": folder.name, "title": title, "status": "draft", "owner": T.author(), "redmine": "", "ips": [],
            "collaterals": [{"kind": k, "impacted": None, "owner": "", "summary": "", "status": "open"}
                            for k in COLLATERALS]}
    (folder / "ecr.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (folder / "rationale.md").write_text(RATIONALE, encoding="utf-8")
    return folder


def _load(folder: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load((folder / "ecr.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        raise EcrError(f"cannot read {folder / 'ecr.yaml'}: {exc}") from exc
    rows = data.get("collaterals") or [] if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise EcrError(f"{folder / 'ecr.yaml'}: expected keys with a list of collaterals")
    return data


def _linked(head: list[str], rows: list[list[Any]], column: int, links: list[str | None]) -> str:
    """A table whose ``column`` is a link where one is known."""
    if not rows:
        return _table(head, rows)
    body = ""
    for row, link in zip(rows, links):
        cells = [D._esc(c) for c in row]
        if link:
            cells[column] = f'<a href="{D._esc(link)}">{cells[column]}</a>'
        body += "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
    th = "".join(f"<th>{D._esc(h)}</th>" for h in head)
    return f'<div class="tw"><table class="grid"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def records_table(records: list[dict[str, Any]]) -> str:
    columns = [("id", "ECR"), ("title", "Title"), ("status", "Status"), ("scope", "Scope"), ("redmine", "Redmine"),
               ("why", "Why"), ("impact", "Impact")]
    columns = [c for c in columns if c[0] != "scope" or any(r.get("scope") for r in records)]
    keys = [k for k, _t in columns]
    rows = []
    for n, r in enumerate(records):
        rows.append([f"\x00{n}\x00" if k == "scope" and "Applied in RTL" in str(r.get(k, "")) else r.get(k, "") for k in keys])
    table = _linked([t for _k, t in columns], rows, keys.index("redmine"), [r["link"] for r in records])
    for n, r in enumerate(records):
        link = f'<a href="#sec-chg" onclick="return dxEcr(\'{D._esc(r["id"])}\')">Applied in RTL: diff</a>'
        table = table.replace(f"\x00{n}\x00", D._esc(str(r.get("scope", ""))).replace("Applied in RTL", link))
    return table


def render_ecr(root: Path, ecr: str, changes_root: Path | None = None, log: list[list[str]] | None = None) -> str:
    folder = folder_of(root, ecr)
    data, st = _load(folder), _trace(root)
    ips = data.get("ips") or []
    redmine = str(data.get("redmine") or "")
    info = [["Title", data.get("title")], ["Status", data.get("status")], ["Owner", data.get("owner")],
            ["Redmine", redmine], ["IPs", ", ".join(map(str, ips)) if isinstance(ips, list) else ips]]
    yes_no = {True: "yes", False: "no"}
    impact = [[r.get("kind"), yes_no.get(r.get("impacted"), "not decided"), r.get("owner"), r.get("summary"),
               r.get("status")] for r in data.get("collaterals") or []]
    text = folder / "rationale.md"
    before = SPEC_DIR.set(root / "spec")
    try:
        rationale = markdown(re.sub(r"\A\s*# .*\n", "", text.read_text(encoding="utf-8-sig"))) if text.is_file() else ""
    finally:
        SPEC_DIR.reset(before)
    changes = [[r["change_set"], r["state"], r["applied_at"], r["by"], r["summary"], ", ".join(r["files"])]
               for r in T.change_record(changes_root, st, ref=folder.name)["rows"]]
    others, commits = overlaps(root, folder.name), commits_of(root, folder.name, log=log)
    title = f"{folder.name} \u00b7 change review"
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{D._esc(title)}</title>'
            f'<style>{D._PRO_CSS}{_DOC_CSS}{F.CSS}</style>{_SAVE_JS}</head><body><div class="wrap">'
            f'<header class="cover"><h1>{D._esc(folder.name)}</h1><div class="kind">Change Review</div></header>'
            + _linked(["Item", "Value"], info, 1, [st.link(redmine) if k == "Redmine" and redmine else None for k, _v in info])
            + "<h2>Rationale</h2>" + rationale
            + "<h2>Impact</h2>" + _table(["Collateral", "Impacted", "Owner", "Summary", "Status"], impact)
            + ("<h2>Open ECRs on the same IPs</h2>" + _table(["ECR", "Title", "Status", "Owner", "Shared IPs"],
               [[o["id"], o["title"], o["status"], o["owner"], ", ".join(o["ips"])] for o in others]) if others else "")
            + ("<h2>Git commits</h2>" + _table(["Commit", "Date", "Author", "Subject"], commits) if commits else "")
            + "<h2>Applied change sets</h2>"
            + _table(["Change set", "State", "Applied", "By", "Summary", "Files"], changes)
            + "</div></body></html>")
    return F.finish(page, {}, folder)   # pictures of images/ go into the page


def export_ecr(root: Path, ecr: str, changes_root: Path | None = None) -> Path:
    """Write the review page into a new run folder ``out/out_<ID>_<date>/spec/``."""
    name, page = folder_of(root, ecr).name, render_ecr(root, ecr, changes_root)
    run = OUT.new_run(root, name, output_dir=_project(root).get("output_dir"), scope=name)
    out = OUT.part(run, "spec") / f"{name}_review.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    OUT.record(run, "spec", out, name)
    return out


def record(root: Path, ecr: str, st: T.TraceSettings | None = None) -> dict[str, Any] | None:
    """What reports show of one ECR; None when there is no spec/ecr/<ID>/ecr.yaml (a URL reference, say). A broken
    file is said, it never stops a report."""
    if not ID.fullmatch(ecr.upper()) or not (folder_of(root, ecr) / "ecr.yaml").is_file():
        return None
    folder = folder_of(root, ecr)
    try:
        data, st = _load(folder), st or _trace(root)
        text = folder / "rationale.md"
        lines = text.read_text(encoding="utf-8-sig") if text.is_file() else ""
    except (EcrError, OSError, UnicodeError) as exc:
        return {"id": folder.name, "title": f"cannot be read: {exc}", "status": "", "redmine": "", "link": None,
                "ips": [], "why": "", "impact": ""}
    lines = re.sub(r"(?ms)^[ \t]*```.*?^[ \t]*```[ \t]*$|<!--.*?-->", "", lines)   # figures are not the reason
    why = next((p for p in (" ".join(x.strip() for x in part.splitlines() if not x.startswith("#")).strip()
                            for part in re.split(r"\n\s*\n", lines)) if p), "")
    rows = data.get("collaterals") or []
    impact = [f"{r.get('kind')}: {r.get('status')}" for r in rows if r.get("impacted") is True]
    undecided = sum(1 for r in rows if not isinstance(r.get("impacted"), bool))
    if undecided:
        impact.append(f"{undecided} not decided")
    ips = data.get("ips") or []
    redmine = str(data.get("redmine") or "")
    return {"id": folder.name, "title": str(data.get("title") or ""), "status": str(data.get("status") or ""),
            "redmine": redmine, "link": st.link(redmine) if redmine else None,
            "ips": [str(x) for x in ips] if isinstance(ips, list) else [str(ips)],
            "why": why[:300], "impact": "; ".join(impact)}


def _all_records(root: Path) -> list[dict[str, Any]]:
    files = sorted((root / "spec" / "ecr").glob("*/ecr.yaml"))
    if not files:
        return []
    try:
        st = _trace(root)
    except EcrError:
        st = T.settings(None)
    return [r for r in (record(root, f.parent.name, st) for f in files) if r]


def scoped_records(root: Path, names: dict[str, str], applied: set[str] = frozenset()) -> list[dict[str, Any]]:
    """The ECRs of one scope: their ``ips`` name something in ``names`` ({lower-case name: what it is in the scope}), or
    their number is in ``applied`` (changes applied to files of the scope). ``scope`` says why each one is listed."""
    out = []
    for r in _all_records(root):
        why = [names[x.lower()] for x in r["ips"] if x.lower() in names]
        if r["id"] in applied:
            why.append("Applied in RTL")
        if why:
            out.append({**r, "scope": ", ".join(dict.fromkeys(why))})
    return out


def records_of(root: Path, ip: str, also: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """The ECRs whose ``ips`` name this spec, or ``also`` (its module and instance); case does not matter."""
    names = {str(x).lower() for x in (ip, *also) if x}
    names |= {x.rsplit(".", 1)[-1] for x in names}
    return scoped_records(root, dict.fromkeys(names, ""))


OPEN = ("draft", "review", "approved", "implementing")


def overlaps(root: Path, ecr: str) -> list[dict[str, Any]]:
    """The other open ECRs that name an IP this one names: their owners should talk."""
    rows = list_ecrs(root)
    name = folder_of(root, ecr).name
    mine = next(({x.lower() for x in r["names"]} for r in rows if r["id"] == name), set())
    out = []
    for r in rows:
        shared = [x for x in r["ips"] if {n.lower() for n in _names(root, [x])} & mine]
        if r["id"] != name and shared and r["status"] in OPEN:
            out.append({"id": r["id"], "title": r["title"], "status": r["status"], "owner": r["owner"], "ips": shared})
    return out


def _log(root: Path) -> list[list[str]]:
    """[commit, date, author, subject, whole message] of the project's Git history (newest first); empty outside Git."""
    args = ["git", "-C", str(root), "log", "--all", "-n5000", "--date=short", "--format=%h%x09%ad%x09%an%x09%s%x09%B%x00"]
    try:
        done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    rows = (x.strip("\n").split("\t", 4) for x in done.stdout.split("\0")) if done.returncode == 0 else ()
    return [r for r in rows if len(r) == 5]


def commits_of(root: Path, ecr: str, limit: int = 50, log: list[list[str]] | None = None) -> list[list[str]]:
    """[commit, date, author, subject] of the Git commits whose message has this ECR number (or its Redmine number).
    Nothing when the project is not in Git."""
    folder = folder_of(root, ecr)
    try:
        redmine = str(_load(folder).get("redmine") or "")
    except EcrError:
        redmine = ""
    words = [folder.name] + ([redmine] if re.fullmatch(r"[A-Za-z]+\d+", redmine) else [])
    found = re.compile(rf"(?i)(?<![A-Za-z0-9])(?:{'|'.join(map(re.escape, words))})(?![0-9])")
    return [r[:4] for r in (_log(root) if log is None else log) if found.search(r[4])][:limit]


def _version(folder: Path) -> str:
    data = b"".join(p.read_bytes() for p in (folder / "ecr.yaml", folder / "rationale.md") if p.is_file())
    return hashlib.sha256(data).hexdigest()[:16]


def _names(root: Path, ips: Any) -> list[str]:
    """The ``ips`` of an ECR, and the module and instance name each of those specs describes."""
    out = [str(x) for x in ips] if isinstance(ips, list) else [str(ips)]
    for ip in list(out):
        path = root / "spec" / ip / "spec.yaml"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", ip) or not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
            out += [str(x).rsplit(".", 1)[-1] for x in (data.get("module"), data.get("instance")) if x]
        except (OSError, yaml.YAMLError, AttributeError):
            continue
    return out


def list_ecrs(root: Path) -> list[dict[str, Any]]:
    out = []
    for f in sorted((root / "spec" / "ecr").glob("*/ecr.yaml")):
        try:
            data = _load(f.parent)
        except EcrError:
            data = {"title": "cannot be read", "status": ""}
        ips = data.get("ips") or []
        out.append({"names": _names(root, ips), "id": f.parent.name, "title": str(data.get("title") or ""), "status": str(data.get("status") or ""),
                    "owner": str(data.get("owner") or ""), "ips": [str(x) for x in ips] if isinstance(ips, list) else [str(ips)]})
    return out


def open_ecr(root: Path, ecr: str) -> dict[str, Any]:
    folder = folder_of(root, ecr)
    data = _load(folder)
    text = folder / "rationale.md"
    return {"data": data, "rationale": text.read_text(encoding="utf-8-sig") if text.is_file() else "",
            "version": _version(folder)}


def save_ecr(root: Path, ecr: str, data: dict[str, Any], rationale: str, version: str) -> str:
    """Write the form's values; keys the form does not know are kept. A file changed on disk is not overwritten."""
    folder = folder_of(root, ecr)
    old = _load(folder)
    if _version(folder) != version:
        raise EcrError(f"{folder.name} changed on disk since you opened it: copy your text, then reopen it")
    rows = data.get("collaterals", old.get("collaterals"))
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise EcrError("collaterals must be a list of rows")
    new = {**old, **data, "id": folder.name}
    (folder / "ecr.yaml").write_text(yaml.safe_dump(new, sort_keys=False, allow_unicode=True), encoding="utf-8")
    (folder / "rationale.md").write_text(rationale, encoding="utf-8")
    return _version(folder)


def _removable(parent: Path, name: str, marker: str) -> Path:
    """``parent/name`` only when it is exactly that folder (same case, not a link) and holds ``marker``."""
    folder = parent / name
    exact = parent.is_dir() and any(p.name == name for p in parent.iterdir())
    if not exact or not (folder / marker).is_file() or folder.resolve().parent != parent.resolve():
        raise EcrError(f"{folder} is not a folder that can be deleted")
    return folder


def delete_ecr(root: Path, ecr: str) -> str:
    """Remove spec/ecr/<ID>/. The change history in changes/ is never touched."""
    folder = _removable(root / "spec" / "ecr", folder_of(root, ecr).name, "ecr.yaml")
    shutil.rmtree(folder)
    return folder.as_posix()


def delete_spec(root: Path, ip: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", ip) or ip.lower() == "ecr":
        raise EcrError(f"'{ip}' is not a spec name")
    folder = _removable(root / "spec", ip, "spec.yaml")
    shutil.rmtree(folder)
    return folder.as_posix()


def applied_count(root: Path, ecr: str, changes_root: Path | None) -> int:
    return len(T.change_record(changes_root, _trace(root), ref=folder_of(root, ecr).name)["rows"])


def clone_ecr(root: Path, source: Path, new: str) -> str:
    """A new ECR with the text, impact list and pictures of ``source`` (an ECR folder); status back to draft."""
    data = _load(source)
    target, st = folder_of(root, new), _trace(root)
    if not st.valid(target.name, re.compile(st.pattern, re.IGNORECASE)):
        raise EcrError(f"'{target.name}' is not an ECR number (project.yaml trace.pattern {st.pattern})")
    if target.exists():
        raise EcrError(f"{target} already exists: nothing written")
    shutil.copytree(source, target)
    rows = [{**r, "status": "n/a" if r.get("impacted") is False else "open"} for r in data.get("collaterals") or []]
    data = {**data, "id": target.name, "status": "draft", "owner": T.author(), "redmine": "", "collaterals": rows}
    (target / "ecr.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return target.name
