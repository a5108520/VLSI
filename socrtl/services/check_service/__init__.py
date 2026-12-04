"""Design check engine (Phase D): CONN001..CONN012, stored with each snapshot."""

from .base import CheckContext, DesignCheck, register, registered_checks
from .runner import CheckRunner, filter_findings, run_checks, sort_for_display

__all__ = ["CheckContext", "CheckRunner", "DesignCheck", "filter_findings", "register",
           "registered_checks", "run_checks", "sort_for_display"]
