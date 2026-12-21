"""Data model of selection -> closure -> filelist / export plans.

    CompilationSnapshot + BuildGraph + DesignSelection
            -> ClosureResolver -> CompilationClosure
                   -> FilelistPlanner -> FilelistPlan -> serializers
                   -> ExportPlanner   -> ExportPlan   -> Materializer -> Validator -> output tree
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------------------------- selection
class SelectionKind(StrEnum):
    INSTANCE = "INSTANCE"
    DEFINITION = "DEFINITION"
    ENDPOINT = "ENDPOINT"  # NOT IMPLEMENTED
    INTERFACE = "INTERFACE"  # NOT IMPLEMENTED
    SELECTION_SET = "SELECTION_SET"  # NOT IMPLEMENTED (selection sets are not built yet)
    ENTIRE_DESIGN = "ENTIRE_DESIGN"
    CHANGED_OBJECTS = "CHANGED_OBJECTS"


class DesignSelection(_M):
    selection_id: str
    snapshot_id: str
    name: str
    query: str | None = None
    object_ids: list[str] = Field(default_factory=list)  # instance ids (or definition ids for DEFINITION)
    object_paths: list[str] = Field(default_factory=list)  # their hierarchical paths / definition names
    source_template_ids: list[str] = Field(default_factory=list)  # definition ids (generate-template mapping is not built yet)
    selection_kind: SelectionKind


# --------------------------------------------------------------------------------------- closure
class ClosureMode(StrEnum):
    DEFINITION = "DEFINITION"
    ELABORATED = "ELABORATED"
    COMPILATION = "COMPILATION"
    STANDALONE = "STANDALONE"


class InclusionReason(StrEnum):
    SELECTED = "SELECTED"
    INSTANTIATED = "INSTANTIATED"
    PACKAGE_REQUIRED = "PACKAGE_REQUIRED"
    INTERFACE_REQUIRED = "INTERFACE_REQUIRED"
    INCLUDE_REQUIRED = "INCLUDE_REQUIRED"
    VHDL_LIBRARY_REQUIRED = "VHDL_LIBRARY_REQUIRED"
    BIND_REQUIRED = "BIND_REQUIRED"
    GENERATED_WRAPPER = "GENERATED_WRAPPER"
    TRANSITIVE_DEPENDENCY = "TRANSITIVE_DEPENDENCY"


class UnresolvedReason(StrEnum):
    MISSING_DEFINITION = "MISSING_DEFINITION"
    MISSING_PACKAGE = "MISSING_PACKAGE"
    MISSING_HEADER = "MISSING_HEADER"
    UNRESOLVED_MACRO = "UNRESOLVED_MACRO"
    UNKNOWN_LIBRARY = "UNKNOWN_LIBRARY"
    UNSUPPORTED_LANGUAGE_BOUNDARY = "UNSUPPORTED_LANGUAGE_BOUNDARY"
    CONDITIONAL_DEPENDENCY = "CONDITIONAL_DEPENDENCY"
    VENDOR_SOURCE_UNAVAILABLE = "VENDOR_SOURCE_UNAVAILABLE"
    AMBIGUOUS_BIND = "AMBIGUOUS_BIND"


class UnresolvedDependency(_M):
    reason: UnresolvedReason
    name: str
    needed_by: str  # source id or object path
    detail: str = ""


class ClosureSource(_M):
    source_id: str
    reason: InclusionReason
    chain: list[str]  # human-readable explanation, root first
    depends_on: list[str] = Field(default_factory=list)  # source ids this one needs


class CompilationClosure(_M):
    closure_id: str
    snapshot_id: str
    selection_id: str
    mode: ClosureMode
    root_objects: list[str]  # instance paths / definition names
    definitions: list[str] = Field(default_factory=list)  # elaborated definitions that take part
    sources: list[ClosureSource] = Field(default_factory=list)  # RTL sources in the project's compile order
    packages: list[str] = Field(default_factory=list)  # source ids that are packages
    interfaces: list[str] = Field(default_factory=list)  # source ids that define interfaces
    headers: list[ClosureSource] = Field(default_factory=list)
    include_dirs: list[str] = Field(default_factory=list)  # logical paths
    defines: dict[str, str | None] = Field(default_factory=dict)
    libraries: dict[str, list[str]] = Field(default_factory=dict)
    blackboxes: list[str] = Field(default_factory=list)
    unresolved: list[UnresolvedDependency] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    compilation_units: int = 0
    configuration_hash: str = ""


# ---------------------------------------------------------------------------------------- filelist
class TopStrategy(StrEnum):
    EXISTING_COMMON_PARENT = "EXISTING_COMMON_PARENT"
    GENERATED_WRAPPER = "GENERATED_WRAPPER"
    NO_TOP = "NO_TOP"


class PathStyle(StrEnum):
    RELATIVE = "RELATIVE"  # relative to the file that is written (portable)
    LOGICAL = "LOGICAL"  # keep ${VARIABLE}/... exactly as the project wrote it
    ABSOLUTE = "ABSOLUTE"
    VARIABLE = "VARIABLE"  # ${NAME}/rest for the project.yaml env: variable that contains the file (FilelistRequest.variables); relative where none does


class BoundaryAction(StrEnum):
    EXPOSE_AS_PORT = "EXPOSE_AS_PORT"
    KEEP_INTERFACE = "KEEP_INTERFACE"  # NOT IMPLEMENTED
    EXPLICIT_TIE = "EXPLICIT_TIE"
    BLACKBOX_BOUNDARY = "BLACKBOX_BOUNDARY"  # NOT IMPLEMENTED
    EXCLUDE = "EXCLUDE"


class BoundaryItem(_M):
    """One connection that crosses the cut around the selected instances."""

    net: str  # net / port name in the parent scope
    direction: str  # INTERNAL | INBOUND | OUTBOUND | BIDIRECTIONAL
    width: int
    pins: list[str]  # instance pins on the net (paths)
    external_users: list[str] = Field(default_factory=list)  # parent-scope objects that also use the net
    port_name: str | None = None
    action: BoundaryAction = BoundaryAction.EXPOSE_AS_PORT
    tie_value: str | None = None
    kind: str = "signal"  # clock | reset | interrupt | dft | interface | signal


class FilelistRequest(_M):
    request_id: str = ""
    snapshot_id: str = ""
    selection_id: str = ""
    closure_mode: ClosureMode = ClosureMode.COMPILATION
    output_format: str = "F_FILELIST"
    output_path: str | None = None
    top_strategy: TopStrategy = TopStrategy.EXISTING_COMMON_PARENT
    include_headers: bool = True
    include_packages: bool = True
    include_interfaces: bool = True
    include_defines: bool = True
    include_verification_binds: bool = False
    path_style: PathStyle = PathStyle.RELATIVE
    variables: dict[str, str] = Field(default_factory=dict)  # VARIABLE style: name -> absolute folder (project.yaml env:)
    deduplicate: bool = True
    wrapper_name: str | None = None
    boundary_actions: dict[str, dict[str, str]] = Field(default_factory=dict)  # net -> {action, tie, port}
    boundary_reviewed: bool = False


class CompilationUnit(_M):
    unit_id: str
    order: int
    source_id: str
    language: str | None = None
    library: str = "work"
    dependency_ids: list[str] = Field(default_factory=list)
    inclusion_reason: InclusionReason
    path: str = ""  # logical path as the project wrote it
    generated: bool = False


class GeneratedSource(_M):
    generated_id: str
    kind: str  # SUBSYSTEM_WRAPPER | RESTRUCTURED_MODULE | BLACKBOX | PORT_PROMOTION_WRAPPER | ADAPTER
    module: str
    rel_path: str  # where it goes in the output tree
    content: str
    content_hash: str
    semantic_object_ids: list[str] = Field(default_factory=list)


class FilelistPlan(_M):
    plan_id: str
    request: FilelistRequest
    closure_id: str
    effective_top: str | None
    generated_wrapper: GeneratedSource | None = None
    boundary: list[BoundaryItem] = Field(default_factory=list)
    compilation_units: list[CompilationUnit] = Field(default_factory=list)
    include_dirs: list[str] = Field(default_factory=list)
    defines: dict[str, str | None] = Field(default_factory=dict)
    libraries: dict[str, list[str]] = Field(default_factory=dict)
    environment_requirements: dict[str, str] = Field(default_factory=dict)
    parameters: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    reproducibility_hash: str = ""
    status: str = "READY"  # READY | READY_WITH_WARNINGS | BLOCKED


# ------------------------------------------------------------------------------------------- export
class ExportMode(StrEnum):
    CHANGED = "CHANGED"
    SELECTION = "SELECTION"
    STANDALONE = "STANDALONE"
    FULL = "FULL"


class Materialization(StrEnum):
    COPY = "COPY"
    SYMLINK = "SYMLINK"
    HYBRID = "HYBRID"
    LINK = "LINK"  # copy only what differs from the baseline (M / A); the filelist points to the ORIGINAL path of the rest


class ExportItemKind(StrEnum):
    RTL = "RTL"
    HEADER = "HEADER"
    FILELIST = "FILELIST"
    MANIFEST = "MANIFEST"
    GENERATED_WRAPPER = "GENERATED_WRAPPER"
    BLACKBOX_STUB = "BLACKBOX_STUB"
    LOCKFILE = "LOCKFILE"
    PATCH = "PATCH"
    METADATA = "METADATA"


class ExportAction(StrEnum):
    COPY = "COPY"
    SYMLINK = "SYMLINK"
    GENERATE = "GENERATE"
    PATCH = "PATCH"
    SKIP = "SKIP"


class ExportProvenance(_M):
    original_snapshot_id: str
    original_source_id: str | None = None
    original_path: str | None = None
    original_hash: str | None = None
    source_template_id: str | None = None
    semantic_object_ids: list[str] = Field(default_factory=list)
    transformation_plan_id: str | None = None


class ExportItem(_M):
    export_item_id: str
    kind: ExportItemKind
    source_path: str | None = None
    output_path: str  # relative to the output directory
    action: ExportAction
    source_hash: str | None = None
    expected_output_hash: str | None = None
    source_id: str | None = None
    reason: str = ""
    ownership: str | None = None
    provenance: ExportProvenance | None = None
    status: str | None = None  # vs the baseline: O original / M modified / A new (None: no baseline, or a generated file)


class ExportRequest(_M):
    export_id: str = ""
    snapshot_id: str = ""
    selection_id: str | None = None
    mode: ExportMode = ExportMode.SELECTION
    output_directory: str = ""
    materialization: Materialization = Materialization.COPY
    closure_mode: ClosureMode | None = None  # default: STANDALONE for STANDALONE, COMPILATION otherwise
    generate_filelist: bool = True
    generate_manifest: bool = True
    generate_lockfile: bool = True
    preserve_directory_structure: bool = True
    include_headers: bool = True
    include_vendor_sources: bool = True
    include_verification: bool = False
    wrapper_strategy: TopStrategy = TopStrategy.GENERATED_WRAPPER
    wrapper_name: str | None = None
    overwrite_policy: str = "FAIL"  # FAIL | REPLACE
    baseline_snapshot_id: str | None = None  # CHANGED mode
    baseline_directory: str | None = None  # CHANGED mode: the baseline TREE (for the patch)
    boundary_actions: dict[str, dict[str, str]] = Field(default_factory=dict)
    boundary_reviewed: bool = False
    include_patch: bool = True
    include_provenance: bool = True


class ExportPlan(_M):
    export_id: str
    request: ExportRequest
    base_snapshot_id: str
    selection: DesignSelection | None = None
    closure_id: str | None = None
    items: list[ExportItem] = Field(default_factory=list)
    generated_sources: list[GeneratedSource] = Field(default_factory=list)
    generated_filelists: list[str] = Field(default_factory=list)
    boundary: list[BoundaryItem] = Field(default_factory=list)
    effective_top: str | None = None
    warnings: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    estimated_copy_bytes: int = 0
    estimated_symlink_count: int = 0
    estimated_file_count: int = 0
    reproducibility_hash: str = ""
    status: str = "PLANNING"  # PLANNING READY READY_WITH_WARNINGS BLOCKED MATERIALIZING VALIDATING COMPLETE FAILED
    standalone: bool = False  # claimed only after validation passes


class ExportValidation(_M):
    export_id: str
    all_files_present: bool = False
    hashes_match: bool = False
    filelist_valid: bool | None = None
    compile_status: str = "NOT_RUN"
    elaborate_status: str = "NOT_RUN"
    selected_hierarchy_preserved: bool | None = None
    unresolved_dependencies: int = 0
    configuration_hash: str | None = None
    diagnostics: list[str] = Field(default_factory=list)
    passed: bool = False
    detail: dict[str, Any] = Field(default_factory=dict)
