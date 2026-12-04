"""Query Service: language-neutral design queries over the normalized model."""

from .grouping import group_key, group_paths
from .models import (
    BindingInfo,
    EndpointInfo,
    Group,
    Hop,
    InstanceInfo,
    PortInfo,
    QueryError,
    TraceEdge,
    TraceNode,
    TraceResult,
)
from .service import DEFAULT_MAX_NODES, QueryService

__all__ = [
    "BindingInfo", "DEFAULT_MAX_NODES", "EndpointInfo", "Group", "Hop", "InstanceInfo",
    "PortInfo", "QueryError", "QueryService", "TraceEdge", "TraceNode", "TraceResult",
    "group_key", "group_paths",
]
