"""Entry point of the installed Windows app (Start menu / desktop icon: ``pythonw.exe -m socrtl.apps.winlaunch [project.yaml]``).

No console window: the output goes to ``%LOCALAPPDATA%\\SoCBuilder\\logs\\app.log`` and a failure is shown in a message
box. Without an argument it opens the last project, or the bundled demo the first time. Dropping a project.yaml on the
icon opens that one.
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
    if log.is_file():
        log.replace(logs / "app.log.1")
    f = open(log, "a", encoding="utf-8", buffering=1)   # noqa: SIM115 - lives as long as the process
    sys.stdout = sys.stderr = f
    return log


def bundled_demo() -> Path | None:
    p = Path(sys.prefix).parent / "demo" / "showcase_soc" / "project.yaml"
    return p if p.is_file() else None


def main(argv: list[str] | None = None) -> int:
    log = _log_to_file()
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        from socrtl.apps.desktop import last_project, run_app

        project = Path(args[0]) if args else (last_project() or bundled_demo())
        if project is None:
            _message("No project to open.\n\nDrop a project.yaml on the SoC Builder icon, or run:\n"
                     "socbuilder app PATH\\TO\\project.yaml")
            return 2
        if not project.is_file():
            _message(f"Project file not found:\n{project}")
            return 2
        return run_app(project, say=print)
    except Exception as exc:  # noqa: BLE001 - shown to the user, details in the log
        traceback.print_exc()
        _message(f"SoC Builder could not open the project:\n\n{exc}" + (f"\n\nDetails: {log}" if log else ""))
        return 1


if __name__ == "__main__":
    sys.exit(main())
