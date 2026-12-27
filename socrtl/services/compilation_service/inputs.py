"""Up-to-date check: did any compile input change since a snapshot was built?

Each compile records its inputs in the snapshot's ``build`` artifact: the project configuration hash (sources, defines,
include dirs, parameters, ... as resolved, so a changed filelist or ``${VAR}`` shows), the SoC Builder code and the compiler
versions, every file the compilers read (includes too) with its SHA-256 and, when it was not touched during the compile, its
size + modification time, and the folders those files / the include and library dirs are in (time + a hash of the names in
them: a new file there could shadow an `include` or a library module).

The check is exact: a file whose size and time are unchanged is taken as unchanged, any other is hashed again, and a folder
whose time changed is listed again. It never says "up to date" when a compile could give another snapshot; when unsure (no
record, an unreadable file) it says "changed". Stats and hashes run on a thread pool (a network share answers slowly but
in parallel).
"""

from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

THREADS = 16
MAX_LISTED = 200


@dataclass
class InputCheck:
    up_to_date: bool
    reason: str = ""                                   # why not (first reason found)
    changed: list[str] = field(default_factory=list)   # changed / deleted files, folders with new or removed files

    def as_dict(self) -> dict[str, Any]:
        return {"up_to_date": self.up_to_date, "reason": self.reason, "changed": self.changed[:MAX_LISTED],
                "changed_count": len(self.changed)}


def config_hash(project: Any) -> str:
    return hashlib.sha256(json.dumps(project.canonical_config(), sort_keys=True, default=str).encode()).hexdigest()


def _sha256(path: str) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _stat(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _names_hash(d: str) -> str | None:
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    return hashlib.sha256("\n".join(names).encode()).hexdigest()


def _dir_entry(d: str) -> list[Any]:
    st = _stat(d)
    return [d, st[1] if st else None, _names_hash(d)]


def record(model: Any, project: Any, started_ns: int) -> dict[str, Any]:
    """The inputs of ``model`` (just compiled from ``project``; the compile started at ``started_ns``, time.time_ns())."""
    paths = [f.path for f in model.files]
    with ThreadPoolExecutor(THREADS) as ex:
        stats = list(ex.map(_stat, paths))
        dirs = sorted({str(Path(p).parent.as_posix()) for p in paths}
                      | {Path(p).as_posix() for p in (*project.include_dirs, *project.library_dirs)})
        dir_entries = list(ex.map(_dir_entry, dirs))
    files = []
    for f, st in zip(model.files, stats):
        # a file written after the compile started may differ from what was compiled: no stat, so it is hashed next time
        files.append([f.path, f.sha256, list(st) if st and st[1] < started_ns else None])
    return {"root": Path(project.root_dir).as_posix(), "config": config_hash(project),
            "frontends": dict(model.compilation.frontends), "files": files, "dirs": dir_entries}


def check(rec: dict[str, Any] | None, project: Any, code: str, versions: dict[str, str]) -> InputCheck:
    """Compare a snapshot's ``build`` artifact ``rec`` with ``project`` as resolved now. ``code``: the running SoC Builder
    code fingerprint; ``versions``: the installed compilers' versions (name -> version) for the frontends ``rec`` used."""
    inputs = (rec or {}).get("inputs")
    if not inputs:
        return InputCheck(False, "no record of its inputs (built by an older SoC Builder)")
    if rec.get("code") != code:
        return InputCheck(False, "SoC Builder was updated since")
    if inputs.get("root") != Path(project.root_dir).as_posix():
        # the configuration hash is root-relative: a copy of the project elsewhere has the same one but other files
        return InputCheck(False, f"another project folder ({inputs.get('root')} -> {Path(project.root_dir).as_posix()})")
    if inputs["config"] != config_hash(project):
        return InputCheck(False, "the project configuration changed (sources, filelists, defines, include dirs, ...)")
    for fe, v in inputs["frontends"].items():
        if versions.get(fe) != v:
            return InputCheck(False, f"compiler {fe} changed ({v} -> {versions.get(fe)})")

    def file_changed(entry: list[Any]) -> str | None:
        path, sha, st = entry
        now = _stat(path)
        if now is None:
            return f"{path} (deleted or unreadable)"
        if st is not None and list(now) == list(st):
            return None
        return None if _sha256(path) == sha else path

    def dir_changed(entry: list[Any]) -> str | None:
        d, mtime, names = entry
        now = _stat(d)
        if now is not None and mtime is not None and now[1] == mtime:
            return None
        return None if names is not None and _names_hash(d) == names else f"{d}/ (files added or removed)"

    with ThreadPoolExecutor(THREADS) as ex:
        changed = [c for c in ex.map(file_changed, inputs["files"]) if c]
        changed += [c for c in ex.map(dir_changed, inputs["dirs"]) if c]
    if changed:
        return InputCheck(False, f"{len(changed)} input file(s) / folder(s) changed", changed)
    return InputCheck(True)


# ---------------------------------------------------------------------------------------------- compiler-run cache
# One compiler run (GHDL / slang) is reused when its request, the compiler / SoC Builder versions and every file it read
# (content) are unchanged, and no file appeared in or vanished from the folders involved. Editing only SystemVerilog then
# skips the VHDL runs of a mixed design, and the other way round. Entries live next to the database (<db>.fecache/).

CACHE_KEEP = 24


def run_key(frontend: str, version: str, code: str, request_json: str) -> str:
    return hashlib.sha256("\x1f".join((frontend, version, code, request_json)).encode()).hexdigest()


def cache_get(cache_dir: Path, key: str) -> dict[str, Any] | None:
    """The cached export (as JSON data) of run ``key``, if every file / folder it depended on is unchanged."""
    import gzip

    f = cache_dir / f"{key}.json.gz"
    if not f.is_file():
        return None
    try:
        with gzip.open(f, "rt", encoding="utf-8") as gz:
            entry = json.load(gz)
    except (OSError, ValueError, EOFError):
        return None

    def same_file(e: list[Any]) -> bool:
        path, sha, st = e
        now = _stat(path)
        if now is None:
            return False
        return (st is not None and list(now) == list(st)) or _sha256(path) == sha

    def same_dir(e: list[Any]) -> bool:
        d, mtime, names = e
        now = _stat(d)
        return (now is not None and mtime is not None and now[1] == mtime) or (names is not None and _names_hash(d) == names)

    with ThreadPoolExecutor(THREADS) as ex:
        if not all(ex.map(same_file, entry["files"])) or not all(ex.map(same_dir, entry["dirs"])):
            return None
    try:
        os.utime(f)   # recently used: kept by the pruning
    except OSError:
        pass
    return entry["export"]


def _stream_export_json(gz: Any, export: Any) -> None:
    """Stream a ``FrontendExport`` (Pydantic model) as JSON without materialising the whole dump in RAM."""
    fields = getattr(type(export), "model_fields", None)
    if not fields:
        json.dump(export.model_dump(mode="json") if hasattr(export, "model_dump") else export, gz)
        return
    gz.write("{")
    first_field = True
    for name in fields:
        if not first_field:
            gz.write(",")
        first_field = False
        gz.write(json.dumps(name))
        gz.write(":")
        val = getattr(export, name)
        if isinstance(val, (list, tuple)):
            gz.write("[")
            for i, item in enumerate(val):
                if i:
                    gz.write(",")
                if hasattr(item, "model_dump_json"):
                    gz.write(item.model_dump_json())
                else:
                    json.dump(item, gz)
            gz.write("]")
        elif hasattr(val, "model_dump_json"):
            gz.write(val.model_dump_json())
        else:
            json.dump(val, gz)
    gz.write("}")


def cache_put(cache_dir: Path, key: str, export: Any, extra_dirs: tuple[str, ...], started_ns: int) -> None:
    """Remember a SUCCESSFUL run (``export`` = FrontendExport). Best effort: a cache that cannot be written is skipped."""
    import gzip

    paths = [f.path for f in export.files]
    with ThreadPoolExecutor(THREADS) as ex:
        stats = list(ex.map(_stat, paths))
        dirs = sorted({Path(p).parent.as_posix() for p in paths} | {Path(d).as_posix() for d in extra_dirs})
        dir_entries = list(ex.map(_dir_entry, dirs))
    files = [[f.path, f.sha256, list(st) if st and st[1] < started_ns else None] for f, st in zip(export.files, stats)]
    tmp = cache_dir / f"{key}.tmp"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as gz:
            gz.write('{"files":')
            json.dump(files, gz)
            gz.write(',"dirs":')
            json.dump(dir_entries, gz)
            gz.write(',"export":')
            _stream_export_json(gz, export)
            gz.write("}")
        tmp.replace(cache_dir / f"{key}.json.gz")
        entries = sorted(cache_dir.glob("*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in entries[CACHE_KEEP:]:
            old.unlink(missing_ok=True)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
