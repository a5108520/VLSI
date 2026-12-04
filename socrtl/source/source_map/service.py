"""Source Map Service: semantic object <-> original RTL, plus edit policy.

An object may be edited only when ALL of the following hold (each failure is
reported with a machine-readable reason code; nothing is guessed):

  ORIGIN_NOT_DIRECT        region origin != DIRECT_SOURCE (macro / include /
                           generated / vendor)
  FILE_MISSING             the file no longer exists
  FILE_NOT_WRITABLE        file is not writable now (or was not at compile time)
  HASH_MISMATCH            file bytes on disk differ from the compiled bytes
  COMPILER_TEXT_MISMATCH   the compiler saw different text than the disk bytes
  AMBIGUOUS_LOCATION       the same text is shared by several elaborated
                           instances (generate loops, instance arrays)
  NO_REGION                the object has no source region
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from socrtl.model.schema.design_model import DesignModel
from socrtl.model.schema.entities import SourceFile, SourceRegion
from socrtl.model.schema.enums import SourceOrigin


class SourceMapError(Exception):
    pass


@dataclass(frozen=True)
class EditabilityVerdict:
    ok: bool
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceSnippet:
    object_id: str
    region_id: str
    path: str
    rel_path: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    origin: SourceOrigin
    text: str
    stale: bool = field(metadata={"doc": "disk bytes no longer match the compiled snapshot"})


class SourceMap:
    """``root``: the *current* project root. Recorded absolute paths are only a fallback: a
    snapshot may have first been built in a different checkout/workspace (ids are path independent)."""

    def __init__(self, model: DesignModel, root: Path | None = None) -> None:
        self._root = Path(root).resolve() if root else None
        self._files: dict[str, SourceFile] = {f.id: f for f in model.files}
        self._regions: dict[str, SourceRegion] = {r.id: r for r in model.regions}
        self._object_region: dict[str, str] = {}
        for coll in (model.definitions, model.ports, model.parameters, model.signals,
                     model.processes, model.instances, model.expressions,
                     model.port_connections, model.diagnostics):
            for obj in coll:
                if obj.region_id is not None:  # type: ignore[attr-defined]
                    self._object_region[obj.id] = obj.region_id  # type: ignore[attr-defined]
        # region -> instances whose elaboration used that region (ambiguity check)
        self._region_instances: dict[str, set[str]] = {}
        for inst in model.instances:
            if inst.region_id:
                self._region_instances.setdefault(inst.region_id, set()).add(inst.id)
        for pc in model.port_connections:
            if pc.region_id:
                self._region_instances.setdefault(pc.region_id, set()).add(pc.instance_id)

    def path_of(self, f: SourceFile) -> Path:
        if self._root is not None and not Path(f.rel_path).is_absolute():
            return self._root / f.rel_path
        return Path(f.path)

    # ----------------------------------------------------------------- lookups
    def region_id_for(self, object_id: str) -> str | None:
        return self._object_region.get(object_id)

    def region(self, region_id: str) -> SourceRegion:
        try:
            return self._regions[region_id]
        except KeyError:
            raise SourceMapError(f"unknown region: {region_id}") from None

    def file(self, file_id: str) -> SourceFile:
        return self._files[file_id]

    def get_source(self, object_id: str) -> SourceSnippet:
        rid = self.region_id_for(object_id)
        if rid is None:
            raise SourceMapError(f"object {object_id} has no source region")
        r = self.region(rid)
        f = self._files[r.file_id]
        data = self.path_of(f).read_bytes()
        stale = hashlib.sha256(data).hexdigest() != f.sha256
        text = data[r.start_byte : r.end_byte].decode("utf-8", "replace")
        return SourceSnippet(object_id, rid, f.path, f.rel_path, r.start_line, r.start_col,
                             r.end_line, r.end_col, r.origin, text, stale)

    def sharers(self, object_or_region_id: str) -> set[str]:
        """Elaborated instances that share the text of this region (a generate/array template)."""
        rid = (object_or_region_id if object_or_region_id in self._regions
               else self.region_id_for(object_or_region_id))
        return set(self._region_instances.get(rid, ())) if rid else set()

    # ------------------------------------------------------------------ policy
    def check_editable(self, object_or_region_id: str) -> EditabilityVerdict:
        rid = (object_or_region_id if object_or_region_id in self._regions
               else self.region_id_for(object_or_region_id))
        if rid is None:
            return EditabilityVerdict(False, ("NO_REGION",))
        r = self.region(rid)
        f = self._files[r.file_id]
        reasons: list[str] = []
        if r.origin != SourceOrigin.DIRECT_SOURCE:
            reasons.append(f"ORIGIN_NOT_DIRECT:{r.origin.value}")
        p = self.path_of(f)
        if not p.is_file():
            reasons.append("FILE_MISSING")
        else:
            if not f.writable or not os.access(p, os.W_OK):
                reasons.append("FILE_NOT_WRITABLE")
            if hashlib.sha256(p.read_bytes()).hexdigest() != f.sha256:
                reasons.append("HASH_MISMATCH")
        if not f.bytes_match_compiler_text:
            reasons.append("COMPILER_TEXT_MISMATCH")
        if len(self._region_instances.get(rid, ())) > 1:
            reasons.append("AMBIGUOUS_LOCATION")
        return EditabilityVerdict(not reasons, tuple(reasons))
