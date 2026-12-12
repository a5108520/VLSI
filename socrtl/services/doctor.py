"""``socbuilder doctor``: what works on this machine, what is missing, and the fix that applies.

Every verdict comes from really doing the thing (importing the frontend, loading libghdl, compiling a tiny VHDL entity
through the same worker the builds use), never from guessing by file names.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import socrtl

ENV_VARS = ("SOCRTL_GHDL_LIBS", "LIBGNAT_DIR", "GHDL_PREFIX", "GHDL", "SOCRTL_GHDL_WORKER_CMD", "SOCRTL_WORKER_TMP",
            "LD_LIBRARY_PATH")

SMOKE_VHDL = """library ieee;
use ieee.std_logic_1164.all;
entity doctor_smoke is
  port (a : in std_logic_vector(3 downto 0); y : out std_logic_vector(3 downto 0));
end entity;
architecture rtl of doctor_smoke is
begin
  y <= not a;
end architecture;
"""


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def add(self, name: str, ok: bool, detail: str) -> bool:
        self.checks.append(Check(name, ok, detail))
        return ok

    def as_dict(self) -> dict:
        return {"ok": self.ok, "checks": [c.__dict__ for c in self.checks], "fixes": self.fixes, "env": self.env}


def glibc() -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    lib, ver = platform.libc_ver()
    return ver if lib == "glibc" and ver else None


def libghdl_file() -> Path | None:
    """The libghdl shared library pyGHDL would load from its own package (``pyGHDL/lib``), if present."""
    try:
        import importlib.util

        spec = importlib.util.find_spec("pyGHDL")
    except Exception:
        return None
    if not spec or not spec.origin:
        return None
    lib = Path(spec.origin).parent / "lib"
    hits = sorted(lib.glob("libghdl-*")) if lib.is_dir() else []
    return hits[0] if hits else None


def parse_ldd(out: str) -> tuple[list[str], str | None]:
    """``ldd`` output -> (missing libraries, highest glibc version required but absent)."""
    import re

    missing, need = [], None
    for ln in out.splitlines():
        m = re.search(r"GLIBC_(\d+)\.(\d+)'? not found", ln)
        if m:
            v = (int(m.group(1)), int(m.group(2)))
            if need is None or v > tuple(int(x) for x in need.split(".")):
                need = f"{v[0]}.{v[1]}"
        elif "=> not found" in ln:
            missing.append(ln.split("=>")[0].strip())
    return missing, need


def ldd_check(lib: Path) -> tuple[list[str], str | None]:
    """Run ``ldd`` on ``lib`` (Linux only): missing libraries and the glibc version it needs, if this host is older."""
    if not sys.platform.startswith("linux") or not shutil.which("ldd"):
        return [], None
    try:
        r = subprocess.run(["ldd", str(lib)], capture_output=True, text=True, timeout=30)
    except Exception:
        return [], None
    return parse_ldd(r.stdout + "\n" + r.stderr)


def load_libghdl() -> None:
    """Load libghdl the way the VHDL frontend does (runtime preload, then pyGHDL); raises the loader's own error."""
    from socrtl.frontends.base import FrontendUnavailableError
    from socrtl.frontends.ghdl.adapter import _import

    try:
        _import()
    except FrontendUnavailableError as exc:
        raise (exc.__cause__ or exc) from None


def _local_vhdl(rep: Report) -> None:
    from socrtl.frontends.ghdl import runtime

    loaded = runtime.preload()
    dirs = runtime.search_dirs()
    rep.add("GNAT runtime search", True,
            ("preloaded " + ", ".join(loaded)) if loaded else
            "no libgnat* / libgnarl* found in: " + (", ".join(map(str, dirs)) or "(no folder exists)"))
    lib = libghdl_file()
    try:
        load_libghdl()
    except ModuleNotFoundError as exc:
        rep.add("VHDL: pyGHDL", False, f"not installed ({exc})")
        rep.fixes.append("Install the GHDL Python bindings: `bash install.sh` (tries the pyghdl wheels that load here) or "
                         "`pip install <pyghdl wheel>`; or run the VHDL worker elsewhere (container / other host, below).")
        _elsewhere(rep)
        return
    except Exception as exc:
        err = str(exc)
        rep.add("VHDL: load libghdl", False, err.strip().splitlines()[-1] if err.strip() else type(exc).__name__)
        miss = runtime.missing_library(err)
        missing, ldd_need = ldd_check(lib) if lib else ([], None)
        if lib and missing:
            rep.add("VHDL: libghdl dependencies", False, f"{lib.name} cannot find: " + ", ".join(missing))
        need = runtime.glibc_needed(err) or ldd_need
        have = glibc()
        if need:
            rep.add("glibc", False, f"this machine has glibc {have or '?'}, {lib.name if lib else 'libghdl'} needs glibc {need}")
            rep.fixes.append(f"glibc too old: this libghdl build needs glibc {need}, this host has {have or '?'}. Copying "
                             "libgnat (or any other library) CANNOT fix that - glibc is the system C library. Options: an older "
                             "pyghdl wheel built for this glibc (`PYGHDL_WHEEL=<wheel> bash install.sh`), or run only the VHDL "
                             "worker in a container / on a host with glibc >= " + need + " (below).")
        names = sorted({m for m in [miss, *missing] if m})
        gnat = [n for n in names if "gnat" in n or "gnarl" in n]
        if gnat and need:
            rep.fixes.append(f"({', '.join(gnat)} is missing too, but adding it alone will not help on this host.)")
        elif gnat:
            rep.fixes.append(
                f"Missing the GNAT (Ada) runtime {', '.join(gnat)} - no root needed: copy the file(s) into "
                f"{Path(socrtl.__file__).resolve().parent.parent / '.tools' / 'gnat' / 'lib'} or set "
                "SOCRTL_GHDL_LIBS=<folder> (the worker preloads them, LD_LIBRARY_PATH is not needed). Where to get them: "
                "another machine that has them (`find / -name \"libgnat*\" 2>/dev/null`), or unpack the distribution "
                "package without installing it (`rpm2cpio libgnat-13*.rpm | cpio -idm`, `dpkg-deb -x libgnat-13*.deb out/`). "
                "The library must be built for this glibc or older"
                + (f" (this host: glibc {have})" if have else "") + "; doctor then re-tests it.")
        elif names:
            rep.fixes.append(f"libghdl cannot find {', '.join(names)}: put the file(s) in a folder listed in "
                             "SOCRTL_GHDL_LIBS (or LD_LIBRARY_PATH) and re-run doctor.")
        _elsewhere(rep)
        return
    from socrtl.frontends.ghdl.adapter import GhdlFrontend

    rep.add("VHDL: load libghdl", True, f"GHDL {GhdlFrontend().version()}" + (f" ({lib})" if lib else ""))


def _elsewhere(rep: Report) -> None:
    rep.fixes.append("Or run ONLY the VHDL worker somewhere GHDL works (this host then needs no libghdl): in the container "
                     "`containers/ghdl-worker.def` - SOCRTL_GHDL_WORKER_CMD='apptainer exec --bind /design03 ghdl.sif "
                     "/opt/venv/bin/python' - or on another host - SOCRTL_GHDL_WORKER_CMD='ssh HOST /path/to/HDL_BOX/.tools/"
                     "venv/bin/python' plus SOCRTL_WORKER_TMP=<folder both hosts see under the same path>.")


def smoke_vhdl(timeout_s: int = 180) -> tuple[bool, str]:
    """Compile a 4-bit inverter entity through the VHDL worker (the same path the builds use, launcher included)."""
    from socrtl.frontends.base import CompileRequest, FrontendError, SourceSpec
    from socrtl.workers.compile_worker.client import WorkerError, run_in_worker

    base = os.environ.get("SOCRTL_WORKER_TMP") or None
    if base:
        Path(base).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="socrtl-doctor-", dir=base) as tmp:
        src = Path(tmp, "doctor_smoke.vhd")
        src.write_text(SMOKE_VHDL, encoding="utf-8")
        req = CompileRequest(root_dir=Path(tmp).as_posix(), top="doctor_smoke",
                             sources=(SourceSpec(path=src.as_posix(), language="vhdl"),))
        try:
            exp = run_in_worker("ghdl", req, timeout_s=timeout_s)
        except (FrontendError, WorkerError) as exc:
            return False, str(exc).strip()
    ports = [p.name for d in exp.definitions if d.name.lower() == "doctor_smoke" for p in getattr(d, "ports", [])]
    errs = [d.message for d in exp.diagnostics if d.severity in ("error", "fatal")]
    if not exp.succeeded or errs:
        return False, "the compile reported errors: " + "; ".join(errs[:3])
    return True, f"entity doctor_smoke compiled by GHDL {exp.frontend_version}: ports {', '.join(ports) or '?'}"


# RHEL / Alma / Rocky package of each library the Qt window may miss (only for the message: the Linux install ships them)
QT_RPMS = {"libxcb-cursor.so.0": "xcb-util-cursor", "libxcb-icccm.so.4": "xcb-util-wm", "libxcb-image.so.0": "xcb-util-image",
           "libxcb-keysyms.so.1": "xcb-util-keysyms", "libxcb-render-util.so.0": "xcb-util-renderutil",
           "libxcb-util.so.1": "xcb-util", "libxkbcommon-x11.so.0": "libxkbcommon-x11", "libnss3.so": "nss",
           "libasound.so.2": "alsa-lib", "libgbm.so.1": "mesa-libgbm", "libxshmfence.so.1": "libxshmfence",
           "libEGL.so.1": "libglvnd-egl", "libGL.so.1": "libglvnd-glx", "libxkbfile.so.1": "libxkbfile"}


def check_gui(rep: Report, timeout_s: int = 120) -> None:
    """The app window: really start Qt WebEngine offscreen (no display needed), with the same Python, libraries and
    fonts the window uses; on failure, ``ldd`` the Qt libraries to name what is missing."""
    from socrtl.apps.desktop import has_display, window_env, window_python

    py = window_python()
    if not py:
        rep.add("GUI: Qt window", False, "no Qt window installed (PySide6 not found; SOCBUILDER_WINDOW_PY not set)")
        rep.fixes.append("Install SoC Builder for Linux from SoCBuilder-<version>-linux-x86_64.tar (sh install.sh FOLDER): it "
                         "brings the window and every library it needs. Without it: socbuilder app --no-window PROJECT and "
                         "open the printed URL through an ssh tunnel.")
        return
    env = window_env()
    try:
        r = subprocess.run([py, "-m", "socrtl.apps.qtwindow", "--self-test", "--timeout", str(timeout_s - 20)],
                           capture_output=True, text=True, timeout=timeout_s, env=env)
        out = (r.stdout + r.stderr).strip()
        ok = r.returncode == 0 and "SB_QT_OK" in r.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        ok, out = False, str(exc)
    line = next((ln for ln in out.splitlines() if ln.startswith(("SB_QT_OK", "SB_QT_FAIL"))), out[-300:])
    rep.add("GUI: Qt window", ok, line.replace("SB_QT_OK ", "").replace("SB_QT_FAIL ", ""))
    if not ok:
        missing = gui_missing_libs(py, env)
        if missing:
            rep.fixes.append("The window cannot load: " + ", ".join(missing) + ". Copy these files (built for glibc 2.28 or "
                             f"older) into {os.environ.get('SOCBUILDER_QTLIBS') or 'the install folder qt-*/lib'} - no root "
                             "needed - or ask IT for the packages: " + " ".join(sorted({QT_RPMS.get(m, m) for m in missing})))
        else:
            rep.fixes.append("The window did not start (output above). Send the output of `socbuilder doctor --gui` to the "
                             "SoC Builder maintainers.")
    disp = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    rep.add("GUI: display", True, f"DISPLAY={disp}" if disp else (
        "here: no display needed" if has_display() else
        "DISPLAY is not set here: start socbuilder -gui from your desktop's terminal (ETX / VNC / ssh -X) or an LSF job "
        "with X forwarding, like Verdi"))


def gui_missing_libs(py: str, env: dict[str, str]) -> list[str]:
    """Libraries the Qt window's libraries need but cannot find (``ldd`` with the window's environment)."""
    if not sys.platform.startswith("linux") or not shutil.which("ldd"):
        return []
    try:
        r = subprocess.run([py, "-c", "import os, PySide6; print(os.path.dirname(PySide6.__file__))"],
                           capture_output=True, text=True, timeout=60, env=env)
        qt = Path(r.stdout.strip()) / "Qt"
    except (OSError, subprocess.TimeoutExpired):
        return []
    libs = [*sorted((qt / "lib").glob("libQt6*.so.6")), *sorted((qt / "plugins" / "platforms").glob("*.so"))]
    missing: list[str] = []
    for lib in libs:
        try:
            out = subprocess.run(["ldd", str(lib)], capture_output=True, text=True, timeout=30, env=env).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        for m in parse_ldd(out)[0]:
            if m not in missing:
                missing.append(m)
    return missing


def diagnose(vhdl_compile: bool = True, gui: bool = False) -> Report:
    rep = Report()
    rep.env = {k: os.environ[k] for k in ENV_VARS if os.environ.get(k)}
    gl = glibc()
    rep.add("platform", True, f"{platform.system()} {platform.machine()}, Python {platform.python_version()}, "
                              f"socrtl {socrtl.__version__}" + (f", glibc {gl}" if gl else ""))
    try:
        from socrtl.frontends.registry import create_frontend

        rep.add("SystemVerilog: pyslang", True, f"pyslang {create_frontend('slang').version()}")
    except Exception as exc:
        rep.add("SystemVerilog: pyslang", False, str(exc))
        rep.fixes.append("SystemVerilog needs pyslang: `pip install -e .` in HDL_BOX (or re-run install.sh).")
    launcher = os.environ.get("SOCRTL_GHDL_WORKER_CMD")
    if launcher:
        rep.add("VHDL: worker launcher", True, f"VHDL compiles run through: {launcher}")
    else:
        _local_vhdl(rep)
    if vhdl_compile and (launcher or all(c.ok for c in rep.checks if c.name.startswith("VHDL"))):
        ok, detail = smoke_vhdl()
        rep.add("VHDL: test compile", ok, detail)
        if not ok and launcher:
            rep.fixes.append("The VHDL worker launcher did not compile the test entity. Check that the command runs a Python "
                             "where `import socrtl, pyGHDL.libghdl` works, that it sees this HDL_BOX folder, and - for ssh / "
                             "containers - that SOCRTL_WORKER_TMP is a folder both sides see under the same path.")
    if gui:
        check_gui(rep)
    return rep


def format_report(rep: Report) -> str:
    lines = []
    for c in rep.checks:
        lines.append(f"[{'ok' if c.ok else 'FAIL':>4}] {c.name}: {c.detail}")
    if rep.env:
        lines.append("")
        lines.append("environment: " + "  ".join(f"{k}={v}" for k, v in rep.env.items()))
    if rep.fixes:
        lines.append("")
        lines.append("How to fix:")
        lines += [f"  {i}. {f}" for i, f in enumerate(rep.fixes, 1)]
    lines.append("")
    lines.append("everything works" if rep.ok else "some checks failed (SystemVerilog is unaffected by VHDL problems)")
    return "\n".join(lines)
