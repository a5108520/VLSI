"""Frontend input DTO. Plain, JSON-serialisable data (it crosses the worker
process boundary). Frontends know nothing about project manifests."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from socrtl.model.schema.enums import Language


class SourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(description="Absolute path.")
    language: Language
    library: str = "work"


class CompileRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    root_dir: str
    top: str
    sources: tuple[SourceSpec, ...]
    include_dirs: tuple[str, ...] = ()
    library_dirs: tuple[str, ...] = ()  # -y
    library_files: tuple[str, ...] = ()  # -v
    library_exts: tuple[str, ...] = ()  # +libext+
    defines: dict[str, str | None] = Field(default_factory=dict)
    parameters: dict[str, str] = Field(
        default_factory=dict, description="Top-level parameter/generic overrides."
    )
    options: dict[str, object] = Field(
        default_factory=dict, description="Frontend-specific options (opaque to the core)."
    )
    for_validation: bool = Field(
        default=False,
        description="Validation-light mode: skip process_trees, definition_syntax, references, "
                    "and (unless need_instance_syntax is set) instance_syntax.",
    )
    need_instance_syntax: bool = Field(
        default=False,
        description="When for_validation is True, still extract instance_syntax (e.g. convert_named).",
    )
