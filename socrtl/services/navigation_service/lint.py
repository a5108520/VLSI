"""Live checking for the RTL editor (the buffer being edited, nothing written).

  style_hints        lint hints from the compiler's own syntax tree of the buffer (socrtl.frontends.slang.lint; no
                     hand-written parsing), each with a quick fix where one is safe:
                       L001 blocking `=` in a clocked block (always_ff / always @(posedge ...))  -> `<=`
                       L002 nonblocking `<=` in a combinational block (always_comb / always @*)  -> `=`
                       L003 case without default in a combinational block (latch risk)          -> add `default: ;`
                       L004 `always @*` in a SystemVerilog file                                 -> `always_comb`
                       L005 `always @(posedge ...)` in a SystemVerilog file: prefer always_ff   (no automatic fix)
  buffer_diagnostics the real compile + elaboration errors / warnings of the design with this file replaced by the
                     buffer (in memory, in a temporary copy of the file: the project and its database are not touched)
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_cache: dict[str, dict[str, Any]] = {}


from socrtl.frontends.slang.lint import style_hints  # noqa: E402,F401 - the syntax-tree hints (pyslang)


def buffer_diagnostics(project: Any, rel_path: str, text: str) -> dict[str, Any]:
    """Compile the design with ``rel_path`` replaced by ``text`` (in memory). Diagnostics of this file with line / col;
    a count of those in other files (an edit can break an instantiation elsewhere)."""
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager

    root = Path(project.root_dir)
    target = (root / rel_path).resolve()
    key = hashlib.sha256(f"{project.manifest_sha256}|{rel_path}|{text}".encode()).hexdigest()
    with _lock:
        if key in _cache:
            return _cache[key]
        t0 = time.time()
        tmpd = Path(tempfile.mkdtemp(prefix="socb-lint-"))
        try:
            tmp = tmpd / target.name
            tmp.write_bytes(text.encode("utf-8"))
            srcs, hit = [], False
            for s in project.sources:
                if Path(s.path).resolve() == target:
                    srcs.append(s.model_copy(update={"path": tmp}))
                    hit = True
                else:
                    srcs.append(s)
            if not hit:
                return {"compiled": False, "reason": "the file is not part of the build", "diagnostics": [],
                        "other_files": 0, "ms": 0}
            proj = project.model_copy(update={"sources": tuple(srcs),
                                              "include_dirs": (target.parent, *project.include_dirs)})
            with SnapshotStore(":memory:") as store:
                model = CompilationManager(store).compile_project(proj).model
            files = {f.id: f for f in model.files}
            regions = {r.id: r for r in model.regions}
            tmp_s = tmp.resolve().as_posix()
            mine, others = [], 0
            for d in model.diagnostics:
                if d.severity.value == "note":
                    continue
                line = col = end_line = end_col = None
                r = regions.get(d.region_id or "")
                path = files[r.file_id].path if r and r.file_id in files else None
                if r is not None:
                    line, col, end_line, end_col = r.start_line, r.start_col, r.end_line, r.end_col
                elif d.location_text:
                    m = re.match(r"(.*):(\d+):(\d+)", d.location_text)
                    if m:
                        path, line, col = m.group(1), int(m.group(2)), int(m.group(3))
                if path is not None and Path(path).as_posix().lower() in (tmp_s.lower(), tmp.as_posix().lower()):
                    mine.append({"code": d.code, "severity": "error" if d.severity.value in ("error", "fatal") else "warning",
                                 "line": line or 1, "col": col or 1, "end_line": end_line or line or 1,
                                 "end_col": (end_col if end_col and (end_line != line or end_col > (col or 1)) else (col or 1) + 1),
                                 "message": d.message.replace(tmp_s, rel_path).replace(str(tmp), rel_path), "source": "compile"})
                elif d.severity.value in ("error", "fatal"):
                    others += 1
            res = {"compiled": True, "status": model.compilation.status.value, "diagnostics": mine, "other_files": others,
                   "ms": int((time.time() - t0) * 1000)}
            if len(_cache) > 32:
                _cache.clear()
            _cache[key] = res
            return res
        finally:
            import shutil
            shutil.rmtree(tmpd, ignore_errors=True)
