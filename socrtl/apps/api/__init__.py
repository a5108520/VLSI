"""REST API (FastAPI + OpenAPI) over the normalized design model."""

from .app import create_app

__all__ = ["create_app"]
