"""Language-neutral enumerations of the unified design model."""

from __future__ import annotations

from enum import StrEnum


class Language(StrEnum):
    SYSTEMVERILOG = "systemverilog"
    VERILOG = "verilog"
    VHDL = "vhdl"


class DefinitionKind(StrEnum):
    SV_MODULE = "SV_MODULE"
    SV_INTERFACE = "SV_INTERFACE"
    SV_PACKAGE = "SV_PACKAGE"
    VHDL_ENTITY = "VHDL_ENTITY"
    VHDL_ARCHITECTURE = "VHDL_ARCHITECTURE"
    BLACKBOX = "BLACKBOX"


class PortDirection(StrEnum):
    INPUT = "input"
    OUTPUT = "output"
    INOUT = "inout"
    REF = "ref"
    INTERFACE = "interface"  # SystemVerilog interface port (bus_if.mp b)


class SignalKind(StrEnum):
    NET = "net"
    VARIABLE = "variable"


class ProcessKind(StrEnum):
    ALWAYS = "always"
    ALWAYS_COMB = "always_comb"
    ALWAYS_FF = "always_ff"
    ALWAYS_LATCH = "always_latch"
    INITIAL = "initial"
    FINAL = "final"
    CONTINUOUS_ASSIGN = "continuous_assign"


class SourceOrigin(StrEnum):
    DIRECT_SOURCE = "DIRECT_SOURCE"
    INCLUDED_SOURCE = "INCLUDED_SOURCE"
    MACRO_EXPANSION = "MACRO_EXPANSION"
    GENERATED_SOURCE = "GENERATED_SOURCE"
    VENDOR_SOURCE = "VENDOR_SOURCE"


class EdgeKind(StrEnum):
    """Structural, source-faithful connectivity. (Resolved driver->load
    relations are a *layer* of the same edge table, see EdgeLayer.)"""

    PORT_BINDING = "PORT_BINDING"
    CONTINUOUS_ASSIGNMENT = "CONTINUOUS_ASSIGNMENT"
    PROCEDURAL_ASSIGNMENT = "PROCEDURAL_ASSIGNMENT"
    ALIAS = "ALIAS"
    CONSTANT_DRIVE = "CONSTANT_DRIVE"
    INTERFACE_BINDING = "INTERFACE_BINDING"
    MODPORT_BINDING = "MODPORT_BINDING"
    BIDIRECTIONAL = "BIDIRECTIONAL"


class EdgeLayer(StrEnum):
    HIERARCHICAL = "HIERARCHICAL"  # exactly what the RTL says, one hop per construct
    RESOLVED = "RESOLVED"  # driver -> final load across hierarchy (populated in Phase C)


class EndpointKind(StrEnum):
    PORT = "PORT"
    NET = "NET"
    VARIABLE = "VARIABLE"
    INTERFACE_INSTANCE = "INTERFACE_INSTANCE"
    INTERFACE_MEMBER = "INTERFACE_MEMBER"
    CONSTANT = "CONSTANT"


class MappingKind(StrEnum):
    DIRECT = "DIRECT"
    REVERSED = "REVERSED"
    TRUNCATED = "TRUNCATED"
    ZERO_EXTENDED = "ZERO_EXTENDED"
    SIGN_EXTENDED = "SIGN_EXTENDED"
    REPLICATED = "REPLICATED"
    CONCATENATED = "CONCATENATED"
    CAST = "CAST"
    UNKNOWN = "UNKNOWN"


class ExprKind(StrEnum):
    ENDPOINT_REFERENCE = "ENDPOINT_REFERENCE"
    BIT_SELECT = "BIT_SELECT"
    PART_SELECT = "PART_SELECT"
    INDEXED_PART_SELECT = "INDEXED_PART_SELECT"
    CONCATENATION = "CONCATENATION"
    REPLICATION = "REPLICATION"
    UNARY_OPERATOR = "UNARY_OPERATOR"
    BINARY_OPERATOR = "BINARY_OPERATOR"
    TERNARY_OPERATOR = "TERNARY_OPERATOR"
    CAST = "CAST"
    CONSTANT = "CONSTANT"
    MEMBER_SELECT = "MEMBER_SELECT"
    ARRAY_INDEX = "ARRAY_INDEX"
    UNKNOWN = "UNKNOWN"


class Severity(StrEnum):
    NOTE = "note"
    WARNING = "warning"
    ERROR = "error"
    FATAL = "fatal"


class DiagnosticStage(StrEnum):
    PROJECT = "project"
    PARSE = "parse"
    ELABORATE = "elaborate"
    NORMALIZE = "normalize"


class SnapshotStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
