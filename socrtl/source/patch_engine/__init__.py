"""Patch engine: byte-exact edits, minimal unified diffs, patch replay. No HDL knowledge."""

from .engine import (
    EditRangeError,
    HashMismatchError,
    OverlappingEditsError,
    PatchApplyError,
    PatchError,
    apply_edits,
    apply_patch,
    detect_eol,
    make_patch,
    parse_patch,
    patch_creations,
    sha256_bytes,
    unified_diff,
)
from .models import FileCreate, TextEdit

__all__ = [
    "EditRangeError", "HashMismatchError", "OverlappingEditsError", "PatchApplyError", "PatchError",
    "FileCreate", "TextEdit", "apply_edits", "apply_patch", "detect_eol", "make_patch", "parse_patch", "patch_creations",
    "sha256_bytes", "unified_diff",
]
