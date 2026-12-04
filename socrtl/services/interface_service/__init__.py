"""Logical interfaces: grouping on top of the endpoint graph, and compatibility analysis."""

from .compat import ERROR, PASS, WARNING, InterfaceLink, Row, find_links
from .inference import SOURCES, build_interface_groups
from .protocols import PROTOCOLS

__all__ = ["ERROR", "PASS", "PROTOCOLS", "SOURCES", "WARNING", "InterfaceLink", "Row",
           "build_interface_groups", "find_links"]
