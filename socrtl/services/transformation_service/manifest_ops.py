"""Build-description operations: edit a filelist, never RTL.

extract_filelist moves source entries of one `.f` into a new nested `.f`:

  * the entries must be plain source lines of ONE writable filelist, adjacent in compile order (only blank /
    comment lines between), in the default library, not inside a conditional;
  * the first moved line becomes `-f <new filelist>`, the other moved lines are deleted, the new file holds the
    moved lines VERBATIM (paths, variables and trailing comments unchanged) - every other byte is untouched;
  * a line that carries anything besides the moved source is refused, never rewritten;
  * the plan's expectation `build_unchanged` makes the validation compare the effective build (source order,
    languages, libraries, include dirs, defines) of the original and of the edited copy.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from socrtl.services.build_service import BuildGraph, EntryKind, ManifestFormat, build_graph

from .context import PlanContext, Reject
from .models import EditFile, ExtractFilelist

_NEUTRAL = (EntryKind.BLANK, EntryKind.COMMENT)


def _rel(root: Path, p: Path) -> str | None:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def plan_extract_filelist(ctx: PlanContext, op: ExtractFilelist) -> None:
    project = ctx.project
    ctx.check("project-known", "the project is known (its filelists are needed)", project is not None,
              "pass the project (--project): the filelists are not part of the snapshot")
    graph: BuildGraph = build_graph(project, ctx.model, _project_env(project))  # type: ignore[arg-type]
    root = Path(graph.root_dir)
    ctx.check("has-sources", "at least one source is named", bool(op.sources), "nothing to move")

    # ---- the new filelist
    new_rel = PurePosixPath(op.filelist.replace("\\", "/")).as_posix()
    ctx.check("filelist-relative", f"'{new_rel}' is a path inside the project",
              not Path(new_rel).is_absolute() and ".." not in PurePosixPath(new_rel).parts, "give a path relative to the project root")
    ctx.check("filelist-suffix", "the new filelist ends in .f", new_rel.endswith(".f"), "use a .f file name")
    ctx.check("filelist-new", f"{new_rel} does not exist yet", not ctx.exists(new_rel), "refusing to overwrite or merge into an existing file")

    # ---- find the entries
    sources = [(m, e) for m in graph.manifests for e in m.entries if e.kind == EntryKind.SOURCE and e.active]
    picked = []
    for want in op.sources:
        w = want.replace("\\", "/")
        hits = [(m, e) for m, e in sources
                if e.raw_text == want or (e.resolved_value or "") == w or (e.resolved_value or "").endswith("/" + w.lstrip("/"))]
        ctx.check("source-found", f"source '{want}' is listed in a filelist", bool(hits),
                  f"not found.{ctx.suggest(w, [Path(e.resolved_value or '').name for _, e in sources])}")
        ctx.check("source-unique", f"'{want}' names one entry", len(hits) == 1,
                  f"{len(hits)} entries match: " + ", ".join(sorted({e.resolved_value or '' for _, e in hits})[:4]))
        if hits[0] not in picked:
            picked.append(hits[0])
    mans = {m.manifest_id for m, _ in picked}
    ctx.check("one-manifest", "all sources are listed in the same filelist", len(mans) == 1,
              "they are in " + ", ".join(sorted(mans)))
    m = picked[0][0]
    ctx.check("manifest-format", "the manifest is a Verilog filelist (.f)", m.format == ManifestFormat.VERILOG_F,
              f"{m.format.value} manifests are NOT IMPLEMENTED for this operation (project.yaml sources use `edit add-ip`)")
    ctx.check("manifest-writable", f"{m.path.logical} may be edited", m.editability.value == "WRITABLE" and m.ownership.value == "PROJECT",
              f"{m.path.logical} is {m.ownership.value}/{m.editability.value}")
    mrel = _rel(root, Path(m.path.resolved))
    ctx.check("manifest-inside", "the filelist is inside the project tree", mrel is not None, "outside the project root")
    assert mrel is not None

    ents = [e for _, e in picked]
    ctx.check("default-library", "the sources are in the default library (work)",
              all((e.library or "work") == "work" for e in ents),
              "moving sources of another library needs library options in the new file: NOT IMPLEMENTED")
    lines_of = {e.source_region.line for e in ents if e.source_region}
    ctx.check("lines-known", "every entry has a known line", len(lines_of) == len(ents) and all(e.source_region for e in ents),
              "an entry shares a line with another moved source or has no location")
    by_line: dict[int, list] = {}
    for e in m.entries:
        if e.source_region:
            by_line.setdefault(e.source_region.line, []).append(e)
    for ln in sorted(lines_of):
        others = [x for x in by_line[ln] if x.kind not in _NEUTRAL and x not in ents]
        ctx.check("line-only-source", f"line {ln} holds only the moved source (a trailing comment is moved with it)",
                  not others and sum(1 for x in by_line[ln] if x.kind == EntryKind.SOURCE) == 1,
                  f"line {ln} also holds: {', '.join(x.raw_text for x in others) or 'several sources'}")
    lo, hi = min(lines_of), max(lines_of)
    between = [e for ln in range(lo, hi + 1) if ln not in lines_of for e in by_line.get(ln, []) if e.kind not in _NEUTRAL]
    ctx.check("contiguous", "the moved sources are adjacent in compile order",
              not between, "between them: " + ", ".join(f"{e.kind.value} {e.raw_text}" for e in between[:4]) +
              " (moving them would change the compile order)")
    ctx.check("not-conditional", "no moved source sits inside a conditional",
              all(e.condition_id is None for e in ents), "a source inside a conditional cannot be moved")

    # ---- text edits, line based (the same line splitting as the manifest reader)
    data = ctx.read(mrel)
    text = data.decode("utf-8")
    pieces = text.splitlines(keepends=True)
    nl = "\r\n" if "\r\n" in text else "\n"
    starts: list[int] = []
    pos = 0
    for p in pieces:
        starts.append(pos)
        pos += len(p.encode("utf-8"))
    first = lo
    body = [pieces[ln - 1].rstrip("\r\n") for ln in sorted(lines_of)]
    indent = pieces[first - 1][: len(pieces[first - 1]) - len(pieces[first - 1].lstrip())]
    for ln in sorted(lines_of):
        s = starts[ln - 1]
        e = s + len(pieces[ln - 1].encode("utf-8"))
        if ln == first:
            term = pieces[ln - 1][len(pieces[ln - 1].rstrip("\r\n")):]
            ctx.add_edit(mrel, s, e, f"{indent}-f {new_rel}{term}", f"include the new filelist {new_rel}")
        else:
            ctx.add_edit(mrel, s, e, "", f"moved to {new_rel}")
    ctx.add_create(new_rel, nl.join(body) + nl, f"filelist holding {len(body)} source(s) moved out of {mrel}")

    names = [Path(e.resolved_value or "").name for e in ents]
    ctx.expectations.append({"kind": "build_unchanged", "manifest": mrel, "filelist": new_rel, "moved": names})
    ctx.notes.append(f"move {len(body)} source(s) ({', '.join(names)}) from {mrel} into the new nested filelist {new_rel}")
    ctx.report_extra.setdefault("filelists_extracted", []).append(
        {"from": mrel, "to": new_rel, "sources": names, "included_by": f"-f {new_rel}"})


def plan_edit_file(ctx: PlanContext, op: EditFile) -> None:
    f = next((x for x in ctx.model.files if x.rel_path == op.file), None)
    ctx.check("file-known", f"'{op.file}' is a compiled source of the snapshot", f is not None,
              f"unknown file.{ctx.suggest(op.file, [x.rel_path for x in ctx.model.files])}")
    assert f is not None
    ctx.check("file-writable", f"{op.file} may be edited", f.writable and f.origin.value == "DIRECT_SOURCE",
              f"{op.file} is {f.origin.value}{'' if f.writable else ' / read-only'}: generated, vendor and read-only files are never edited")
    ctx.check("file-bytes-match", "the compiler saw exactly the bytes on disk (UTF-8)", f.bytes_match_compiler_text,
              "the file is not plain UTF-8: a text edit could shift offsets")
    old = ctx.read(op.file).decode("utf-8")
    new = op.new_text
    if "\r\n" in old and "\r" not in new:  # keep the file's line endings
        new = new.replace("\n", "\r\n")
    ctx.check("text-changed", "the new text differs from the file", new != old, "nothing changed")
    ctx.replace_file_text(op.file, old, new, "edited as text")
    ctx.expectations.append({"kind": "free_edit", "file": op.file})
    ctx.notes.append(f"edit {op.file} as text ({abs(len(new) - len(old))} character(s) {'added' if len(new) >= len(old) else 'removed'})")


def register_source(ctx: PlanContext, rel_new: str, near_rel: str, reason: str) -> str:
    """Make a NEW source file part of the build, next to an existing one (``near_rel``, e.g. the parent module's file):

    * if ``near_rel`` is listed in a writable project ``.f``: one line is inserted just before it, written in the same style
      (the neighbour's text with its file name replaced when both live in the same directory, else a path relative to the .f);
    * otherwise project.yaml gets a ``sources`` group (only when it lists sources literally).
    Returns where it was registered."""
    from socrtl.source.patch_engine import sha256_bytes

    from .projectfile import ProjectFileError, sources_group_edit

    project = ctx.project
    ctx.check("project-known", "the project is known (the new file must be registered)", project is not None,
              "pass the project (--project): the new file must be registered in the build")
    graph = build_graph(project, ctx.model, _project_env(project))  # type: ignore[arg-type]
    root = Path(graph.root_dir)
    near_abs = (root / near_rel).resolve().as_posix()
    for m in graph.manifests:
        if m.format.value != "VERILOG_F":
            continue
        e = next((x for x in m.entries if x.kind == EntryKind.SOURCE and x.active and x.path and x.path.resolved == near_abs), None)
        if e is None:
            continue
        ctx.check("filelist-writable", f"{m.path.logical} may be edited", m.editability.value == "WRITABLE" and m.ownership.value == "PROJECT",
                  f"{m.path.logical} (which lists {near_rel}) is {m.ownership.value}/{m.editability.value}")
        ctx.check("filelist-line", f"the line of {near_rel} in {m.path.logical} is known", e.source_region is not None, "unknown line")
        frel = _rel(root, Path(m.path.resolved))
        ctx.check("filelist-inside", f"{m.path.logical} is inside the project", frel is not None, "outside the project root")
        assert frel is not None and e.source_region is not None
        ctx.check("filelist-fresh", f"{frel} is unchanged since the compile", sha256_bytes(ctx.read(frel)) == m.content_hash,
                  f"{frel} changed after the last compile: recompile first")
        data = ctx.read(frel)
        lines = data.split(b"\n")
        start = sum(len(x) + 1 for x in lines[:e.source_region.line - 1])
        line = lines[e.source_region.line - 1].decode("utf-8", "replace")
        indent = line[:len(line) - len(line.lstrip())]
        raw = e.raw_text.strip()
        new_name = PurePosixPath(rel_new).name
        if PurePosixPath(rel_new).parent == PurePosixPath(near_rel).parent and raw.endswith(PurePosixPath(near_rel).name):
            text = raw[: -len(PurePosixPath(near_rel).name)] + new_name
        else:
            text = os.path.relpath((root / rel_new).as_posix(), (root / frel).parent.as_posix()).replace("\\", "/")
        eol = "\r\n" if data[start + len(lines[e.source_region.line - 1]) - 1:start + len(lines[e.source_region.line - 1])] == b"\r" else "\n"
        ctx.add_edit(frel, start, start, f"{indent}{text}{eol}", reason)
        return f"{frel} (before {near_rel})"
    # project.yaml with literal sources
    mp = getattr(project, "manifest_path", None)
    ctx.check("project-manifest", "project.yaml is known", mp is not None, "pass the project (--project)")
    ctx.check("one-project-edit", "no other operation of this plan edits project.yaml", not ctx.project_edited,
              "plan the operations one after the other")
    ctx.project_edited = True
    mrel = _rel(root, Path(mp))  # type: ignore[arg-type]
    ctx.check("project-inside", "project.yaml is inside the project root", mrel is not None, "it cannot be edited")
    assert mrel is not None
    ctx.check("project-manifest-fresh", "project.yaml is unchanged since the compile",
              sha256_bytes(ctx.read(mrel)) == ctx.model.project.manifest_sha256, "project.yaml changed after the last compile: recompile first")
    try:
        a, b, t = sources_group_edit(ctx.read(mrel).decode("utf-8"), [rel_new], None)
    except ProjectFileError as exc:
        raise Reject(f"{near_rel} is not listed in a project .f and project.yaml cannot take the new file ({exc})") from None
    ctx.add_edit(mrel, a, b, t, reason)
    return mrel

def _project_env(project) -> dict[str, str]:
    """Environment + project.yaml env: defaults (as load_project), for re-reading the filelists."""
    from socrtl.services.project_service.loader import manifest_env

    return manifest_env(project)

