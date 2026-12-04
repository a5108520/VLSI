"""Syntax-preserving reading of the project's build descriptions into ``BuildManifest``s.

Same rules as ``project_service.filelist`` (that parser decides what a project compiles; this one must agree
with it and ADDITIONALLY keeps every comment, blank line, variable and ordering). A test pins that the source
order found here equals ``ResolvedProject.sources``.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

import yaml

from socrtl.services.project_service.filelist import (
    _ENV,
    _IGNORED,
    _IGNORED_PREFIX,
    _TOKEN,
    _UNC,
    _blank_block_comments,
    _expand,
    _libname,
    resolve_rel,
)
from socrtl.services.project_service.models import ProjectError, ResolvedProject

from .models import (
    BuildManifest,
    BuildPath,
    Editability,
    EntryKind,
    ManifestEntry,
    ManifestFormat,
    Ownership,
    SourceRegion,
)


def posix(p: Path | str) -> str:
    return Path(p).as_posix()


def make_path(raw: str, resolved: Path, root: Path, env: dict[str, str]) -> BuildPath:
    """raw as written, logical (reusable) and resolved (absolute) forms of one path."""
    used = {n: env[n] for m in _ENV.finditer(raw) for n in [next(g for g in m.groups() if g)] if n in env}
    r = resolved.resolve()
    if used:
        logical = raw
    else:
        try:
            logical = r.relative_to(root.resolve()).as_posix()
        except ValueError:
            logical = r.as_posix()
    return BuildPath(raw=raw, logical=logical, resolved=r.as_posix(), variables=used)


def sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def classify(path: Path, root: Path, ip_dirs: list[Path], origin: str = "DIRECT_SOURCE") -> tuple[Ownership, Editability]:
    """Ownership says WHO owns it; editability is decided separately from facts (existence, permissions, origin)."""
    r = path.resolve()
    try:
        r.relative_to(root.resolve())
        inside = True
    except ValueError:
        inside = False
    if origin == "GENERATED_SOURCE":
        own = Ownership.GENERATED
    elif origin == "VENDOR_SOURCE":
        own = Ownership.VENDOR
    elif not inside:
        own = Ownership.EXTERNAL
    elif any(_under(r, d) for d in ip_dirs) or _under(r, root.resolve() / "ip"):
        own = Ownership.IP_OWNED
    else:
        own = Ownership.PROJECT
    if own == Ownership.GENERATED:
        ed = Editability.GENERATED_ONLY
    elif not r.exists():
        ed = Editability.UNKNOWN
    elif own == Ownership.VENDOR or not os.access(r, os.W_OK):
        ed = Editability.READ_ONLY
    else:
        ed = Editability.WRITABLE
    return own, ed


def _under(p: Path, d: Path) -> bool:
    try:
        p.relative_to(d.resolve())
        return True
    except ValueError:
        return False


def _define_text(spec: str) -> str:
    return spec


class _Walker:
    def __init__(self, project: ResolvedProject, env: dict[str, str], ip_dirs: list[Path]) -> None:
        self.p = project
        self.root = project.root_dir
        self.env = env
        self.ip_dirs = ip_dirs
        self.manifests: dict[str, BuildManifest] = {}
        self.order: list[tuple[Path, str | None, ManifestEntry]] = []  # SOURCE entries in compile order
        self.notes: list[str] = []

    def mid(self, path: Path) -> str:
        try:
            rel = path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            rel = path.resolve().as_posix()
        return f"manifest:{rel}"

    # ------------------------------------------------------------------------------- .f files
    def filelist(self, path: Path, parent: str | None, base: Path | None, group_lib: str | None,
                 stack: tuple[Path, ...]) -> str:
        path = path.resolve()
        if path in stack:
            raise ProjectError(f"filelist cycle: {' -> '.join(str(p) for p in (*stack, path))}")
        if not path.is_file():
            raise ProjectError(f"filelist not found: {path}")
        mid = self.mid(path)
        own, ed = classify(path, self.root, self.ip_dirs)
        m = BuildManifest(manifest_id=mid, path=make_path(str(path), path, self.root, self.env),
                          format=ManifestFormat.VERILOG_F, content_hash=sha(path), ownership=own, editability=ed,
                          parent_manifest_ids=[parent] if parent else [])
        self.manifests[mid] = m
        base = self.root if base is None else base
        original = path.read_text(encoding="utf-8")
        blanked = _blank_block_comments(original)

        def resolve(token: str) -> Path:
            q = Path(token)
            return (q if q.is_absolute() else base / q).resolve()  # type: ignore[operator]

        lib: str | None = group_lib
        in_makelib = False
        n = 0

        def add(kind: EntryKind, raw: str, region: SourceRegion | None, **kw: Any) -> ManifestEntry:
            nonlocal n
            n += 1
            e = ManifestEntry(entry_id=f"{mid}#{n}", manifest_id=mid, kind=kind, raw_text=raw, source_region=region, **kw)
            m.entries.append(e)
            return e

        lines_o = original.splitlines()
        lines_b = blanked.splitlines()
        for lineno, (lo, lb) in enumerate(zip(lines_o, lines_b, strict=True), 1):
            if not lo.strip():
                add(EntryKind.BLANK, lo, SourceRegion(line=lineno, col_start=0, col_end=len(lo)))
                continue
            if not lb.strip():  # a line that is only (part of) a block comment
                add(EntryKind.COMMENT, lo, SourceRegion(line=lineno, col_start=0, col_end=len(lo)))
                continue
            code, comment_at = _split_comment(lb)
            if comment_at is not None:
                pass
            toks = [(mm.start(), mm.end(), mm.group(0).strip('"')) for mm in _TOKEN.finditer(code)]
            i = 0
            while i < len(toks):
                s, e_, tok0 = toks[i]
                i += 1
                where = f"{path}:{lineno}"
                region = SourceRegion(line=lineno, col_start=s, col_end=e_)
                tok = _expand(tok0, where, self.env)
                consumed: list[str] = [tok0]

                def arg() -> tuple[str, str]:
                    nonlocal i
                    # an argument may sit on the NEXT line only when the option is last on its line (rare); keep it strict
                    if i >= len(toks):
                        raise ProjectError(f"{where}: option '{tok}' needs an argument")
                    raw_a = toks[i][2]
                    i += 1
                    consumed.append(raw_a)
                    return raw_a, _expand(raw_a, where, self.env)

                raw_text = tok0
                if tok.startswith("+incdir+"):
                    for d in [x for x in tok[len("+incdir+"):].split("+") if x]:
                        add(EntryKind.INCLUDE_DIR, raw_text, region, resolved_value=resolve(d).as_posix(),
                            path=make_path(d if not _ENV.search(tok0) else tok0[len("+incdir+"):], resolve(d), self.root, self.env))
                elif tok.startswith("+define+"):
                    for d in [x for x in tok[len("+define+"):].split("+") if x]:
                        add(EntryKind.DEFINE, raw_text, region, resolved_value=d)
                elif tok.startswith("+libext+"):
                    add(EntryKind.LIBRARY, raw_text, region, resolved_value=tok)
                elif tok in ("-I", "-incdir"):
                    ra, a = arg()
                    add(EntryKind.INCLUDE_DIR, f"{tok0} {ra}", region, resolved_value=resolve(a).as_posix(),
                        path=make_path(ra, resolve(a), self.root, self.env))
                elif tok.startswith("-I") and len(tok) > 2:
                    add(EntryKind.INCLUDE_DIR, raw_text, region, resolved_value=resolve(tok[2:]).as_posix(),
                        path=make_path(tok0[2:], resolve(tok[2:]), self.root, self.env))
                elif tok in ("-D", "-define"):
                    ra, a = arg()
                    add(EntryKind.DEFINE, f"{tok0} {ra}", region, resolved_value=a)
                elif tok.startswith("-D") and len(tok) > 2:
                    add(EntryKind.DEFINE, raw_text, region, resolved_value=tok[2:])
                elif tok in ("-y", "-v"):
                    ra, a = arg()
                    add(EntryKind.LIBRARY, f"{tok0} {ra}", region, resolved_value=resolve(a).as_posix(),
                        path=make_path(ra, resolve(a), self.root, self.env))
                elif tok == "-makelib":
                    ra, a = arg()
                    in_makelib, lib = True, _libname(a)
                    add(EntryKind.LIBRARY, f"{tok0} {ra}", region, resolved_value=lib)
                elif tok == "-endlib":
                    in_makelib, lib = False, group_lib
                    add(EntryKind.LIBRARY, raw_text, region, resolved_value="")
                elif tok == "-work":
                    ra, a = arg()
                    lib = _libname(a)
                    add(EntryKind.LIBRARY, f"{tok0} {ra}", region, resolved_value=lib)
                elif tok in ("-f", "-F", "-file"):
                    ra, a = arg()
                    nested = resolve_rel(self.root, a) if tok != "-F" else resolve_rel(path.parent, a)
                    e = add(EntryKind.NESTED_FILELIST, f"{tok0} {ra}", region, resolved_value=nested.as_posix(),
                            path=make_path(ra, nested, self.root, self.env))
                    self.filelist(nested, mid, self.root if tok != "-F" else nested.parent, lib, (*stack, path))
                    del e
                elif tok in _IGNORED:
                    args = [arg()[0] for _ in range(_IGNORED[tok])]
                    add(EntryKind.OPTION, " ".join([tok0, *args]), region, resolved_value=tok)
                    self.notes.append(f"{where}: ignored simulator option '{' '.join([tok0, *args])}'")
                elif tok.startswith(_IGNORED_PREFIX):
                    add(EntryKind.OPTION, raw_text, region, resolved_value=tok)
                    self.notes.append(f"{where}: ignored simulator option '{tok0}'")
                elif tok.startswith(("-", "+")):
                    raise ProjectError(f"{where}: unsupported filelist option '{tok}'")
                else:
                    p = resolve(tok)
                    e = add(EntryKind.SOURCE, raw_text, region, resolved_value=p.as_posix(),
                            path=make_path(tok0, p, self.root, self.env), library=lib)
                    self.order.append((p, lib, e))
            if comment_at is not None:
                add(EntryKind.COMMENT, lo[comment_at:], SourceRegion(line=lineno, col_start=comment_at, col_end=len(lo)))
        if in_makelib:
            raise ProjectError(f"{path}: -makelib without a closing -endlib")
        return mid

    # ------------------------------------------------------------------------------ project.yaml
    def project_yaml(self) -> str:
        path = self.p.manifest_path.resolve()
        mid = self.mid(path)
        own, ed = classify(path, self.root, self.ip_dirs)
        m = BuildManifest(manifest_id=mid, path=make_path(str(path), path, self.root, self.env),
                          format=ManifestFormat.YAML_PROJECT, content_hash=sha(path), ownership=own, editability=ed)
        self.manifests[mid] = m
        text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(text) or {}
        node = yaml.compose(text)
        lines: dict[tuple[str, int, str], int] = {}
        # line numbers of scalar items (for source regions)
        try:
            for k, v in node.value:
                if k.value == "sources":
                    for gi, g in enumerate(v.value):
                        for gk, gv in g.value:
                            if gk.value == "files":
                                for fi, f in enumerate(gv.value):
                                    lines[("files", gi, f.value)] = f.start_mark.line + 1
                            elif gk.value == "filelist":
                                lines[("filelist", gi, gv.value)] = gv.start_mark.line + 1
        except Exception:  # noqa: BLE001 - positions are a nicety
            pass
        n = 0

        def add(kind: EntryKind, raw: str, line: int | None, **kw: Any) -> ManifestEntry:
            nonlocal n
            n += 1
            e = ManifestEntry(entry_id=f"{mid}#{n}", manifest_id=mid, kind=kind, raw_text=raw,
                              source_region=SourceRegion(line=line, col_start=0, col_end=len(raw)) if line else None, **kw)
            m.entries.append(e)
            return e

        def rp(t: str) -> Path:
            q = Path(t)
            return (q if q.is_absolute() else self.root / q).resolve()

        for gi, g in enumerate(data.get("sources", [])):
            lib = g.get("library", "work")
            for f in g.get("files", []):
                p = rp(f)
                e = add(EntryKind.SOURCE, f, lines.get(("files", gi, f)), resolved_value=p.as_posix(),
                        path=make_path(f, p, self.root, self.env), library=lib)
                self.order.append((p, lib, e))
            if "filelist" in g:
                p = rp(g["filelist"])
                add(EntryKind.NESTED_FILELIST, g["filelist"], lines.get(("filelist", gi, g["filelist"])),
                    resolved_value=p.as_posix(), path=make_path(g["filelist"], p, self.root, self.env))
                self.filelist(p, mid, None, lib, (path,))
        for d in data.get("include_dirs", []):
            add(EntryKind.INCLUDE_DIR, d, None, resolved_value=rp(d).as_posix(), path=make_path(d, rp(d), self.root, self.env))
        for k, v in data.get("defines", {}).items():
            add(EntryKind.DEFINE, f"{k}={v}" if v else k, None, resolved_value=f"{k}={v}" if v else k)
        for key in ("library_dirs", "library_files"):
            for d in data.get(key, []):
                add(EntryKind.LIBRARY, d, None, resolved_value=rp(d).as_posix(), path=make_path(d, rp(d), self.root, self.env))
        return mid


def _split_comment(line: str) -> tuple[str, int | None]:
    """(code part, column where a trailing // or # comment starts or None). Same rules as the filelist parser."""
    stripped = line.lstrip()
    if stripped.startswith("//") and _UNC.match(stripped):
        markers: tuple[str, ...] = ("#",)
    else:
        markers = ("//", "#")
    cut: int | None = None
    for marker in markers:
        idx = line.find(marker)
        if idx == 0 or (idx > 0 and line[idx - 1].isspace()):
            cut = idx if cut is None else min(cut, idx)
    if cut is None:
        return line, None
    return line[:cut], cut


def read_manifests(project: ResolvedProject, env: dict[str, str] | None = None,
                   ip_dirs: list[Path] | None = None) -> tuple[list[BuildManifest], list[tuple[Path, str | None, ManifestEntry]], list[str]]:
    env = dict(os.environ) if env is None else env
    w = _Walker(project, env, ip_dirs or [Path(p).parent for p, _ in project.ip_manifests])
    w.project_yaml()
    return list(w.manifests.values()), w.order, w.notes
