"""IP Service: manifests, catalog, and verification of a manifest against its RTL."""

from .catalog import CatalogProblem, IPCatalog
from .manifest import (
    IPError,
    IPManifest,
    LoadedManifest,
    ip_manifest_schema,
    load_manifest,
    version_key,
    version_matches,
)

__all__ = [
    "CatalogProblem", "IPCatalog", "IPError", "IPIssue", "IPManifest", "LoadedManifest", "compile_ip",
    "ip_manifest_schema", "load_manifest", "verify_manifest", "version_key", "version_matches",
]


def __getattr__(name: str):  # verify imports the compiler: load it lazily (project_service must not import it)
    if name in ("IPIssue", "compile_ip", "verify_manifest"):
        from . import verify
        return getattr(verify, name)
    if name in ("scaffold_ip", "import_ip", "infer_manifest", "add_to_catalog", "preview_import", "create_ip"):
        from . import tools
        return getattr(tools, name)
    raise AttributeError(name)
