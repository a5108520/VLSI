"""The SoC Builder window on Linux (and anywhere PySide6 is installed): a native Qt window showing the app - no browser.

    python -m socrtl.apps.qtwindow http://127.0.0.1:PORT/?open=...  [--title T] [--profile DIR]
    python -m socrtl.apps.qtwindow --self-test [URL]      # offscreen: can Qt WebEngine start and show the page here?

Started by ``socbuilder -gui`` (socrtl.apps.desktop.open_window) as its own process, with the system's C library, so
Qt loads the X11 libraries of the machine the window is on (ETX, VNC, ``ssh -X``, an LSF job with X forwarding) while the
server and the compiles keep their own runtime. The window lives as long as the app: closing it stops the server.

Only the app's own pages (127.0.0.1 / localhost) open in the window; any other link (a Jira / Redmine ticket) goes to the
system's browser. Downloads ask where to save. No GPU is assumed (remote displays have none): software rendering.

Imports nothing of socrtl (it must start with only PySide6 and the standard library).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", ""}
SELF_TEST_OK = "SB_QT_OK"
# the number of elements the page has drawn (the app's page: its own elements, not the empty shell)
PROBE_JS = ("(document.getElementById('root') || document.body).querySelectorAll('*').length")


def _prepare_env(offscreen: bool) -> None:
    """Before QApplication: software rendering, no Chromium sandbox (the window only shows this app's local pages;
    remote displays and LSF hosts often lack the user namespaces the sandbox needs)."""
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    for f in ("--disable-gpu", "--disable-gpu-compositing", "--disable-dev-shm-usage", "--log-level=3"):
        if f not in flags:
            flags = f"{flags} {f}".strip()
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")    # X11 (ETX, VNC, ssh -X, LSF): the bundled libraries are for it
        # no OpenGL: Qt Quick (the web view is a QQuickWidget) must draw in software too, or it asks for a GL / RHI
        # context and the window stays empty ("QRhiGles2: Failed to create context")
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.gl=false;qt.rhi.*=false")
        _utf8_locale()
    if offscreen:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"


def _utf8_locale() -> None:
    """Qt needs a UTF-8 locale; under LSF / ETX it is often "C" (Qt then warns and switches to C.UTF-8 itself)."""
    cur = os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or os.environ.get("LANG") or ""
    if "utf" not in cur.lower().replace("-", ""):
        os.environ["LC_ALL"] = "C.UTF-8"


def _icon_path() -> Path | None:
    p = Path(__file__).resolve().parents[1] / "assets" / "socbuilder-256.png"
    return p if p.is_file() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="socbuilder-window")
    ap.add_argument("url", nargs="?", default=None)
    ap.add_argument("--title", default="SoC Builder")
    ap.add_argument("--profile", default=None, help="folder for the window's storage (layout, recent searches)")
    ap.add_argument("--self-test", action="store_true", help="offscreen: start Qt WebEngine, load URL (or a test page)")
    ap.add_argument("--timeout", type=float, default=60.0)
    a = ap.parse_args(argv)
    if not a.url and not a.self_test:
        ap.error("a URL is needed")
    _prepare_env(a.self_test)
    try:
        from PySide6.QtCore import QCoreApplication, Qt, QTimer, QUrl
        from PySide6.QtGui import QDesktopServices, QIcon
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow
    except ImportError as exc:      # a missing system library shows up here (libxkbcommon, libnss3, ...)
        print(f"SoC Builder window: Qt cannot start here: {exc}", file=sys.stderr)
        print("  check with: socbuilder doctor --gui", file=sys.stderr)
        return 3

    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    if os.environ.get("QT_QUICK_BACKEND") == "software":
        try:
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
        except ImportError:
            pass
    app = QApplication([sys.argv[0], *(["--no-sandbox"] if os.environ.get("QTWEBENGINE_DISABLE_SANDBOX") else [])])
    app.setApplicationName("SoC Builder")
    app.setOrganizationName("SoC Builder")
    icon = _icon_path()
    if icon:
        app.setWindowIcon(QIcon(str(icon)))

    if a.profile:
        Path(a.profile).mkdir(parents=True, exist_ok=True)
        profile = QWebEngineProfile("socbuilder", app)
        profile.setPersistentStoragePath(str(Path(a.profile) / "storage"))
        profile.setCachePath(str(Path(a.profile) / "cache"))
    else:
        profile = QWebEngineProfile(app)          # off the record (self-test)

    def local(url: QUrl) -> bool:
        return url.scheme() in ("data", "about", "blob") or (url.scheme() in ("http", "https") and url.host() in LOCAL_HOSTS)

    windows: list[QMainWindow] = []

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # noqa: N802 - Qt API
            if is_main_frame and not local(url):
                QDesktopServices.openUrl(url)                     # a ticket / external page: the system browser
                if not self.url().isValid() or self.url().isEmpty():
                    QTimer.singleShot(0, self.view().window().close)   # a new window opened only for that link
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)

        def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802 - Qt API
            if a.self_test or os.environ.get("SOCBUILDER_WINDOW_DEBUG"):
                print(f"[page {getattr(level, 'name', level)}] {source}:{line}: {message}", file=sys.stderr)

        def createWindow(self, _type):  # noqa: N802 - target=_blank: "Open the report", the API docs, ...
            return new_window(None).page()

    def new_window(url: str | None) -> QWebEngineView:
        win = QMainWindow()
        view = QWebEngineView(win)
        page = Page(profile, view)
        view.setPage(page)
        s = page.settings()
        for attr in ("JavascriptCanAccessClipboard", "JavascriptCanPaste", "LocalStorageEnabled"):
            if hasattr(QWebEngineSettings.WebAttribute, attr):
                s.setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), True)
        page.titleChanged.connect(lambda t, w=win: w.setWindowTitle(t or a.title))
        if hasattr(view, "printRequested"):
            view.printRequested.connect(lambda v=view: print_pdf(v))
        win.setCentralWidget(view)
        win.setWindowTitle(a.title)
        win.resize(1600, 950)
        windows.append(win)
        win.destroyed.connect(lambda *_x, w=win: windows.remove(w) if w in windows else None)
        win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if url:
            view.load(QUrl(url))
        if not a.self_test:
            win.show()
        return view

    def print_pdf(view: QWebEngineView) -> None:
        """window.print() (the reports' "print / PDF" button): save the page as a PDF."""
        path, _f = QFileDialog.getSaveFileName(view.window(), "Save as PDF", str(Path.home() / "report.pdf"), "PDF (*.pdf)")
        if path:
            view.page().printToPdf(path)

    def on_download(req) -> None:  # noqa: ANN001 - QWebEngineDownloadRequest
        default = str(Path(req.downloadDirectory() or Path.home()) / req.downloadFileName())
        path, _f = QFileDialog.getSaveFileName(windows[0] if windows else None, "Save", default)
        if not path:
            req.cancel()
            return
        req.setDownloadDirectory(str(Path(path).parent))
        req.setDownloadFileName(Path(path).name)
        req.accept()

    profile.downloadRequested.connect(on_download)

    if a.self_test:
        url = a.url or "data:text/html,<title>socbuilder-self-test</title><p id=x>ok</p>"
        need = 5 if a.url else 1          # the app page: React has drawn into #root (the welcome page is small)
        view = new_window(None)
        view.window().resize(1500, 900)
        result = {"code": 4, "why": f"the page did not load within {a.timeout:.0f} s"}

        def loaded(ok: bool) -> None:
            if not ok:
                result.update(code=5, why=f"could not load {url}")
                app.quit()
                return
            # the app's page draws itself with JavaScript: wait until it has put something on the page
            def probe(n: int = 0) -> None:
                def got(count) -> None:  # noqa: ANN001
                    if (count or 0) >= need:
                        result.update(code=0, why=f"{int(count)} element(s) drawn")
                        app.quit()
                    elif n < 160:
                        QTimer.singleShot(250, lambda: probe(n + 1))
                    else:
                        result.update(code=6, why="the page loaded but drew nothing (JavaScript did not run?)")
                        app.quit()
                view.page().runJavaScript(PROBE_JS, 0, got)
            probe()

        view.loadFinished.connect(loaded)
        view.load(QUrl(url))
        QTimer.singleShot(int(a.timeout * 1000), app.quit)
        app.exec()
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion

        if result["code"] == 0:
            print(f"{SELF_TEST_OK} Qt {qVersion()} PySide6 {pyside_version}: {result['why']}")
        else:
            print(f"SB_QT_FAIL Qt {qVersion()}: {result['why']}", file=sys.stderr)
        return int(result["code"])

    new_window(a.url)
    return int(app.exec())


if __name__ == "__main__":
    sys.exit(main())
