"""Temporary workspace: a copy of the project's compiled sources with the planned edits applied.

The original tree is never touched. Files outside the project root are referenced in place
(they cannot be edited, and the planner refuses to edit them). The workspace keeps the *same
root-relative layout*, so snapshot ids and object ids are identical to a compile of the real tree.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from socrtl.model.schema import DesignModel
from socrtl.services.project_service import ResolvedProject


@dataclass
class Workspace:
    root: Path
    project: ResolvedProject

    def cleanup(self) -> None:
        shutil.rmtree(self.root.parent, ignore_errors=True)


def create_workspace(project: ResolvedProject, model: DesignModel, new_files: dict[str, bytes],
                     parent: Path | None = None, also_copy: tuple[str, ...] = ()) -> Workspace:
    """A temporary copy of the project tree with the plan's files. ``also_copy``: more files of the tree to copy (files
    the plan lists as sources for the first time - they were never compiled, so they are not in ``model.files``)."""
    base = Path(tempfile.mkdtemp(prefix="socbuilder-ws-", dir=str(_work_parent(project, parent))))
    root = (base / "ws").resolve()
    root.mkdir()
    src_root = project.root_dir.resolve()

    def inside(p: Path) -> bool:
        try:
            p.resolve().relative_to(src_root)
            return True
        except ValueError:
            return False

    copied: set[str] = set()
    for f in model.files:  # every compiled file (sources, includes) that lives under the root
        p = Path(f.path)
        if inside(p):
            rel = p.resolve().relative_to(src_root)
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(p, dst)
            copied.add(rel.as_posix())
    # the manifest and any filelists it names (they define the compilation)
    for extra in (project.manifest_path, *_filelists(project)):
        if inside(extra) and extra.is_file():
            rel = extra.resolve().relative_to(src_root)
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(extra, dst)
    for inc in project.include_dirs:  # headers not seen by the compile are still part of the tree
        if inside(inc) and inc.is_dir():
            dst = root / inc.resolve().relative_to(src_root)
            shutil.copytree(inc, dst, dirs_exist_ok=True, copy_function=_link_or_copy, ignore=lambda d, names: [n for n in names if n == ".socrtl" or (Path(d).resolve() == src_root and n in ("db", "logs", "changes", ".git"))])
    for mp, _ in project.ip_manifests:  # IP manifests (interface declarations) are part of the compile input
        if inside(mp) and mp.is_file():
            dst = root / mp.resolve().relative_to(src_root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(mp, dst)
    for rel in also_copy:
        p = src_root / rel
        if rel not in new_files and p.is_file() and inside(p):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(p, root / rel)
    for rel, data in new_files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        dst = root / rel
        if dst.exists() or dst.is_symlink():
            dst.unlink()   # may be a hard link to the original file: never write through it
        dst.write_bytes(data)

    def remap(p: Path) -> Path:
        return root / p.resolve().relative_to(src_root) if inside(p) else p

    manifest_rel = project.manifest_path.resolve().relative_to(src_root).as_posix() if inside(project.manifest_path) else None
    edits_build = manifest_rel is not None and (manifest_rel in new_files or any(
        # an edited file of the tree that is not a compiled source is a filelist (.f, .list, .vf, nested -f ...)
        r.endswith(".f") or (r not in copied and (src_root / r).is_file()) for r in new_files))
    if edits_build:
        # the plan edits project.yaml or a filelist (sources / IP): the workspace compiles what the EDITED description
        # says. Path variables that point into the original tree (e.g. $SOC_ROOT) are pointed at the copy.
        import os

        from socrtl.services.project_service import load_project
        env = dict(os.environ)
        for k, v in list(env.items()):
            try:
                if v and Path(v).is_absolute() and inside(Path(v)):
                    env[k] = str(remap(Path(v)))
            except (OSError, ValueError):
                continue
        return Workspace(root=root, project=load_project(root / manifest_rel, env))  # type: ignore[operator]

    wproj = project.model_copy(update={
        "root_dir": root,
        "manifest_path": remap(project.manifest_path),
        "sources": tuple(s.model_copy(update={"path": remap(s.path)}) for s in project.sources),
        "include_dirs": tuple(remap(p) for p in project.include_dirs),
        "vhdl_libraries": {k: tuple(remap(p) for p in v) for k, v in project.vhdl_libraries.items()},
        "ip_manifests": tuple((remap(p), h) for p, h in project.ip_manifests),
    })
    return Workspace(root=root, project=wproj)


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


def _link_or_copy(src: str | Path, dst: str | Path) -> str:
    """An unchanged file in the copy: a hard link (no data copied), else a copy (another file system). An existing entry is
    replaced by unlinking it first, so nothing is ever written THROUGH a link into the original file."""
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
    except OSError:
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
