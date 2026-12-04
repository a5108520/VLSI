"""SOCRTL_GHDL_WORKER_CMD: the VHDL worker can run through another interpreter / container."""

from __future__ import annotations

import sys

import pytest

from socrtl.frontends.base import CompileRequest, SourceSpec
from socrtl.workers.compile_worker import client


def test_launcher_prefix_is_used_and_failures_are_reported(monkeypatch, tmp_path):
    seen = []
    real = client.subprocess.run

    def fake(cmd, **kw):
        seen.append(cmd)
        return real([sys.executable, "-c", "raise SystemExit(0)"], **kw)       # worker 'dies' without output

    monkeypatch.setattr(client.subprocess, "run", fake)
    monkeypatch.setenv("SOCRTL_GHDL_WORKER_CMD", "mylauncher --flag /opt/venv/bin/python")
    req = CompileRequest(root_dir=str(tmp_path), top="t", sources=(SourceSpec(path=str(tmp_path / "a.vhd"), language="vhdl"),))
    with pytest.raises(client.WorkerError, match="without output"):
        client.run_in_worker("ghdl", req)
    assert seen[0][:3] == ["mylauncher", "--flag", "/opt/venv/bin/python"] and seen[0][3:5] == ["-m", "socrtl.workers.compile_worker"]
    seen.clear()
    with pytest.raises(client.WorkerError):                                      # other frontends never use it
        client.run_in_worker("slang", req)
    assert seen[0][0] == sys.executable
