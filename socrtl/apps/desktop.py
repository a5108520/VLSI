"""``socbuilder app``: SoC Builder as a desktop application.

One command (behind the Start-menu / desktop icon) does what ``compile`` + ``serve`` + opening a browser do:

* the design database lives in a per-user application folder on the LOCAL disk (``%LOCALAPPDATA%\\SoCBuilder`` on Windows,
  ``~/.cache/socbuilder`` elsewhere), one per project - never next to the RTL on a share;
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
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

HANDOFF_S = 5  # an app window that "closes" faster than this was handed over to an already open one
IDLE_S = 300   # handed-over window: stop when no page has asked anything for this long (the GUI polls every few seconds)


def app_home() -> Path:
    if os.environ.get("SOCBUILDER_APP_HOME"):
        return Path(os.environ["SOCBUILDER_APP_HOME"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "SoCBuilder"
    return Path.home() / ".cache" / "socbuilder"


def project_dir(project: Path) -> Path:
    """The application folder of one project: ``<name>-<hash of its path>`` (two copies never share a database)."""
    p = project.resolve()
    h = hashlib.sha256(str(p).lower().encode() if sys.platform == "win32" else str(p).encode()).hexdigest()[:8]
    return app_home() / "projects" / f"{p.parent.name}-{h}"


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


def compile_into(project: Path, db: Path, say=print, progress=None) -> str:
    """Compile ``project`` into ``db``. ``progress`` (optional) gets one line per compile stage. The project is loaded
    BEFORE the database is touched, so a bad project.yaml / filelist never leaves an empty database behind."""
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    say(f"compiling {project} ...")
    from socrtl.services import snapshot_service as SS

    if progress:
        progress(f"loading {project} ...")
    resolved = load_project(project)
    db.parent.mkdir(parents=True, exist_ok=True)
    with SnapshotStore(db) as st:
        prev = st.latest_snapshot_id()
        out = CompilationManager(st).compile_project(resolved, progress=progress)
        SS.after_compile(st, prev, out.model.snapshot_id, checkpoint=True)   # opening / rebuilding = a build
    m = out.model
    say(f"snapshot {m.snapshot_id}: {len(m.instances)} instances, {m.error_count} compile error(s), "
        f"{len(m.check_findings)} finding(s)")
    return m.snapshot_id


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


def wait_idle(th: threading.Thread, last_seen: list[float], idle_s: float, step: float = 2.0) -> None:
    """Return when the server thread ends or no request came for ``idle_s`` seconds."""
    while th.is_alive() and time.time() - last_seen[0] < idle_s:
        th.join(step)


def run_app(project: Path, catalogs: list[Path] | None = None, rebuild: bool = False, window: bool = True,
            say=print, port: int | None = None, exit_on_stdin_close: bool = False) -> int:
    import uvicorn

    from socrtl.apps.api import create_app

    project = project.resolve()
    home = project_dir(project)
    db = home / "design.db"
    if rebuild or not db.is_file():
        compile_into(project, db, say)
    elif needs_rebuild(db):
        say("SoC Builder was updated since this design was last built: rebuilding so the results are current")
        compile_into(project, db, say)
    remember(project)
    if port:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                say(f"port {port} is busy")
                return PORT_BUSY
    else:
        port = free_port()
    url = f"http://127.0.0.1:{port}/"
    api = create_app(db, project, home / "changes", catalogs or None, app_mode=True)
    last_seen = [time.time()]

    @api.middleware("http")
    async def _seen(request, call_next):  # noqa: ANN001 - when a page last talked to this server
        last_seen[0] = time.time()
        return await call_next(request)

    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    if not wait_ready(url):
        say("the server did not start")
        server.should_exit = True
        return 4
    say(f"SoC Builder: {url}   project {project}   database {db}")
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
    browser = app_browser() if window else None
    try:
        if browser:
            # its own profile: the window is a separate process that lives exactly as long as the app window
            t0 = time.time()
            proc = subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={home / 'window'}", "--no-first-run",
                                     "--no-default-browser-check", "--window-size=1600,950"])
            proc.wait()
            if time.time() - t0 < HANDOFF_S:  # handed over to an already running window of this profile: keep serving
                # nothing to wait for (pythonw has no console for Ctrl+C): serve while a page uses this server
                say(f"the app window is already open elsewhere; this server stops after {IDLE_S // 60} min without a page")
                wait_idle(th, last_seen, IDLE_S)
        else:
            if window:
                webbrowser.open(url)
            say("press Ctrl+C to stop")
            th.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        th.join(timeout=10)
    return 0
