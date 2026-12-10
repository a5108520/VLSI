"""Resolved project configuration. The Project Service owns this; it does no
HDL parsing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from socrtl.model.schema.enums import Language, SourceOrigin


class ProjectError(Exception):
    """Invalid or unusable project configuration (user error)."""


class MissingSourcesError(ProjectError):
    """Listed source files that do not exist (``missing``: absolute paths). They can be skipped with project.yaml
    ``blackbox.missing_files`` (the modules they define then become black boxes when listed in ``blackbox.modules``)."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__("source files not found:\n  - " + "\n  - ".join(missing))
        self.missing = list(missing)


class ResolvedSource(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: Path
    language: Language
    library: str = "work"
    origin: SourceOrigin = SourceOrigin.DIRECT_SOURCE


class ResolvedProject(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    top: str
    root_dir: Path
    manifest_path: Path
    manifest_sha256: str
    sources: tuple[ResolvedSource, ...]
    include_dirs: tuple[Path, ...] = ()
    defines: dict[str, str | None] = Field(default_factory=dict)
    parameters: dict[str, str] = Field(default_factory=dict)
    compiler: dict[str, Any] = Field(default_factory=dict)
    vhdl_libraries: dict[str, tuple[Path, ...]] = Field(default_factory=dict)
    interfaces: tuple[dict[str, Any], ...] = ()
    # IP manifests of this design: (path, sha256). Their interface declarations apply to the model,
    # so they are part of the snapshot input. Catalogs only feed add_ip/replace_ip (no model effect).
    ip_manifests: tuple[tuple[Path, str], ...] = ()
    ip_catalogs: tuple[Path, ...] = ()
    # library search (-y / -v / +libext+): modules that are instantiated but not defined are looked up here
    library_dirs: tuple[Path, ...] = ()
    library_files: tuple[Path, ...] = ()
    library_exts: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()  # e.g. simulator options of a filelist that were ignored; never part of the model
    blackbox_modules: tuple[str, ...] = ()        # project.yaml blackbox.modules
    skipped_files: tuple[Path, ...] = ()          # missing sources skipped by blackbox.missing_files

    def rel(self, p: Path) -> str:
        try:
            return p.resolve().relative_to(self.root_dir).as_posix()
        except ValueError:
            return p.resolve().as_posix()

    def languages(self) -> set[Language]:
        return {s.language for s in self.sources}

    def canonical_config(self) -> dict[str, Any]:
        """Root-relative, machine-independent view used for the snapshot input hash."""
        return {
            "name": self.name,
            "top": self.top,
            "sources": [
                {"path": self.rel(s.path), "language": s.language.value,
                 "library": s.library, "origin": s.origin.value}
                for s in self.sources
            ],
            "include_dirs": [self.rel(p) for p in self.include_dirs],
            "defines": dict(sorted(self.defines.items())),
            "parameters": dict(sorted(self.parameters.items())),
            "compiler": self.compiler,
            "interfaces": [dict(sorted(i.items())) for i in self.interfaces],
            "vhdl_libraries": {k: [self.rel(p) for p in v]
                               for k, v in sorted(self.vhdl_libraries.items())},
            **({"ip_manifests": [{"path": self.rel(p), "sha256": h} for p, h in self.ip_manifests]}
               if self.ip_manifests else {}),
            **({"library": {"dirs": [self.rel(p) for p in self.library_dirs],
                            "files": [self.rel(p) for p in self.library_files],
                            "exts": list(self.library_exts)}}
               if (self.library_dirs or self.library_files) else {}),
            **({"blackbox": {"modules": sorted(self.blackbox_modules),
                             "skipped_files": sorted(self.rel(p) for p in self.skipped_files)}}
               if (self.blackbox_modules or self.skipped_files) else {}),
        }
