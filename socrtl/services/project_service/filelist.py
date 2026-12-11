"""VCS / xrun / Questa style ``.f`` filelist parser.

Understood (and applied):

  path/to/file.sv                  source file (`$VAR`, `${VAR}`, `$(VAR)` expanded; undefined -> error)
  +incdir+a+b   -incdir a  -I a    include directories
  +define+A=1+B -define A=1 -D A=1 preprocessor defines
  -f other.f                       nested filelist, relative paths resolve from the project root
  -F other.f                       nested filelist, relative paths resolve from that filelist
  -y DIR  +libext+.v+.sv  -v FILE  library search: a module that is instantiated but not defined is looked
                                   up as DIR/<module><ext>, or in a -v file (only those files are compiled)
  -makelib NAME ... -endlib        xrun: the files in between belong to library NAME (a path keeps its last part)
  -work NAME                       the files that follow belong to library NAME
  // comment   # comment           line comments; /* ... */ block comments (also across lines).
                                   A line starting `//host/share/..` is a UNC path, not a comment.

Simulator-only options are *recorded and ignored* (they do not change what is parsed): -sv, -sverilog, -full64,
-64bit, +v2k, -timescale, -access, -debug_access[+x], -l, -logfile, -nowarn, +nowarn..., +vcs+..., -notimingcheck,
-lca, -assert, -uvm, -q, -gui, -R, ... Each one is listed in ``notes`` so `compile` can show what was ignored.

Everything else is an explicit error with file and line: a wrong filelist must never be half-understood.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .models import ProjectError, norm_path

_TOKEN = re.compile(r'"[^"]*"|\S+')
_ENV = re.compile(r"\$\{(\w+)\}|\$\((\w+)\)|\$(\w+)")
_BLOCK = re.compile(r"/\*.*?\*/", re.S)

# option -> number of arguments it consumes (simulator-only: no effect on what we parse)
_IGNORED: dict[str, int] = {
    "-sv": 0, "-sverilog": 0, "-full64": 0, "-64bit": 0, "-notimingcheck": 0, "-nospecify": 0, "-lca": 0,
    "-assert": 1, "-uvm": 0, "-q": 0, "-quiet": 0, "-nocopyright": 0, "-unbuffered": 0, "-status": 0,
    "-gui": 0, "-R": 0, "-ntb_opts": 1, "-timescale": 1, "-access": 1, "-l": 1, "-logfile": 1,
    "-nowarn": 1, "-licqueue": 0, "-xmlibdirname": 1, "-uvmhome": 1, "-Mupdate": 0, "-debug": 0, "-v2k": 0,
    "-override_timescale": 1, "-cm": 1, "-cm_dir": 1, "-o": 1, "-top": 1, "-snapshot": 1, "-elaborate": 0,
    "-parse": 0, "-vlog_ext": 1, "-nclibdirname": 1, "-Wall": 0, "-sverilog_ext": 1,
}
_IGNORED_PREFIX = ("+vcs+", "+nowarn", "+warn", "+lint", "+v2k", "+verilog", "+systemverilogext+", "+libverbose",
                   "-timescale=", "-debug_access", "-debug_pp", "-kdb", "-lca", "-access", "-override_timescale=",
                   "-cm_", "-ntb_opts", "-assert", "-nowarn", "-xmlibdirname=", "-top=", "-l=")


@dataclass
class FilelistContent:
    files: list[Path] = field(default_factory=list)
    file_libs: dict[Path, str] = field(default_factory=dict)  # file -> library (-makelib / -work)
    include_dirs: list[Path] = field(default_factory=list)
    defines: dict[str, str | None] = field(default_factory=dict)
    library_dirs: list[Path] = field(default_factory=list)  # -y
    library_files: list[Path] = field(default_factory=list)  # -v
    library_exts: list[str] = field(default_factory=list)  # +libext+
    notes: list[str] = field(default_factory=list)  # ignored simulator options, one line each

    def extend(self, other: FilelistContent) -> None:
        self.files.extend(other.files)
        self.file_libs.update(other.file_libs)
        self.include_dirs.extend(other.include_dirs)
        self.defines.update(other.defines)
        self.library_dirs.extend(other.library_dirs)
        self.library_files.extend(other.library_files)
        self.library_exts.extend(other.library_exts)
        self.notes.extend(other.notes)


def _expand(token: str, where: str, env: dict[str, str]) -> str:
    def sub(m: re.Match[str]) -> str:
        name = next(g for g in m.groups() if g)
        if name not in env:
            raise ProjectError(f"{where}: environment variable '{name}' is not set "
                               f"(set it in the environment, or give a default in project.yaml: env: {{{name}: <path>}})")
        return env[name]

    return _ENV.sub(sub, token)


# a host name never starts with $: "//${GPUBASE}/f.v" is a commented-out file, not \\host\share
_UNC = re.compile(r"//[^/\s$(][^/\s]*/\S")


def _strip_comment(line: str) -> str:
    # A leading '//host/share/...' is a UNC path, not a comment.
    if line.lstrip().startswith("//") and _UNC.match(line.lstrip()):
        markers: tuple[str, ...] = ("#",)
    else:
        markers = ("//", "#")
    for marker in markers:
        idx = line.find(marker)
        if idx == 0 or (idx > 0 and line[idx - 1].isspace()):
            line = line[:idx]
    return line.strip()


def _blank_block_comments(text: str) -> str:
    """Replace /* ... */ by spaces, keeping newlines (so line numbers in messages stay right)."""
    return _BLOCK.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _define(spec: str, out: dict[str, str | None]) -> None:
    name, sep, value = spec.partition("=")
    if not name:
        raise ProjectError(f"empty define in '{spec}'")
    out[name] = value if sep else None


def _libname(arg: str) -> str:
    """`-makelib ies_lib/xil_defaultlib` and `-makelib xil_defaultlib:/path` both mean library `xil_defaultlib`."""
    return re.split(r"[:]", arg.replace("\\", "/").rstrip("/"))[0].rsplit("/", 1)[-1] or "work"


def parse_filelist(path: Path, root_dir: Path, env: dict[str, str] | None = None,
                   _base: Path | None = None, _stack: tuple[Path, ...] = ()) -> FilelistContent:
    env = dict(os.environ) if env is None else env
    path = norm_path(path)
    if path in _stack:
        raise ProjectError(f"filelist cycle: {' -> '.join(str(p) for p in (*_stack, path))}")
    if not path.is_file():
        raise ProjectError(f"filelist not found: {path}")
    base = root_dir if _base is None else _base
    out = FilelistContent()

    def resolve(p: str) -> Path:
        q = Path(p)
        return norm_path(q if q.is_absolute() else base / q)

    text = _blank_block_comments(path.read_text(encoding="utf-8"))
    tokens_iter: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw)
        if line:
            tokens_iter.extend((lineno, t.strip('"')) for t in _TOKEN.findall(line))

    lib: str | None = None  # library of the files that follow (-makelib ... -endlib / -work)
    in_makelib = False
    i = 0
    while i < len(tokens_iter):
        lineno, tok = tokens_iter[i]
        where = f"{path}:{lineno}"
        tok = _expand(tok, where, env)
        i += 1

        def arg() -> str:
            nonlocal i
            if i >= len(tokens_iter):
                raise ProjectError(f"{where}: option '{tok}' needs an argument")
            val = _expand(tokens_iter[i][1], where, env)
            i += 1
            return val

        if tok.startswith("+incdir+"):
            out.include_dirs.extend(resolve(d) for d in tok[len("+incdir+"):].split("+") if d)
        elif tok.startswith("+define+"):
            for d in tok[len("+define+"):].split("+"):
                if d:
                    _define(d, out.defines)
        elif tok.startswith("+libext+"):
            out.library_exts.extend(e if e.startswith(".") else f".{e}" for e in tok[len("+libext+"):].split("+") if e)
        elif tok in ("-I", "-incdir"):
            out.include_dirs.append(resolve(arg()))
        elif tok.startswith("-I") and len(tok) > 2:
            out.include_dirs.append(resolve(tok[2:]))
        elif tok in ("-D", "-define"):
            _define(arg(), out.defines)
        elif tok.startswith("-D") and len(tok) > 2:
            _define(tok[2:], out.defines)
        elif tok == "-y":
            out.library_dirs.append(resolve(arg()))
        elif tok == "-v":
            out.library_files.append(resolve(arg()))
        elif tok == "-makelib":
            if in_makelib:
                raise ProjectError(f"{where}: -makelib inside another -makelib (missing -endlib?)")
            in_makelib, lib = True, _libname(arg())
        elif tok == "-endlib":
            if not in_makelib:
                raise ProjectError(f"{where}: -endlib without -makelib")
            in_makelib, lib = False, None
        elif tok == "-work":
            lib = _libname(arg())
        elif tok in ("-f", "-F", "-file"):
            nested = resolve_rel(root_dir, arg()) if tok != "-F" else resolve_rel(path.parent, arg())
            sub = parse_filelist(nested, root_dir, env,
                                 _base=root_dir if tok != "-F" else nested.parent,
                                 _stack=(*_stack, path))
            if lib is not None:  # files of a nested list inherit the surrounding library unless they set their own
                for f in sub.files:
                    sub.file_libs.setdefault(f, lib)
            out.extend(sub)
        elif tok in _IGNORED:
            n = _IGNORED[tok]
            args = [arg() for _ in range(n)]
            out.notes.append(f"{where}: ignored simulator option '{' '.join([tok, *args])}'")
        elif tok.startswith(_IGNORED_PREFIX):
            out.notes.append(f"{where}: ignored simulator option '{tok}'")
        elif tok.startswith(("-", "+")):
            raise ProjectError(f"{where}: unsupported filelist option '{tok}'")
        else:
            p = resolve(tok)
            out.files.append(p)
            if lib is not None:
                out.file_libs[p] = lib
    if in_makelib:
        raise ProjectError(f"{path}: -makelib without a closing -endlib")
    return out


def resolve_rel(base: Path, p: str) -> Path:
    q = Path(p)
    return norm_path(q if q.is_absolute() else base / q)
