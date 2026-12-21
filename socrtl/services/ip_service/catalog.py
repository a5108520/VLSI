"""IP catalog: every ``ip.yaml`` below one or more directories, indexed by name and version.

A broken manifest never hides the good ones: it is recorded in ``problems`` (with its path and
reason) and skipped. Two manifests claiming the same ``name@version`` are a problem too: the
first one (in sorted path order) wins, deterministically, and the other is reported.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path

from .manifest import MANIFEST_NAMES, IPError, LoadedManifest, load_manifest, version_key, version_matches


@dataclass(frozen=True)
class CatalogProblem:
    path: str
    message: str


_SCAN_CACHE: dict[tuple[str, ...], tuple[tuple, tuple, "IPCatalog"]] = {}


def _stamp(p: Path) -> tuple[int, int] | None:
    try:
        st = p.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _listed_files(cat: "IPCatalog") -> tuple:
    """(path, stamp) of every file the catalog's manifests list: a file added / removed / edited invalidates the cache."""
    return tuple((str(lm.root / f), _stamp(lm.root / f)) for lm in cat.list() for f in lm.manifest.files)


@dataclass
class IPCatalog:
    entries: dict[str, dict[str, LoadedManifest]] = field(default_factory=dict)
    problems: list[CatalogProblem] = field(default_factory=list)
    roots: list[Path] = field(default_factory=list)

    # ------------------------------------------------------------------ build
    @classmethod
    def scan(cls, roots: list[Path | str]) -> IPCatalog:
        cat = cls(roots=[Path(r).resolve() for r in roots])
        for r in cat.roots:
            if not r.is_dir():
                cat.problems.append(CatalogProblem(str(r), "catalog directory does not exist"))
                continue
            found = sorted({p for n in MANIFEST_NAMES for p in r.rglob(n)}, key=lambda p: p.as_posix())
            for p in found:
                cat.add(p)
        return cat

    @classmethod
    def scan_cached(cls, roots: list[Path | str]) -> IPCatalog:
        """``scan`` that reuses the last result while nothing it read has changed: the manifests found (path, mtime, size)
        and every file they list. The directory walk is still done each time (it is what notices a new / removed IP); the
        manifest parsing is not. A catalog with problems is never cached (what a broken manifest lists is unknown).
        The result is shared: read it, do not ``add`` to it (use ``scan``)."""
        key = tuple(str(Path(r).resolve()) for r in roots)
        paths: list[Path] = []
        for r in key:
            rp = Path(r)
            if rp.is_dir():
                paths.extend(sorted({p for n in MANIFEST_NAMES for p in rp.rglob(n)}, key=lambda p: p.as_posix()))
        manifests = tuple((str(p), _stamp(p)) for p in paths)
        hit = _SCAN_CACHE.get(key)
        if hit is not None and hit[0] == manifests and hit[1] == _listed_files(hit[2]):
            return hit[2]
        cat = cls.scan(roots)
        if cat.problems:
            _SCAN_CACHE.pop(key, None)
        else:
            _SCAN_CACHE[key] = (manifests, _listed_files(cat), cat)
        return cat

    def add(self, path: Path) -> LoadedManifest | None:
        try:
            lm = load_manifest(path)
        except IPError as exc:
            self.problems.append(CatalogProblem(str(path), str(exc)))
            return None
        m = lm.manifest
        have = self.entries.setdefault(m.ip.name, {})
        if m.ip.version in have:
            self.problems.append(CatalogProblem(
                str(path), f"duplicate {m.key}: already provided by {have[m.ip.version].path}"))
            return None
        have[m.ip.version] = lm
        return lm

    # ------------------------------------------------------------------ query
    def names(self) -> list[str]:
        return sorted(self.entries)

    def versions(self, name: str) -> list[str]:
        """Newest first."""
        return sorted(self.entries.get(name, {}), key=version_key, reverse=True)

    def list(self) -> list[LoadedManifest]:
        return [self.entries[n][v] for n in self.names() for v in self.versions(n)]

    def get(self, name: str, version: str | None = None) -> LoadedManifest:
        """``version`` is None/'latest' (newest release; pre-releases only if nothing else),
        an exact version, a wildcard (``1.x``) or a bound (``>=1.0.0``)."""
        if name not in self.entries:
            close = difflib.get_close_matches(name, self.names(), n=3, cutoff=0.6)
            raise IPError(f"unknown IP '{name}'." + (f" Did you mean: {', '.join(close)}?" if close else
                                                    f" Known: {', '.join(self.names()) or '(catalog is empty)'}"))
        spec = version or "latest"
        ok = [v for v in self.versions(name) if version_matches(spec, v)]
        if not ok:
            raise IPError(f"IP '{name}' has no version matching '{spec}'. Available: {', '.join(self.versions(name))}")
        releases = [v for v in ok if "-" not in v]
        return self.entries[name][(releases or ok)[0]]

    def by_module(self, module: str) -> list[LoadedManifest]:
        return [lm for lm in self.list() if lm.manifest.module == module]

    def search(self, text: str) -> list[LoadedManifest]:
        t = text.lower()
        out = []
        for lm in self.list():
            m = lm.manifest
            hay = " ".join([m.ip.name, m.module, m.ip.vendor or "", m.ip.description,
                            *(i.protocol or i.kind for i in m.interfaces)]).lower()
            if t in hay:
                out.append(lm)
        return out
