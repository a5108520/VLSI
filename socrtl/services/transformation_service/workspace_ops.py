"""Workspace operations: what goes into the build, edited in project.yaml - never RTL.

* ``create_file``    - a new file in the project tree (refused if it exists; never overwrites);
* ``add_sources``    - list workspace files as sources (appended to a matching ``sources`` group, or a new group);
* ``remove_sources`` - unlist sources (the files stay on disk); only files project.yaml lists literally;
* ``add_catalog``    - an IP catalog directory under ``ip.catalogs``.

project.yaml is edited with :mod:`.projectfile` (YAML node positions: comments and layout survive). The plan is
validated like every other: the copy is recompiled, and a source that does not parse / compile / elaborate blocks it.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from .context import PlanContext, Reject
from .models import AddCatalog, AddSources, CreateFile, RemoveSources

LANG_BY_EXT = {".sv": "systemverilog", ".v": "verilog", ".vhd": "vhdl", ".vhdl": "vhdl"}
INCLUDE_EXT = (".svh", ".vh", ".h", ".inc")


def norm_rel(p: str) -> str:
    """A clean project-relative POSIX path, or Reject (absolute paths, '..', empty names)."""
    s = p.strip().replace("\\", "/")
    pp = PurePosixPath(s)
    if not s or pp.is_absolute() or (len(s) > 1 and s[1] == ":") or any(x in ("..", "") for x in s.split("/")):
        raise Reject(f"'{p}' must be a path inside the project (relative, no '..')")
    return pp.as_posix()


def language_of(rel: str, given: str | None) -> str:
    if given:
        return given
    ext = PurePosixPath(rel).suffix.lower()
    if ext in INCLUDE_EXT:
        raise Reject(f"{rel} is an include file: it is found through `include_dirs`, not listed as a source")
    if ext not in LANG_BY_EXT:
        raise Reject(f"{rel}: unknown HDL extension '{ext}' (pass the language)")
    return LANG_BY_EXT[ext]


def _manifest(ctx: PlanContext) -> tuple[Path, str]:
    """(project root, project.yaml relative path), checked fresh and edited once per plan."""
    from socrtl.source.patch_engine import sha256_bytes

    mp = getattr(ctx.project, "manifest_path", None)
    ctx.check("project-known", "the project manifest is available", mp is not None,
              "pass the project (--project): project.yaml is edited")
    root = ctx.tree_path("").resolve()
    try:
        mrel = Path(mp).resolve().relative_to(root).as_posix()  # type: ignore[arg-type]
    except ValueError:
        mrel = None
    ctx.check("project-inside", "project.yaml is inside the project root", mrel is not None, "it cannot be edited")
    assert mrel is not None
    ctx.check("project-manifest-fresh", "project.yaml is unchanged since the compile",
              sha256_bytes(ctx.read(mrel)) == ctx.model.project.manifest_sha256,
              "project.yaml changed after the last compile: Build & Check first")
    ctx.check("one-project-edit", "no other operation of this plan edits project.yaml", not ctx.project_edited,
              "plan the project.yaml changes one after the other")
    ctx.project_edited = True
    return root, mrel


def plan_create_file(ctx: PlanContext, op: CreateFile) -> None:
    rel = norm_rel(op.file)
    ctx.check("file-new", f"{rel} does not exist yet", not ctx.exists(rel), f"{rel} already exists: it is never overwritten")
    ctx.check("file-not-meta", f"{rel} is not a SoC Builder file", not rel.startswith((".socrtl/", "changes/")) and rel != "project.yaml",
              "project.yaml, .socrtl/ and changes/ are managed by SoC Builder")
    text = op.text if op.text.endswith("\n") or not op.text else op.text + "\n"
    ctx.add_create(rel, text, "new file")
    ctx.expectations.append({"kind": "workspace_changed", "created": [rel]})
    ctx.notes.append(f"create {rel} ({len(text.splitlines())} line(s))")


def plan_add_sources(ctx: PlanContext, op: AddSources) -> None:
    from .projectfile import ProjectFileError, add_files_edit

    ctx.check("has-files", "at least one file is named", bool(op.files), "nothing to add")
    rels = [norm_rel(f) for f in op.files]
    compiled = {f.rel_path for f in ctx.model.files}
    listed = {ctx.project.rel(s.path) for s in getattr(ctx.project, "sources", ())} if ctx.project is not None else set()  # type: ignore[attr-defined]
    for r in rels:
        ctx.check("source-exists", f"{r} exists (or is created by this plan)", ctx.exists(r), f"{r} not found in the project tree")
        ctx.check("source-new", f"{r} is not a source yet", r not in compiled and r not in listed, f"{r} is already part of the build")
    lang_map = {norm_rel(k): v for k, v in op.languages.items()}
    lib_map = {norm_rel(k): v for k, v in op.libraries.items()}
    extra = sorted((set(lang_map) | set(lib_map)) - set(rels))
    ctx.check("map-files", "languages / libraries name only files of this operation", not extra, f"not in files: {', '.join(extra)}")
    by_lang: dict[tuple[str, str | None], list[str]] = {}
    for r in rels:
        by_lang.setdefault((lang_map.get(r) or language_of(r, op.language), lib_map.get(r, op.library)), []).append(r)
    root, mrel = _manifest(ctx)
    old = ctx.read(mrel).decode("utf-8")
    new = old
    try:
        for (lang, lib), files in by_lang.items():
            a, b, t = add_files_edit(new, files, lang, lib)
            new = new[:a] + t + new[b:]
    except ProjectFileError as exc:
        raise Reject(f"project.yaml cannot take the new source(s) safely: {exc}") from None
    ctx.replace_file_text(mrel, old, new, "list new source file(s)")
    ctx.expectations.append({"kind": "sources_changed", "added": rels, "removed": []})
    ctx.notes.append(f"add {len(rels)} source file(s) to {mrel}: {', '.join(rels)}")


def plan_remove_sources(ctx: PlanContext, op: RemoveSources) -> None:
    from .projectfile import ProjectFileError, remove_sources_edits

    ctx.check("has-files", "at least one file is named", bool(op.files), "nothing to remove")
    rels = [norm_rel(f) for f in op.files]
    root, mrel = _manifest(ctx)
    text = ctx.read(mrel).decode("utf-8")
    want = {(root / r).resolve(): r for r in rels}
    hit: set[str] = set()

    def is_removed(v: str) -> bool:
        p = Path(v)
        r = want.get((p if p.is_absolute() else root / p).resolve())
        if r is not None:
            hit.add(r)
        return r is not None

    try:
        spans = remove_sources_edits(text, is_removed)
    except ProjectFileError as exc:
        raise Reject(f"project.yaml cannot be edited safely: {exc}") from None
    missing = [r for r in rels if r not in hit]
    ctx.check("sources-listed", "every file is listed literally in project.yaml", not missing,
              f"{', '.join(missing)}: not listed in project.yaml (listed through a filelist? edit the .f instead)")
    new = text
    for a, b in sorted(spans, reverse=True):
        new = new[:a] + new[b:]
    ctx.replace_file_text(mrel, text, new, "unlist source file(s) (the files stay on disk)")
    ctx.expectations.append({"kind": "sources_changed", "added": [], "removed": rels})
    ctx.notes.append(f"remove {len(rels)} source file(s) from {mrel} (files kept): {', '.join(rels)}")


def plan_add_catalog(ctx: PlanContext, op: AddCatalog) -> None:
    from .projectfile import ProjectFileError, ip_catalog_edit

    root = ctx.tree_path("").resolve()
    p = Path(op.path)
    absolute = (p if p.is_absolute() else root / p).resolve()
    ctx.check("catalog-dir", f"{op.path} is a directory", absolute.is_dir(), f"{op.path}: directory not found")
    try:
        ref = absolute.relative_to(root).as_posix()
    except ValueError:
        ref = absolute.as_posix()
    _, mrel = _manifest(ctx)
    text = ctx.read(mrel).decode("utf-8")
    try:
        edit = ip_catalog_edit(text, ref)
    except ProjectFileError as exc:
        raise Reject(f"project.yaml cannot be edited safely: {exc}") from None
    ctx.check("catalog-new", f"{ref} is not a catalog yet", edit is not None, f"{ref} is already an IP catalog of the project")
    assert edit is not None
    a, b, t = edit
    ctx.replace_file_text(mrel, text, text[:a] + t + text[b:], "register an IP catalog")
    ctx.expectations.append({"kind": "workspace_changed", "catalog": ref})
    ctx.notes.append(f"add IP catalog {ref} to {mrel}")
