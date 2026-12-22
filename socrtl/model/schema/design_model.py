"""DesignModel: the complete content of one immutable snapshot."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .entities import (
    CheckFinding,
    Compilation,
    ConnectivityEdge,
    DataType,
    Definition,
    Diagnostic,
    Endpoint,
    EndpointConnectivitySummary,
    Expression,
    ExpressionOperand,
    DefinitionSyntax,
    Instance,
    InstanceParameter,
    InstanceSyntax,
    InterfaceGroup,
    Reference,
    Parameter,
    Port,
    PortConnection,
    Process,
    ProcessTree,
    Project,
    Signal,
    SourceFile,
    SourceRegion,
)
from .enums import Severity


class DesignModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    project: Project
    compilation: Compilation
    files: tuple[SourceFile, ...] = ()
    regions: tuple[SourceRegion, ...] = ()
    definitions: tuple[Definition, ...] = ()
    definition_syntax: tuple[DefinitionSyntax, ...] = ()
    references: tuple[Reference, ...] = ()
    ports: tuple[Port, ...] = ()
    parameters: tuple[Parameter, ...] = ()
    signals: tuple[Signal, ...] = ()
    processes: tuple[Process, ...] = ()
    instances: tuple[Instance, ...] = ()
    instance_syntax: tuple[InstanceSyntax, ...] = ()
    expressions: tuple[Expression, ...] = ()
    expression_operands: tuple[ExpressionOperand, ...] = ()
    process_trees: tuple[ProcessTree, ...] = ()  # control structure of procedural blocks (older snapshots: none)
    port_connections: tuple[PortConnection, ...] = ()
    data_types: tuple[DataType, ...] = ()
    instance_parameters: tuple[InstanceParameter, ...] = ()
    endpoints: tuple[Endpoint, ...] = ()
    edges: tuple[ConnectivityEdge, ...] = ()  # HIERARCHICAL layer
    resolved_edges: tuple[ConnectivityEdge, ...] = ()  # RESOLVED layer (driver -> final loads)
    endpoint_summaries: tuple[EndpointConnectivitySummary, ...] = ()
    interface_groups: tuple[InterfaceGroup, ...] = ()
    check_findings: tuple[CheckFinding, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def snapshot_id(self) -> str:
        return self.compilation.snapshot_id

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity in (Severity.ERROR, Severity.FATAL))

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == Severity.WARNING)
