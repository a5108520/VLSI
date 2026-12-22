"""Frontend export DTOs ("raw model").

This is the *only* thing a frontend adapter hands to the rest of the system.
It is plain data (no compiler objects, no pointers), carries compiler-observed
facts (what was seen, where), and is deliberately not yet normalised: it has
no stable IDs, no origin policy (GENERATED/VENDOR), no editability verdicts.
The ModelNormalizer turns it into the unified DesignModel.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from socrtl.model.schema.enums import ExprKind, Language


class _Raw(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RawLocation(_Raw):
    file: str = Field(description="Absolute posix path of the *original* file.")
    start_byte: int
    end_byte: int
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    origin: Literal["direct", "included", "macro"]
    macro_name: str | None = None


class RawFile(_Raw):
    path: str
    sha256: str
    size_bytes: int
    bytes_match_compiler_text: bool
    included: bool = Field(description="True if only ever seen via an include directive.")


class RawPort(_Raw):
    name: str
    direction: Literal["input", "output", "inout", "ref", "interface"]
    type_text: str
    width: int | None
    signal_name: str | None = None
    location: RawLocation | None = None


class RawParameter(_Raw):
    name: str
    type_text: str
    value: str | None
    is_local: bool
    is_port: bool
    location: RawLocation | None = None


class RawSignal(_Raw):
    name: str
    kind: Literal["net", "variable"]
    type_text: str
    width: int | None
    port_name: str | None = None
    location: RawLocation | None = None


class RawProcess(_Raw):
    kind: Literal["always", "always_comb", "always_ff", "always_latch", "initial", "final", "continuous_assign"]
    location: RawLocation | None = None


class RawPortItem(_Raw):
    name: str
    ordinal: int
    item: RawLocation | None = None  # whole port declaration, e.g. "input logic [W-1:0] d"
    declarator: RawLocation | None = None  # the name (and initializer, if any)
    comma_after: RawLocation | None = None


class RawDeclarator(_Raw):
    name: str
    location: RawLocation | None = None
    has_initializer: bool = False


class RawDeclaration(_Raw):
    kind: Literal["data", "net", "port"]  # port = a non-ANSI port declaration in the body (`input logic [3:0] a, b;`)
    statement: RawLocation | None = None  # e.g. "logic [3:0] a, b;"
    declarators: list[RawDeclarator] = Field(default_factory=list)


class RawDefinitionSyntax(_Raw):
    """Source anchors of a module definition: where a port/declaration can be inserted or removed."""

    header: RawLocation | None = None  # `module m #(...) (...);`
    name: RawLocation | None = None
    ports_style: Literal["ansi", "nonansi", "none"] = "none"
    open_paren: RawLocation | None = None
    close_paren: RawLocation | None = None
    semi: RawLocation | None = None
    endmodule: RawLocation | None = None
    begin: RawLocation | None = None  # VHDL: the architecture's `begin` (new declarations go before it)
    context: list[str] = Field(default_factory=list)  # VHDL: `library ieee` / `use ieee.numeric_std.all` -> "ieee", "ieee.numeric_std"
    context_at: RawLocation | None = None  # VHDL: the `entity` keyword (a context clause is inserted before its line)
    port_items: list[RawPortItem] = Field(default_factory=list)
    declarations: list[RawDeclaration] = Field(default_factory=list)
    has_uninstantiated_generate: bool = False  # some generate branch is not elaborated anywhere


class RawRef(_Raw):
    """One textual reference to a net/variable/port, with its exact location."""

    endpoint_path: str
    location: RawLocation | None = None


class RawDefinition(_Raw):
    name: str
    kind: Literal["module", "interface", "package", "blackbox"]  # blackbox: ports only (e.g. a VHDL entity seen from SystemVerilog)
    language: Language
    library: str = "work"
    location: RawLocation | None = None
    elaborated: bool
    representative_instance: str | None = None
    ports: list[RawPort] = Field(default_factory=list)
    parameters: list[RawParameter] = Field(default_factory=list)
    signals: list[RawSignal] = Field(default_factory=list)
    processes: list[RawProcess] = Field(default_factory=list)
    syntax: RawDefinitionSyntax | None = None
    references: list[RawRef] = Field(default_factory=list)
    # a VHDL entity as seen from SystemVerilog: a ports-only `module` whose port ranges are SV expressions over its
    # generics (the SV compiler evaluates them per instance), and what could not be expressed that way
    sv_declaration: str | None = None
    sv_declaration_notes: list[str] = Field(default_factory=list)


class RawExpr(_Raw):
    """Language-neutral expression tree node (see ExprKind).

    ``width``/``signed`` describe the value of this node. Selects carry
    constant-folded ``index_lo``/``sel_width`` (index space of the selected
    object; None if not constant). ENDPOINT_REFERENCE names the referenced
    object by hierarchical path. Constant-foldable subtrees are exported as a
    single CONSTANT node.
    """

    kind: ExprKind
    width: int | None = None
    signed: bool = False
    endpoint: str | None = None
    operands: list[RawExpr] = Field(default_factory=list)
    const: str | None = None
    op: str | None = None
    implicit: bool = False  # CAST: implicit conversion inserted by the compiler
    index_lo: int | None = None
    sel_width: int | None = None
    count: int | None = None  # REPLICATION
    text: str | None = None  # source text when cheaply available
    location: RawLocation | None = None


class RawEndpoint(_Raw):
    path: str = Field(description="Full hierarchical path; unique in the elaborated design.")
    name: str = Field(description="Relative to the owning instance.")
    kind: Literal["port", "net", "variable", "interface_instance", "interface_member"]
    direction: Literal["input", "output", "inout", "ref", "interface"] | None = None
    type_text: str | None = None
    width: int | None = None
    signed: bool = False
    msb: int | None = None
    lsb: int | None = None
    descending: bool = True
    unpacked: bool = False
    modport: str | None = None
    alias_of: str | None = Field(
        default=None,
        description="Port endpoints only: path of the differently-named internal object carrying the port (non-ANSI `.ext(int)` ports).",
    )
    location: RawLocation | None = None


class RawAssignment(_Raw):
    kind: Literal["continuous", "blocking", "nonblocking"]
    target: RawExpr
    source: RawExpr
    compound: bool = False  # `a += b`: target is also a source
    process: int | None = Field(
        default=None,
        description="Index of the procedural block (per instance) containing this assignment; "
        "None for continuous assignments. Assignments of one process are one driver.",
    )
    location: RawLocation | None = None


class RawConnection(_Raw):
    port_name: str
    expression_text: str | None = Field(description="None if unconnected / empty.")
    expression_kind: str | None = None
    implicit: bool = False
    location: RawLocation | None = None
    direction: Literal["input", "output", "inout", "ref", "interface"] | None = None
    expr: RawExpr | None = Field(
        default=None, description="Connected expression (an lvalue for output/inout ports)."
    )
    iface_instance: str | None = Field(default=None, description="Interface-port bindings only.")
    modport: str | None = None


class RawSyntaxItem(_Raw):
    """One entry of an instance's port-connection list, with exact source ranges."""

    kind: Literal["named", "ordered", "wildcard", "implicit_named"]  # .p(x) | x | .* | .p
    name: str | None = None  # None for ordered / wildcard
    ordinal: int = 0
    item: RawLocation | None = None  # the whole item, e.g. ".y()"
    open_paren: RawLocation | None = None
    close_paren: RawLocation | None = None


class RawParamSyntaxItem(_Raw):
    kind: Literal["named", "ordered"]
    name: str | None = None
    ordinal: int = 0
    item: RawLocation | None = None
    open_paren: RawLocation | None = None
    close_paren: RawLocation | None = None


class RawInstanceSyntax(_Raw):
    """Syntactic anchors of one instance, for exact minimal edits and precise findings."""

    statement: RawLocation | None = None  # `leaf #(..) u (..);` including the semicolon
    instances_in_statement: int = 1
    module_name: RawLocation | None = None
    name: RawLocation | None = None
    open_paren: RawLocation | None = None
    close_paren: RawLocation | None = None
    param_block: RawLocation | None = None  # `#( ... )`
    param_items: list[RawParamSyntaxItem] = Field(default_factory=list)
    items: list[RawSyntaxItem] = Field(default_factory=list)


class RawCaseItem(_Raw):
    labels: list[RawExpr] = Field(default_factory=list)
    body: RawStmt | None = None


class RawStmt(_Raw):
    """The control structure of a procedural block (what the flat assignment list loses).

    ``seq``    children in order        ``if``     cond / then_ / else_ (an ``else if`` is an ``if`` in else_)
    ``case``   cond, case_kind, check, items, default_    ``assign``  assignment = index into RawInstance.assignments
    ``opaque`` a statement that is not modelled (loop, wait, task call, ...): ``reason`` says why; its references stay
               visible through ``refs`` so no dependency is dropped."""

    kind: Literal["seq", "if", "case", "assign", "opaque"]
    children: list[RawStmt] = Field(default_factory=list)
    cond: RawExpr | None = None
    then_: RawStmt | None = None
    else_: RawStmt | None = None
    case_kind: Literal["case", "casez", "casex", "inside"] | None = None
    check: Literal["unique", "unique0", "priority"] | None = None
    items: list[RawCaseItem] = Field(default_factory=list)
    default_: RawStmt | None = None
    assignment: int | None = None
    reason: str | None = None
    refs: list[str] = Field(default_factory=list)
    location: RawLocation | None = None


class RawEvent(_Raw):
    edge: Literal["posedge", "negedge", "anyedge", "level"]  # level: `@(a or b)` / `@*` entries without an edge
    expr: RawExpr | None = None
    iff: RawExpr | None = None


class RawProcessTree(_Raw):
    """One procedural block of one elaborated instance. ``process`` is the same index RawAssignment.process uses."""

    process: int
    kind: Literal["always", "always_comb", "always_ff", "always_latch", "initial", "final"]
    events: list[RawEvent] = Field(default_factory=list)  # empty: no event control at the top (always_comb / always_latch)
    implicit_events: bool = False  # `@*` / always_comb: the sensitivity is implied by the body
    body: RawStmt | None = None
    location: RawLocation | None = None


class RawInstance(_Raw):
    path: str
    name: str
    definition_name: str
    parent_path: str | None
    parameter_values: dict[str, str] = Field(default_factory=dict)
    location: RawLocation | None = None
    is_interface: bool = False
    n_procedures: int = 0
    syntax: RawInstanceSyntax | None = None
    connections: list[RawConnection] = Field(default_factory=list)
    endpoints: list[RawEndpoint] = Field(default_factory=list)
    assignments: list[RawAssignment] = Field(default_factory=list)
    process_trees: list[RawProcessTree] = Field(default_factory=list)  # control structure of the procedural blocks (additive)


class RawDiagnostic(_Raw):
    severity: Literal["note", "warning", "error", "fatal"]
    stage: Literal["parse", "elaborate", "normalize"]
    code: str
    message: str
    location: RawLocation | None = None


class FileFacts(_Raw):
    """What one source file needs, as the compiler's preprocessor/parser sees it (no elaboration)."""

    path: str  # absolute posix
    includes: list[str] = Field(default_factory=list)  # resolved absolute paths of `include`d files
    unresolved_includes: list[str] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list)  # packages named by import / `pkg::name`
    modules: list[str] = Field(default_factory=list)  # modules / interfaces / packages this file defines
    binds: list[str] = Field(default_factory=list)  # `bind TARGET CHECKER ...` directives, as 'TARGET|CHECKER'
    defines_packages: list[str] = Field(default_factory=list)  # VHDL: packages this file defines
    entities_of: list[str] = Field(default_factory=list)  # VHDL: entities whose architecture this file holds


class FrontendExport(_Raw):
    frontend: str
    frontend_version: str
    succeeded: bool = Field(
        description="False if compile/elaborate produced errors; in that case only "
        "files and diagnostics are populated (no partial model is exported)."
    )
    files: list[RawFile] = Field(default_factory=list)
    definitions: list[RawDefinition] = Field(default_factory=list)
    instances: list[RawInstance] = Field(default_factory=list)
    top_paths: list[str] = Field(default_factory=list)
    diagnostics: list[RawDiagnostic] = Field(default_factory=list)


RawExpr.model_rebuild()
RawCaseItem.model_rebuild()
RawStmt.model_rebuild()
