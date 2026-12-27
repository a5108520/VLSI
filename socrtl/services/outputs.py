"""Where every designer output goes: one run folder per output session, next to project.yaml.

    <project>/out/                         (``output_dir:`` in project.yaml changes it)
        index.html                         every run, newest first
        out_<what>_<YYYY-MM-DD_HHMM>/      one run = one designer session / handoff
            README.txt  run.yaml           what is in it; snapshot, tool, every output written
            export/ filelist/ dossier/ changes/ equiv/ checks/ io/ spec/

Nothing is overwritten: an existing run name gets _2, _3, ... State (db/, changes/, recipes/) is not an output.
"""

from __future__ import annotations

import html
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

import socrtl

KINDS = ("export", "filelist", "dossier", "changes", "equiv", "checks", "io", "rtl", "spec")
PREFIX = "out_"


def slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9._+-]+", "-", (text or "").strip())).strip("-.").lower()
    return s[:limit].rstrip("-.") or "design"


def root(project_dir: str | Path, output_dir: str | Path | None = None) -> Path:
    """The output root: ``output_dir`` (relative = inside the project folder), else <project>/out."""
    base = Path(project_dir)
    output_dir = output_dir or os.environ.get("SOCBUILDER_OUTPUT_DIR")   # e.g. a read-only project, a shared disk
    if output_dir:
        p = Path(output_dir).expanduser()
        return p if p.is_absolute() else base / p
    return base / "out"


def run_name(what: str, now: datetime | None = None) -> str:
    return f"{PREFIX}{slug(what)}_{(now or datetime.now()).strftime('%Y-%m-%d_%H%M')}"


def new_run(project_dir: str | Path, what: str, *, output_dir: str | Path | None = None,
            snapshot: str | None = None, scope: str | None = None, now: datetime | None = None) -> Path:
    """Create a new run folder (never an existing one) with its README.txt and run.yaml."""
    r = root(project_dir, output_dir)
    name = run_name(what, now)
    run, n = r / name, 2
    while run.exists():
        run, n = r / f"{name}_{n}", n + 1
    run.mkdir(parents=True)
    _save(run, {"run": run.name, "created": (now or datetime.now()).isoformat(timespec="seconds"),
                "tool": f"SoC Builder {socrtl.__version__}", "project": Path(project_dir).as_posix(),
                "what": what, "snapshot": snapshot, "scope": scope, "outputs": []})
    write_index(r)
    return run


def run_dir(project_dir: str | Path, run: str | None, what: str, **kw: Any) -> Path:
    """``run``: an existing run (its folder name, or a path) to add to; None / missing = a new run."""
    if run:
        p = Path(run)
        p = p if p.is_absolute() else root(project_dir, kw.get("output_dir")) / p
        if (p / "run.yaml").is_file():
            return p
    return new_run(project_dir, what, **kw)


def part(run: str | Path, kind: str, name: str | None = None) -> Path:
    """The folder of one output kind inside a run (``name``: a sub folder, e.g. one export of several)."""
    if kind not in KINDS:
        raise ValueError(f"unknown output kind {kind!r} (one of {', '.join(KINDS)})")
    p = Path(run) / kind
    if name:
        base, q, n = slug(name), None, 2
        q = p / base
        while q.exists():
            q, n = p / f"{base}_{n}", n + 1
        p = q
    return p


def record(run: str | Path, kind: str, path: str | Path, what: str = "", **info: Any) -> None:
    """Note one written output in run.yaml / README.txt and refresh out/index.html."""
    run = Path(run)
    d = load(run)
    try:
        rel = Path(path).resolve().relative_to(run.resolve()).as_posix()
    except ValueError:
        rel = Path(path).as_posix()
    d.setdefault("outputs", []).append({"kind": kind, "path": rel, "what": what,
                                        "at": datetime.now().isoformat(timespec="seconds"),
                                        **{k: v for k, v in info.items() if v is not None}})
    _save(run, d)
    write_index(run.parent)


def load(run: str | Path) -> dict[str, Any]:
    f = Path(run) / "run.yaml"
    try:
        return yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def runs(out_root: str | Path) -> list[Path]:
    """Run folders, newest first."""
    r = Path(out_root)
    if not r.is_dir():
        return []
    xs = [p for p in r.iterdir() if p.is_dir() and p.name.startswith(PREFIX) and (p / "run.yaml").is_file()]
    return sorted(xs, key=lambda p: (load(p).get("created") or "", p.name), reverse=True)


def latest(out_root: str | Path, kind: str | None = None) -> Path | None:
    """The newest run (with an output of ``kind`` when given)."""
    for p in runs(out_root):
        if kind is None or (p / kind).is_dir():
            return p
    return None


def _save(run: Path, d: dict[str, Any]) -> None:
    (run / "run.yaml").write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    lines = [f"SoC Builder outputs: {run.name}", "=" * (22 + len(run.name)), "",
             f"Made by {d.get('tool', '')} on {str(d.get('created', ''))[:16].replace('T', ' ')}.",
             f"Project:  {d.get('project', '')}",
             f"Snapshot: {d.get('snapshot') or '-'}    Scope: {d.get('scope') or 'whole design'}", "",
             "Folders: export/ (copied RTL, generated top, export.yaml), filelist/ (.f), dossier/ (open dossier.html),",
             "         changes/ (open report.html), equiv/, checks/, io/, spec/ - only those that were used.",
             "run.yaml lists every output written into this run.", "", "Outputs:"]
    lines += [f"  {o.get('kind', ''):<9} {o.get('path', '')}" + (f"  - {o['what']}" if o.get("what") else "")
              for o in d.get("outputs", [])] or ["  (none yet)"]
    (run / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_index(out_root: str | Path) -> Path:
    """out/index.html: every run, newest first, each output linked."""
    r = Path(out_root)
    r.mkdir(parents=True, exist_ok=True)
    e = html.escape
    rows = []
    for p in runs(r):
        d = load(p)
        outs = "".join(f'<a class="o" href="{e(p.name)}/{e(o.get("path", ""))}">{e(o.get("kind", ""))}</a>'
                       for o in d.get("outputs", [])) or '<span class="m">empty</span>'
        rows.append(f'<tr><td><a href="{e(p.name)}/README.txt"><code>{e(p.name)}</code></a></td>'
                    f'<td>{e(str(d.get("created", ""))[:16].replace("T", " "))}</td>'
                    f'<td><code>{e(d.get("scope") or "whole design")}</code></td><td>{outs}</td></tr>')
    css = ('body{font:13.5px/1.5 "Segoe UI",Inter,Roboto,Arial,sans-serif;margin:24px;color:#0b1324;background:#f2f5f9}'
           'table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #e3e8ef}'
           'th,td{text-align:left;padding:7px 12px;border-bottom:1px solid #e3e8ef}'
           'th{font-size:11px;text-transform:uppercase;letter-spacing:.5px;color:#334155;background:#f4f7fb}'
           'code{font-family:"JetBrains Mono","Cascadia Code",Consolas,monospace;font-size:12px}'
           'a.o{display:inline-block;margin:1px 6px 1px 0;padding:1px 8px;border-radius:999px;background:#eaf0fd;'
           'color:#2156d9;text-decoration:none;font-size:12px}.m{color:#64748b}')
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>SoC Builder outputs</title>'
            f'<style>{css}</style></head><body><h2>SoC Builder outputs</h2>'
            '<table><thead><tr><th>Run</th><th>Created</th><th>Scope</th><th>Outputs</th></tr></thead>'
            f'<tbody>{"".join(rows) or "<tr><td colspan=4>No runs yet.</td></tr>"}</tbody></table></body></html>')
    f = r / "index.html"
    f.write_text(page, encoding="utf-8")
    return f