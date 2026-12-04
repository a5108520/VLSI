"""Transformation Service: semantic operations -> atomic plans -> minimal patches."""

from .engine import TransformationEngine, plan_id
from .models import (
    AddIP,
    AddPort,
    AddSignal,
    Connect,
    Disconnect,
    Operation,
    Precondition,
    ChangeIPVersion,
    Reconnect,
    RemoveIP,
    RemovePort,
    ReplaceIP,
    SetParameter,
    ExtractFilelist,
    EditFile,
    CreateFile,
    AddSources,
    RemoveSources,
    AddCatalog,
    ExtractHierarchy,
    BulkConnect,
    BulkDisconnect,
    BulkSetParameter,
    FlattenInstance,
    MoveInstance,
    MoveInstanceOut,
    ConvertNamed,
    RemoveSignal,
    RenameLocalSignal,
    Stage,
    TransformationPlan,
    ValidationResult,
)

__all__ = [
    "AddIP", "AddPort", "AddSignal", "Connect", "Disconnect", "Operation", "Precondition", "Reconnect",
    "ChangeIPVersion", "RemoveIP", "RemovePort", "RemoveSignal", "ReplaceIP", "SetParameter", "ExtractFilelist", "EditFile", "CreateFile", "AddSources", "RemoveSources", "AddCatalog", "ExtractHierarchy", "BulkConnect", "BulkDisconnect", "BulkSetParameter", "FlattenInstance", "MoveInstance", "MoveInstanceOut", "ConvertNamed", "RenameLocalSignal", "Stage", "TransformationEngine",
    "TransformationPlan", "ValidationResult", "plan_id",
]
