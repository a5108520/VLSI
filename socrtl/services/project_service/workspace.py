"""The project folder as a workspace (the GUI Explorer): every file and folder under the project root, marked with
its role in the build (listed in project.yaml / compiled / include / filelist / IP catalog).

Only two things are written here, both outside the build: a new folder, and a new file that is NOT listed as a
source. Anything that changes the build (listing / unlisting sources, IP catalogs, a new file that is listed) is a
change set (create_file / add_sources / remove_sources / add_catalog): planned, validated, reviewed, applied.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
from typing import Any

SKIP_DIRS = {".socrtl", "changes", ".git", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".idea", ".vscode"}
HDL_EXT = {".sv": "hdl", ".v": "hdl", ".vhd": "hdl", ".vhdl": "hdl", ".svh": "include", ".vh": "include",
           ".h": "include", ".inc": "include", ".f": "filelist", ".fl": "filelist", ".yaml": "yaml", ".yml": "yaml"}
MAX_ENTRIES = 5000


class WorkspaceError(Exception):
    pass


def safe_rel(root: Path, rel: str) -> Path:
    """The absolute path of ``rel`` inside ``root`` (refuses absolute paths, '..' and SoC Builder's own folders)."""
    s = rel.strip().replace("\\", "/").strip("/")
    parts = s.split("/") if s else []
    if not parts or any(p in ("", ".", "..") for p in parts) or PurePosixPath(s).is_absolute() or (len(s) > 1 and s[1] == ":"):
        raise WorkspaceError(f"'{rel}' must be a path inside the project (relative, no '..')")
    if parts[0] in SKIP_DIRS or s == "project.yaml":
        raise WorkspaceError(f"'{rel}': project.yaml, .socrtl/ and changes/ are managed by SoC Builder")
    p = (root / s).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError as exc:
        raise WorkspaceError(f"'{rel}' is outside the project") from exc
    return p


def _rel(root: Path, p: Path) -> str | None:
    try:
        return Path(p).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def tree(project: Any, compiled: set[str], manifest_sha256: str | None = None) -> dict[str, Any]:
    """The workspace listing. ``compiled``: rel paths of the snapshot's files; ``manifest_sha256``: project.yaml as compiled."""
    root = Path(project.root_dir).resolve()
    listed = {r for r in (_rel(root, s.path) for s in project.sources) if r}
    catalogs = [_rel(root, c) or Path(c).as_posix() for c in getattr(project, "ip_catalogs", ())]
    incdirs = {r for r in (_rel(root, d) for d in getattr(project, "include_dirs", ())) if r}
    entries: list[dict[str, Any]] = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        base = Path(dirpath)
        rel_dir = _rel(root, base) or ""
        rel_dir = "" if rel_dir == "." else rel_dir
        for d in dirnames:
            r = f"{rel_dir}/{d}" if rel_dir else d
            entries.append({"path": r, "dir": True, "catalog": r in catalogs, "include_dir": r in incdirs})
        for f in sorted(filenames):
            r = f"{rel_dir}/{f}" if rel_dir else f
            entries.append({"path": r, "dir": False, "kind": HDL_EXT.get(Path(f).suffix.lower(), "other"),
                            "in_project": r in listed, "compiled": r in compiled})
        if len(entries) > MAX_ENTRIES:
            truncated = True
            break
    mp = Path(project.manifest_path)
    changed = None
    if manifest_sha256 and mp.is_file():
        changed = hashlib.sha256(mp.read_bytes()).hexdigest() != manifest_sha256
    return {"root": root.as_posix(), "project_file": _rel(root, mp) or mp.as_posix(), "entries": entries[:MAX_ENTRIES],
            "truncated": truncated, "catalogs": catalogs, "manifest_changed": changed,
            "not_in_project": sorted(e["path"] for e in entries if not e["dir"] and e.get("kind") == "hdl" and not e["in_project"]
                                     and not e["compiled"])[:200]}


def create_folder(root: Path, rel: str) -> str:
    p = safe_rel(root, rel)
    if p.exists():
        raise WorkspaceError(f"'{rel}' already exists")
    p.mkdir(parents=True)
    return _rel(root, p) or rel


def create_file(root: Path, rel: str, text: str = "") -> str:
    """A new file that is NOT part of the build (list it with add_sources). Never overwrites."""
    p = safe_rel(root, rel)
    if p.exists():
        raise WorkspaceError(f"'{rel}' already exists: it is never overwritten")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "x", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return _rel(root, p) or rel


MAX_TEXT = 4 * 1024 * 1024


def read_text(root: Path, rel: str) -> dict[str, Any]:
    """Any text file of the project tree (project.yaml included) for viewing."""
    s = rel.strip().replace("\\", "/")
    p = (root / s).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError as exc:
        raise WorkspaceError(f"'{rel}' is outside the project") from exc
    if not p.is_file():
        raise WorkspaceError(f"'{rel}' not found")
    data = p.read_bytes()
    if len(data) > MAX_TEXT or b"\0" in data[:8192]:
        raise WorkspaceError(f"'{rel}' is not a text file the editor can show")
    ext = p.suffix.lower()
    lang = "vhdl" if ext in (".vhd", ".vhdl") else "systemverilog" if ext in HDL_EXT and HDL_EXT[ext] in ("hdl", "include") else \
        "yaml" if ext in (".yaml", ".yml") else "plaintext"
    return {"rel_path": _rel(root, p) or rel, "text": data.decode("utf-8", "replace"), "language": lang,
            "sha256": hashlib.sha256(data).hexdigest()}


def save_text(root: Path, rel: str, text: str, base_sha256: str, in_build: set[str]) -> str:
    """Save a workspace file that is NOT part of the build (files in the build: Validate & Review = edit_file)."""
    p = safe_rel(root, rel)
    r = _rel(root, p) or rel
    if r in in_build:
        raise WorkspaceError(f"{r} is part of the build: save it with Validate & Review (a validated edit)")
    if not p.is_file():
        raise WorkspaceError(f"'{rel}' not found")
    if hashlib.sha256(p.read_bytes()).hexdigest() != base_sha256:
        raise WorkspaceError(f"{r} changed on disk since it was opened: reopen it")
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return r


def skeleton(rel: str) -> str:
    """A starting text for a new HDL file, named after the file."""
    name = PurePosixPath(rel).stem
    ident = "".join(c if c.isalnum() or c == "_" else "_" for c in name) or "new_module"
    if ident[0].isdigit():
        ident = "m_" + ident
    ext = PurePosixPath(rel).suffix.lower()
    if ext in (".vhd", ".vhdl"):
        return (f"library ieee;\nuse ieee.std_logic_1164.all;\n\nentity {ident} is\n  port (\n    clk : in std_logic\n  );\n"
                f"end entity;\n\narchitecture rtl of {ident} is\nbegin\nend architecture;\n")
    if ext == ".v":
        return f"module {ident} (\n  input wire clk\n);\n\nendmodule\n"
    if ext == ".sv":
        return f"module {ident} (\n  input logic clk\n);\n\nendmodule\n"
    return ""
