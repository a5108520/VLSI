"""Entry point of the installed Windows app (Start menu / desktop icon: ``pythonw.exe -m socrtl.apps.winlaunch [project.yaml]``).

No console window: the output goes to ``%LOCALAPPDATA%\\SoCBuilder\\logs\\app.log`` and a failure is shown in a message
box. Without an argument the window starts with no project (File > Open Project suggests the built-in demo and the recent
projects). Dropping a project.yaml on the icon opens that one.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path


def _message(text: str, title: str = "SoC Builder") -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)   # MB_ICONERROR
    except Exception:  # noqa: BLE001 - not on Windows / no GUI: the log has it
        pass


def _log_to_file() -> Path | None:
    """pythonw has no stdout / stderr: write them to the app log (the last run; the previous one kept as .1)."""
    from socrtl.apps.desktop import app_home

    if sys.stdout is not None and sys.stderr is not None:
        return None
    logs = app_home() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "app.log"
    try:
        if log.is_file():
            log.replace(logs / "app.log.1")
        f = open(log, "a", encoding="utf-8", buffering=1)   # noqa: SIM115 - lives as long as the process
    except OSError:
        # another SoC Builder still has app.log open (Windows cannot rename an open file): never fail the start for it
        import os

        log = logs / f"app-{os.getpid()}.log"
        f = open(log, "a", encoding="utf-8", buffering=1)   # noqa: SIM115
    sys.stdout = sys.stderr = f
    return log


def main(argv: list[str] | None = None) -> int:
    try:
        log = _log_to_file()
    except Exception as exc:  # noqa: BLE001 - no log file: still start, and say why if it fails later
        log = None
        _message(f"SoC Builder could not write its log file:\n\n{exc}\n\nIt starts without one.")
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        from socrtl.apps.desktop import run_app

        project = Path(args[0]) if args else None
        if project is not None and not project.is_file():
            _message(f"Project file not found:\n{project}")
            return 2
        return run_app(project, say=print)
    except Exception as exc:  # noqa: BLE001 - shown to the user, details in the log
        traceback.print_exc()
        _message(f"SoC Builder could not open the project:\n\n{exc}" + (f"\n\nDetails: {log}" if log else ""))
        return 1


if __name__ == "__main__":
    sys.exit(main())
