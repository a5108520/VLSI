"""Change reports: every change to the design's files since a baseline build and the change record (ECR), in one
report for designers, DV and reviewers.

One report = one folder ``reports/changes/changes_<what>_<YYYY-MM-DD_HHMM>/`` (next to project.yaml, or
``review.reports_dir`` of project.yaml, or ``out``)::

    README.txt      what this is, what to open first, the comparison, the files
    report.html     ONE self-contained page: summary, by ECR, the change log (every applied / reverted change set: why,
                    who, when), the files with side-by-side / unified diffs, design structure, equivalence; an ECR filter
                    in the page (print = PDF)
    changes.patch   unified diff baseline -> now (``git apply``); comment lines say where each change came from
    before/ after/  only the changed files (vimdiff, Beyond Compare, ``git diff --no-index before after``)
    change-log.csv  the change log for spreadsheets
    report.yaml     all of it, for scripts

Every file's changes are labelled with where they came from:

* **by SoC Builder**: an applied change set (Change set panel, schematic, RTL editor, CLI ``edit apply``, a recipe step).
  Its exact before / after comes from the change set itself (its backup and patch), so it always has a diff.
* **outside SoC Builder**: anything else (another editor, a script, a new delivery). The text before it needs an earlier
  copy of the file: the change sets' backups, the project's git history, or the copies SoC Builder keeps when
  ``review.keep_sources: true`` (``<database>.sources/``, one compressed copy per distinct file content; a snapshot cleanup
  removes the ones no snapshot uses). Without one the file is listed as changed, with its current text only.

The baseline is the first build in the database (``since``: any kept snapshot). Nothing in the project is changed.
"""

from __future__ import annotations

import difflib
import gzip
import hashlib
import html
import json
import os
import re
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import socrtl

THREADS = 16
SHOW_LINES = 4000          # lines of one diff shown in the page (all of them are in changes.patch and after/)


class ReviewError(ValueError):
    pass


def _sha(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _read(p: Path) -> bytes | None:
    try:
        return p.read_bytes()
    except OSError:
        return None


# ------------------------------------------------------------------------------------------- kept sources
def sources_dir(db: Path) -> Path:
    return Path(str(db) + ".sources")


def _blob_path(db: Path, sha: str) -> Path:
    return sources_dir(db) / sha[:2] / f"{sha}.gz"


def keep_sources(db: Path, files: list[tuple[str, str]]) -> int:
    """Keep a compressed copy of each (path, sha256) not kept yet; only when the file still has that content (it was
    compiled like this). Returns how many were added. Never raises for one file: a copy that cannot be written is
    skipped (its review diff then shows the current text only). Files with the same content share one copy."""
    if str(db) == ":memory:":
        return 0
    first: dict[str, str] = {}
    for path, sha in files:                 # one writer per content (identical files share the copy)
        first.setdefault(sha, path)

    def one(item: tuple[str, str]) -> int:
        sha, path = item
        dst = _blob_path(db, sha)
        if dst.is_file():
            return 0
        tmp = None
        try:
            data = _read(Path(path))
            if data is None or _sha(data) != sha:
                return 0
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(f"{dst.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")   # unique per writer
            tmp.write_bytes(gzip.compress(data, 6))
            tmp.replace(dst)
            return 1
        except OSError:
            return 0                        # e.g. another SoC Builder wrote it at the same moment: it is there
        finally:
            if tmp is not None and tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    with ThreadPoolExecutor(THREADS) as ex:
        return sum(ex.map(one, first.items()))


def kept(db: Path, sha: str) -> bytes | None:
    p = _blob_path(db, sha)
    try:
        return gzip.decompress(p.read_bytes()) if p.is_file() else None
    except (OSError, EOFError, gzip.BadGzipFile):
        return None


def prune_sources(store: Any) -> int:
    """Remove the kept copies that no snapshot in the database uses any more (after a snapshot cleanup)."""
    d = sources_dir(store.path)
    if not d.is_dir():
        return 0
    used = store.all_file_hashes()          # also the compressed (older) snapshots' files
    n = 0
    for f in d.glob("*/*.gz"):
        if f.name[:-3] not in used:
            try:
                f.unlink()
                n += 1
            except OSError:
                pass
    return n


def kept_usage(db: Path) -> dict[str, int]:
    d = sources_dir(db)
    files = list(d.glob("*/*.gz")) if d.is_dir() else []
    return {"files": len(files), "bytes": sum(f.stat().st_size for f in files)}


# ------------------------------------------------------------------------------------------- git
def _git(cwd: Path, *args: str) -> bytes | None:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _git_find(path: Path, sha: str, max_commits: int = 200) -> bytes | None:
    """The content of ``path`` with this sha256 somewhere in its git history (HEAD first, then older commits)."""
    top = _git(path.parent, "rev-parse", "--show-toplevel")
    if not top:
        return None
    root = Path(top.decode().strip())
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    log = _git(root, "log", f"-n{max_commits}", "--format=%H", "--", rel) or b""
    for rev in ["HEAD", *log.decode().split()]:
        data = _git(root, "show", f"{rev}:{rel}")
        if data is not None and _sha(data) == sha:
            return data
    return None


# ------------------------------------------------------------------------------------------- the model
@dataclass
class Segment:
    by: str                          # "socbuilder" | "outside"
    what: str                        # in words
    before: bytes | None             # None: absent (created) when before_known, else no earlier copy
    after: bytes | None              # None: deleted
    before_known: bool = True
    change_set: str | None = None
    validated: bool | None = None
    when: str | None = None
    recipe: dict[str, Any] | None = None
    refs: list[str] = field(default_factory=list)     # ECR numbers of the change set (trace_service)
    reason: str = ""
    urls: dict[str, str] = field(default_factory=dict)  # the ticket link of each number given with the apply

    def ecr(self) -> str:
        return " ".join(self.refs) if self.refs else ("no ECR" + (f": {self.reason}" if self.reason else ""))

    def label(self) -> str:
        if self.by == "socbuilder":
            v = "validated" if self.validated else "applied with an override (not validated)"
            return f"by SoC Builder: {self.what} (changes/{self.change_set}, {v}; {self.ecr()})"
        return f"outside SoC Builder: {self.what}, not validated by SoC Builder"


@dataclass
class FileChange:
    rel: str
    path: Path
    before: bytes | None             # at the baseline (None: absent, or unknown when not before_known)
    after: bytes | None              # now (None: deleted)
    before_known: bool
    segments: list[Segment] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.after is None:
            return "deleted"
        return "added" if self.before is None and self.before_known else "modified"

    def counts(self) -> tuple[int, int]:
        if not self.before_known:
            return (len(_lines(self.after)), 0) if self.after is not None else (0, 0)
        return _count(self.before, self.after)

    def sources(self) -> list[str]:
        return sorted({s.by for s in self.segments})


@dataclass
class Review:
    project: Path
    database: Path
    baseline: dict[str, Any]
    latest: str | None
    created: str
    files: list[FileChange]
    structure: dict[str, Any] | None
    notes: list[str]
    equiv: dict[str, Any] | None = None     # the equivalence check of the changed modules (equiv_service.check)
    ref: str | None = None                  # only the changes of this ECR
    trace: Any = None                       # trace_service.TraceSettings (links of ECR numbers)
    record: dict[str, Any] | None = None    # trace_service.change_record: every applied / reverted change set


def _lines(data: bytes | None) -> list[str]:
    return [] if data is None else data.decode("utf-8", "replace").splitlines(keepends=True)


def _count(a: bytes | None, b: bytes | None) -> tuple[int, int]:
    add = rem = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, _lines(a), _lines(b), autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            rem += i2 - i1
        if tag in ("replace", "insert"):
            add += j2 - j1
    return add, rem


def _at(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _files_of(store: Any, sid: str) -> dict[str, tuple[str, str]]:
    return {rel: (path, sha) for rel, path, sha in store.snapshot_files(sid)}


def _pick_snapshot(store: Any, since: str | None) -> dict[str, Any]:
    """The snapshot to compare with: ``None`` / ``"baseline"`` the first build; ``"previous"`` the one before the latest
    (the latest itself when it is the only one); else a snapshot id or its start."""
    rows = store.list_snapshots()
    if not rows:
        raise ReviewError("no snapshots in the database: build the design first")
    if not since or since == "baseline":
        return {**rows[0], "why": "first build (baseline)"}
    if since == "previous":
        latest = store.latest_snapshot_id()
        ids = [r["snapshot_id"] for r in rows]
        i = ids.index(latest) if latest in ids else len(rows) - 1
        return ({**rows[i - 1], "why": "previous build"} if i > 0
                else {**rows[0], "why": "first build (baseline; no earlier build)"})
    hits = [r for r in rows if r["snapshot_id"].startswith(since)]
    if len(hits) != 1:
        raise ReviewError(f"snapshot {since!r}: " + ("not in the database" if not hits else "ambiguous, give more of it"))
    return {**hits[0], "why": "chosen"}


def _change_sets(changes_root: Path | None, after: datetime | None) -> list[dict[str, Any]]:
    """Applied change sets (applied after ``after``), oldest first, with each file's before / after bytes."""
    from socrtl.services.validation_service.changes import BACKUP, applied_info, load_change_set
    from socrtl.source.patch_engine import apply_patch

    out: list[dict[str, Any]] = []
    if changes_root is None or not changes_root.is_dir():
        return out
    for d in changes_root.iterdir():
        info = applied_info(d) if d.is_dir() else None
        if not info:
            continue
        when = _at(info.get("applied_at"))
        if after is not None and when is not None and when < after:
            continue
        try:
            plan = load_change_set(d)
        except Exception:  # noqa: BLE001 - a broken change set is reported, not fatal
            out.append({"id": d.name, "when": when, "broken": True, "info": info, "files": {}})
            continue
        backup = {rel: (d / BACKUP / rel).read_bytes() for rel in info.get("files", [])
                  if rel not in info.get("created", []) and (d / BACKUP / rel).is_file()}
        try:
            new = apply_patch(plan.patch, lambda rel: backup[rel])
        except Exception:  # noqa: BLE001
            new = {}
        origin = {}
        if (d / "origin.json").is_file():
            try:
                origin = json.loads((d / "origin.json").read_text("utf-8"))
            except ValueError:
                origin = {}
        files = {rel: (backup.get(rel), new.get(rel)) for rel in info.get("files", []) if rel in new}
        summary = "; ".join(info.get("summary") or []) or ", ".join(info.get("operations") or []) or "change set"
        from socrtl.services.trace_service import effective

        out.append({"id": d.name, "when": when, "info": info, "files": files, "summary": summary, "origin": origin,
                    "validated": "override" not in info, "trace": effective(d, info)})
    out.sort(key=lambda c: (c["when"] or datetime.min.replace(tzinfo=UTC), c["id"]))
    return out


def local_time(iso: str | None) -> str:
    """'2026-12-11T00:52:17+00:00' -> '2026-12-11 09:52' in this computer's time zone."""
    d = _at(iso)
    return d.astimezone().strftime("%Y-%m-%d %H:%M") if d else (iso or "")


def _what(cs: dict[str, Any]) -> str:
    o = cs.get("origin") or {}
    if o.get("recipe"):
        return f"recipe {o['recipe']}, step {o.get('step')} \"{o.get('title', '')}\" - {cs['summary']}"
    return cs["summary"]


def collect(project_root: Path, db: Path, changes_root: Path | None, since: str | None = None,
            structure: bool = True) -> Review:
    """Every file that differs between the baseline snapshot and the disk now, with where each change came from."""
    from socrtl.model.persistence import SnapshotStore

    project_root = Path(project_root)
    notes: list[str] = []
    with SnapshotStore(db) as store:
        base = _pick_snapshot(store, since)
        latest = store.latest_snapshot_id()
        base_files = _files_of(store, base["snapshot_id"])
        latest_files = _files_of(store, latest) if latest else {}
        struct = None
        if structure and latest and latest != base["snapshot_id"]:
            from socrtl.services.validation_service.diff import diff_snapshots

            sa, sb = store.load(base["snapshot_id"]), store.load(latest)
            struct = _structure(diff_snapshots(sa, sb), {f.fingerprint: f for f in [*sa.check_findings, *sb.check_findings]})
    sets = _change_sets(changes_root, _at(base["created_at"]))
    notes += [f"change set {c['id']} could not be read: its changes are shown as outside SoC Builder"
              for c in sets if c.get("broken")]

    paths: dict[str, Path] = {}
    for rel, (p, _sha_) in {**latest_files, **base_files}.items():
        paths[rel] = Path(p)
    for c in sets:
        for rel in c["files"]:
            paths.setdefault(rel, project_root / rel)
    with ThreadPoolExecutor(THREADS) as ex:
        now = dict(zip(paths, ex.map(lambda r: _read(paths[r]), paths)))

    files: list[FileChange] = []
    for rel in sorted(paths):
        base_sha = base_files.get(rel, (None, None))[1]
        chain = [c for c in sets if rel in c["files"]]
        cur = now[rel]
        if not chain and _sha(cur) == base_sha:
            continue
        files.append(_timeline(rel, paths[rel], base_sha, cur, chain, db))
    return Review(project_root, Path(db), base, latest, datetime.now(UTC).isoformat(timespec="seconds"), files,
                  struct, notes)


def _earlier(path: Path, sha: str, db: Path, chain: list[dict[str, Any]], rel: str) -> bytes | None:
    for c in chain:
        b = c["files"][rel][0]
        if b is not None and _sha(b) == sha:
            return b
    return kept(db, sha) or _git_find(path, sha)


def _timeline(rel: str, path: Path, base_sha: str | None, now: bytes | None, chain: list[dict[str, Any]],
              db: Path) -> FileChange:
    base_bytes = _earlier(path, base_sha, db, chain, rel) if base_sha else None
    known = base_sha is None or base_bytes is not None
    fc = FileChange(rel, path, base_bytes, now, known)
    cur, cur_sha, cur_known = base_bytes, base_sha, known
    for c in chain:
        before, after = c["files"][rel]
        b_sha = _sha(before)
        if b_sha != cur_sha:   # edited outside SoC Builder before this change set
            fc.segments.append(Segment("outside", "edited before " + f"changes/{c['id']}", cur, before, cur_known))
        t = c.get("trace") or {}
        fc.segments.append(Segment("socbuilder", _what(c), before, after, True, c["id"], c["validated"],
                                   c["when"].isoformat(timespec="seconds") if c["when"] else None, c.get("origin"),
                                   list(t.get("refs") or []), str(t.get("reason") or ""), dict(t.get("urls") or {})))
        cur, cur_sha, cur_known = after, _sha(after), True
    if _sha(now) != cur_sha:
        what = ("edited after the last SoC Builder change" if chain else
                "added after the baseline" if base_sha is None else
                "deleted after the baseline" if now is None else "edited after the baseline")
        if not cur_known:
            what += " (no earlier copy to compare: current text only)"
        fc.segments.append(Segment("outside", what, cur, now, cur_known))
    return fc


def _finding_line(f: Any) -> str:
    """One finding of the structure diff: check, severity, title, where and what (two findings of one check on two
    instances must not read as one listed twice)."""
    where = f.endpoint_path or f.instance_path or "(design)"
    return f"{f.check_id} ({f.severity.value}) {f.title} at {where}: {f.message}"


def _structure(d: Any, by_fp: dict[str, Any] | None = None) -> dict[str, Any]:
    by_fp = by_fp or {}

    def fl(m: dict[str, tuple[str, str | None, str]]) -> list[str]:
        return sorted(_finding_line(by_fp[k]) if k in by_fp else f"{v[0]} ({v[2]}) at {v[1] or '(design)'}"
                      for k, v in m.items())

    def s(xs: Any) -> list[str]:
        return sorted(".".join(x) if isinstance(x, tuple) else str(x) for x in xs)

    return {
        "instances_added": s(d.instances_added), "instances_removed": s(d.instances_removed),
        "ports_added": s(d.ports_added), "ports_removed": s(d.ports_removed),
        "ports_changed": s(d.ports_changed), "signals_added": s(d.signals_added),
        "signals_removed": s(d.signals_removed),
        "connections_changed": [f"{k}: {(v[0][1] if v[0] else None) or '(open)'} -> {(v[1][1] if v[1] else None) or '(open)'}"
                                for k, v in sorted(d.connections_changed.items())],
        "parameters_changed": [f"{'.'.join(k)}: {v[0]} -> {v[1]}" for k, v in sorted(d.parameters_changed.items())],
        "definitions_added": s(d.definitions_added), "definitions_removed": s(d.definitions_removed),
        "findings_added": fl(d.findings_added), "findings_removed": fl(d.findings_removed),
    }


# ------------------------------------------------------------------------------------------- writing
def slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip())).strip("-.").lower()
    return (s[:limit].rstrip("-.") or "report")


def folder_name(review: Review, title: str | None, now: datetime | None = None) -> str:
    now = now or datetime.now()
    if title:
        what = slug(title)
    elif review.ref:
        what = slug(review.ref)
    elif not review.files:
        what = "no-changes"
    elif len(review.files) == 1:
        what = slug(Path(review.files[0].rel).stem)
    else:
        what = f"{slug(Path(review.files[0].rel).stem, 24)}+{len(review.files) - 1}-more"
    return f"changes_{what}_{now.strftime('%Y-%m-%d_%H%M')}"


def _safe_rel(rel: str) -> str:
    parts = [("_up_" if p == ".." else p.replace(":", "_")) for p in Path(rel).as_posix().split("/") if p not in ("", ".")]
    return "/".join(parts) or "file"


def _udiff(rel: str, a: bytes | None, b: bytes | None, a_absent: bool) -> str:
    return "".join(difflib.unified_diff(_lines(a), _lines(b), "/dev/null" if a_absent else f"a/{rel}",
                                        "/dev/null" if b is None else f"b/{rel}"))


def write(review: Review, out_root: Path, title: str | None = None) -> Path:
    out_root = Path(out_root)
    name = folder_name(review, title)
    out = out_root / name
    n = 2
    while out.exists():
        out = out_root / f"{name}_{n}"
        n += 1
    out.mkdir(parents=True)
    for fc in review.files:
        r = _safe_rel(fc.rel)
        if fc.before is not None:
            (out / "before" / r).parent.mkdir(parents=True, exist_ok=True)
            (out / "before" / r).write_bytes(fc.before)
        if fc.after is not None:
            (out / "after" / r).parent.mkdir(parents=True, exist_ok=True)
            (out / "after" / r).write_bytes(fc.after)
    (out / "changes.patch").write_text(_patch(review, title), encoding="utf-8", newline="\n")
    data = as_dict(review, title, out)
    import yaml

    (out / "report.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120),
                                     encoding="utf-8")
    if review.record is not None:
        from socrtl.services.trace_service import record_csv

        (out / "change-log.csv").write_text(record_csv(review.record), encoding="utf-8-sig", newline="")
    (out / "report.html").write_text(_html(review, title, data), encoding="utf-8")
    (out / "README.txt").write_text(_readme(review, title, data), encoding="utf-8")
    return out


def as_dict(review: Review, title: str | None, folder: Path | None = None) -> dict[str, Any]:
    files = []
    for fc in review.files:
        add, rem = fc.counts()
        files.append({
            "path": fc.rel, "status": fc.status, "added": add, "removed": rem,
            "source": " + ".join("by SoC Builder" if s == "socbuilder" else "outside SoC Builder" for s in fc.sources()),
            "diff": "full" if fc.before_known else "current text only (no earlier copy)",
            "changes": [{"by": "SoC Builder" if s.by == "socbuilder" else "outside SoC Builder", "what": s.what,
                         **({"change_set": s.change_set, "validated": bool(s.validated), "applied_at": s.when,
                             "refs": s.refs, **({"links": s.urls} if s.urls else {}),
                             **({"reason": s.reason} if s.reason else {})}
                            if s.by == "socbuilder" else {}),
                         **({"recipe": s.recipe} if s.recipe else {}),
                         "added": _count(s.before, s.after)[0] if s.before_known else None,
                         "removed": _count(s.before, s.after)[1] if s.before_known else None} for s in fc.segments]})
    return {
        "title": title or "All changes", "kind": "all-changes", "created": review.created,
        "tool": f"SoC Builder {socrtl.__version__}", "project": review.project.as_posix(),
        "folder": folder.as_posix() if folder else None,
        "compared": {"from": {"snapshot": review.baseline["snapshot_id"], "built": review.baseline["created_at"],
                              "what": review.baseline.get("why")},
                     "to": "the files on disk now" + (f" (last build: snapshot {review.latest})" if review.latest else "")},
        "summary": {"files": len(files),
                    "by_socbuilder": sum(1 for fc in review.files if "socbuilder" in fc.sources()),
                    "outside_socbuilder": sum(1 for fc in review.files if "outside" in fc.sources()),
                    "added_lines": sum(f["added"] for f in files), "removed_lines": sum(f["removed"] for f in files)},
        "files": files, "by_ref": by_ref(review), **({"ref": review.ref} if review.ref else {}),
        **({"structure": review.structure} if review.structure else {}),
        **({"equivalence": {"summary": review.equiv["summary"], "folder": review.equiv["folder"],
                            "scope": review.equiv["scope"],
                            "modules": [{k: m[k] for k in ("module", "language", "verdict", "reason", "params",
                                                           "differences")} for m in review.equiv["modules"]]}}
           if review.equiv else {}),
        **({"record": {"counts": review.record["counts"], "by_ref": review.record["by_ref"],
                       "change_log": review.record["rows"]}} if review.record is not None else {}),
        "notes": review.notes,
    }


def _patch(review: Review, title: str | None) -> str:
    out = [f"# {title or 'All changes'}: SoC Builder {socrtl.__version__} review, {review.created}\n",
           f"# project {review.project.as_posix()}\n",
           f"# from snapshot {review.baseline['snapshot_id']} ({review.baseline.get('why')}, built "
           f"{review.baseline['created_at']}) to the files on disk now\n",
           "# lines starting with '#' are comments (git apply / patch ignore them)\n\n"]
    for fc in review.files:
        add, rem = fc.counts()
        out.append(f"# ==== {fc.rel}  ({fc.status}, +{add} -{rem})\n")
        out += [f"#   {s.label()}\n" for s in fc.segments]
        if fc.before_known:
            out.append(_udiff(fc.rel, fc.before, fc.after, fc.before is None))
        else:
            out.append(f"#   no earlier copy of this file: its current text is in after/{_safe_rel(fc.rel)}\n")
        out.append("\n")
    return "".join(out)


def _readme(review: Review, title: str | None, d: dict[str, Any]) -> str:
    s = d["summary"]
    lines = [f"{title or 'All changes'}", "=" * len(title or "All changes"), "",
             f"Made by SoC Builder {socrtl.__version__} on {local_time(review.created)}.",
             f"Project:  {review.project.as_posix()}",
             f"Compared: snapshot {review.baseline['snapshot_id']} ({review.baseline.get('why')}, built "
             f"{local_time(review.baseline['created_at'])}) -> the files on disk now", "",
             f"{s['files']} file(s) changed: {s['by_socbuilder']} by SoC Builder, {s['outside_socbuilder']} outside "
             f"SoC Builder; +{s['added_lines']} -{s['removed_lines']} lines.", "",
             "Open first:  report.html  (any browser, works offline; print it to get a PDF): everything in one page -",
             "             summary, by ECR, the change log (why / who / when), the diffs, structure, equivalence",
             "Also:        changes.patch            unified diff (git apply / any diff viewer)",
             "             before/ and after/       only the changed files:",
             "                                      vimdiff before/<file> after/<file>",
             "                                      git diff --no-index before after",
             "             change-log.csv           every applied / reverted change set, for spreadsheets",
             "             report.yaml              all of it, for scripts", "",
             "Where each change comes from:",
             "  by SoC Builder       an applied change set (validated by recompiling the design), or a recipe step",
             "  outside SoC Builder  another editor, a script or a new delivery: NOT validated by SoC Builder", "",
             "Files:"]
    for f in d["files"]:
        lines.append(f"  {f['path']}  ({f['status']}, +{f['added']} -{f['removed']})")
        lines += [f"      # {c['by']}: {c['what']}" + (f" (changes/{c['change_set']})" if c.get("change_set") else "")
                  for c in f["changes"]]
    if review.equiv:
        e = review.equiv["summary"]
        lines += ["", f"Equivalence of the changed modules ({review.equiv['scope']}): {e['EQUIVALENT']} equivalent, "
                      f"{e['NOT PROVEN']} not proven, {e['INTERFACE CHANGED']} interface changed, {e['NOT CHECKED']} "
                      f"not checked (details: {review.equiv['folder']})"]
        lines += [f"  {m['verdict']:<18} {m['module']}" + (f"  - {m['reason']}" if m["reason"] else "")
                  for m in review.equiv["modules"]]
    if review.notes:
        lines += ["", "Notes:"] + [f"  {n}" for n in review.notes]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------- html
_KW = re.compile(r"\b(module|endmodule|input|output|inout|wire|logic|reg|assign|always_ff|always_comb|always|begin|end|"
                 r"if|else|case|endcase|parameter|localparam|generate|endgenerate|for|interface|endinterface|"
                 r"entity|architecture|is|port|map|signal|process|component|library|use|package|body|when|others|"
                 r"then|elsif|downto|to|in|out|of|generic|constant|variable|function|return|type|subtype)\b",
                 re.IGNORECASE)
_CMT = re.compile(r"(//.*$|--.*$)")


def _hl(text: str) -> str:
    text = text.rstrip("\r\n")
    m = _CMT.search(text)
    code, cmt = (text[:m.start()], text[m.start():]) if m else (text, "")
    out = []
    last = 0
    for k in _KW.finditer(code):
        out.append(html.escape(code[last:k.start()]))
        out.append(f'<b class="k">{html.escape(k.group(0))}</b>')
        last = k.end()
    out.append(html.escape(code[last:]))
    if cmt:
        out.append(f'<i class="c">{html.escape(cmt)}</i>')
    return "".join(out) or "&nbsp;"


def _side(a: bytes | None, b: bytes | None) -> tuple[str, str, int]:
    """(side-by-side rows, unified rows, lines shown) with 3 lines of context."""
    la, lb = _lines(a), _lines(b)
    side, uni = [], []
    shown = 0
    groups = difflib.SequenceMatcher(None, la, lb, autojunk=False).get_grouped_opcodes(3)
    for g in groups:
        i0, j0 = g[0][1], g[0][3]
        side.append(f'<tr class="hunk"><td colspan="4">@@ -{i0 + 1} +{j0 + 1} @@</td></tr>')
        uni.append(f'<tr class="hunk"><td colspan="3">@@ -{i0 + 1} +{j0 + 1} @@</td></tr>')
        for tag, i1, i2, j1, j2 in g:
            if shown > SHOW_LINES:
                break
            if tag == "equal":
                for k in range(i2 - i1):
                    t = _hl(la[i1 + k])
                    side.append(f'<tr><td class="n">{i1 + k + 1}</td><td>{t}</td><td class="n">{j1 + k + 1}</td><td>{t}</td></tr>')
                    uni.append(f'<tr><td class="n">{i1 + k + 1}</td><td class="n">{j1 + k + 1}</td><td>&nbsp;{t}</td></tr>')
                shown += i2 - i1
                continue
            n = max(i2 - i1, j2 - j1)
            for k in range(n):
                li, ri = i1 + k, j1 + k
                left = (f'<td class="n">{li + 1}</td><td class="del">{_hl(la[li])}</td>' if li < i2
                        else '<td class="n"></td><td class="none"></td>')
                right = (f'<td class="n">{ri + 1}</td><td class="add">{_hl(lb[ri])}</td>' if ri < j2
                         else '<td class="n"></td><td class="none"></td>')
                side.append(f"<tr>{left}{right}</tr>")
            uni += [f'<tr><td class="n">{i + 1}</td><td class="n"></td><td class="del">-{_hl(la[i])}</td></tr>' for i in range(i1, i2)]
            uni += [f'<tr><td class="n"></td><td class="n">{j + 1}</td><td class="add">+{_hl(lb[j])}</td></tr>' for j in range(j1, j2)]
            shown += n
    if shown > SHOW_LINES:
        more = '<tr class="hunk"><td colspan="4">... more changes: see changes.patch and after/</td></tr>'
        side.append(more)
        uni.append(more)
    return "".join(side), "".join(uni), shown


_CSS = """
:root{--fg:#1d2330;--mut:#5d6675;--line:#e3e7ee;--bg:#f4f6f9;--pan:#fff;--acc:#2f4bb0;--add:#e4f6e7;--del:#fde8e8;
--addt:#1f6b33;--delt:#b42318}
*{box-sizing:border-box}
body{font:14px/1.5 system-ui,"Segoe UI",sans-serif;margin:0;color:var(--fg);background:var(--bg)}
.wrap{max-width:1360px;margin:0 auto;padding:0 24px}
code,.mono{font-family:ui-monospace,Consolas,monospace;font-size:12.5px}
a{color:var(--acc)}
.muted{color:var(--mut)}.small{font-size:12px}
/* top bar */
.bar{position:sticky;top:0;z-index:5;background:#fff;border-bottom:1px solid var(--line);box-shadow:0 1px 3px rgba(20,30,50,.06)}
.bar .row{display:flex;align-items:center;gap:6px;min-height:44px;flex-wrap:wrap}
.bar .brand{font-weight:600;margin-right:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:360px}
nav.toc{display:flex;gap:2px;flex-wrap:wrap}
nav.toc a{padding:5px 10px;border-radius:6px;text-decoration:none;color:var(--fg)}nav.toc a:hover{background:var(--bg)}
.bar .act{margin-left:auto;display:flex;gap:4px}
.seg-btn{display:inline-flex;border:1px solid #cdd3dd;border-radius:6px;overflow:hidden}
button{font:inherit;font-size:13px;cursor:pointer;border:1px solid #cdd3dd;background:#fff;border-radius:6px;padding:3px 10px}
button:hover{background:var(--bg)}
.seg-btn button{border:0;border-radius:0}.seg-btn button+button{border-left:1px solid #cdd3dd}
body:not(.unified) #b-side,body.unified #b-uni{background:var(--acc);color:#fff}
.chips{padding:0 0 8px;display:flex;align-items:center;flex-wrap:wrap;gap:4px}
/* header */
header.top{padding:22px 0 6px}
h1{font-size:24px;margin:0 0 2px}
.meta span+span:before{content:"\\00b7";margin:0 8px;color:#a3abb8}
/* panels */
section.panel{background:var(--pan);border:1px solid var(--line);border-radius:10px;padding:4px 20px 18px;margin:16px 0}
h2{font-size:17px;margin:14px 0 10px;scroll-margin-top:96px}
h2 .count{font-weight:400;color:var(--mut);font-size:14px;margin-left:6px}
.note{color:var(--mut);font-size:12.5px;margin:-4px 0 10px}
/* tags */
.tag{display:inline-block;border-radius:10px;padding:0 8px;font-size:12px;line-height:19px;margin:1px 4px 1px 0;border:1px solid;white-space:nowrap}
.soc{background:#e3f1e6;color:var(--addt);border-color:#a9d3b4}.out{background:#fdeedd;color:#8a4b08;border-color:#f0c48f}
.tag.ecr{background:#e8eefc;color:var(--acc);border-color:#b9c8ef;text-decoration:none;font-weight:600}
.st{display:inline-block;font-size:11.5px;padding:0 7px;border-radius:4px;background:var(--bg);color:var(--mut);border:1px solid var(--line)}
.plus{color:var(--addt);font-weight:600}.minus{color:var(--delt);font-weight:600}
/* cards */
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px;margin:16px 0}
.card{background:#fff;border:1px solid var(--line);border-left:4px solid #9aa3b2;border-radius:8px;padding:10px 14px}
.card b{display:block;font-size:24px;line-height:1.2}.card .lbl{font-weight:500}
.card.warn{border-left-color:#e08a2c}.card.bad{border-left-color:#d64545}.card.good{border-left-color:#3d9a57}
.basis{background:#fff;border:1px solid var(--line);border-radius:8px;padding:10px 14px;font-size:13px}
.basis p{margin:0 0 6px}.legend{display:flex;gap:18px;flex-wrap:wrap;color:var(--mut);font-size:12.5px}
/* tables */
table.log,table.sum{border-collapse:collapse;width:100%;font-size:13px}
table.log th,table.log td,table.sum th,table.sum td{border-bottom:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}
table.log th,table.sum th{background:#f7f8fa;font-weight:600;font-size:12px;color:var(--mut);text-transform:uppercase;letter-spacing:.03em}
table.log tbody tr:hover,table.sum tbody tr:hover{background:#fafbfd}
td.nw{white-space:nowrap}td.num{white-space:nowrap;font-variant-numeric:tabular-nums}
tr.rev td.what{text-decoration:line-through;color:#888}.noref{color:var(--delt);font-weight:600}
a.fl,span.fl{font-family:ui-monospace,Consolas,monospace;font-size:12px;display:block;white-space:nowrap}span.fl{color:#888}
/* files and diffs */
.file{border:1px solid var(--line);border-radius:8px;margin:18px 0;overflow:hidden;scroll-margin-top:96px}
.fh{display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:#f7f8fa;border-bottom:1px solid var(--line);padding:8px 12px}
.fh h3{font:600 14px ui-monospace,Consolas,monospace;margin:0}.fh .top-link{margin-left:auto;font-size:12px}
.fnote{padding:6px 12px;font-size:12.5px;color:var(--mut);border-bottom:1px solid var(--line)}
.seg{padding:7px 12px;border-left:4px solid #9aa3b2;background:#fbfbfc;border-bottom:1px solid var(--line);font-size:13px}
.seg.socbuilder{border-left-color:#3d9a57}.seg.outside{border-left-color:#e08a2c}
.seg .sm{color:var(--mut);font-size:12px;margin-top:2px}
table.d{border-collapse:collapse;width:100%;font:12px/1.5 ui-monospace,Consolas,monospace;table-layout:fixed}
table.d td{padding:0 8px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}
col.nc{width:50px}table.d td.n{color:#9aa2b0;text-align:right;user-select:none;background:#fafbfc;padding:0 6px}
table.side td:nth-child(3){border-left:1px solid var(--line)}
td.del{background:var(--del)}td.add{background:var(--add)}td.none{background:#f6f7f9}
tr.hunk td{background:#eef2fa;color:#4a5a7a;padding:2px 8px}
.chg+.chg{border-top:2px solid var(--line)}
b.k{color:var(--acc);font-weight:600}i.c{color:#6b7a5b}
.uni{display:none}body.unified .uni{display:table}body.unified .side{display:none}
details{margin:6px 0}summary{cursor:pointer}details ul{margin:6px 0 10px;columns:2;column-gap:32px}
@media (max-width:900px){details ul{columns:1}}
@media print{.bar{display:none}body{background:#fff}.wrap{max-width:none;padding:0}section.panel{border:0;padding:0}
.file{page-break-inside:auto}td.del,td.add,.card{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def _ecr_html(review: Review, seg: Segment) -> str:
    e = html.escape
    if not seg.refs:
        return f"<span class='tag out' title='{e(seg.reason)}'>no ECR</span>" + (
            f"<span class='muted'>({e(seg.reason)})</span> " if seg.reason else "")
    link = getattr(review.trace, "link", None)
    known = _known(review)
    out = []
    for r in seg.refs:
        u = seg.urls.get(r) or known.get(r) or (link(r) if link else None)
        from socrtl.services.trace_service import label

        out.append(f"<a class='tag ecr' href='{e(u)}' title='{e(r)}'>{e(label(r))}</a>" if u
                   else f"<span class='tag ecr'>{e(r)}</span>")
    return "".join(out)


_NONE, _OUT = "__none__", "__outside__"        # filter keys of "no ECR" and "outside SoC Builder"


def _keys(refs: list[str] | None, outside: bool = False) -> list[str]:
    return [_OUT] if outside else (list(refs) if refs else [_NONE])


def _dk(keys: Any) -> str:
    """data-k attribute: the filter keys of a row / change (space separated; ECR numbers and URLs have no spaces)."""
    return html.escape(" ".join(sorted(set(keys))))


_JS = """
(function(){
  var on = new Set();
  function apply(){
    document.querySelectorAll('[data-k]').forEach(function(el){
      var ks = el.getAttribute('data-k').split(' ');
      el.classList.toggle('hid', on.size > 0 && !ks.some(function(k){ return on.has(k); }));
    });
    document.querySelectorAll('.file').forEach(function(f){
      var segs = f.querySelectorAll('.chg');
      f.classList.toggle('hid', on.size > 0 && segs.length > 0 && !Array.prototype.some.call(segs, function(s){ return !s.classList.contains('hid'); }));
    });
    document.querySelectorAll('.chip').forEach(function(c){ c.classList.toggle('on', on.has(c.getAttribute('data-f'))); });
    var n = document.getElementById('only');
    if (n) n.textContent = on.size ? 'showing only: ' + Array.from(document.querySelectorAll('.chip.on')).map(function(c){ return c.textContent; }).join(', ') : '';
  }
  document.querySelectorAll('.chip').forEach(function(c){
    c.addEventListener('click', function(){ var k = c.getAttribute('data-f'); if (on.has(k)) on.delete(k); else on.add(k); apply(); });
  });
  var all = document.getElementById('chip-all');
  if (all) all.addEventListener('click', function(){ on.clear(); apply(); });
  var q = new URLSearchParams(location.search).get('ecr');
  if (q) { q.split(/[ ,;]+/).forEach(function(k){ if (k) on.add(k); }); apply(); }
})();
"""

_CSS2 = """
.chip{cursor:pointer;border:1px solid #b9c8ef;background:#fff;color:var(--acc);border-radius:12px;padding:1px 10px;font-size:12px}
.chip.on{background:var(--acc);color:#fff}.chip.none{border-color:#f1b0b0;color:#b00}.chip.none.on{background:#b00;color:#fff}
.chip.out{border-color:#f0c48f;color:#8a4b08}.chip.out.on{background:#8a4b08;color:#fff}
#only{color:var(--acc);font-weight:600;margin-left:8px;font-size:12.5px}.hid{display:none!important}
table.log th{position:sticky;top:var(--bar,84px);z-index:1}
"""


def _html(review: Review, title: str | None, d: dict[str, Any]) -> str:
    """One page with everything: summary, by ECR, the change log (record), the files with their diffs, the design
    structure, the equivalence check, notes; an ECR filter (chips) that hides what is not of the chosen ECR(s)."""
    from socrtl.services.trace_service import NO_REF, label, local

    e = html.escape
    s = d["summary"]
    rec = review.record or {"rows": [], "by_ref": [], "links": {}, "counts": {}}
    c = rec.get("counts") or {}
    anchor = {fc.rel: f"f{i}" for i, fc in enumerate(review.files)}
    links = {**_known(review), **(rec.get("links") or {})}
    tlink = getattr(review.trace, "link", None)

    def ref_html(k: str) -> str:
        if k in (NO_REF, _NONE):
            return "<span class='tag out'>no ECR</span>"
        if k == _OUT:
            return "<span class='tag out'>outside SoC Builder</span>"
        u = links.get(k) or next((g.get("link") for g in rec["by_ref"] if g["ref"] == k and g.get("link")), None) \
            or (tlink(k) if tlink else None)
        return (f"<a class='tag ecr' href='{e(u)}' title='{e(k)}'>{e(label(k))}</a>" if u
                else f"<span class='tag ecr'>{e(label(k))}</span>")

    def files_html(files: list[str]) -> str:
        return "".join(f"<a class='fl' href='#{anchor[f]}'>{e(f)}</a>" if f in anchor
                           else f"<span class='fl' title='no diff in this report (not changed since the compared build, "
                                f"or changed back)'>{e(f)}</span>" for f in files)

    outside_files = [fc.rel for fc in review.files if "outside" in fc.sources()]
    # every filter key in the report: the ECRs of the record and of the diffs, no ECR, outside
    keys: list[str] = []
    for g in rec["by_ref"]:
        k = _NONE if g["ref"] == NO_REF else g["ref"]
        if k not in keys:
            keys.append(k)
    for fc in review.files:
        for seg in fc.segments:
            for k in _keys(seg.refs, seg.by != "socbuilder"):
                if k not in keys:
                    keys.append(k)
    keys.sort(key=lambda k: (k in (_NONE, _OUT), k == _OUT, k))

    eq = review.equiv
    sections = [("summary", "Summary"), ("by-ecr", "By ECR"), ("log", "Change log"), ("files", "Files &amp; diffs")]
    if review.structure:
        sections.append(("structure", "Design structure"))
    if eq:
        sections.append(("equiv", "Equivalence"))
    if review.notes:
        sections.append(("notes", "Notes"))
    chip_cls = {_NONE: " none", _OUT: " out"}
    chip_txt = {_NONE: "no ECR", _OUT: "outside SoC Builder"}
    name = title or "Change report"
    h = [f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
         f"<title>{e(name)}</title><style>{_CSS}{_CSS2}</style></head><body>",
         f"<div class='bar'><div class='wrap'><div class='row'><span class='brand' title='{e(name)}'>{e(name)}</span>"
         "<nav class='toc'>" + "".join(f"<a href='#{k}'>{t}</a>" for k, t in sections) + "</nav>"
         "<span class='act'><span class='seg-btn'>"
         "<button id='b-side' onclick=\"document.body.classList.remove('unified')\">side by side</button>"
         "<button id='b-uni' onclick=\"document.body.classList.add('unified')\">unified</button></span>"
         "<button onclick='window.print()'>print / PDF</button></span></div>"
         + (("<div class='chips'><span class='muted small'>ECR filter</span> "
             + "".join(f"<button class='chip{chip_cls.get(k, '')}' data-f='{e(k)}' title='show only the changes of {e(k)} "
                       f"(click several to combine)'>{e(chip_txt.get(k) or label(k))}</button>" for k in keys)
             + "<button class='chip' id='chip-all' title='show every change'>all</button><span id='only'></span></div>")
            if keys else "")
         + "</div></div><main class='wrap'>",
         f"<header class='top'><h1 id='summary'>{e(name)}</h1>",
         f"<div class='muted meta'><span>SoC Builder {e(socrtl.__version__)}</span><span>{e(local_time(review.created))}"
         f"</span><span class='mono'>{e(review.project.as_posix())}</span></div></header>"]
    if review.ref:
        h.append(f"<p><b>Only the changes of:</b> {e(review.ref)}</p>")
    cards = [("", s["files"], "file(s) changed", f"<span class='plus'>+{s['added_lines']}</span> "
              f"<span class='minus'>&minus;{s['removed_lines']}</span> lines"),
             ("", c.get("change_sets", 0), "change set(s) applied", f"{c.get('reverted', 0)} reverted"),
             ("", c.get("refs", 0), "ECR(s)", "")]
    if c.get("without_ref"):
        cards.append(("bad", c["without_ref"], "applied without an ECR", ""))
    if outside_files:
        cards.append(("warn", len(outside_files), "file(s) edited outside SoC Builder", "not validated by SoC Builder"))
    if eq:
        es = eq["summary"]
        n = sum(es[k] for k in ("EQUIVALENT", "NOT PROVEN", "INTERFACE CHANGED", "NOT CHECKED"))
        cards.append(("good" if es["EQUIVALENT"] == n else "warn", f"{es['EQUIVALENT']}/{n}", "module(s) equivalent",
                      f"{es['NOT PROVEN']} not proven, {es['INTERFACE CHANGED']} interface changed"))
    h.append("<div class='cards'>" + "".join(f"<div class='card {k}'><b>{v}</b><span class='lbl'>{t}</span>"
                                             + (f"<div class='muted small'>{sub}</div>" if sub else "") + "</div>"
                                             for k, v, t, sub in cards) + "</div>")
    h.append(f"<div class='basis'><p>Diffs: from snapshot <code>{e(review.baseline['snapshot_id'])}</code> "
             f"({e(str(review.baseline.get('why')))}, built {e(local_time(review.baseline['created_at']))}) to the files on "
             "disk now. The change log lists every change set applied through SoC Builder in this project (also older "
             "and reverted ones).</p><div class='legend'>"
             "<span><span class='tag soc'>by SoC Builder</span> an applied change set with its ECR, validated by "
             "recompiling the design (or applied with a recorded override)</span><span><span class='tag out'>outside "
             "SoC Builder</span> another editor, a script or a new delivery: not validated, no ECR known</span></div></div>")

    # ---- by ECR: the record's summary per request + the files with a diff in this report
    h.append("<section class='panel'><h2 id='by-ecr'>By ECR</h2>")
    reasons: dict[str, list[str]] = {}
    for r in rec["rows"]:
        if not r["refs"] and r["reason"]:
            reasons.setdefault(NO_REF, [])
            if r["reason"] not in reasons[NO_REF]:
                reasons[NO_REF].append(r["reason"])
    def table(cols: list[tuple[str, str]], rows: list[tuple[str, list[str]]], cls: str = "log") -> str:
        """A table without the columns that are empty in every row; cols: (header, td class), rows: (tr attrs, cells)."""
        keep = [i for i in range(len(cols)) if any(r[1][i].strip() for r in rows)]
        th = "".join(f"<th>{cols[i][0]}</th>" for i in keep)
        td = [f"<td class='{c}'>" if c else "<td>" for _h, c in cols]
        body = "".join(f"<tr{attrs}>" + "".join(f"{td[i]}{cells[i]}</td>" for i in keep) + "</tr>" for attrs, cells in rows)
        return f"<table class='{cls}'><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"

    if rec["by_ref"] or outside_files:
        rows = []
        for g in rec["by_ref"]:
            k = _NONE if g["ref"] == NO_REF else g["ref"]
            rows.append((f" data-k='{_dk([k])}'", [
                ref_html(g["ref"]), f"{g['applied']} applied" + (f", {g['reverted']} reverted" if g["reverted"] else ""),
                files_html(g["files"]), e(", ".join(g["by"])), e(local(g["first"])), e(local(g["last"])),
                e("; ".join(reasons.get(g["ref"], [])))]))
        if outside_files:
            rows.append((f" data-k='{_OUT}'", [ref_html(_OUT), "<span class='muted'>no change set</span>",
                                               files_html(outside_files), "", "", "", ""]))
        h.append(table([("ECR", "nw"), ("Change sets", "nw"), ("Files", ""), ("By", ""), ("First", "num"),
                        ("Last", "num"), ("Reason (no ECR)", "")], rows))
    else:
        h.append("<p class='muted'>No change was applied through SoC Builder" + (f" for {e(review.ref)}" if review.ref else "")
                 + ".</p>")
    from socrtl.services.ecr_service import record as ecr_record

    found = [(g["ref"], ecr_record(review.project, g["ref"])) for g in rec["by_ref"] if g["ref"] != NO_REF]
    rows = [(f" data-k='{_dk([ref])}'", [
        ref_html(ref), e(r["title"]), e(r["status"]),
        f"<a href='{e(r['link'])}'>{e(r['redmine'])}</a>" if r["link"] else e(r["redmine"]),
        e(r["why"]), e(r["impact"])]) for ref, r in found if r]
    if rows:
        h.append("<h3>ECR records (spec/ecr/)</h3>" + table(
            [("ECR", "nw"), ("Title", ""), ("Status", "nw"), ("Redmine", "nw"), ("Why", ""), ("Impact", "")], rows))
    h.append("</section>")

    # ---- change log: every change set (why / who / when), then the edits made outside SoC Builder
    n_log = len(rec["rows"]) + len(outside_files)
    h.append(f"<section class='panel'><h2 id='log'>Change log<span class='count'>{n_log}</span></h2><p class='note'>"
             "Oldest first. A struck-through change was reverted. File names link to their diff below (grey: no diff in "
             "this report).</p>")
    if rec["rows"] or outside_files:
        rows = []
        for r in rec["rows"]:
            rv = r["state"] == "reverted"
            extra = (f"<div class='muted small'>reverted {e(local(r['reverted_at']))}</div>" if rv else "")
            am = (f"<div class='muted small'>ECR amended by {e(r['amended'].get('by') or '?')}</div>" if r["amended"] else "")
            rc = f"<div class='muted small'>recipe {e(r['recipe'])}" + (f", step {r['step']}" if r.get("step") else "") \
                + "</div>" if r["recipe"] else ""
            rows.append((f" data-k='{_dk(_keys(r['refs']))}'" + (" class='rev'" if rv else ""), [
                e(local(r["applied_at"])) + extra, " ".join(ref_html(k) for k in r["refs"] or [NO_REF]) + am,
                e(r["summary"]) + rc, e(r["reason"]), e(r["by"]),
                "<span class='plus'>yes</span>" if r["validated"] else "<span class=noref>override</span>: " + e(r["override"]),
                files_html(r["files"]), f"<code class='small'>{e(r['change_set'])}</code>"]))
        for f in outside_files:
            rows.append((f" data-k='{_OUT}'", ["<span class='muted'>since the compared build</span>", ref_html(_OUT),
                                               "edited outside SoC Builder", "", "", "<span class='minus'>no</span>",
                                               files_html([f]), ""]))
        h.append(table([("When", "num"), ("ECR", "nw"), ("Change", "what"), ("Reason", ""), ("By", "nw"),
                        ("Validated", "nw"), ("Files", ""), ("Change set", "nw")], rows))
    else:
        h.append("<p class='muted'>No change set.</p>")
    h.append("</section>")

    # ---- files and their diffs
    h.append(f"<section class='panel'><h2 id='files'>Files &amp; diffs<span class='count'>{len(d['files'])}</span></h2>")
    if not d["files"]:
        h.append("<p>No file differs from the snapshot.</p>")
    else:
        rows = []
        for i, (f, fc) in enumerate(zip(d["files"], review.files, strict=True)):
            fk = [k for seg in fc.segments for k in _keys(seg.refs, seg.by != "socbuilder")]
            rows.append((f" data-k='{_dk(fk)}'", [
                f"<a href='#f{i}'><code>{e(f['path'])}</code></a>", f"<span class='st'>{e(f['status'])}</span>",
                f"<span class='plus'>+{f['added']}</span> <span class='minus'>&minus;{f['removed']}</span>",
                "".join(ref_html(k) for k in dict.fromkeys(fk))]))
        h.append(table([("File", ""), ("Status", "nw"), ("Lines", "num"), ("Changes", "")], rows, "sum"))
    for i, fc in enumerate(review.files):
        add, rem = fc.counts()
        h.append(f"<div class='file' id='f{i}'><div class='fh'><h3>{e(fc.rel)}</h3><span class='st'>{e(fc.status)}</span>"
                 f"<span class='small'><span class='plus'>+{add}</span> <span class='minus'>&minus;{rem}</span></span>"
                 "<a class='top-link' href='#files'>&uarr; files</a></div>"
                 + ("" if fc.before_known else "<div class='fnote'>No earlier copy: the whole current text is shown.</div>"))
        for seg in fc.segments:
            cls = "soc" if seg.by == "socbuilder" else "out"
            meta = ([f"changes/{e(seg.change_set)}", "validated" if seg.validated else "override, not validated"]
                    + ([e(local_time(seg.when))] if seg.when else [])) if seg.by == "socbuilder" else []
            h.append(f"<div class='chg' data-k='{_dk(_keys(seg.refs, seg.by != 'socbuilder'))}'>"
                     f"<div class='seg {seg.by}'><span class='tag {cls}'>"
                     f"{'by SoC Builder' if seg.by == 'socbuilder' else 'outside SoC Builder'}</span>"
                     + (_ecr_html(review, seg) if seg.by == "socbuilder" else "") + f"{e(seg.what)}"
                     + (f"<div class='sm'>{' &middot; '.join(meta)}</div>" if meta else "")
                     + "</div>")
            side, uni, _n = _side(seg.before if seg.before_known else None, seg.after)
            h.append("<table class='d side'><colgroup><col class='nc'><col><col class='nc'><col></colgroup>"
                     f"{side}</table><table class='d uni'><colgroup><col class='nc'><col class='nc'><col></colgroup>"
                     f"{uni}</table></div>")
        h.append("</div>")
    h.append("</section>")
    if review.structure:
        h.append("<section class='panel'><h2 id='structure'>Design structure: baseline build &rarr; last build</h2>"
                 "<p class='note'>From the compiled designs (edits made after the last build are not in it yet).</p>")
        for key, items in review.structure.items():
            if items:
                h.append(f"<details open><summary><b>{e(key.replace('_', ' '))}</b> <span class='muted'>({len(items)})"
                         "</span></summary><ul>"
                         + "".join(f"<li><code>{e(x)}</code></li>" for x in items[:300])
                         + (f"<li>... {len(items) - 300} more (report.yaml)</li>" if len(items) > 300 else "")
                         + "</ul></details>")
        h.append("</section>")
    if eq:
        cls = {"EQUIVALENT": "soc", "NOT PROVEN": "out", "INTERFACE CHANGED": "out", "NOT CHECKED": "out"}
        h.append(f"<section class='panel'><h2 id='equiv'>Equivalence of the changed modules</h2><p class='note'>Scope "
                 f"{e(eq['scope'])}: each changed module compared before / now on its own, its sub-instances as black boxes "
                 f"(Yosys equiv_make / equiv_induct). Details and logs: <code>{e(eq['folder'])}</code></p>")
        rows = []
        for m in eq["modules"]:
            what = "; ".join([m["reason"]] * bool(m["reason"]) + m["differences"][:8])
            rows.append(("", [f"<code>{e(m['module'])}</code>" + (f" <span class='muted'>{e(str(m['params']))}</span>"
                                                                  if m["params"] else ""),
                              f"<span class='tag {cls.get(m['verdict'], 'out')}'>{e(m['verdict'])}</span>", e(what)]))
        h.append(table([("Module", ""), ("Result", "nw"), ("Why / what differs", "")], rows, "sum") + "</section>")
    if review.notes:
        h.append("<section class='panel'><h2 id='notes'>Notes</h2><ul>" + "".join(f"<li>{e(n)}</li>" for n in review.notes)
                 + "</ul></section>")
    h.append("</main>")
    h.append(f"<script>{_JS}</script></body></html>")
    return "\n".join(h)


def by_ref(review: Review) -> list[dict[str, Any]]:
    """Per ECR number: the change sets and files of the SoC Builder changes; ``(no ECR)``: those without one;
    ``outside SoC Builder``: files edited outside it (no ECR can be known)."""
    g: dict[str, dict[str, Any]] = {}
    for fc in review.files:
        for s in fc.segments:
            keys = (s.refs or ["(no ECR)"]) if s.by == "socbuilder" else ["outside SoC Builder"]
            for k in keys:
                x = g.setdefault(k, {"ref": k, "change_sets": [], "files": [], "reasons": []})
                if s.change_set and s.change_set not in x["change_sets"]:
                    x["change_sets"].append(s.change_set)
                if fc.rel not in x["files"]:
                    x["files"].append(fc.rel)
                if s.reason and not s.refs and s.reason not in x["reasons"]:
                    x["reasons"].append(s.reason)
    link = getattr(review.trace, "link", None)
    known = _known(review)
    for x in g.values():
        real = x["ref"][:1] != "(" and x["ref"] != "outside SoC Builder"
        x["link"] = (known.get(x["ref"]) or (link(x["ref"]) if link else None)) if real else None
    return sorted(g.values(), key=lambda x: (x["ref"].startswith("(") or x["ref"].startswith("outside"), x["ref"]))


def _known(review: Review) -> dict[str, str]:
    """The ticket link of each ECR number, as last given with an apply (given once, used for all its changes)."""
    segs = sorted((s for fc in review.files for s in fc.segments if s.urls), key=lambda s: s.when or "")
    out: dict[str, str] = {}
    for s in segs:
        out.update(s.urls)
    return out


def only_ref(review: Review, ref: str) -> Review:
    """Keep only the SoC Builder changes of the ECR(s) ``ref`` (one or more: ``ECR0001, ECR0002``; ``(no ECR)`` = those
    applied without one): per file its segments of them, the file's before / after = before the first / after the last
    of them (a note when changes of other requests lie between)."""
    from socrtl.services.trace_service import matches, ref_filter

    want, none = ref_filter(ref)
    keep: list[FileChange] = []
    for fc in review.files:
        idx = [i for i, s in enumerate(fc.segments) if s.by == "socbuilder" and matches(list(s.refs), want, none)]
        if not idx:
            continue
        segs = [fc.segments[i] for i in idx]
        between = [s for s in fc.segments[idx[0]:idx[-1] + 1] if s not in segs]
        if between:
            review.notes.append(f"{fc.rel}: the file diff of {ref} also contains "
                                + "; ".join(s.label() for s in between) + " (made between its changes)")
        keep.append(FileChange(fc.rel, fc.path, segs[0].before, segs[-1].after, True, segs))
    review.files = keep
    review.ref = ref
    if not keep:
        review.notes.append(f"no change applied by SoC Builder carries {ref}")
    return review


def report(project_root: Path, db: Path, changes_root: Path | None, out_root: Path, since: str | None = None,
           title: str | None = None, structure: bool = True, equiv: dict[str, Any] | None = None,
           ref: str | None = None, trace: Any = None) -> dict[str, Any]:
    """Collect and write one report; returns the review.yaml content plus ``folder`` and ``html``. ``equiv``: the result
    of an equivalence check (equiv_service.check) to include. ``ref``: only the changes of that ECR (e.g. ECR0001);
    ``trace``: the project's trace settings (ECR links)."""
    from socrtl.services import trace_service as TR

    r = collect(project_root, db, changes_root, since, structure and not ref)
    r.trace = trace
    r.record = TR.change_record(changes_root, trace or TR.TraceSettings(), ref)
    if ref:
        only_ref(r, ref)
    r.equiv = equiv
    folder = write(r, out_root, title)
    return {**as_dict(r, title, folder), "html": (folder / "report.html").as_posix()}


def page(project_root: Path, db: Path, changes_root: Path | None, since: str | None = None,
         title: str | None = None, structure: bool = True, ref: str | None = None, trace: Any = None) -> tuple[str, dict[str, Any]]:
    """The change report page (the same report.html that ``report`` writes: summary, by ECR, change log, files and
    diffs, structure) built in memory: nothing is written. Returns (html, the report.yaml content). Used by the design
    dossier, so its change section is exactly the change report."""
    from socrtl.services import trace_service as TR

    r = collect(project_root, db, changes_root, since, structure and not ref)
    r.trace = trace
    r.record = TR.change_record(changes_root, trace or TR.TraceSettings(), ref)
    if ref:
        only_ref(r, ref)
    d = as_dict(r, title, None)
    return _html(r, title, d), d


def default_out(project_root: Path, reports_dir: Path | None = None) -> Path:
    return Path(reports_dir) if reports_dir else Path(project_root) / "reports" / "changes"


def page_of(folder: Path) -> Path:
    """The page of a report folder (report.html; review.html in reports written before 2026.12.17)."""
    folder = Path(folder)
    return folder / "report.html" if (folder / "report.html").is_file() or not (folder / "review.html").is_file() \
        else folder / "review.html"


def data_of(folder: Path) -> Path:
    folder = Path(folder)
    return folder / "report.yaml" if (folder / "report.yaml").is_file() or not (folder / "review.yaml").is_file() \
        else folder / "review.yaml"
