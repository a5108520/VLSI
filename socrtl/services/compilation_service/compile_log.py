"""A compile log in the style of a simulator's compile log (VCS ``-l``): header, the design files, progress with times,
every error / warning with its file, line and source line, top-level modules, a design summary, counts by code, stage times,
CPU / elapsed time and peak memory, and the final verdict.

The log is written as the compile goes (a crash or a kill still leaves what happened so far); ``echo`` receives the short
progress lines only (the GUI's progress box).
"""

from __future__ import annotations

import collections
import os
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import socrtl
from socrtl.model.schema import DefinitionKind, SourceOrigin

_SEV = {"error": "Error", "fatal": "Error", "warning": "Warning", "note": "Note"}


def peak_memory_mb() -> float | None:
    """Peak resident memory of this process (MB), or None when unknown."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return c.PeakWorkingSetSize / 1e6
            return None
        import resource

        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return kb / 1e6 if sys.platform == "darwin" else kb / 1e3
    except Exception:  # noqa: BLE001 - informational only
        return None


class CompileLog:
    def __init__(self, path: Path | None, echo: Callable[[str], None] | None = None, command: str = "") -> None:
        self.path = path
        self.echo = echo
        self.command = command
        self.t0 = time.monotonic()
        self.cpu0 = time.process_time()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    # ------------------------------------------------------------------ output
    def write(self, text: str = "") -> None:
        if self.path is None:
            return
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass

    def progress(self, msg: str) -> None:
        """One progress line: to the log with the elapsed time, and to ``echo``."""
        line = f"[{time.monotonic() - self.t0:8.1f}s] {msg}"
        self.write(line)
        if self.echo:
            self.echo(line)

    # ------------------------------------------------------------------ sections
    def header(self, project_file: Path, project: Any | None = None) -> None:
        w = self.write
        w(f"{'SoC Builder':>40}  Version {socrtl.__version__}")
        w(f"{'Compiler-backed SystemVerilog / Verilog / VHDL compile':>66}")
        w(f"{datetime.now():%a %b %d %H:%M:%S %Y}".center(80))
        w()
        if self.command:
            w(f"Command     : {self.command}")
        w(f"Project     : {project_file}")
        w(f"Host        : {socket.gethostname()}    Python {sys.version.split()[0]}    pid {os.getpid()}")
        if project is None:
            w()
            return
        w(f"Top         : {project.top}")
        w(f"Directory   : {project.root_dir}")
        for k, v in sorted(project.defines.items()):
            w(f"Define      : +define+{k}" + ("" if v is None else f"={v}"))
        for k, v in sorted(project.parameters.items()):
            w(f"Parameter   : {k}={v}")
        for d in project.include_dirs:
            w(f"Incdir      : +incdir+{d}")
        for d in project.library_dirs:
            w(f"Library dir : -y {d}")
        for n in project.notes:
            w(f"Note        : {n}")
        w()
        langs = collections.Counter(s.language.value for s in project.sources)
        w(f"Design files: {len(project.sources)} (" + ", ".join(f"{n} {lang}" for lang, n in sorted(langs.items())) + ")")
        for s in project.sources:
            w(f"Parsing design file '{s.path}'" + (f"  [library {s.library}]" if s.library and s.library != "work" else ""))
        w()

    def finish(self, outcome: Any | None = None, error: str | None = None, database: Path | None = None) -> None:
        """The diagnostics, summary and verdict (``outcome`` = a CompilationOutcome, or ``error`` = why it stopped)."""
        w = self.write
        elapsed, cpu, mem = time.monotonic() - self.t0, time.process_time() - self.cpu0, peak_memory_mb()
        w()
        errors = warnings = 0
        if outcome is not None:
            m = outcome.model
            files = {f.id: f for f in m.files}
            regions = {r.id: r for r in m.regions}
            included = [f for f in m.files if f.origin == SourceOrigin.INCLUDED_SOURCE]
            for f in included:
                w(f"Parsing included file '{f.path}'.")
            if included:
                w()
            by_code: collections.Counter[tuple[str, str]] = collections.Counter()
            lines_cache: dict[str, list[str]] = {}
            for d in m.diagnostics:
                sev = _SEV.get(d.severity.value, d.severity.value.title())
                by_code[(sev, d.code)] += 1
                if sev == "Note" and not d.code.endswith("-hint"):
                    continue   # notes are counted; hints (what to change) are shown
                w(f"{sev}-[{d.code}] {d.message}")
                r = regions.get(d.region_id) if d.region_id else None
                f = files.get(r.file_id) if r else None
                if f is not None and r is not None:
                    w(f'  "{f.path}", {r.start_line}')
                    src = lines_cache.get(f.path)
                    if src is None:
                        try:
                            src = Path(f.path).read_text(encoding="utf-8", errors="replace").splitlines()
                        except OSError:
                            src = []
                        lines_cache[f.path] = src
                    if 0 < r.start_line <= len(src):
                        text = src[r.start_line - 1].rstrip()
                        w(f"  {text}")
                        w("  " + " " * max(0, r.start_col - 1) + "^")
                elif d.location_text:
                    w(f"  {d.location_text}")
                w()
            errors, warnings = m.error_count, m.warning_count
            boxes = [d for d in m.definitions if d.kind == DefinitionKind.BLACKBOX]
            if boxes:
                users: dict[str, list[str]] = collections.defaultdict(list)
                for i in m.instances:
                    users[i.definition_id].append(i.path)
                w(f"Black boxes ({len(boxes)}; no compiled body, ports only - their insides are not checked):")
                for d in sorted(boxes, key=lambda x: x.name):
                    why = ("VHDL entity GHDL could not elaborate here" if d.language.value == "vhdl"
                           else "undefined module (project.yaml blackbox.modules)")
                    paths = users.get(d.id, [])
                    w(f"  {d.name:<32} {why}; {len(paths)} instance(s): " + ", ".join(paths[:8])
                      + (" ..." if len(paths) > 8 else ""))
                w()
            w("Top Level Modules:")
            w(f"       {m.project.top}")
            w()
            w("Design summary:")
            w(f"  {len(m.files)} file(s) read ({len(included)} included), {len(m.definitions)} definition(s), "
              f"{len(m.instances)} instance(s)")
            w(f"  {len(m.ports)} port(s), {len(m.signals)} signal(s), {len(m.port_connections)} port connection(s), "
              f"{len(m.check_findings)} check finding(s)")
            if by_code:
                w()
                w("Diagnostics by code:")
                for (sev, code), n in sorted(by_code.items(), key=lambda x: (-x[1], x[0])):
                    w(f"  {n:7d}  {sev:<8} {code}")
            w()
            w(f"Snapshot    : {m.snapshot_id} ({'new' if outcome.created else 'existing snapshot reused'})")
            if database is not None:
                w(f"Database    : {database}")
            timings = list(getattr(outcome, "timings", ()) or ())
            if timings:
                w()
                w("Stage times:")
                for name, secs in timings:
                    w(f"  {name:<40} {secs:9.1f} s")
        if error is not None:
            errors = max(errors, 1)
            w("Error-[COMPILE-STOPPED] The compile stopped")
            for ln in str(error).splitlines():
                w(f"  {ln}")
            w()
        w()
        verdict = "FAILED" if errors else "completed"
        w(f"{errors} error(s), {warnings} warning(s)")
        w(f"Compilation {verdict}")
        w(f"CPU time: {cpu:.3f} seconds to compile (this process; compiler workers not counted)    Elapsed: {elapsed:.1f} s"
          + (f"    Peak memory: {mem:.0f} MB" if mem else ""))
