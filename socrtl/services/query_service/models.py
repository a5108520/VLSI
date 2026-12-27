"""Query result models (Pydantic). Plain data; safe to serialise for the CLI/API/GUI."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from socrtl.model.schema.entities import (
    ConnectivityEdge,
    Definition,
    Endpoint,
    EndpointConnectivitySummary,
    Instance,
    PortConnection,
)


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class QueryError(Exception):
    """Unknown object / invalid query (user error)."""


class InstanceInfo(_M):
    instance: Instance
    definition: Definition
    children: int
    ports: int
    parameters: dict[str, str]


class PortInfo(_M):
    name: str
    direction: str
    width: int | None
    type_text: str
    endpoint_id: str | None
    connected: bool
    expression: str | None
    drivers: int
    loads: int
    fully_driven: bool | None


class BindingInfo(_M):
    instance: str
    port: str
    connection: PortConnection
    expression_text: str | None
    unconnected: bool
    edges: tuple[ConnectivityEdge, ...]


class EndpointInfo(_M):
    endpoint: Endpoint
    summary: EndpointConnectivitySummary | None
    instance_path: str


class Hop(_M):
    """One neighbour reached from a queried endpoint."""

    endpoint_id: str
    path: str
    lo: int | None
    width: int | None
    mapping: str
    kind: str
    layer: str
    via: tuple[str, ...] = ()  # intermediate pass-through endpoints (collapsed / resolved views)
    hops: int = 1
    detail: str | None = None
    edge_id: str | None = None


class TraceNode(_M):
    endpoint_id: str
    path: str
    kind: str
    instance_path: str
    width: int | None
    depth: int
    direction: str | None
    port_direction: str | None = None


class TraceEdge(_M):
    source: str
    target: str
    kind: str
    layer: str
    mapping: str
    source_lsb: int | None
    target_lsb: int | None
    width: int | None
    target_width: int | None
    hops: int = 1
    via: tuple[str, ...] = ()
    detail: str | None = None
    edge_id: str | None = None


class Group(_M):
    key: str  # e.g. soc_top.u_gpu.g_gpc[*].u_gpc.scan_en
    label: str  # e.g. soc_top.u_gpu.g_gpc[0:3].u_gpc.scan_en
    count: int
    members: tuple[str, ...]


class TraceFrontier(_M):
    """A pin where the trace stopped (depth or node limit) with more behind it in ``direction``: the GUI offers to
    continue from there."""
    path: str
    direction: str  # loads | drivers


class TraceResult(_M):
    root: str
    direction: str
    mode: str  # hierarchical | collapsed | resolved
    bits: tuple[int, int] | None
    max_depth: int
    max_nodes: int
    truncated: bool
    nodes: tuple[TraceNode, ...]
    edges: tuple[TraceEdge, ...]
    groups: tuple[Group, ...] = Field(default=())
    notes: tuple[str, ...] = ()
    frontier: tuple[TraceFrontier, ...] = ()


class HierarchyNode(_M):
    path: str
    name: str
    definition: str
    depth: int
    child_count: int
    collapsed_group: str | None = None  # set when replicated siblings were grouped
    group_size: int = 1
