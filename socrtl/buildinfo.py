"""Fingerprint of the code that builds a snapshot.

A snapshot id hashes its inputs; the tool's own code is one of them. The version string alone is not enough: a fix
shipped under the same version (an editable install picks up every change) must not reuse a snapshot built by the old
code, or the old results (findings, black boxes...) come back for byte-identical design files.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from pathlib import Path

_PKG = Path(__file__).resolve().parent
_SKIP = {"tests", "__pycache__", "static", "node_modules"}
_LOCK = threading.Lock()
_FP: list[str] = []


def code_fingerprint() -> str:
    """SHA-256 over every Python / SQL / JSON-schema file of the socrtl package that can change a compiled model
    (tests and the GUI bundle excluded). Computed once per process (a concurrent caller waits for that one)."""
    with _LOCK:
        if not _FP:
            _FP.append(_compute())
        return _FP[0]


def _cache_file() -> Path:
    if os.environ.get("SOCBUILDER_APP_HOME"):
        return Path(os.environ["SOCBUILDER_APP_HOME"]) / "code-fingerprint.json"
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "SoCBuilder" / "code-fingerprint.json"
    return Path.home() / ".cache" / "socbuilder" / "code-fingerprint.json"


def _compute() -> str:
    """Reading every source is slow on a network install (~10 s for 140 files on an SMB share); listing them with their
    size / modification time is not. The fingerprint is cached per user under that listing: the sources are read again
    only when one of them changed (an update, an edit)."""
    files: list[tuple[str, os.DirEntry[str]]] = []
    for d, dirs, _names in os.walk(_PKG):      # prune the skipped folders (tests/ holds large design corpora)
        dirs[:] = [x for x in dirs if x not in _SKIP and not x.startswith(".")]
        with os.scandir(d) as it:
            files += [(Path(e.path).relative_to(_PKG).as_posix(), e) for e in it
                      if e.name.endswith((".py", ".sql", ".json")) and e.is_file()]
    files.sort(key=lambda x: x[0])
    listing = hashlib.sha256("\n".join(f"{rel}\0{e.stat().st_size}\0{e.stat().st_mtime_ns}" for rel, e in files).encode()).hexdigest()
    cache, key = _cache_file(), _PKG.as_posix()
    try:
        known = json.loads(cache.read_text("utf-8"))
        if known.get(key, {}).get("listing") == listing:
            return str(known[key]["code"])
    except (OSError, ValueError, AttributeError, KeyError):
        known = {}
    h = hashlib.sha256()
    for rel, e in files:
        h.update(rel.encode() + b"\0" + hashlib.sha256(Path(e.path).read_bytes()).digest())
    code = h.hexdigest()[:16]
    try:
        known = known if isinstance(known, dict) else {}
        known[key] = {"listing": listing, "code": code}
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(known), encoding="utf-8")
        os.replace(tmp, cache)
    except OSError:
        pass                                   # a read-only home: computed again next time
    return code


def built_by_older(store, snapshot_id: str | None) -> bool:
    """Was this snapshot built by other (older) SoC Builder code than the running one? Every compile records its code
    fingerprint (artifact ``build``); a snapshot without one predates that record, so it is older too."""
    if not snapshot_id:
        return False
    rec = store.get_artifact("build", snapshot_id)
    return rec is None or rec.get("code") != code_fingerprint()
