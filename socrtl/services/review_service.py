"""Review reports: every change to the design's files since a baseline build, for DV and reviewers.

One report = one folder ``reports/review/all-changes_<what>_<YYYY-MM-DD_HHMM>/`` (next to project.yaml, or
``review.reports_dir`` of project.yaml, or ``out``)::

    README.txt      what this is, what to open first, the comparison, the files
    review.html     one self-contained page: summary, files, side-by-side / unified diffs, structural changes (print = PDF)
    changes.patch   unified diff baseline -> now (``git apply``); comment lines say where each change came from
    before/ after/  only the changed files (vimdiff, Beyond Compare, ``git diff --no-index before after``)
    review.yaml     the same, for scripts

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
    used = {r[0] for r in store.connection.execute("SELECT DISTINCT sha256 FROM source_files")}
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
    return {rel: (path, sha) for rel, path, sha in store.connection.execute(
        "SELECT rel_path, path, sha256 FROM source_files WHERE snapshot_id = ?", (sid,))}


def _pick_snapshot(store: Any, since: str | None) -> dict[str, Any]:
    rows = store.list_snapshots()
    if not rows:
        raise ReviewError("no snapshots in the database: build the design first")
    if not since:
        return {**rows[0], "why": "first build (baseline)"}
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
    return f"all-changes_{what}_{now.strftime('%Y-%m-%d_%H%M')}"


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

    (out / "review.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120),
                                     encoding="utf-8")
    (out / "review.html").write_text(_html(review, title, data), encoding="utf-8")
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
             "Open first:  review.html  (any browser, works offline; print it to get a PDF)",
             "Also:        changes.patch            unified diff (git apply / any diff viewer)",
             "             before/ and after/       only the changed files:",
             "                                      vimdiff before/<file> after/<file>",
             "                                      git diff --no-index before after",
             "             review.yaml              the same for scripts", "",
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
body{font:14px/1.45 system-ui,Segoe UI,sans-serif;margin:24px;color:#1d2330}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #d8dde6;padding-bottom:4px}
.muted{color:#5d6675}.tag{display:inline-block;border-radius:10px;padding:1px 8px;font-size:12px;margin-right:4px}
.soc{background:#e3f1e6;color:#1f6b33;border:1px solid #a9d3b4}.out{background:#fdeedd;color:#8a4b08;border:1px solid #f0c48f}
table.sum{border-collapse:collapse}table.sum td,table.sum th{padding:3px 10px;border-bottom:1px solid #eceff4;text-align:left}
.file{margin:18px 0 26px}.file h3{font:600 15px ui-monospace,Consolas,monospace;margin:0 0 6px}
.seg{margin:10px 0 4px;padding:6px 10px;border-left:4px solid #9aa3b2;background:#f6f7f9}
.seg.socbuilder{border-color:#3d9a57}.seg.outside{border-color:#e08a2c}
table.d{border-collapse:collapse;width:100%;font:12px/1.4 ui-monospace,Consolas,monospace;table-layout:fixed}
table.d td{padding:0 6px;vertical-align:top;white-space:pre-wrap;word-break:break-all}
col.nc{width:52px}table.d td.n{color:#8a93a3;text-align:right;user-select:none;background:#fafbfc}
td.del{background:#fde8e8}td.add{background:#e4f6e7}td.none{background:#f3f4f6}tr.hunk td{background:#eef2fa;color:#4a5a7a}
b.k{color:#2f4bb0;font-weight:600}i.c{color:#6b7a5b}
.uni{display:none}body.unified .uni{display:table}body.unified .side{display:none}
.bar{position:sticky;top:0;background:#fff;padding:6px 0;border-bottom:1px solid #eceff4;z-index:2}
button{font:inherit;padding:2px 10px}
.tag.ecr{background:#e8eefc;color:#2f4bb0;border-color:#b9c8ef;text-decoration:none;font-weight:600}
@media print{.bar{display:none}.file{page-break-before:always}body{margin:8mm}td.del,td.add{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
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


def _html(review: Review, title: str | None, d: dict[str, Any]) -> str:
    e = html.escape
    s = d["summary"]
    h = [f"<!doctype html><html><head><meta charset='utf-8'><title>{e(title or 'All changes')}</title>"
         f"<style>{_CSS}</style></head><body>",
         "<div class='bar'><button onclick=\"document.body.classList.remove('unified')\">side by side</button> "
         "<button onclick=\"document.body.classList.add('unified')\">unified</button> "
         "<button onclick='window.print()'>print / PDF</button></div>",
         f"<h1>{e(title or 'All changes')}</h1>",
         f"<div class='muted'>SoC Builder {e(socrtl.__version__)} &middot; {e(local_time(review.created))} &middot; "
         f"{e(review.project.as_posix())}</div>",
         f"<p>From snapshot <code>{e(review.baseline['snapshot_id'])}</code> ({e(str(review.baseline.get('why')))}, "
         f"built {e(local_time(review.baseline['created_at']))}) to the files on disk now. "
         f"<b>{s['files']}</b> file(s): {s['by_socbuilder']} with changes <span class='tag soc'>by SoC Builder</span>"
         f", {s['outside_socbuilder']} with changes <span class='tag out'>outside SoC Builder</span> "
         f"(+{s['added_lines']} &minus;{s['removed_lines']} lines).</p>",
         "<p class='muted small'><span class='tag soc'>by SoC Builder</span> an applied change set, validated by "
         "recompiling the design (or applied with a recorded override). <span class='tag out'>outside SoC Builder</span> "
         "another editor, a script or a new delivery: not validated by SoC Builder.</p>",
         "<h2>Files</h2><table class='sum'><tr><th>File</th><th>Status</th><th>Lines</th><th>Changes</th></tr>"]
    for i, f in enumerate(d["files"]):
        tags = "".join(f"<span class='tag {'soc' if c['by'] == 'SoC Builder' else 'out'}'>"
                       f"{'by SoC Builder' if c['by'] == 'SoC Builder' else 'outside SoC Builder'}</span>"
                       for c in {c["by"]: c for c in f["changes"]}.values())
        h.append(f"<tr><td><a href='#f{i}'><code>{e(f['path'])}</code></a></td><td>{e(f['status'])}</td>"
                 f"<td>+{f['added']} &minus;{f['removed']}</td><td>{tags}</td></tr>")
    h.append("</table>")
    if d["by_ref"]:
        h.append("<h2>By request (ECR)</h2><table class='sum'><tr><th>Request</th><th>Change sets</th><th>Files</th>"
                 "<th>Reason (no ECR)</th></tr>")
        for g in d["by_ref"]:
            from socrtl.services.trace_service import label

            k = e(label(g["ref"]))
            k = f"<a href='{e(g['link'])}' title='{e(g['ref'])}'>{k}</a>" if g.get("link") else (
                f"<span class='tag out'>{k}</span>" if g["ref"].startswith(("(", "outside")) else f"<b>{k}</b>")
            h.append(f"<tr><td>{k}</td><td>{len(g['change_sets'])}</td><td>"
                     + "<br>".join(f"<code>{e(f)}</code>" for f in g["files"]) + f"</td><td>{e('; '.join(g['reasons']))}</td></tr>")
        h.append("</table>")
    if not d["files"]:
        h.append("<p>No file differs from the snapshot.</p>")
    for i, fc in enumerate(review.files):
        add, rem = fc.counts()
        h.append(f"<div class='file' id='f{i}'><h3>{e(fc.rel)}</h3><div class='muted'>{e(fc.status)}, +{add} &minus;{rem}"
                 + ("" if fc.before_known else " &middot; no earlier copy: the whole current text is shown") + "</div>")
        for seg in fc.segments:
            cls = "soc" if seg.by == "socbuilder" else "out"
            h.append(f"<div class='seg {seg.by}'><span class='tag {cls}'>"
                     f"{'by SoC Builder' if seg.by == 'socbuilder' else 'outside SoC Builder'}</span>"
                     + (_ecr_html(review, seg) if seg.by == "socbuilder" else "") + f"{e(seg.what)}"
                     + (f" <span class='muted'>&middot; changes/{e(seg.change_set)} &middot; "
                        f"{'validated' if seg.validated else 'override, not validated'}"
                        + (f" &middot; {e(local_time(seg.when))}" if seg.when else "") + "</span>"
                        if seg.by == "socbuilder" else "")
                     + "</div>")
            side, uni, _n = _side(seg.before if seg.before_known else None, seg.after)
            h.append("<table class='d side'><colgroup><col class='nc'><col><col class='nc'><col></colgroup>"
                     f"{side}</table><table class='d uni'><colgroup><col class='nc'><col class='nc'><col></colgroup>"
                     f"{uni}</table>")
        h.append("</div>")
    if review.structure:
        st = review.structure
        h.append("<h2>Design structure: baseline build &rarr; last build</h2><p class='muted'>From the compiled designs "
                 "(edits made after the last build are not in it yet).</p>")
        for key, items in st.items():
            if items:
                h.append(f"<details open><summary><b>{e(key.replace('_', ' '))}</b> ({len(items)})</summary><ul>"
                         + "".join(f"<li><code>{e(x)}</code></li>" for x in items[:300])
                         + (f"<li>... {len(items) - 300} more (review.yaml)</li>" if len(items) > 300 else "")
                         + "</ul></details>")
    if review.equiv:
        eq = review.equiv
        cls = {"EQUIVALENT": "soc", "NOT PROVEN": "out", "INTERFACE CHANGED": "out", "NOT CHECKED": "out"}
        h.append(f"<h2>Equivalence of the changed modules</h2><p class='muted'>Scope {e(eq['scope'])}: each changed module "
                 "compared before / now on its own, its sub-instances as black boxes (Yosys equiv_make / equiv_induct). "
                 f"Details and logs: <code>{e(eq['folder'])}</code></p><table class='sum'><tr><th>Module</th><th>Result</th>"
                 "<th>Why / what differs</th></tr>")
        for m in eq["modules"]:
            what = "; ".join([m["reason"]] * bool(m["reason"]) + m["differences"][:8])
            h.append(f"<tr><td><code>{e(m['module'])}</code>" + (f" <span class='muted'>{e(str(m['params']))}</span>"
                     if m["params"] else "") + f"</td><td><span class='tag {cls.get(m['verdict'], 'out')}'>"
                     f"{e(m['verdict'])}</span></td><td>{e(what)}</td></tr>")
        h.append("</table>")
    if review.notes:
        h.append("<h2>Notes</h2><ul>" + "".join(f"<li>{e(n)}</li>" for n in review.notes) + "</ul>")
    h.append("</body></html>")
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
    r = collect(project_root, db, changes_root, since, structure and not ref)
    r.trace = trace
    if ref:
        only_ref(r, ref)
    r.equiv = equiv
    folder = write(r, out_root, title)
    return {**as_dict(r, title, folder), "html": (folder / "review.html").as_posix()}


def default_out(project_root: Path, reports_dir: Path | None = None) -> Path:
    return Path(reports_dir) if reports_dir else Path(project_root) / "reports" / "review"
