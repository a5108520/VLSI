"""Patch engine data contract.

The patch engine has ZERO knowledge of HDL semantics: it sees only files,
byte offsets and replacement text. (Enforced by an architecture test: this
package may not import the model, frontends or services.)
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class FileCreate(BaseModel):
    """A new file (UTF-8 text, kept byte-exact including line endings). It must not exist yet."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str
    content: str
    reason: str


class TextEdit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str
    start_byte: int = Field(ge=0)
    end_byte: int = Field(ge=0)
    replacement: str
    expected_original_hash: str = Field(description="SHA-256 of the whole file before the edit.")
    reason: str
