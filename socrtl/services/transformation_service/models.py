"""Transformation data model: semantic operations, plan, validation result.

The *semantic operation* is primary; the text edits and the patch are merely its generated
implementation. A plan is fully reproducible from its operations + base snapshot
(``change-plan.json`` records both, and ``replay`` re-derives the edits to prove it).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from socrtl.source.patch_engine import FileCreate, TextEdit

IDENT = r"^[A-Za-z_][A-Za-z0-9_$]*$"
ABSENT = "absent"  # original hash of a file the plan creates


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddPort(_Op):
    operation: Literal["add_port"] = "add_port"
    module: str
    name: str = Field(pattern=IDENT)
    direction: Literal["input", "output", "inout"]
    type: str = "logic"
    width: int = Field(default=1, ge=1)


class RemovePort(_Op):
    operation: Literal["remove_port"] = "remove_port"
    module: str
    name: str = Field(pattern=IDENT)


class AddSignal(_Op):
    operation: Literal["add_signal"] = "add_signal"
    module: str
    name: str = Field(pattern=IDENT)
    type: str = "logic"
    width: int = Field(default=1, ge=1)


class RemoveSignal(_Op):
    operation: Literal["remove_signal"] = "remove_signal"
    module: str
    name: str = Field(pattern=IDENT)


class RenameLocalSignal(_Op):
    operation: Literal["rename_local_signal"] = "rename_local_signal"
    module: str
    old_name: str = Field(pattern=IDENT)
    new_name: str = Field(pattern=IDENT)


class Connect(_Op):
    """Bind ``destination`` (an instance port, e.g. ``soc_top.u_gpu.scan_mode``) to ``source``
    (an endpoint path, optionally with ``bits`` 'msb:lsb', or a constant like ``1'b0``)."""

    operation: Literal["connect"] = "connect"
    source: str
    destination: str
    bits: str | None = None
    allow_width_mismatch: bool = False
    strategy: Literal["SAME_SCOPE", "PROMOTE_THROUGH_PORTS"] = "SAME_SCOPE"
    # PROMOTE_THROUGH_PORTS: name of the new ports/wire created along the route
    # (default: the source name, or `<instance>_<source>` when the signal has to leave its module)
    promoted_name: str | None = Field(default=None, pattern=IDENT)
    # PROMOTE_THROUGH_PORTS through a module that has OTHER instances off the route: the new input port appears on all of
    # them; this constant (e.g. 1'b0) is what they are bound to. Without it such a route is refused (nothing is guessed).
    shared_tie: str | None = None
    # PROMOTE_THROUGH_PORTS onto a port that is ALREADY connected: replace its binding (the old net keeps its other users)
    replace_existing: bool = False


class Reconnect(_Op):
    """Like connect, but the port may already be connected (its current binding is replaced)."""

    operation: Literal["reconnect"] = "reconnect"
    source: str
    destination: str
    bits: str | None = None
    allow_width_mismatch: bool = False


class BulkConnect(_Op):
    """Bind MANY instance ports to ONE source in a single atomic plan. Destinations may be anywhere in the hierarchy
    (``strategy`` PROMOTE_THROUGH_PORTS builds each shared route once) and may be the elaborated copies of ONE shared
    generate/array statement: such a template is edited once, and only if the destinations cover EVERY instance that
    shares it (a partial selection is refused, never broadened)."""

    operation: Literal["bulk_connect"] = "bulk_connect"
    destinations: list[str] = Field(default_factory=list)
    select: str | None = None  # a Pattern Search query: resolved on the CURRENT design each time it is planned (replaces the list)
    source: str
    bits: str | None = None
    mode: Literal["connect", "reconnect"] = "connect"
    allow_width_mismatch: bool = False
    strategy: Literal["SAME_SCOPE", "PROMOTE_THROUGH_PORTS"] = "SAME_SCOPE"
    promoted_name: str | None = Field(default=None, pattern=IDENT)
    # copies of a shared generate statement: "none" = the same source for all; "bit" = copy k <- source[k];
    # "slice" = copy k <- source[k*W +: W] (W = slice_width or the port width). ``genvar`` names the loop variable the
    # edited statement uses (as written in the RTL); the validation proves every copy got its own bits.
    shared_tie: str | None = None  # see Connect.shared_tie
    per_copy: Literal["none", "bit", "slice"] = "none"
    genvar: str | None = Field(default=None, pattern=IDENT)
    slice_width: int | None = Field(default=None, ge=1)


class BulkDisconnect(_Op):
    """Disconnect MANY instance ports in one atomic plan. The copies of a shared generate/array statement are changed by ONE
    edit, and only if every copy is listed (a partial selection is refused, never broadened)."""

    operation: Literal["bulk_disconnect"] = "bulk_disconnect"
    ports: list[str] = Field(default_factory=list)
    select: str | None = None  # a Pattern Search query: resolved on the CURRENT design each time it is planned (replaces the list)


class BulkSetParameter(_Op):
    """Set one parameter override on MANY instances in one atomic plan. The copies of a shared generate/array statement carry
    one override list: they are changed by ONE edit, and only if every copy is listed."""

    operation: Literal["bulk_set_parameter"] = "bulk_set_parameter"
    instances: list[str] = Field(default_factory=list)
    select: str | None = None  # a Pattern Search query: resolved on the CURRENT design each time it is planned (replaces the list)
    name: str = Field(pattern=IDENT)
    value: int | str


class AddIP(_Op):
    """Instantiate a catalog IP in the module of ``parent`` (an instance path).

    The IP's files are vendored into the project (``destination``, default ``ip/<name>/<version>``),
    registered in project.yaml, and one instance is inserted. Required connections come from the
    IP manifest and are never guessed: ``connections`` maps IP ports to a signal of the parent
    module, a bit select, or a constant."""

    operation: Literal["add_ip"] = "add_ip"
    ip: str
    version: str | None = None
    parent: str
    instance_name: str = Field(pattern=IDENT)
    parameters: dict[str, int | str] = Field(default_factory=dict)
    connections: dict[str, str] = Field(default_factory=dict)
    destination: str | None = None
    # inputs without a connection (and no manifest tie) are left open - to connect next, e.g. in the GUI - instead of
    # refusing the plan; the report lists them and their 'undriven input' findings are expected
    leave_open: bool = False


class RemoveIP(_Op):
    """Remove one instance (and everything below it) after a dependency analysis; REJECTED if
    anything outside still depends on it. ``remove_sources`` also unlists source files that
    become unused from project.yaml (files are never deleted from disk)."""

    operation: Literal["remove_ip"] = "remove_ip"
    instance: str
    remove_sources: bool = False


class ReplaceIP(_Op):
    """Swap the IP behind ``instance`` for another catalog IP (or version), migrating its connections.
    ``ip`` None = the IP the instance runs now. ``port_map`` renames old ports to new ones beyond what
    the new manifest's ``migrations`` say; ``drop_ports`` lists old ports that have no counterpart."""

    operation: Literal["replace_ip"] = "replace_ip"
    instance: str
    ip: str | None = None
    version: str | None = None
    parameters: dict[str, int | str] = Field(default_factory=dict)
    connections: dict[str, str] = Field(default_factory=dict)
    port_map: dict[str, str] = Field(default_factory=dict)
    drop_ports: list[str] = Field(default_factory=list)
    drop_parameters: list[str] = Field(default_factory=list)
    destination: str | None = None


class ChangeIPVersion(_Op):
    """replace_ip of the same IP at another version (the migration comes from the new manifest)."""

    operation: Literal["change_ip_version"] = "change_ip_version"
    instance: str
    version: str
    parameters: dict[str, int | str] = Field(default_factory=dict)
    connections: dict[str, str] = Field(default_factory=dict)
    port_map: dict[str, str] = Field(default_factory=dict)
    drop_ports: list[str] = Field(default_factory=list)
    drop_parameters: list[str] = Field(default_factory=list)
    destination: str | None = None


class SetParameter(_Op):
    """Set one parameter override of one instance (not the module's default)."""

    operation: Literal["set_parameter"] = "set_parameter"
    instance: str
    name: str = Field(pattern=IDENT)
    value: int | str


class ExtractFilelist(_Op):
    """Move source entries of one filelist (.f) into a NEW nested filelist, `-f`-included at the place of the
    first moved entry. The effective build (source order, include dirs, defines, libraries) must not change;
    the validation recompiles a copy and compares it."""

    operation: Literal["extract_filelist"] = "extract_filelist"
    sources: list[str]  # the sources as listed (or a unique path suffix such as rtl/gpu_top.sv)
    filelist: str  # new filelist, relative to the project root (e.g. filelists/gpu.f)


class EditFile(_Op):
    """Validated save of one RTL file edited as TEXT (the GUI editor / an IDE). Unlike the semantic operations the
    result is not predicted: the plan is a minimal diff, the validation recompiles a copy and REPORTS what changed
    (hierarchy, connectivity, findings). Compile or elaboration errors block it; nothing is written before apply."""

    operation: Literal["edit_file"] = "edit_file"
    file: str  # path relative to the project root, a compiled source of the snapshot
    new_text: str


class ExtractHierarchy(_Op):
    """Group sibling instances (same parent) into a NEW module = a new hierarchy level. The new module's ports come from the
    connectivity cut; see restructure.py for what is refused. ``file`` defaults to rtl/<module>.sv."""

    operation: Literal["extract_hierarchy"] = "extract_hierarchy"
    instances: list[str]
    module: str = Field(pattern=IDENT)
    instance_name: str = Field(pattern=IDENT)
    file: str | None = None
    expose: list[str] = Field(default_factory=list)  # nets only the group uses, promoted to OUTPUT ports of the new module


class FlattenInstance(_Op):
    """Dissolve one hierarchy level: the instance's children and internal nets move up into its parent (structural modules
    only; see restructure2.py)."""

    operation: Literal["flatten_instance"] = "flatten_instance"
    instance: str


class MoveInstance(_Op):
    """Move an instance into a sibling instance's module (new ports are added there for the nets it needs)."""

    operation: Literal["move_instance"] = "move_instance"
    instance: str
    into: str


class MoveInstanceOut(_Op):
    """Move an instance OUT of its parent's module, one level up (the inverse of move_instance)."""

    operation: Literal["move_instance_out"] = "move_instance_out"
    instance: str


class ConvertNamed(_Op):
    """Rewrite positional, `.name` and `.*` connections of an instance as explicit `.port(expr)` (connectivity unchanged)."""

    operation: Literal["convert_named"] = "convert_named"
    instance: str


class Disconnect(_Op):
    operation: Literal["disconnect"] = "disconnect"
    port: str  # instance port path, e.g. soc_top.u_gpu.scan_mode


class CreateFile(_Op):
    """A NEW file in the project tree (never overwrites). Listed in the build only with an add_sources of the same plan."""

    operation: Literal["create_file"] = "create_file"
    file: str  # relative to the project root
    text: str = ""


class AddSources(_Op):
    """List workspace files as sources in project.yaml (appended to a matching group, else a new group).
    ``language`` defaults from the extension (.sv systemverilog, .v verilog, .vhd/.vhdl vhdl)."""

    operation: Literal["add_sources"] = "add_sources"
    files: list[str]
    language: Literal["systemverilog", "verilog", "vhdl"] | None = None
    library: str | None = Field(default=None, pattern=IDENT)
    languages: dict[str, Literal["systemverilog", "verilog", "vhdl"]] = Field(default_factory=dict)  # file -> language, where it differs
    libraries: dict[str, str] = Field(default_factory=dict)  # file -> library, where it differs from ``library``


class RemoveSources(_Op):
    """Unlist sources from project.yaml; the files stay on disk. Only files project.yaml lists literally."""

    operation: Literal["remove_sources"] = "remove_sources"
    files: list[str]


class AddCatalog(_Op):
    """Register an IP catalog directory under ``ip.catalogs`` of project.yaml (feeds add_ip / replace_ip)."""

    operation: Literal["add_catalog"] = "add_catalog"
    path: str


class CloneInstance(_Op):
    """A copy of an instance (same module) placed in a module of the design. Parameters are copied from the original unless
    ``inherit_parameters`` is false; ``parameters`` overrides. Connections are never guessed: ``connections`` (port -> net /
    select / constant of the parent) and, with ``inherit_inputs``, the original's input bindings. Anything else is left open."""

    operation: Literal["clone_instance"] = "clone_instance"
    instance: str
    instance_name: str = Field(pattern=IDENT)
    parent: str | None = None  # instance path of the module that gets the copy (default: the original's parent)
    inherit_parameters: bool = True
    parameters: dict[str, int | str] = Field(default_factory=dict)
    inherit_inputs: bool = False
    connections: dict[str, str] = Field(default_factory=dict)


class ModulePort(BaseModel):
    name: str = Field(pattern=IDENT)
    direction: Literal["input", "output", "inout"]
    width: int = Field(default=1, ge=1)


class CreateModule(_Op):
    """A new module in a new file (listed in project.yaml unless ``add_to_project`` is false). ``body`` is put inside it as given."""

    operation: Literal["create_module"] = "create_module"
    module: str = Field(pattern=IDENT)
    file: str | None = None  # default rtl/<module>.sv
    ports: list[ModulePort] = Field(default_factory=list)
    body: str = ""
    add_to_project: bool = True
    parent: str | None = None  # instance path of a module that also gets one instance of the new module (all ports open)
    instance_name: str | None = Field(default=None, pattern=IDENT)


class SetTop(_Op):
    """Make another module the project's top (project.yaml ``project.top``). The design is rebuilt from it."""

    operation: Literal["set_top"] = "set_top"
    top: str = Field(pattern=IDENT)


class WrapTop(_Op):
    """A NEW module around the whole design: same ports as the current top, one instance of it, and (default) the new module
    becomes the project's top. The new file is listed in project.yaml in the same edit."""

    operation: Literal["wrap_top"] = "wrap_top"
    module: str = Field(pattern=IDENT)
    instance_name: str = Field(default="u_core", pattern=IDENT)
    file: str | None = None  # default rtl/<module>.sv
    make_top: bool = True


Operation = Annotated[
    AddPort | RemovePort | AddSignal | RemoveSignal | RenameLocalSignal | Connect | Reconnect | Disconnect | AddIP | RemoveIP | ReplaceIP | ChangeIPVersion | SetParameter | ExtractFilelist | EditFile | ExtractHierarchy | BulkConnect | BulkDisconnect | BulkSetParameter | FlattenInstance | MoveInstance | MoveInstanceOut | ConvertNamed | CreateFile | AddSources | RemoveSources | AddCatalog | CloneInstance | CreateModule | SetTop | WrapTop,
    Field(discriminator="operation"),
]


class Precondition(BaseModel):
    id: str
    description: str
    ok: bool
    detail: str = ""


class Stage(BaseModel):
    name: str
    status: Literal["PASS", "FAIL", "SKIPPED"]
    detail: str = ""


class ValidationResult(BaseModel):
    passed: bool
    stages: list[Stage] = Field(default_factory=list)
    result_snapshot: str | None = None
    unexpected_changes: list[str] = Field(default_factory=list)
    semantic_failures: list[str] = Field(default_factory=list)
    new_errors: list[str] = Field(default_factory=list)
    accepted_findings: list[str] = []  # new error findings the engineer accepted (accept_new_findings)
    delta: dict[str, Any] = Field(default_factory=dict)
    validation_scope: str = "full"
    validation_seconds: float | None = None


class TransformationPlan(BaseModel):
    plan_id: str
    base_snapshot: str
    operations: list[Operation]
    status: Literal["PLANNED", "REJECTED", "VALIDATED", "FAILED", "APPLIED"] = "PLANNED"
    preconditions: list[Precondition] = Field(default_factory=list)
    affected_objects: list[str] = Field(default_factory=list)
    files_affected: list[str] = Field(default_factory=list)
    edits: list[TextEdit] = Field(default_factory=list)
    creates: list[FileCreate] = Field(default_factory=list)
    report: dict[str, Any] = Field(default_factory=dict)
    expectations: list[dict[str, Any]] = Field(default_factory=list)
    original_hashes: dict[str, str] = Field(default_factory=dict)
    result_hashes: dict[str, str] = Field(default_factory=dict)
    patch: str = ""
    validation: ValidationResult | None = None

    @property
    def rejected(self) -> bool:
        return self.status == "REJECTED"

    def failures(self) -> list[Precondition]:
        return [p for p in self.preconditions if not p.ok]
