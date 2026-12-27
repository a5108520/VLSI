"""``socbuilder app``: SoC Builder as a desktop application.

One command (behind the Start-menu / desktop icon) does what ``compile`` + ``serve`` + opening a browser do:

* the design database and its outputs (change sets, kept source copies) live next to the project: ``<project folder>/db/``
  (``db/<file name>/`` for a project file not called ``project.yaml``). Only when that folder cannot be written they go
  to a per-user application folder on the local disk (``%LOCALAPPDATA%\\SoCBuilder\\projects`` on Windows,
  ``~/.cache/socbuilder/projects`` elsewhere); a database built there by an earlier version is copied over once;
* the project is compiled when it has no database yet (or with ``--rebuild``); afterwards *Build & Check* in the GUI
  recompiles, and snapshots stay immutable as always;
* the server runs on a free local port (127.0.0.1 only) and the GUI opens in an app window (Edge / Chrome ``--app`` mode:
  no tabs, no address bar); closing that window stops the server. Without Edge / Chrome the default browser is used and
  the server runs until Ctrl+C;
* the last project is remembered, so the plain icon reopens it.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import re
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any
import urllib.request
import webbrowser
from pathlib import Path

NO_WINDOW = 6  # exit code: no window could be opened (no display, Qt could not start)
QT_FAIL_S = 10  # a Qt window that ends with an error faster than this did not start (missing library, no display access)
HANDOFF_S = 5  # an app window that "closes" faster than this was handed over to an already open one
IDLE_S = 1800  # handed-over window: stop when no page has asked anything for this long (the GUI polls every few
               # seconds; a minimized window may be put to sleep by the browser, so this is generous)


def _install_home() -> Path:
    """A per-install application folder next to the package (``<install>/.appdata/SoCBuilder``).
    desktop.py lives at ``<install>/socrtl/apps/desktop.py`` so ``parents[2]`` is the install root."""
    return Path(__file__).resolve().parents[2] / ".appdata" / "SoCBuilder"


def app_home() -> Path:
    # Explicit override always wins.
    if os.environ.get("SOCBUILDER_APP_HOME"):
        return Path(os.environ["SOCBUILDER_APP_HOME"])
    # Prefer a folder inside the installation (keeps last.json / recent.json / server.json /
    # window profiles off $HOME, which may be over quota). Fall back to the per-user locations
    # when the install folder cannot be written (shared / read-only install).
    install_home = _install_home()
    if _writable(install_home):
        return install_home
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "SoCBuilder"
    return Path.home() / ".cache" / "socbuilder"


def local_project_dir(project: Path) -> Path:
    """The per-user local folder of one project: ``<name>-<hash of its path>`` (two copies never share a database).
    Used when the project's own folder cannot be written; earlier versions kept every database here."""
    p = project.resolve()
    h = hashlib.sha256(str(p).lower().encode() if sys.platform == "win32" else str(p).encode()).hexdigest()[:8]
    return app_home() / "projects" / f"{p.parent.name}-{h}"


def project_db_dir(project: Path) -> Path:
    """``<project folder>/db`` for ``project.yaml``; ``<project folder>/db/<stem>`` for any other project file name
    (two project files in one folder never share a database)."""
    p = project.resolve()
    return p.parent / "db" if p.name == "project.yaml" else p.parent / "db" / p.stem


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        t = d / f".write-test-{os.getpid()}"
        t.write_bytes(b"")
        t.unlink()
        return True
    except OSError:
        return False


def project_dir(project: Path) -> Path:
    """Where one project's database and outputs live: next to the project (``project_db_dir``), else - that folder
    cannot be written - the local ``local_project_dir``. A database an earlier version built in the local folder is
    copied next to the project once (with its change sets and source copies), so it is not compiled again."""
    d = project_db_dir(project)
    if not _writable(d):
        return local_project_dir(project)
    old = local_project_dir(project)
    if not (d / "design.db").exists() and (old / "design.db").is_file():
        try:
            for name in ("changes", "design.db.sources"):
                if (old / name).is_dir() and not (d / name).exists():
                    shutil.copytree(old / name, d / name)
            shutil.copy2(old / "design.db", d / "design.db.copying")
            os.replace(d / "design.db.copying", d / "design.db")
        except OSError:
            pass   # not copied: it is compiled again there
    return d


def project_db(project: Path) -> Path:
    """The database file for ``project``: ``$SOCBUILDER_DB`` when set, else ``project_dir(project) / 'design.db'``."""
    env = (os.environ.get("SOCBUILDER_DB") or "").strip()
    if env:
        return Path(env).expanduser()
    return project_dir(project) / "design.db"


def remember(project: Path) -> None:
    """The last project (what the icon reopens) and the recent list (File > Open project)."""
    app_home().mkdir(parents=True, exist_ok=True)
    p = str(project.resolve())
    (app_home() / "last.json").write_text(json.dumps({"project": p}), encoding="utf-8")
    rec = [x for x in recent_projects(existing_only=False) if x != p]
    (app_home() / "recent.json").write_text(json.dumps([p] + rec[:11], indent=1), encoding="utf-8")


def recent_projects(existing_only: bool = True) -> list[str]:
    try:
        rec = [str(x) for x in json.loads((app_home() / "recent.json").read_text("utf-8"))]
    except (OSError, ValueError, TypeError):
        rec = []
    return [r for r in rec if Path(r).is_file()] if existing_only else rec


def browse(path: str | None, start: Path | None = None) -> dict:
    """One folder of the LOCAL machine for the GUI's file picker: sub-folders, project.yaml files and filelists.

    The app server only listens on 127.0.0.1 and serves its own user, so this is that user's own file system - the
    same as a native "Open file" dialog. ``path`` empty: the start folder (the current project's folder, else home)."""
    import string

    if not path:
        base = start if start and start.is_dir() else Path.home()
    else:
        base = Path(path).expanduser()
    if not base.is_dir():
        raise FileNotFoundError(f"not a folder: {base}")
    dirs, files = [], []
    try:
        entries = sorted(base.iterdir(), key=lambda e: e.name.lower())
    except OSError as exc:
        raise PermissionError(f"cannot list {base}: {exc.strerror or exc}") from None
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir():
                dirs.append(e.name)
            elif e.suffix.lower() in (".yaml", ".yml"):
                files.append({"name": e.name, "kind": "project" if e.name.lower() in ("project.yaml", "project.yml")
                              else "yaml"})
            elif e.suffix.lower() in (".f", ".vf", ".flist", ".lst"):
                files.append({"name": e.name, "kind": "filelist"})
        except OSError:
            continue
    roots = [str(Path.home())]
    if sys.platform == "win32":
        roots += [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
    else:
        roots.append("/")
    parent = str(base.parent) if base.parent != base else None
    return {"path": str(base.resolve()), "parent": parent, "dirs": dirs, "files": files, "roots": roots}


def last_project() -> Path | None:
    try:
        p = Path(json.loads((app_home() / "last.json").read_text("utf-8"))["project"])
    except (OSError, ValueError, KeyError):
        return None
    return p if p.is_file() else None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def app_browser() -> str | None:
    """Edge or Chrome, which can open a URL as an app window (``--app``)."""
    cands: list[str] = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if base:
                cands += [str(Path(base) / "Microsoft/Edge/Application/msedge.exe"),
                          str(Path(base) / "Google/Chrome/Application/chrome.exe")]
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    return next((c for c in cands if Path(c).is_file()), None)


# ------------------------------------------------------------------------------------- the app window (Qt / browser)
class NoWindow(RuntimeError):
    """No window can be opened here (no display, or Qt could not start): the message says why and what to do."""


def window_python() -> str | None:
    """The Python that runs the Qt window (socrtl.apps.qtwindow): ``$SOCBUILDER_WINDOW_PY`` (set by the Linux install:
    its Python on the system's C library, with PySide6 in ``$SOCBUILDER_QTSITE``), else this Python if it has PySide6."""
    env = os.environ.get("SOCBUILDER_WINDOW_PY")
    if env:
        return env if Path(env).is_file() else None
    import importlib.util

    try:
        return sys.executable if importlib.util.find_spec("PySide6.QtWebEngineWidgets") else None
    except (ImportError, ValueError):
        return None


def window_env() -> dict[str, str]:
    """The window process's environment: the bundled Qt site-packages, X11 / NSS / font libraries and fonts first."""
    env = dict(os.environ)

    def front(var: str, value: str | None, sep: str) -> None:
        if value:
            env[var] = value + (sep + env[var] if env.get(var) else "")

    front("PYTHONPATH", os.environ.get("SOCBUILDER_QTSITE"), os.pathsep)
    front("LD_LIBRARY_PATH", os.environ.get("SOCBUILDER_QTLIBS"), ":")        # a Linux loader variable: always ':' 
    fc = os.environ.get("SOCBUILDER_FONTCONFIG")
    if fc and Path(fc).is_file() and "FONTCONFIG_FILE" not in env:
        env["FONTCONFIG_FILE"] = fc
    return env


def has_display() -> bool:
    return sys.platform in ("win32", "darwin") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


NO_DISPLAY = ("no display: DISPLAY is not set. Start SoC Builder from a terminal of your desktop (ETX, VNC), with "
              "'ssh -X', or in an LSF job the way you start Verdi (bs ... socbuilder -gui ...). To serve without a window: "
              "socbuilder app --no-window PROJECT (prints the URL).")


QT_GLIBC = (2, 28)     # the Qt window (PySide6 manylinux_2_28): RHEL 8 or newer


def system_glibc(py: str) -> tuple[int, int] | None:
    """The glibc of this machine as the window's Python sees it (the window runs on the system's C library; this server
    may run on its own, newer one)."""
    try:
        out = subprocess.run([py, "-c", "import os; print(os.confstr('CS_GNU_LIBC_VERSION'))"], capture_output=True,
                             text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"glibc (\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def too_old_for_window(py: str) -> str | None:
    """A message when this Linux machine cannot show the Qt window (RHEL 7: glibc 2.17), else None."""
    if not sys.platform.startswith("linux"):
        return None
    g = system_glibc(py)
    if g is None or g >= QT_GLIBC:
        return None
    host = socket.gethostname()
    return (f"{host} has glibc {g[0]}.{g[1]} (RHEL 7): the SoC Builder window needs RHEL 8 or newer (glibc 2.28). "
            "Start it on a RHEL 8 machine: in LSF use  bs -os RHEL8 ...  (not \"RHEL7 RHEL8\", which may pick this one). "
            "Commands without a window (socbuilder -batch ..., compile, check) work here.")


def window_order() -> list[str]:
    """Which windows to try: Windows / macOS the Edge / Chrome app window first; Linux the Qt window first (no browser
    needed), then a Chromium app window if one is installed. Never a plain browser tab on Linux (it would open Firefox
    on whatever machine the job runs)."""
    pref = os.environ.get("SOCBUILDER_WINDOW", "").strip().lower()    # qt | browser: which one first (any platform)
    if pref in ("qt", "browser"):
        return [pref, "browser" if pref == "qt" else "qt"]
    return ["browser", "qt"] if sys.platform in ("win32", "darwin") else ["qt", "browser"]


def open_window(url: str, home: Path, say=print) -> tuple[str, subprocess.Popen] | None:
    """Open the app window at ``url``: ("qt" | "browser", process), or None when neither can be opened."""
    if not has_display():
        raise NoWindow(NO_DISPLAY)
    for kind in window_order():
        if kind == "qt":
            py = window_python()
            if py:
                old = too_old_for_window(py)
                if old:
                    raise NoWindow(old)
                cmd = [py, "-m", "socrtl.apps.qtwindow", url, "--profile", str(home / "qtwindow")]
                return "qt", subprocess.Popen(cmd, env=window_env())
        else:
            browser = app_browser()
            if browser:
                return "browser", subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={home / 'window'}",
                                                    "--no-first-run", "--no-default-browser-check", "--window-size=1600,950"])
    return None


def compile_into(project: Path, db: Path, say=print, progress=None, force: bool = False, log=None, notice=None) -> str:
    """Compile ``project`` into ``db``. ``progress`` (optional) gets one line per compile stage; ``log`` (a
    :class:`CompileLog`) gets the whole compile log (header, design files, diagnostics, summary). The project is loaded
    BEFORE the database is touched, so a bad project.yaml / filelist never leaves an empty database behind."""
    import time as _t

    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    say(f"compiling {project} ...")
    from socrtl.services import snapshot_service as SS

    step = log.progress if log is not None else (progress or (lambda m: say(m)))
    step(f"loading {project} ...")
    t0 = _t.monotonic()
    try:
        resolved = load_project(project)
    except BaseException as exc:
        if log is not None:
            log.header(project)
            log.finish(error=f"{type(exc).__name__}: {exc}")
        raise
    t_load = _t.monotonic() - t0
    if log is not None:
        log.header(project, resolved)
    step(f"loaded in {t_load:.1f}s")
    db.parent.mkdir(parents=True, exist_ok=True)
    try:
        with SnapshotStore(db) as st:
            prev = st.latest_snapshot_id()
            out = CompilationManager(st).compile_project(resolved, progress=step, force=force, notice=notice)
            if out.created or out.model.snapshot_id != prev:
                SS.after_compile(st, prev, out.model.snapshot_id, checkpoint=True)   # opening / rebuilding = a build
    except BaseException as exc:
        if log is not None:
            log.finish(error=f"{type(exc).__name__}: {exc}")
        raise
    if log is not None:
        from dataclasses import replace

        log.finish(replace(out, timings=(("load the project (filelists)", t_load), *out.timings)), database=db)
    m = out.model
    say(f"snapshot {m.snapshot_id}: {len(m.instances)} instances, {m.error_count} compile error(s), "
        f"{len(m.check_findings)} finding(s)")
    return m.snapshot_id


def activity(root: Path | None, text: str) -> Path | None:
    """One line in the project's activity log ``<project folder>/logs/socbuilder.log``: projects opened, compiles (and
    their log files), black boxes added, change sets applied / reverted, builds, exports. Best effort; returns the log."""
    if root is None:
        return None
    from datetime import datetime

    f = Path(root) / "logs" / "socbuilder.log"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
        return f
    except OSError:
        return None


BB_BEGIN = "# >>> blackbox: written by SoC Builder after you confirmed (File > Open Project); edit freely"
BB_END = "# <<< blackbox"


def add_blackboxes(project: Path, modules: list[str], missing_files: list[str]) -> dict[str, Any]:
    """Add ``modules`` (undefined modules) and ``missing_files`` (absolute paths) to project.yaml ``blackbox:``, in a block
    between marker comments at the end of the file (the rest of the file, comments included, is untouched). A
    ``blackbox:`` section the user wrote is not rewritten: ValueError says what to add there."""
    import yaml

    from socrtl.services.project_service import validate_manifest

    text = project.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    cur = data.get("blackbox") or {}
    if "blackbox" in data and BB_BEGIN not in text:
        raise ValueError("project.yaml already has a 'blackbox:' section: add these there yourself:\n"
                         + "".join(f"  modules: {m}\n" for m in modules) + "".join(f"  missing_files: {f}\n" for f in missing_files))
    root = project.parent.resolve()

    def rel(p: str) -> str:
        q = Path(p)
        try:
            return q.resolve().relative_to(root).as_posix()
        except ValueError:
            return q.as_posix()

    mods = list(dict.fromkeys([*cur.get("modules", []), *modules]))
    files = list(dict.fromkeys([*cur.get("missing_files", []), *(rel(f) for f in missing_files)]))
    lines = [BB_BEGIN, "blackbox:"]
    if mods:
        lines += ["  modules:          # instantiated but undefined: black boxes (ports from their instantiations)",
                  *(f"    - {json.dumps(m)}" for m in mods)]
    if files:
        lines += ["  missing_files:    # listed but not on disk: skipped", *(f"    - {json.dumps(f)}" for f in files)]
    block = "\n".join([*lines, BB_END]) + "\n"
    if BB_BEGIN in text:
        a = text.index(BB_BEGIN)
        b = text.index(BB_END, a) + len(BB_END)
        new = text[:a] + block.rstrip("\n") + text[b:]
    else:
        new = text.rstrip("\n") + "\n\n" + block
    problems = validate_manifest(yaml.safe_load(new))
    if problems:
        raise ValueError("the black-box entries would make project.yaml invalid: " + "; ".join(problems))
    project.write_text(new, encoding="utf-8")
    added = [*(f"module {m}" for m in modules if m not in cur.get("modules", [])),
             *(f"missing file {rel(f)}" for f in missing_files)]
    activity(project.parent, f"black boxes added to {project.name} (you confirmed): " + ", ".join(added))
    return {"project": str(project), "modules": mods, "missing_files": files}


CP_BEGIN = "# >>> compat: written by SoC Builder after the designer agreed (File > Open Project); edit freely"
CP_END = "# <<< compat"


def compat_candidates(db: Path) -> dict[str, Any] | None:
    """The latest build failed on VHDL-93 case statements GHDL rejects ('choice subtype is not locally static') and the
    designer has not agreed to the compat rewrite: where they are (the GUI then offers option 1 = fix the RTL with the
    suggestions, option 2 = let SoC Builder rewrite them for its own compile). None otherwise."""
    from socrtl.model.persistence import SnapshotStore

    with SnapshotStore(db) as st:
        sid = st.latest_snapshot_id()
        if sid is None:
            return None
        m = SimpleNamespace(**st.load_tables(sid, ("diagnostics", "regions", "files")))   # not the whole design
    hints = [d for d in m.diagnostics if d.code == "ghdl-rewrite-hint"]
    if not hints:
        return None
    regions = {r.id: r for r in m.regions}
    files = {f.id: f for f in m.files}
    where = []
    for d in hints:
        r = regions.get(d.region_id) if d.region_id else None
        where.append(f"{files[r.file_id].rel_path}:{r.start_line}" if r is not None and r.file_id in files
                     else (d.location_text or "?"))
    return {"case_statements": where, "suggestions": [d.message for d in hints[:50]]}


def add_compat(project: Path) -> dict[str, Any]:
    """The designer agreed to option 2: project.yaml ``compat: vhdl_case_select_rewrite: true`` with who agreed and when,
    in a block between marker comments at the end (the rest of the file is untouched). A ``compat:`` section the user
    wrote is not rewritten: ValueError says what to add there."""
    import yaml

    from socrtl.services.project_service import validate_manifest
    from socrtl.services.trace_service import author

    text = project.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    if "compat" in data and CP_BEGIN not in text:
        raise ValueError("project.yaml already has a 'compat:' section: add this there yourself:\n"
                         "  vhdl_case_select_rewrite: true")
    from datetime import datetime

    who, when = author(), datetime.now().isoformat(timespec="seconds")
    block = "\n".join([
        CP_BEGIN, "compat:",
        "  # VHDL-93 'choice subtype is not locally static': SoC Builder compiles each such case statement with its selector",
        "  # copied into a constrained variable, for its own compile only - the files on disk are unchanged. Option 1",
        "  # instead: make that change in the RTL (the compile log suggests it per case statement), then remove this block.",
        "  vhdl_case_select_rewrite: true",
        f"  agreed_by: {json.dumps(who)}",
        f"  agreed_at: {json.dumps(when)}",
        CP_END]) + "\n"
    if CP_BEGIN in text:
        a = text.index(CP_BEGIN)
        b = text.index(CP_END, a) + len(CP_END)
        new = text[:a] + block.rstrip("\n") + text[b:]
    else:
        new = text.rstrip("\n") + "\n\n" + block
    problems = validate_manifest(yaml.safe_load(new))
    if problems:
        raise ValueError("the compat entry would make project.yaml invalid: " + "; ".join(problems))
    project.write_text(new, encoding="utf-8")
    activity(project.parent, f"compat rewrite of VHDL-93 case statements enabled in {project.name} "
                             f"(the designer agreed: {who})")
    return {"project": str(project), "agreed_by": who, "agreed_at": when}


class CompileCancelled(Exception):
    """The user cancelled the compile (File > Open Project > Cancel). Nothing of it is kept: the database is as before."""


def _child_compile(project: str, db: str, log_path: str | None, command: str, q: Any) -> None:
    """The compile of :func:`compile_cancellable`, in its own process: progress lines and the outcome go to ``q``."""
    from socrtl.services.compilation_service.compile_log import CompileLog

    def echo(line: str) -> None:
        q.put(("line", line))

    try:
        log = CompileLog(Path(log_path) if log_path else None, echo=echo, command=command)
    except OSError:
        log = CompileLog(None, echo=echo)
    log.progress(f"SoC Builder {__import__('socrtl').__version__}: compiling {project}")
    try:
        sid = compile_into(Path(project), Path(db), say=lambda *_: None, log=log,
                           notice=lambda kind, data: q.put(("notice", kind, data)))
        log.progress("done")
        q.put(("done", sid))
    except BaseException as exc:   # noqa: BLE001 - every failure goes back to the app, typed
        log.progress(f"FAILED: {type(exc).__name__}: {exc}")
        q.put(("error", type(exc).__name__, str(exc), list(getattr(exc, "missing", []) or [])))


def _rebuild_error(name: str, msg: str, missing: list[str]) -> BaseException:
    from socrtl.services import compilation_service as CS
    from socrtl.services import project_service as PS

    if name == "MissingSourcesError":
        return PS.MissingSourcesError(missing)
    for mod in (PS, CS):
        cls = getattr(mod, name, None)
        if isinstance(cls, type) and issubclass(cls, Exception):
            try:
                return cls(msg)
            except Exception:  # noqa: BLE001 - another signature: a plain error with the same text
                break
    return RuntimeError(f"{name}: {msg}")


def compile_cancellable(project: Path, db: Path, log_path: Path | None, echo, cancel: threading.Event,
                        command: str = "File > Open Project (SoC Builder app)", notice=None) -> str:
    """:func:`compile_into` in a separate process, so a compile can be cancelled at any moment - also in the middle of a
    long compiler stage (slang elaborating a big design for many minutes cannot be interrupted inside this process).
    ``echo`` gets the progress lines; ``cancel`` set: the process is stopped and :class:`CompileCancelled` raised. An
    unfinished database write is rolled back by SQLite, so the database stays as it was. Errors come back with their
    type (MissingSourcesError keeps its file list). ``SOCBUILDER_COMPILE_INPROCESS=1``: in this process (no cancel
    during a compiler stage). ``notice(kind, data)``: what needs the designer while the compile goes on (see
    ``CompilationManager.compile_project``)."""
    import queue as _queue
    import tempfile

    if os.environ.get("SOCBUILDER_COMPILE_INPROCESS") == "1":
        q: Any = _queue.Queue()
        _child_compile(str(project), str(db), str(log_path) if log_path else None, command, q)
        res = None
        while not q.empty():
            item = q.get()
            if item[0] == "line":
                echo(item[1])
            elif item[0] == "notice":
                if notice:
                    notice(item[1], item[2])
            else:
                res = item
        if res and res[0] == "done":
            return res[1]
        raise _rebuild_error(*res[1:]) if res else RuntimeError("the compile ended without a result")
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"   # a console python (its window hidden below): stdout is a real pipe
    env = dict(os.environ)
    pkg_parent = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = pkg_parent + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    errf = tempfile.TemporaryFile()
    proc = subprocess.Popen(
        [str(exe), "-m", "socrtl.apps.compile_child", str(project), str(db), str(log_path) if log_path else "-", command],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errf, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    q: Any = _queue.Queue()

    def _read() -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            try:
                q.put(json.loads(raw.decode("utf-8")))
            except ValueError:
                q.put({"line": raw.decode("utf-8", "replace").rstrip()})
        q.put(None)   # the process closed its output

    threading.Thread(target=_read, daemon=True, name="compile-child-output").start()
    result: dict | None = None
    try:
        while True:
            if cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise CompileCancelled("cancelled: the compile was stopped; nothing of it was kept")
            try:
                item = q.get(timeout=0.3)
            except _queue.Empty:
                continue
            if item is None:
                break
            if "line" in item:
                echo(item["line"])
            elif "notice" in item:
                if notice:
                    notice(*item["notice"])
            else:
                result = item
        proc.wait(60)
    finally:
        if proc.poll() is None and cancel.is_set():
            proc.kill()
    if result is None:
        errf.seek(0)
        tail = errf.read().decode("utf-8", "replace").strip().splitlines()[-15:]
        raise RuntimeError(f"the compile process ended unexpectedly (exit code {proc.returncode})"
                           + (":\n" + "\n".join(tail) if tail else "; see the compile log"))
    errf.close()
    if "done" in result:
        return str(result["done"])
    raise _rebuild_error(*result["error"])


def blackbox_candidates(db: Path) -> dict[str, Any] | None:
    """The latest snapshot failed with undefined modules: which, and where they are instantiated (the GUI then offers
    to black-box them). ``other_errors``: the errors black-boxing does not fix (e.g. a VHDL file GHDL could not analyse,
    after which the rest of the VHDL was not read: a module named here may be defined there). None when no module is
    undefined."""
    import re

    from socrtl.model.persistence import SnapshotStore
    from socrtl.model.schema import Severity

    with SnapshotStore(db) as st:
        sid = st.latest_snapshot_id()
        if sid is None:
            return None
        m = SimpleNamespace(**st.load_tables(sid, ("diagnostics", "regions", "files")))   # not the whole design
    errors = [d for d in m.diagnostics if d.severity in (Severity.ERROR, Severity.FATAL)]
    others = [d for d in errors if "UnknownModule" not in d.code]
    errors = [d for d in errors if "UnknownModule" in d.code]
    if not errors:
        return None
    regions = {r.id: r for r in m.regions}
    files = {f.id: f for f in m.files}
    mods: dict[str, list[str]] = {}
    for d in errors:
        hit = re.search(r"unknown module '([^']+)'", d.message)
        if not hit:
            continue
        r = regions.get(d.region_id) if d.region_id else None
        where = f"{files[r.file_id].rel_path}:{r.start_line}" if r is not None and r.file_id in files else (d.location_text or "")
        mods.setdefault(hit.group(1), []).append(where)
    if not mods:
        return None
    return {"modules": [{"name": n, "used_at": w} for n, w in sorted(mods.items())], "missing_files": [],
            "other_errors": {"count": len(others), "first": [f"[{d.code}] {d.message.splitlines()[0][:400]}" for d in others[:5]]}}


def check_inputs(project: Path, db: Path):
    """Did the design change since the latest snapshot in ``db``? (:class:`InputCheck`; exact, without compiling.)"""
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.compilation_service.inputs import InputCheck
    from socrtl.services.project_service import ProjectError, load_project

    try:
        resolved = load_project(project)
    except ProjectError as exc:
        return InputCheck(False, f"the project does not load now: {exc}")
    with SnapshotStore(db) as st:
        return CompilationManager(st).check_inputs(resolved)


def needs_rebuild(db: Path) -> bool:
    """The latest snapshot was built by an older SoC Builder (a tool update since): its results may be outdated."""
    from socrtl.buildinfo import built_by_older
    from socrtl.model.persistence import SnapshotStore

    if not db.is_file():
        return True
    with SnapshotStore(db) as st:
        sid = st.latest_snapshot_id()
        # no snapshot at all: an earlier compile failed or was interrupted -> compile again, never open it empty
        return sid is None or built_by_older(st, sid)


def wait_ready(url: str, timeout_s: float = 60) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "api/health", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


PORT_BUSY = 5   # exit code of `app --port N` when N is taken (Connect to Server then tries another port)


def _server_file() -> Path:
    return app_home() / "server.json"


def running_server() -> str | None:
    """The URL of this user's SoC Builder app server that is running now (``server.json``, answering /api/health),
    else None. The icon then opens a window of it instead of starting a second server: two servers would compile and
    write the same project database at the same time."""
    try:
        info = json.loads(_server_file().read_text("utf-8"))
        url = str(info["url"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        with urllib.request.urlopen(url + "api/health", timeout=3) as r:
            return url if r.status == 200 else None
    except OSError:
        return None


def _claim_server(url: str) -> None:
    try:
        app_home().mkdir(parents=True, exist_ok=True)
        _server_file().write_text(json.dumps({"url": url, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass


def _release_server() -> None:
    try:
        if json.loads(_server_file().read_text("utf-8")).get("pid") == os.getpid():
            _server_file().unlink()
    except (OSError, ValueError, AttributeError):
        pass


def wait_idle(th: threading.Thread, last_seen: list[float], idle_s: float, step: float = 2.0,
              busy: list[int] | None = None) -> None:
    """Return when the server thread ends or no request came for ``idle_s`` seconds. A request still being answered
    (``busy[0]`` > 0: e.g. File > Open Project compiling a large design for most of an hour) keeps the server alive:
    stopping then would drop the answer the page is waiting for ("Failed to fetch")."""
    while th.is_alive():
        if busy and busy[0] > 0:
            last_seen[0] = time.time()
        elif time.time() - last_seen[0] >= idle_s:
            return
        th.join(step)


def bundled_demo() -> Path | None:
    """The demo design shipped with the installed app (``<app>/demo/showcase_soc/project.yaml``), if there is one;
    ``SOCBUILDER_DEMO`` (a project.yaml) names another one (a source install, tests)."""
    env = os.environ.get("SOCBUILDER_DEMO")
    p = Path(env) if env else Path(sys.prefix).parent / "demo" / "showcase_soc" / "project.yaml"
    return p if p.is_file() else None


def run_app(project: Path | None, catalogs: list[Path] | None = None, rebuild: bool = False, window: bool = True,
            say=print, port: int | None = None, exit_on_stdin_close: bool = False) -> int:
    """Serve the app and open its window.

    * no ``project``: the window starts with NO project (a welcome page: File > Open Project, the built-in demo, recent ones).
    * a ``project`` with a window: the window opens at once and opens it through File > Open Project: compiled when needed
      (first open, ``rebuild``, built by older code) with progress and a log file, a failure leaves the window usable; a
      design changed since its last build offers *Rebuild now* / *Open as is*.
    * a ``project`` without a window (``--no-window``, e.g. File > Connect to Server): compiled before serving when any
      input changed (an unchanged design is not compiled again).
    """
    import urllib.parse

    import uvicorn

    from socrtl.apps.api import create_app

    db: Path | None = None
    open_q = ""
    env_db = (os.environ.get("SOCBUILDER_DB") or "").strip()
    if project is not None:
        project = project.resolve()
        if env_db:
            db = Path(env_db).expanduser()
            home = db.parent
        else:
            home = project_dir(project)
            db = home / "design.db"
        if window and not env_db:
            open_q = "?" + urllib.parse.urlencode({"open": str(project), **({"rebuild": "1"} if rebuild else {})})
            project, db = None, None
        else:
            if db.is_file() and not rebuild and needs_rebuild(db):
                say("SoC Builder was updated since this design was last built: rebuilding so the results are current")
            compile_into(project, db, say, force=rebuild)   # skipped when no input changed (and not --rebuild)
            remember(project)
    if project is None:
        home = app_home()
    window_home = app_home()
    if window and not port and not env_db:
        running = running_server()
        if running:   # already running (its window closed or behind others): one more window of it, no second server
            try:
                opened = open_window(running + open_q, window_home, say)
            except NoWindow as exc:
                say(f"error: {exc}")
                return NO_WINDOW
            if opened is None:
                if sys.platform.startswith("linux"):
                    say(f"error: SoC Builder is running ({running}) but no window can be opened here: socbuilder doctor --gui")
                    return NO_WINDOW
                webbrowser.open(running + open_q)
            say(f"SoC Builder is already running ({running}): opened a window of it")
            return 0
    if window and not has_display():
        say(f"error: {NO_DISPLAY}")
        return NO_WINDOW
    if port:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                say(f"port {port} is busy")
                return PORT_BUSY
    else:
        port = free_port()
    url = f"http://127.0.0.1:{port}/"
    api = create_app(db, project, home / "changes" if project else None, catalogs or None, app_mode=True)
    last_seen = [time.time()]
    busy = [0]   # requests being answered now

    @api.middleware("http")
    async def _seen(request, call_next):  # noqa: ANN001 - when a page last talked to this server
        last_seen[0] = time.time()
        busy[0] += 1
        try:
            return await call_next(request)
        finally:
            busy[0] -= 1
            last_seen[0] = time.time()

    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    if not wait_ready(url):
        say("the server did not start")
        server.should_exit = True
        return 4
    say(f"SoC Builder: {url}   " + (f"project {project}   database {db}" if project else "no project open"))
    if window:
        _claim_server(url)
    if exit_on_stdin_close:
        # started by File > Connect to Server through ssh: when the SSH session ends (window closed, network gone), stdin
        # reaches EOF and this server stops - it never lingers on the server
        def _watch() -> None:
            try:
                while sys.stdin.read(1024):
                    pass
            except (OSError, ValueError):
                pass
            server.should_exit = True
        threading.Thread(target=_watch, daemon=True).start()
    code = 0
    try:
        try:
            opened = open_window(url + open_q, window_home, say) if window else None
        except NoWindow as exc:
            say(f"error: {exc}")
            opened, code = None, NO_WINDOW
        if code:
            pass
        elif opened and opened[0] == "qt":
            # the Qt window is its own process (the system's C library, the bundled X11 libraries): the app lives as long
            t0 = time.time()
            rc = opened[1].wait()
            if rc != 0 and time.time() - t0 < QT_FAIL_S:
                say(f"error: the SoC Builder window could not start here (exit code {rc}, the reason is above). "
                    "Check with: socbuilder doctor --gui")
                code = NO_WINDOW
        elif opened:
            # its own profile: the window is a separate process that lives exactly as long as the app window
            t0 = time.time()
            opened[1].wait()
            if time.time() - t0 < HANDOFF_S:  # handed over to an already running window of this profile: keep serving
                # nothing to wait for (pythonw has no console for Ctrl+C): serve while a page uses this server
                say(f"the app window is already open elsewhere; this server stops after {IDLE_S // 60} min without a page")
                wait_idle(th, last_seen, IDLE_S, busy=busy)
        elif window and sys.platform.startswith("linux"):
            say("error: no window can be opened here (no Qt window installed, no Chromium). Install SoC Builder for "
                "Linux with its window (install.sh of SoCBuilder-<version>-linux-x86_64.tar), or serve without a window: "
                "socbuilder app --no-window PROJECT. Check with: socbuilder doctor --gui")
            code = NO_WINDOW
        else:
            if window:
                webbrowser.open(url + open_q)
            say("press Ctrl+C to stop")
            th.join()
    except KeyboardInterrupt:
        pass
    finally:
        if window:
            _release_server()
        server.should_exit = True
        th.join(timeout=10)
    return code
