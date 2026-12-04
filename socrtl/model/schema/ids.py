"""Deterministic, stable design-object IDs.

Design decision: IDs are *derived from semantic identity* (readable
path-like strings), never from database row ids or compiler pointers. The
same object in two snapshots of the same design therefore has the same ID,
which is what lets the TransformationService (Milestone 3) refer to objects
across snapshots, and lets tests assert on IDs.

Files are identified by their path *relative to the project root* so that a
snapshot built from a temporary modified workspace copy keeps the same IDs.
Source regions are the exception: they are keyed by byte offsets, so they are
only stable within one snapshot (edits legitimately move them).
"""

from __future__ import annotations

import hashlib

_LANG_PREFIX = {"systemverilog": "sv", "verilog": "sv", "vhdl": "vhdl"}


def _h(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:16]


def file_id(rel_path: str) -> str:
    return f"file:{rel_path}"


def region_id(file_id_: str, start_byte: int, end_byte: int) -> str:
    return f"region:{_h(file_id_, start_byte, end_byte)}"


def definition_id(language: str, library: str, name: str) -> str:
    return f"def:{_LANG_PREFIX[language]}:{library}:{name}"


def port_id(definition_id_: str, name: str) -> str:
    return f"{definition_id_}/port:{name}"


def parameter_id(definition_id_: str, name: str) -> str:
    return f"{definition_id_}/param:{name}"


def signal_id(definition_id_: str, name: str) -> str:
    return f"{definition_id_}/sig:{name}"


def process_id(definition_id_: str, index: int) -> str:
    return f"{definition_id_}/proc:{index}"


def instance_id(hier_path: str) -> str:
    return f"inst:{hier_path}"


def connection_id(instance_id_: str, port_name: str) -> str:
    return f"{instance_id_}/conn:{port_name}"


def expression_id(owner_id: str) -> str:
    return f"{owner_id}/expr"


def child_expression_id(parent_id: str, ordinal: int) -> str:
    return f"{parent_id}/{ordinal}"


def operand_id(expression_id_: str, ordinal: int) -> str:
    return f"{expression_id_}/op:{ordinal}"


def continuous_assign_id(instance_id_: str, index: int) -> str:
    return f"{instance_id_}/assign:{index}"


def procedural_assign_id(instance_id_: str, process: int, index: int) -> str:
    return f"{instance_id_}/proc:{process}/assign:{index}"


def endpoint_id(path: str) -> str:
    return f"ep:{path}"


def constant_endpoint_id(binding_id: str) -> str:
    return f"ep:const:{binding_id}"


def datatype_id(text: str, width: int | None, signed: bool) -> str:
    return f"type:{text}|{width}|{'s' if signed else 'u'}"


def instance_param_id(instance_id_: str, name: str) -> str:
    return f"{instance_id_}/iparam:{name}"


def edge_id(kind: str, source_id: str, source_lsb: int | None, target_id: str,
            target_lsb: int | None, width: int | None, via: str | None) -> str:
    return f"edge:{kind}:{_h(source_id, source_lsb, target_id, target_lsb, width, via)}"


def diagnostic_id(index: int) -> str:
    return f"diag:{index}"
