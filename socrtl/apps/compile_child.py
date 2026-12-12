"""The compile of the desktop app's File > Open Project, in its own process (``python -m socrtl.apps.compile_child``), so
Cancel can stop it at any moment. Started by :func:`socrtl.apps.desktop.compile_cancellable`.

usage: python -m socrtl.apps.compile_child PROJECT DB LOG|- COMMAND

Writes one JSON object per line to stdout: ``{"line": ...}`` (progress), ``{"notice": [KIND, DATA]}`` (something that
needs the designer, while the compile goes on), then ``{"done": SNAPSHOT_ID}`` or ``{"error": [TYPE, MESSAGE, MISSING_FILES]}``.
"""

from __future__ import annotations

import json
import sys


def main(argv: list[str] | None = None) -> int:
    project, db, log_path, command = (sys.argv[1:] if argv is None else argv)[:4]
    out = sys.stdout

    def send(obj: dict) -> None:
        out.write(json.dumps(obj) + "\n")
        out.flush()

    from socrtl.apps.desktop import _child_compile

    class Q:  # what _child_compile reports to
        @staticmethod
        def put(item: tuple) -> None:
            if item[0] == "line":
                send({"line": item[1]})
            elif item[0] == "notice":
                send({"notice": [item[1], item[2]]})
            elif item[0] == "done":
                send({"done": item[1]})
            else:
                send({"error": list(item[1:])})

    _child_compile(project, db, None if log_path == "-" else log_path, command, Q)
    return 0


if __name__ == "__main__":
    sys.exit(main())
