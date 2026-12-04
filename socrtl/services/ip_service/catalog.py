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
