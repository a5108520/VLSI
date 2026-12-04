"""BuildGraph: the EFFECTIVE compilation configuration of a project, as data.

    project.yaml  ->  soc.f -> common.f
                           -> cluster.f -> gpu.f, dma.f
                           -> soc_top.sv

Everything is syntax-preserving where it matters (comments, blank lines, variables, ordering are kept in
``ManifestEntry``), and every path is kept three ways (``BuildPath``: raw / logical / resolved) so output can
stay reusable (``${GPU_ROOT}/rtl/x.sv``) instead of machine specific.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _B(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False)


class ManifestFormat(StrEnum):
    VERILOG_F = "VERILOG_F"
    YAML_PROJECT = "YAML_PROJECT"
    # later adapters: TCL, CSH, CMAKE, FUSESOC, BAZEL, CUSTOM


class Ownership(StrEnum):
    PROJECT = "PROJECT"
    IP_OWNED = "IP_OWNED"
    VENDOR = "VENDOR"
    GENERATED = "GENERATED"
    EXTERNAL = "EXTERNAL"


class Editability(StrEnum):
    WRITABLE = "WRITABLE"
    READ_ONLY = "READ_ONLY"
    GENERATED_ONLY = "GENERATED_ONLY"
    UNKNOWN = "UNKNOWN"


class EntryKind(StrEnum):
    SOURCE = "SOURCE"
    NESTED_FILELIST = "NESTED_FILELIST"
    INCLUDE_DIR = "INCLUDE_DIR"
    DEFINE = "DEFINE"
    LIBRARY = "LIBRARY"
    OPTION = "OPTION"
    CONDITIONAL = "CONDITIONAL"
    COMMENT = "COMMENT"
    BLANK = "BLANK"
    UNKNOWN = "UNKNOWN"


class DependencyKind(StrEnum):
    INSTANTIATES = "INSTANTIATES"
    IMPORTS_PACKAGE = "IMPORTS_PACKAGE"
    USES_INTERFACE = "USES_INTERFACE"
    INCLUDES_HEADER = "INCLUDES_HEADER"
    BINDS = "BINDS"  # a bind file -> the file of its target module (and of the bound checker)
    VHDL_LIBRARY = "VHDL_LIBRARY"  # NOT PRODUCED yet
    VHDL_ENTITY = "VHDL_ENTITY"  # NOT PRODUCED yet
    VHDL_PACKAGE = "VHDL_PACKAGE"  # NOT PRODUCED yet
    MACRO_DEPENDENCY = "MACRO_DEPENDENCY"  # NOT PRODUCED yet
    TYPE_DEPENDENCY = "TYPE_DEPENDENCY"  # NOT PRODUCED yet
    CONFIGURATION_DEPENDENCY = "CONFIGURATION_DEPENDENCY"  # NOT PRODUCED yet


class BuildPath(_B):
    raw: str  # exactly as written (variables unexpanded)
    logical: str  # reusable form: raw if it uses variables, else relative to the project root
    resolved: str  # absolute, posix
    variables: dict[str, str] = Field(default_factory=dict)  # name -> value used to resolve it


class SourceRegion(_B):
    line: int
    col_start: int
    col_end: int


class ManifestEntry(_B):
    entry_id: str
    manifest_id: str
    kind: EntryKind
    raw_text: str
    source_region: SourceRegion | None = None
    active: bool = True
    condition_id: str | None = None
    resolved_value: str | None = None  # path / dir / NAME=value / library
    path: BuildPath | None = None  # SOURCE / NESTED_FILELIST / INCLUDE_DIR
    library: str | None = None  # library active for a SOURCE (-makelib / -work / group library)


class BuildManifest(_B):
    manifest_id: str
    path: BuildPath
    format: ManifestFormat
    content_hash: str
    ownership: Ownership
    editability: Editability
    entries: list[ManifestEntry] = Field(default_factory=list)
    parent_manifest_ids: list[str] = Field(default_factory=list)


class BuildSource(_B):
    source_id: str  # == the snapshot's file id when the file is in the snapshot
    path: BuildPath
    role: str = "source"  # source | header
    language: str | None = None
    library: str = "work"
    owning_manifest_id: str | None = None
    content_hash: str | None = None
    ownership: Ownership
    editability: Editability
    order_index: int = -1  # compile order of a source (-1 for headers)
    conditions: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)  # manifest chain, entry id, origin
    defines: list[str] = Field(default_factory=list)  # modules / interfaces / packages the file defines


class BuildDependency(_B):
    dependency_id: str
    source_id: str  # the file that needs ...
    target_id: str  # ... this file
    kind: DependencyKind
    evidence: str


class BuildGraph(_B):
    build_graph_id: str
    snapshot_id: str
    project_name: str
    top: str
    root_dir: str
    sources: list[BuildSource] = Field(default_factory=list)
    manifests: list[BuildManifest] = Field(default_factory=list)
    include_dirs: list[BuildPath] = Field(default_factory=list)
    defines: dict[str, str | None] = Field(default_factory=dict)
    libraries: dict[str, list[str]] = Field(default_factory=dict)  # library -> source ids (compile order)
    library_dirs: list[BuildPath] = Field(default_factory=list)  # -y
    parameters: dict[str, str] = Field(default_factory=dict)
    language_config: dict[str, Any] = Field(default_factory=dict)
    environment_variables: dict[str, str] = Field(default_factory=dict)
    dependencies: list[BuildDependency] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)  # e.g. includes nobody could resolve
    notes: list[str] = Field(default_factory=list)  # ignored simulator options, unsupported constructs
    configuration_hash: str = ""

    def source(self, source_id: str) -> BuildSource:
        for s in self.sources:
            if s.source_id == source_id:
                return s
        raise KeyError(source_id)
