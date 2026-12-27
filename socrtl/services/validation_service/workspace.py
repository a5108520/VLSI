"""Temporary workspace: a copy of the project's compiled sources with the planned edits applied.

The original tree is never touched. Files outside the project root are referenced in place
(they cannot be edited, and the planner refuses to edit them). The workspace keeps the *same
root-relative layout*, so snapshot ids and object ids are identical to a compile of the real tree.

Staging avoids byte copies on large SoCs:
- Untouched subdirectories (with no planned edits underneath) are linked in one syscall via a
  directory symlink (POSIX / Windows Dev Mode) or NTFS junction (Windows local volumes), avoiding
  walking or linking thousands of files under ``include_dirs`` (including ``+incdir+.``) and clean
  IP directories.
- Remaining untouched files are hard-linked (same filesystem), or symlinked (cross-filesystem when
  not sharing a directory with edited files), falling back to ``shutil.copy2`` only when neither is
  permitted.
- Edited files are always written as fresh real files (any link is unlinked first).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from socrtl.model.schema import DesignModel
from socrtl.services.project_service import ResolvedProject
from socrtl.services.project_service.models import norm_path

_ROOT_IGNORE = frozenset({"db", "logs", "changes", ".git"})
_STAGE_THREADS = 16


class _WorkspaceProject(ResolvedProject):
    """A ``ResolvedProject`` rooted at a temporary validation workspace.

    Preserves lexical root-relative paths even when untouched files or directories inside the
    workspace are symlinks or junctions pointing back to ``source_root`` (on POSIX,
    ``ResolvedProject.rel`` calls ``realpath``, which would otherwise follow symlinks out of the
    workspace and alter ``canonical_config`` / ``snapshot_id``).
    """

    source_root: Path | None = None

    def rel(self, p: Path) -> str:
        ap = Path(os.path.normpath(os.path.abspath(p)))
        for base in (self.root_dir, self.source_root):
            if base is None:
                continue
            try:
                return ap.relative_to(base).as_posix()
            except ValueError:
                pass
        return super().rel(p)


@dataclass
class Workspace:
    root: Path
    project: ResolvedProject
    source_root: Path | None = None
    _dir_links: tuple[Path, ...] = ()

    def cleanup(self) -> None:
        # Remove directory symlinks / NTFS junctions explicitly before rmtree so we never rely on
        # platform/Python-version rmtree semantics for reparse points.
        for d in self._dir_links:
            try:
                if d.is_symlink():
                    os.unlink(d)
                elif os.name == "nt" and os.path.isdir(d):
                    os.rmdir(d)
            except OSError:
                pass
        shutil.rmtree(self.root.parent, ignore_errors=True)


def create_workspace(project: ResolvedProject, model: DesignModel, new_files: dict[str, bytes],
                     parent: Path | None = None, also_copy: tuple[str, ...] = ()) -> Workspace:
    """A temporary copy of the project tree with the plan's files. ``also_copy``: more files of the tree to copy (files
    the plan lists as sources for the first time - they were never compiled, so they are not in ``model.files``)."""
    base = Path(tempfile.mkdtemp(prefix="socbuilder-ws-", dir=str(_work_parent(project, parent))))
    root = (base / "ws").resolve()
    root.mkdir()
    src_root = project.root_dir.resolve()
    raw_src_root = norm_path(project.root_dir)
    base_resolved = base.resolve()

    rel_cache: dict[Path, Path | None] = {}

    def rel_inside(p: Path) -> Path | None:
        if p in rel_cache:
            return rel_cache[p]
        np = norm_path(p)
        for cand_root in (src_root, raw_src_root):
            try:
                r = np.relative_to(cand_root)
                rel_cache[p] = r
                return r
            except ValueError:
                pass
        try:
            r = p.resolve().relative_to(src_root)
        except ValueError:
            r = None
        rel_cache[p] = r
        return r

    def inside(p: Path) -> bool:
        return rel_inside(p) is not None

    # Directories that contain edited files (or the workspace itself if created inside src_root)
    # must be materialized as real directories; every clean subdirectory can be linked in 1 syscall.
    new_rels: set[str] = set()
    dirty_dirs: set[str] = {""}  # "" == src_root itself
    for rel_str in new_files:
        rp = Path(rel_str).as_posix()
        new_rels.add(rp)
        cur = rp.rpartition("/")[0]
        while cur and cur not in dirty_dirs:
            dirty_dirs.add(cur)
            cur = cur.rpartition("/")[0]

    ws_in_src: Path | None = rel_inside(base_resolved)
    ws_ignore_rel: str | None = None
    if ws_in_src is not None:
        ws_ignore_rel = ws_in_src.as_posix()
        cur = ws_ignore_rel
        while cur and cur not in dirty_dirs:
            dirty_dirs.add(cur)
            cur = cur.rpartition("/")[0]

    linked_dir_rels: set[str] = set()
    dir_links: list[Path] = []
    dir_link_supported = True
    pending_files: dict[str, tuple[Path, Path, bool]] = {}  # rel_posix -> (src, dst, allow_symlink)

    def under_linked_dir(rel_posix: str) -> bool:
        if not linked_dir_rels:
            return False
        cur = rel_posix.rpartition("/")[0]
        while cur:
            if cur in linked_dir_rels:
                return True
            cur = cur.rpartition("/")[0]
        return False

    def try_link_clean_dir(src_dir: Path, rel_posix: str) -> bool:
        nonlocal dir_link_supported
        if not dir_link_supported or not rel_posix or rel_posix in dirty_dirs or rel_posix in linked_dir_rels:
            return False
        dst_dir = root / rel_posix
        if dst_dir.exists() or dst_dir.is_symlink():
            return False
        dst_dir.parent.mkdir(parents=True, exist_ok=True)
        if _try_link_dir(src_dir, dst_dir):
            linked_dir_rels.add(rel_posix)
            dir_links.append(dst_dir)
            return True
        dir_link_supported = False
        return False

    def queue_file(src_path: Path, rel_posix: str) -> None:
        if rel_posix in new_rels or rel_posix in pending_files or under_linked_dir(rel_posix):
            return
        parent_rel = rel_posix.rpartition("/")[0]
        # Avoid file symlinks inside dirty directories so relative `include`s next to edited
        # files/subdirectories always resolve against the workspace tree rather than src_root.
        allow_symlink = parent_rel not in dirty_dirs
        pending_files[rel_posix] = (src_path, root / rel_posix, allow_symlink)

    def stage_dir(cur_src: Path, cur_rel: str) -> None:
        if cur_rel and (cur_rel in linked_dir_rels or under_linked_dir(cur_rel)):
            return
        if cur_rel and cur_rel not in dirty_dirs:
            if try_link_clean_dir(cur_src, cur_rel):
                return
        cur_dst = root / cur_rel if cur_rel else root
        cur_dst.mkdir(parents=True, exist_ok=True)
        is_root = cur_rel == ""
        try:
            it = os.scandir(cur_src)
        except OSError:
            return
        with it:
            for entry in it:
                name = entry.name
                if name == ".socrtl" or (is_root and name in _ROOT_IGNORE):
                    continue
                sub_rel = f"{cur_rel}/{name}" if cur_rel else name
                if sub_rel == ws_ignore_rel:
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    if sub_rel not in dirty_dirs and try_link_clean_dir(Path(entry.path), sub_rel):
                        continue
                    stage_dir(Path(entry.path), sub_rel)
                else:
                    queue_file(Path(entry.path), sub_rel)

    # 1. Include directories (shallowest first, deduplicated): clean subtrees are linked in 1 syscall
    inc_entries: list[tuple[str, Path]] = []
    seen_inc: set[str] = set()
    for inc in project.include_dirs:
        rel = rel_inside(inc)
        if rel is None:
            continue
        rpos = "" if rel == Path(".") else rel.as_posix()
        if rpos in seen_inc:
            continue
        seen_inc.add(rpos)
        inc_entries.append((rpos, src_root / rel if rpos else src_root))
    inc_entries.sort(key=lambda x: (0 if x[0] == "" else x[0].count("/") + 1, x[0]))
    for rpos, inc_path in inc_entries:
        if inc_path.is_dir():
            stage_dir(inc_path, rpos)

    # 2. Compiled files from model.files: directory-link clean ancestor directories when possible
    copied: set[str] = set()
    for f in model.files:  # every compiled file (sources, includes) that lives under the root
        p = Path(f.path)
        rel = rel_inside(p)
        if rel is None:
            continue
        rpos = rel.as_posix()
        copied.add(rpos)
        if rpos in new_rels or under_linked_dir(rpos):
            continue
        # Link the highest clean ancestor directory (if any) so all untouched files in that subtree
        # are staged in a single syscall.
        parent = rpos.rpartition("/")[0]
        top_clean = ""
        while parent and parent not in dirty_dirs:
            top_clean = parent
            parent = parent.rpartition("/")[0]
        if top_clean and try_link_clean_dir(src_root / top_clean, top_clean):
            continue
        queue_file(p, rpos)

    # 3. Manifest, filelists, IP manifests, and newly added existing files
    for extra in (project.manifest_path, *_filelists(project)):
        rel = rel_inside(extra)
        if rel is not None and extra.is_file():
            queue_file(extra, rel.as_posix())
    for mp, _ in project.ip_manifests:  # IP manifests (interface declarations) are part of the compile input
        rel = rel_inside(mp)
        if rel is not None and mp.is_file():
            queue_file(mp, rel.as_posix())
    for rel_str in also_copy:
        rpos = Path(rel_str).as_posix()
        if rpos in new_rels or under_linked_dir(rpos):
            continue
        p = src_root / rel_str
        if p.is_file() and inside(p):
            queue_file(p, rpos)

    # Materialize remaining individual files (concurrently when large)
    if pending_files:
        items = list(pending_files.values())
        for d in {dst.parent for _, dst, _ in items}:
            d.mkdir(parents=True, exist_ok=True)
        if len(items) > 32:
            with ThreadPoolExecutor(max_workers=_STAGE_THREADS) as ex:
                list(ex.map(lambda it: _link_or_copy(it[0], it[1], allow_symlink=it[2]), items))
        else:
            for src_p, dst_p, allow_sym in items:
                _link_or_copy(src_p, dst_p, allow_symlink=allow_sym)

    # 4. Write planned edits as fresh real files (never write through a hard link or symlink)
    for rel_str, data in new_files.items():
        dst = root / rel_str
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        dst.write_bytes(data)

    def remap(p: Path) -> Path:
        np = norm_path(p)
        try:
            np.relative_to(root)
            return p  # already inside workspace root (e.g. from load_project on edits_build)
        except ValueError:
            pass
        r = rel_inside(p)
        return (root / r) if r is not None else p

    manifest_rel_p = rel_inside(project.manifest_path)
    manifest_rel = manifest_rel_p.as_posix() if manifest_rel_p is not None else None
    edits_build = manifest_rel is not None and (manifest_rel in new_files or any(
        # an edited file of the tree that is not a compiled source is a filelist (.f, .list, .vf, nested -f ...)
        r.endswith(".f") or (r not in copied and (src_root / r).is_file()) for r in new_files))
    if edits_build:
        # the plan edits project.yaml or a filelist (sources / IP): the workspace compiles what the EDITED description
        # says. Path variables that point into the original tree (e.g. $SOC_ROOT) are pointed at the copy.
        from socrtl.services.project_service import load_project

        env = dict(os.environ)
        for k, v in list(env.items()):
            try:
                if v and Path(v).is_absolute() and inside(Path(v)):
                    env[k] = str(remap(Path(v)))
            except (OSError, ValueError):
                continue
        loaded = load_project(root / manifest_rel, env)  # type: ignore[operator]
        wproj = _to_workspace_project(loaded, root, src_root, remap)
        return Workspace(root=root, project=wproj, source_root=src_root, _dir_links=tuple(dir_links))

    wproj = _to_workspace_project(project, root, src_root, remap)
    return Workspace(root=root, project=wproj, source_root=src_root, _dir_links=tuple(dir_links))


def _to_workspace_project(project: ResolvedProject, root: Path, src_root: Path, remap) -> _WorkspaceProject:
    """Build a ``_WorkspaceProject`` with all in-tree paths remapped into ``root``."""
    data = {name: getattr(project, name) for name in ResolvedProject.model_fields}
    data.update({
        "root_dir": root,
        "manifest_path": remap(project.manifest_path),
        "sources": tuple(s.model_copy(update={"path": remap(s.path)}) for s in project.sources),
        "include_dirs": tuple(remap(p) for p in project.include_dirs),
        "vhdl_libraries": {k: tuple(remap(p) for p in v) for k, v in project.vhdl_libraries.items()},
        "ip_manifests": tuple((remap(p), h) for p, h in project.ip_manifests),
        "source_root": src_root,
    })
    return _WorkspaceProject.model_construct(**data)


def _work_parent(project: ResolvedProject, parent: Path | None) -> Path:
    """Where the temporary copies go: ``parent`` if given, else ``$SOCBUILDER_VALIDATE_DIR``, else ``<project>/.socrtl/validate``
    (next to project.yaml, on the same file system as the sources, so they can be hard-linked; never the system temp)."""
    if parent is not None:
        return parent
    env = os.environ.get("SOCBUILDER_VALIDATE_DIR")
    p = Path(env) if env else project.root_dir.resolve() / ".socrtl" / "validate"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OSError(f"cannot create the validation folder {p}: {exc} (set SOCBUILDER_VALIDATE_DIR to a writable folder)") from exc
    return p


def _try_link_dir(src: Path, dst: Path) -> bool:
    """Create a directory symlink (POSIX / Windows Dev Mode) or NTFS junction (Windows local disks)."""
    try:
        os.symlink(src, dst, target_is_directory=True)
        return True
    except OSError:
        pass
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(src), str(dst))
            return True
        except (ImportError, OSError):
            pass
    return False


def _link_or_copy(src: str | Path, dst: str | Path, *, allow_symlink: bool = True) -> str:
    """An unchanged file in the copy: hard link (same FS, no data copied), else symlink (cross-FS,
    no data copied, when ``allow_symlink`` is True), else ``shutil.copy2``. An existing entry is
    unlinked first so nothing is ever written THROUGH a link into the original file."""
    s, d = Path(src), Path(dst)
    if d.exists() or d.is_symlink():
        try:
            if os.path.samefile(s, d):
                return str(d)
        except OSError:
            pass
        d.unlink()
    try:
        os.link(s, d)
        return str(d)
    except OSError:
        pass
    if allow_symlink:
        try:
            os.symlink(s, d)
            return str(d)
        except OSError:
            pass
    shutil.copy2(s, d)
    return str(d)


def _filelists(project: ResolvedProject) -> list[Path]:
    """Filelists are not retained in ResolvedProject; re-read the manifest for them."""
    import yaml

    try:
        data = yaml.safe_load(project.manifest_path.read_text("utf-8")) or {}
    except Exception:  # noqa: BLE001 - manifest was valid when the project was loaded
        return []
    out = []
    for g in data.get("sources", []):
        if "filelist" in g:
            p = Path(g["filelist"])
            out.append((p if p.is_absolute() else project.manifest_path.parent / p).resolve())
    return out
