"""DesignSelection: which semantic objects an export / filelist is about.

Selections are made from the semantic model (instance paths, glob patterns over elaborated paths,
definitions, the whole design, or what changed between two snapshots). Never from file names.
"""

from __future__ import annotations

import fnmatch  # noqa: F401  (kept for callers that want plain fnmatch semantics)
import hashlib
import re

from socrtl.model.schema import DesignModel

from .models import DesignSelection, SelectionKind


class SelectionError(Exception):
    pass


def path_regex(pattern: str) -> re.Pattern[str]:
    """Glob over hierarchical instance paths: `*` = one name (no dots), `**` = any depth, `[*]` = any index,
    `[3:7]` = indices 3..7. Everything else is literal."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern.startswith("[*]", i):
            out.append(r"\[\d+\]")
            i += 3
        elif pattern[i] == "[":
            j = pattern.index("]", i) if "]" in pattern[i:] else -1
            rng = re.fullmatch(r"\[(\d+):(\d+)\]", pattern[i:j + 1]) if j > 0 else None
            if rng:
                lo, hi = int(rng[1]), int(rng[2])
                out.append(r"\[(?:" + "|".join(str(k) for k in range(min(lo, hi), max(lo, hi) + 1)) + r")\]")
                i = j + 1
            else:
                out.append(re.escape(pattern[i]))
                i += 1
        elif pattern[i] == "*":
            out.append(r"[^.]*")
            i += 1
        elif pattern[i] == "?":
            out.append(r"[^.]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _sid(snapshot: str, name: str, kind: str, paths: list[str]) -> str:
    return "sel-" + hashlib.sha256(f"{snapshot}|{name}|{kind}|{sorted(paths)}".encode()).hexdigest()[:12]


def select_instances(model: DesignModel, name: str, paths: list[str] | None = None,
                     patterns: list[str] | None = None) -> DesignSelection:
    by_path = {i.path: i for i in model.instances}
    chosen: dict[str, str] = {}
    for p in paths or []:
        if p not in by_path:
            import difflib
            close = difflib.get_close_matches(p, list(by_path), n=3, cutoff=0.6)
            raise SelectionError(f"unknown instance '{p}'." + (f" Did you mean: {', '.join(close)}?" if close else ""))
        chosen[p] = by_path[p].id
    for pat in patterns or []:
        rx = path_regex(pat)
        hits = [i for i in model.instances if rx.match(i.path)]
        if not hits:
            raise SelectionError(f"the pattern '{pat}' matches no instance")
        for i in hits:
            chosen[i.path] = i.id
    if not chosen:
        raise SelectionError("nothing selected: give instance paths or a pattern")
    ordered = sorted(chosen)
    q = "; ".join([*(paths or []), *(f"path:{p}" for p in (patterns or []))])
    return DesignSelection(selection_id=_sid(model.snapshot_id, name, "INSTANCE", ordered), snapshot_id=model.snapshot_id,
                           name=name, query=q, object_ids=[chosen[p] for p in ordered], object_paths=ordered,
                           source_template_ids=sorted({by_path[p].definition_id for p in ordered}),
                           selection_kind=SelectionKind.INSTANCE)


def select_definitions(model: DesignModel, name: str, definitions: list[str]) -> DesignSelection:
    by_name = {d.name: d for d in model.definitions}
    miss = [d for d in definitions if d not in by_name]
    if miss:
        raise SelectionError(f"unknown definition(s): {', '.join(miss)}")
    ids = [by_name[d].id for d in sorted(definitions)]
    return DesignSelection(selection_id=_sid(model.snapshot_id, name, "DEFINITION", sorted(definitions)),
                           snapshot_id=model.snapshot_id, name=name, query=", ".join(definitions), object_ids=ids,
                           object_paths=sorted(definitions), source_template_ids=ids, selection_kind=SelectionKind.DEFINITION)


def select_design(model: DesignModel, name: str = "ENTIRE_DESIGN") -> DesignSelection:
    tops = [i for i in model.instances if i.parent_id is None]
    return DesignSelection(selection_id=_sid(model.snapshot_id, name, "ENTIRE", [t.path for t in tops]),
                           snapshot_id=model.snapshot_id, name=name, object_ids=[t.id for t in tops],
                           object_paths=[t.path for t in tops], source_template_ids=sorted({t.definition_id for t in tops}),
                           selection_kind=SelectionKind.ENTIRE_DESIGN)


def select_changed(candidate: DesignModel, baseline: DesignModel, name: str = "CHANGED") -> DesignSelection:
    """The instances whose DEFINITION lives in a file that differs between the two snapshots."""
    fa = {f.rel_path: f.sha256 for f in baseline.files}
    changed = {f.rel_path for f in candidate.files if fa.get(f.rel_path) != f.sha256}
    regions = {r.id: r for r in candidate.regions}
    files = {f.id: f for f in candidate.files}
    def_changed = set()
    for d in candidate.definitions:
        r = regions.get(d.region_id) if d.region_id else None
        if r is not None and files[r.file_id].rel_path in changed:
            def_changed.add(d.id)
    insts = sorted((i for i in candidate.instances if i.definition_id in def_changed), key=lambda i: i.path)
    return DesignSelection(selection_id=_sid(candidate.snapshot_id, name, "CHANGED", [i.path for i in insts]),
                           snapshot_id=candidate.snapshot_id, name=name, query=f"changed vs {baseline.snapshot_id}",
                           object_ids=[i.id for i in insts], object_paths=[i.path for i in insts],
                           source_template_ids=sorted(def_changed), selection_kind=SelectionKind.CHANGED_OBJECTS)
