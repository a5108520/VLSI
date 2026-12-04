"""Make libghdl loadable WITHOUT installing anything system-wide.

libghdl (GHDL's compiler as a shared library) is written in Ada. On Linux it links against the GNAT runtime
(``libgnat-<N>.so``, sometimes ``libgnarl-<N>.so``), which the pyghdl wheels do not ship. When the system has no such
package and you cannot install one, put the files anywhere and point ``SOCRTL_GHDL_LIBS`` at them (folders or the files
themselves, separated by ``os.pathsep``). Before pyGHDL is imported, those libraries are loaded with ``RTLD_GLOBAL``; the
dynamic linker then reuses them for libghdl's dependency of the same soname, so ``LD_LIBRARY_PATH`` is not needed.

Folders searched automatically (in this order): ``$SOCRTL_GHDL_LIBS``, ``$LIBGNAT_DIR``, ``<HDL_BOX>/.tools/gnat/lib``,
the folder of ``$GHDL_PREFIX`` / ``$GHDL`` and its ``lib``, and the pyGHDL package ``lib`` folder.

This only changes where an existing compiled runtime is found; it never replaces the compiler.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from pathlib import Path

_RUNTIME = re.compile(r"^lib(gnat|gnarl)(-[\w.]+)?\.(so(\.[\d.]+)?|dylib|dll)$")
_LOADED: list[str] = []
_TRIED = False


def search_dirs() -> list[Path]:
    """The folders (and explicit files) examined for a GNAT runtime, without duplicates, existing ones only."""
    out: list[Path] = []
    for item in os.environ.get("SOCRTL_GHDL_LIBS", "").split(os.pathsep):
        if item.strip():
            out.append(Path(item.strip()).expanduser())
    if os.environ.get("LIBGNAT_DIR"):
        out.append(Path(os.environ["LIBGNAT_DIR"]).expanduser())
    out.append(Path(__file__).resolve().parents[3] / ".tools" / "gnat" / "lib")
    for var in ("GHDL_PREFIX", "GHDL", "VUNIT_GHDL_PATH"):
        v = os.environ.get(var)
        if v:
            p = Path(v).expanduser()
            base = p.parent if p.is_file() else p
            out += [base, base / "lib", base.parent / "lib"]
    try:
        import importlib.util

        spec = importlib.util.find_spec("pyGHDL")
        if spec and spec.origin:
            out.append(Path(spec.origin).parent / "lib")
    except Exception:
        pass
    seen: set[str] = set()
    res = []
    for p in out:
        k = str(p)
        if k not in seen and p.exists():
            seen.add(k)
            res.append(p)
    return res


def runtime_files(dirs: list[Path] | None = None) -> list[Path]:
    """GNAT runtime libraries found in ``dirs``; libgnat before libgnarl (libgnarl depends on libgnat)."""
    found: list[Path] = []
    for d in search_dirs() if dirs is None else dirs:
        cands = [d] if d.is_file() else sorted(d.iterdir()) if d.is_dir() else []
        found += [c for c in cands if c.is_file() and _RUNTIME.match(c.name)]
    found.sort(key=lambda f: 0 if "gnat" in f.name else 1)
    return found


def preload() -> list[str]:
    """Load the GNAT runtime libraries found by :func:`runtime_files` globally. Idempotent; never raises.

    Returns the libraries loaded. A file that does not load (wrong architecture, needs a newer glibc...) is skipped:
    importing pyGHDL then reports the real problem, and ``socbuilder doctor`` explains it.
    """
    global _TRIED
    if _TRIED:
        return list(_LOADED)
    _TRIED = True
    files = runtime_files()
    if sys.platform == "win32":
        for d in {f.parent for f in files}:
            try:
                os.add_dll_directory(str(d))
            except Exception:
                pass
    mode = getattr(os, "RTLD_GLOBAL", 0) | getattr(os, "RTLD_NOW", 0)
    for f in files:
        try:
            ctypes.CDLL(str(f), mode=mode)
            _LOADED.append(str(f))
        except OSError:
            pass
    return list(_LOADED)


def loaded() -> list[str]:
    return list(_LOADED)


def missing_library(error: str) -> str | None:
    """The shared library a loader error names as missing (``libgnat-13.so: cannot open shared object file``)."""
    m = re.search(r"([\w.+-]+\.so[\w.]*): cannot open shared object file", error) or \
        re.search(r"[Cc]ould not find module '([^']+)'", error)
    return Path(m.group(1)).name if m else None


def glibc_needed(error: str) -> str | None:
    """``version `GLIBC_2.38' not found`` -> ``2.38``."""
    m = re.search(r"GLIBC_(\d+\.\d+)'? not found", error)
    return m.group(1) if m else None
