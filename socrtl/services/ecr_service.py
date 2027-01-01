"""ECR Studio (small first version): ``spec/ecr/<ID>/`` with ecr.yaml and rationale.md, exported as one HTML page.

The ID is the request number used when a change is applied, so the applied change sets of that ECR are listed."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from socrtl.services import outputs as OUT
from socrtl.services import spec_format as F
from socrtl.services import trace_service as T
from socrtl.services.export_service import dossier as D
from socrtl.services.spec_export import _DOC_CSS, _table, markdown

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
    st = _trace(root)
    # the folder name is checked first: a URL is a valid reference but never a folder
    if not ID.fullmatch(ecr) or not st.valid(ecr, re.compile(st.pattern, re.IGNORECASE)):
        raise EcrError(f"'{ecr}' is not an ECR number (project.yaml trace.pattern {st.pattern})")
    return root / "spec" / "ecr" / ecr


def new_ecr(root: Path, ecr: str, title: str = "") -> Path:
    folder = folder_of(root, ecr)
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


def export_ecr(root: Path, ecr: str, changes_root: Path | None = None) -> Path:
    """Write the review page into a new run folder ``out/out_<ID>_<date>/spec/``."""
    folder = folder_of(root, ecr)
    data = _load(folder)
    project, st = _project(root), _trace(root)
    ips = data.get("ips") or []
    info = [["Title", data.get("title")], ["Status", data.get("status")], ["Owner", data.get("owner")],
            ["Redmine", data.get("redmine")], ["IPs", ", ".join(map(str, ips)) if isinstance(ips, list) else ips]]
    yes_no = {True: "yes", False: "no"}
    redmine = str(data.get("redmine") or "")
    link = st.link(redmine) if redmine else None
    impact = [[r.get("kind"), yes_no.get(r.get("impacted"), "not decided"), r.get("owner"), r.get("summary"),
               r.get("status")] for r in data.get("collaterals") or []]
    text = folder / "rationale.md"
    rationale = markdown(re.sub(r"\A\s*# .*\n", "", text.read_text(encoding="utf-8-sig"))) if text.is_file() else ""
    changes = [[r["change_set"], r["state"], r["applied_at"], r["by"], r["summary"], ", ".join(r["files"])]
               for r in T.change_record(changes_root, st, ref=folder.name)["rows"]]
    title = f"{folder.name} · change review"
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{D._esc(title)}</title>'
            f'<style>{D._PRO_CSS}{_DOC_CSS}{F.CSS}</style></head><body><div class="wrap">'
            f'<header class="cover"><h1>{D._esc(folder.name)}</h1><div class="kind">Change Review</div></header>'
            + _table(["Item", "Value"], info)
            + "<h2>Rationale</h2>" + rationale
            + "<h2>Impact</h2>" + _table(["Collateral", "Impacted", "Owner", "Summary", "Status"], impact)
            + "<h2>Applied change sets</h2>"
            + _table(["Change set", "State", "Applied", "By", "Summary", "Files"], changes)
            + "</div></body></html>")
    if link:
        page = page.replace(f"<td>{D._esc(redmine)}</td>", f'<td><a href="{D._esc(link)}">{D._esc(redmine)}</a></td>', 1)
    page = F.finish(page, {}, folder)   # pictures of images/ go into the page
    run = OUT.new_run(root, folder.name, output_dir=project.get("output_dir"), scope=folder.name)
    out = OUT.part(run, "spec") / f"{folder.name}_review.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    OUT.record(run, "spec", out, folder.name)
    return out


def record(root: Path, ecr: str) -> dict[str, Any] | None:
    """What reports show of one ECR; None when it has no folder. A broken file is said, it never stops a report."""
    try:
        folder = folder_of(root, ecr)
        if not (folder / "ecr.yaml").is_file():
            return None
        data, st = _load(folder), _trace(root)
        text = folder / "rationale.md"
        lines = re.sub(r"<!--.*?-->", "", text.read_text(encoding="utf-8-sig"), flags=re.S) if text.is_file() else ""
    except (EcrError, OSError, UnicodeError) as exc:
        return {"id": ecr, "title": f"cannot be read: {exc}", "status": "", "redmine": "", "link": None, "ips": [],
                "why": "", "impact": ""}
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


def records_of(root: Path, ip: str) -> list[dict[str, Any]]:
    """The ECRs whose ``ips`` name this spec."""
    found = (record(root, f.parent.name) for f in sorted((root / "spec" / "ecr").glob("*/ecr.yaml")))
    return [r for r in found if r and ip in r["ips"]]
