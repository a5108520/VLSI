"""Connectivity construction (Phase A): endpoints, range edges, summaries."""

from .graph import Graph, Reach, build_resolved_edges, compose_mapping, is_transparent
from .builder import (
    ConnectivityError,
    ConnNote,
    EndpointSet,
    assignment_ids,
    build_edges,
    build_endpoints,
    build_expressions,
    driver_group,
    pieces,
    resolve,
    summarize,
)

__all__ = ["Graph", "Reach", "build_resolved_edges", "compose_mapping", "is_transparent",
           "ConnNote", "ConnectivityError", "EndpointSet", "assignment_ids", "build_edges",
           "build_endpoints", "build_expressions", "driver_group", "pieces", "resolve",
           "summarize"]
