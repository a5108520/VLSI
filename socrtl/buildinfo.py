"""Fingerprint of the code that builds a snapshot.

A snapshot id hashes its inputs; the tool's own code is one of them. The version string alone is not enough: a fix
shipped under the same version (an editable install picks up every change) must not reuse a snapshot built by the old
code, or the old results (findings, black boxes...) come back for byte-identical design files.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

_PKG = Path(__file__).resolve().parent
_SKIP = {"tests", "__pycache__", "static", "node_modules"}


@lru_cache(maxsize=1)
def code_fingerprint() -> str:
    """SHA-256 over every Python / SQL / JSON-schema file of the socrtl package that can change a compiled model
    (tests and the GUI bundle excluded). Computed once per process."""
    h = hashlib.sha256()
    for p in sorted(_PKG.rglob("*")):
        if p.suffix not in (".py", ".sql", ".json") or not p.is_file():
            continue
        rel = p.relative_to(_PKG)
        if _SKIP.intersection(rel.parts):
            continue
        h.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()[:16]
