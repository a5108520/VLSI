"""Unified, language-neutral design model entities (Pydantic).

Everything here is immutable (frozen) data. No compiler type appears in this
module or anywhere downstream of the frontend adapters.

Ownership:

    Definition --< Port, Parameter, Signal, Process     (definition_id)
    Instance   --< PortConnection                        (instance_id)
    * --> SourceRegion --> SourceFile                    (region_id / file_id)

Definition-level members (ports/parameters/signals/processes) are taken from
a *representative elaborated instance* of the definition
(``Definition.representative_instance``). If a module is instantiated with
different parameters, widths shown on the Definition are those of that
representative; per-instance parameter values are on ``Instance``.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .enums import (
    DefinitionKind,
    DiagnosticStage,
    EdgeKind,
    EdgeLayer,
    EndpointKind,
    Language,
    MappingKind,
    PortDirection,
    ProcessKind,
    Severity,
    SignalKind,
    SnapshotStatus,
    SourceOrigin,
)


class _Entity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Project(_Entity):
    name: str
    top: str
    root_dir: str
    manifest_sha256: str
    config: dict[str, Any] = Field(
        description="Resolved project configuration (root-relative paths)."
    )


class Compilation(_Entity):
    """One compilation == one immutable design snapshot."""

    snapshot_id: str
    status: SnapshotStatus
    tool_version: str
    frontends: dict[str, str] = Field(description="frontend name -> version")
    input_hash: str
    created_at: str


class SourceFile(_Entity):
    id: str
    path: str = Field(description="Absolute path at compile time (posix separators).")
    rel_path: str
    language: Language | None = None
    sha256: str = Field(description="SHA-256 of the file bytes compiled.")
    size_bytes: int
    origin: SourceOrigin
    writable: bool
    bytes_match_compiler_text: bool = Field(
        description="False if the compiler's view of the text differs from the "
        "bytes on disk (e.g. non-UTF-8 content); offsets are then untrustworthy "
        "and the file must not be edited."
    )


class SourceRegion(_Entity):
    id: str
    file_id: str
    start_byte: int
    end_byte: int
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    origin: SourceOrigin
    source_sha256: str
    macro_name: str | None = None


class Definition(_Entity):
    id: str
    name: str
    kind: DefinitionKind
    language: Language
    library: str = "work"
    region_id: str | None = None
    elaborated: bool = Field(
        description="False if no elaborated instance exists, in which case "
        "ports/parameters/signals are NOT populated."
    )
    representative_instance: str | None = None


class Port(_Entity):
    id: str
    definition_id: str
    name: str
    direction: PortDirection
    type_text: str
    width: int | None
    index: int
    signal_id: str | None = None
    region_id: str | None = None


class Parameter(_Entity):
    id: str
    definition_id: str
    name: str
    type_text: str
    value: str | None = Field(
        description="Resolved value in the representative instance."
    )
    is_local: bool
    is_port: bool
    region_id: str | None = None


class Signal(_Entity):
    id: str
    definition_id: str
    name: str = Field(description="Scope-relative name, e.g. 'g[0].tmp' in generates.")
    kind: SignalKind
    type_text: str
    width: int | None
    port_id: str | None = None
    region_id: str | None = None


class Process(_Entity):
    id: str
    definition_id: str
    kind: ProcessKind
    index: int
    region_id: str | None = None


class Instance(_Entity):
    id: str
    path: str
    name: str
    parent_id: str | None
    definition_id: str
    definition_name: str
    parameter_values: dict[str, str] = Field(default_factory=dict)
    is_top: bool = False
    region_id: str | None = None


class SyntaxItem(_Entity):
    kind: str  # named | ordered | wildcard | implicit_named
    name: str | None = None
    ordinal: int = 0
    item_region_id: str | None = None
    open_region_id: str | None = None
    close_region_id: str | None = None


class ParamSyntaxItem(_Entity):
    kind: str  # named | ordered
    name: str | None = None
    ordinal: int = 0
    item_region_id: str | None = None
    open_region_id: str | None = None
    close_region_id: str | None = None


class InstanceSyntax(_Entity):
    """Source anchors of one instantiation, as region ids (so origin/hash/ambiguity policy
    applies): what an edit may touch and what a finding should point at."""

    id: str  # == the instance id
    instance_id: str
    statement_region_id: str | None = None
    instances_in_statement: int = 1
    module_name_region_id: str | None = None
    name_region_id: str | None = None
    open_paren_region_id: str | None = None
    close_paren_region_id: str | None = None
    param_block_region_id: str | None = None
    param_items: tuple[ParamSyntaxItem, ...] = ()
    items: tuple[SyntaxItem, ...] = ()


class PortSyntaxItem(_Entity):
    name: str
    ordinal: int
    item_region_id: str | None = None
    declarator_region_id: str | None = None
    comma_region_id: str | None = None


class DeclaratorSyntax(_Entity):
    name: str
    region_id: str | None = None
    has_initializer: bool = False


class DeclarationSyntax(_Entity):
    kind: str  # data | net | port (a non-ANSI port declaration)
    statement_region_id: str | None = None
    declarators: tuple[DeclaratorSyntax, ...] = ()


class DefinitionSyntax(_Entity):
    """Source anchors of a module definition (region ids, so origin/hash policy applies)."""

    id: str  # == the definition id
    definition_id: str
    header_region_id: str | None = None
    name_region_id: str | None = None
    ports_style: str = "none"  # ansi | nonansi | none
    open_paren_region_id: str | None = None
    close_paren_region_id: str | None = None
    semi_region_id: str | None = None
    endmodule_region_id: str | None = None
    begin_region_id: str | None = None  # VHDL: the architecture's `begin` (new declarations go before it)
    context: tuple[str, ...] = ()  # VHDL: libraries / packages visible to the entity and its architecture
    context_region_id: str | None = None  # VHDL: the `entity` keyword (a context clause goes before its line)
    port_items: tuple[PortSyntaxItem, ...] = ()
    declarations: tuple[DeclarationSyntax, ...] = ()
    has_uninstantiated_generate: bool = Field(
        default=False, description="A generate branch exists that no instance elaborates: "
        "textual references there are invisible, so rename must refuse.")


class Reference(_Entity):
    """A textual reference to a net/variable/port. ``definition_id`` is the definition whose
    text contains it; ``target_*`` is the definition + local name it refers to. ``hierarchical``
    means it reaches into a different definition (an upward/downward name reference)."""

    id: str
    definition_id: str
    target_definition_id: str | None = None
    target_name: str | None = None
    endpoint_path: str
    region_id: str | None = None
    hierarchical: bool = False


class Expression(_Entity):
    """One node of an expression tree. Roots are owned by a port binding
    (``owner_id`` = PortConnection id) or an assignment; children are linked by
    ``ExpressionOperand`` rows. ``dependencies`` are the endpoints the subtree reads
    (block-local variables excluded); only roots carry them (empty below the root)."""

    id: str
    kind: str  # ExprKind value, or INTERFACE_REFERENCE for interface bindings
    text: str | None = None
    region_id: str | None = None
    owner_id: str | None = None
    role: str | None = Field(default=None, description="connection | source | target (roots only)")
    width: int | None = None
    signed: bool = False
    op: str | None = None
    const: str | None = None
    endpoint_id: str | None = None
    index_lo: int | None = None
    sel_width: int | None = None
    count: int | None = None
    implicit: bool = False
    dependencies: tuple[str, ...] = ()


class ExpressionOperand(_Entity):
    id: str
    expression_id: str
    ordinal: int
    operand_id: str


class PortConnection(_Entity):
    id: str
    instance_id: str
    port_name: str
    port_id: str | None
    direction: PortDirection | None
    port_endpoint_id: str | None = Field(
        default=None, description="The instance-qualified PORT endpoint this binds."
    )
    expression_id: str | None = Field(
        description="None for an unconnected / explicitly empty port."
    )
    implicit: bool = Field(
        description="True for .* / .name style connections with no explicit "
        "expression text of their own."
    )
    region_id: str | None = None


class DataType(_Entity):
    id: str
    text: str
    width: int | None
    signed: bool


class InstanceParameter(_Entity):
    id: str
    instance_id: str
    name: str
    value: str


class Endpoint(_Entity):
    """One electrical object in one elaborated instance: a port, net, variable,
    interface instance/member, or a constant driving a binding.

    ID is ``ep:<hierarchical path>`` (constants: ``ep:const:<binding id>``).
    A port and the net inside the module that carries it are ONE endpoint
    (kind PORT), which is what ``u_gpu.scan_mode`` means to an engineer.

    Bit ranges: ``width`` is the total bit count; offsets used by edges are
    0-based from the least significant bit. ``msb``/``lsb`` are the declared
    packed range (for index <-> offset translation); ``descending`` is False
    for ascending ranges such as ``[0:7]`` whose selects are never resolved
    to a DIRECT mapping.
    """

    id: str
    instance_id: str
    kind: EndpointKind
    name: str = Field(description="Name relative to the owning instance.")
    path: str
    direction: PortDirection | None = None
    data_type_id: str | None = None
    width: int | None = None
    msb: int | None = None
    lsb: int | None = None
    descending: bool = True
    unpacked: bool = Field(default=False, description="Has unpacked dimensions / is not a flat bit vector.")
    constant_value: str | None = None
    port_id: str | None = Field(default=None, description="Definition-level Port, for PORT endpoints.")
    modport: str | None = None
    region_id: str | None = None


class ConnectivityEdge(_Entity):
    """Value flows source -> target over a *contiguous bit range*.

    One row describes ``source[source_lsb +: width] -> target[target_lsb +: width]``;
    a bus is never expanded to one row per bit. ``width``/``*_lsb`` are None
    only when ``mapping == UNKNOWN`` (dependency known, bit mapping not
    resolved - never guessed).
    """

    id: str
    kind: EdgeKind
    layer: EdgeLayer = EdgeLayer.HIERARCHICAL
    source_id: str
    source_lsb: int | None = None
    target_id: str
    target_lsb: int | None = None
    width: int | None = Field(default=None, description="Source bits consumed.")
    target_width: int | None = Field(
        default=None,
        description="Target bits driven; differs from width for extension (more) and "
        "replication (width * count). None means 'same as width'.",
    )
    mapping: MappingKind = MappingKind.DIRECT
    binding_id: str | None = Field(default=None, description="PortConnection / assignment that created the edge.")
    path_edges: tuple[str, ...] = Field(
        default=(),
        description="RESOLVED layer only: the hierarchical edge ids this edge collapses, in order.",
    )
    detail: str | None = None
    region_id: str | None = None


class EndpointConnectivitySummary(_Entity):
    """Precomputed per-endpoint facts that checks and the GUI read cheaply."""

    endpoint_id: str
    width: int | None
    in_edges: int
    out_edges: int
    driven_ranges: tuple[tuple[int, int], ...] = Field(
        description="Merged [lsb, lsb+width) ranges covered by known-range incoming edges."
    )
    has_unknown_in: bool
    has_const_in: bool
    fully_driven: bool | None = Field(
        description="True/False when decidable from known ranges; None if unknown edges exist."
    )


class CheckFinding(_Entity):
    """Populated by the check engine (Phase D); the table exists so the schema is stable."""

    id: str
    check_id: str
    severity: Severity
    category: str
    instance_id: str | None = None
    instance_path: str | None = None
    endpoint_id: str | None = None
    endpoint_path: str | None = None
    title: str
    message: str
    region_id: str | None = None
    file: str | None = None
    line: int | None = None
    column: int | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    suggested_actions: tuple[str, ...] = ()
    fingerprint: str = Field(
        description="Stable across unrelated edits: built from check id + instance + endpoint + "
        "a content discriminator, never from line numbers or generated ids."
    )


class InterfaceMember(_Entity):
    name: str  # protocol member name, e.g. "awaddr"
    endpoint_id: str  # the PORT endpoint (or interface member endpoint) carrying it
    port_name: str
    direction: PortDirection | None = None
    required: bool = False


class InterfaceGroup(_Entity):
    """A logical interface of one instance. It *references* endpoints; it is not a second
    connectivity representation: connections between groups are derived from the endpoint graph.

    ``source`` records which metadata produced it, in priority order:
    SV_INTERFACE > IP_MANIFEST > USER_DEFINED > INFERRED (naming rules)."""

    id: str
    instance_id: str
    name: str
    kind: str = "bus"  # bus | clock | reset | interrupt | dft
    protocol: str  # AXI4, AXI4-Lite, AHB, APB, CHI, clock, reset, interrupt, DFT, custom
    role: str | None = None  # master | slave | source | sink | None (unknown)
    source: str
    prefix: str | None = None
    polarity: str | None = None
    members: tuple[InterfaceMember, ...] = ()
    missing_required: tuple[str, ...] = ()
    parameters: dict[str, int] = Field(default_factory=dict)  # ADDR_WIDTH, DATA_WIDTH, ID_WIDTH, USER_WIDTH


class Diagnostic(_Entity):
    id: str
    severity: Severity
    stage: DiagnosticStage
    code: str
    message: str
    region_id: str | None = None
    location_text: str | None = Field(
        default=None, description="file:line:col fallback when no region exists."
    )


class ProcessEvent(_Entity):
    """One entry of a process's event control: ``@(posedge clk or negedge rst_n)`` is two of these."""

    edge: str  # posedge | negedge | anyedge | level
    expression_id: str | None = None  # the signal expression (an Expression root, role "condition")
    iff_expression_id: str | None = None


class ProcessCaseItem(_Entity):
    label_expression_ids: tuple[str, ...] = ()
    body: StmtNode | None = None


class StmtNode(_Entity):
    """Control structure of a procedural block, one node. It REFERENCES expressions and assignments (it copies
    nothing): ``cond_expression_id`` / labels are Expression roots (role "condition"), ``assignment_id`` is the id
    the connectivity builder gave that assignment (``<inst>/proc:p/assign:k``).

    kind: seq | if | case | assign | opaque. An ``opaque`` node is a statement that is not modelled; ``reason`` says
    why and ``ref_endpoint_ids`` keeps every endpoint it touches, so no dependency is hidden."""

    id: str
    kind: str
    children: tuple[StmtNode, ...] = ()
    cond_expression_id: str | None = None
    then_: StmtNode | None = None
    else_: StmtNode | None = None
    case_kind: str | None = None  # case | casez | casex | inside
    check: str | None = None  # unique | unique0 | priority
    items: tuple[ProcessCaseItem, ...] = ()
    default_: StmtNode | None = None
    assignment_id: str | None = None
    reason: str | None = None
    ref_endpoint_ids: tuple[str, ...] = ()
    region_id: str | None = None


class ProcessTree(_Entity):
    """The control structure of one procedural block of one ELABORATED instance (conditions fold per instance, so
    this is not per definition). ``process`` is the index RawAssignment.process / the assignment ids use."""

    id: str  # <instance id>/proc:<process>/tree
    instance_id: str
    process: int
    kind: str  # always | always_comb | always_ff | always_latch | initial | final
    events: tuple[ProcessEvent, ...] = ()
    implicit_events: bool = False  # `@*` / always_comb / always_latch: the sensitivity is implied by the body
    body: StmtNode | None = None
    region_id: str | None = None


ProcessCaseItem.model_rebuild()
StmtNode.model_rebuild()
ProcessTree.model_rebuild()
