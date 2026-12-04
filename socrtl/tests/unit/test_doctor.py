"""VHDL without root: GNAT runtime preload (SOCRTL_GHDL_LIBS), shared worker temp folder, and `socbuilder doctor`."""

from __future__ import annotations

import json
import sys

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app
from socrtl.frontends.base import CompileRequest, SourceSpec
from socrtl.frontends.ghdl import runtime
from socrtl.services import doctor
from socrtl.workers.compile_worker import client


def test_loader_errors_are_understood():
    e = "OSError: libgnat-13.so: cannot open shared object file: No such file or directory"
    assert runtime.missing_library(e) == "libgnat-13.so"
    assert runtime.glibc_needed("/lib64/libc.so.6: version `GLIBC_2.38' not found (required by libghdl-6_1_0.so)") == "2.38"
    assert runtime.missing_library("something else") is None and runtime.glibc_needed("x") is None


def test_runtime_files_come_from_socrtl_ghdl_libs(tmp_path, monkeypatch):
    d = tmp_path / "gnat"
    d.mkdir()
    for n in ("libgnarl-13.so", "libgnat-13.so", "libfoo.so", "notes.txt"):
        (d / n).write_bytes(b"not a real library")
    single = tmp_path / "libgnat-12.so.1"
    single.write_bytes(b"x")
    monkeypatch.setenv("SOCRTL_GHDL_LIBS", f"{d}{__import__('os').pathsep}{single}")
    assert d in runtime.search_dirs() and single in runtime.search_dirs()
    names = [f.name for f in runtime.runtime_files([d, single])]
    assert names == ["libgnat-13.so", "libgnat-12.so.1", "libgnarl-13.so"]            # libgnat first, others ignored
    # files that do not load are skipped, never raised: the import then reports the real problem
    monkeypatch.setattr(runtime, "_TRIED", False)
    monkeypatch.setattr(runtime, "_LOADED", [])
    monkeypatch.setattr(runtime, "search_dirs", lambda: [d])
    assert runtime.preload() == []


def test_worker_temp_folder_and_missing_launcher(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    seen = []
    real = client.subprocess.run

    def fake(cmd, **kw):
        seen.append(cmd)
        return real([sys.executable, "-c", "raise SystemExit(0)"], **kw)

    monkeypatch.setattr(client.subprocess, "run", fake)
    monkeypatch.setenv("SOCRTL_WORKER_TMP", str(shared))
    monkeypatch.setenv("SOCRTL_GHDL_WORKER_CMD", "ssh host python")
    req = CompileRequest(root_dir=str(tmp_path), top="t", sources=(SourceSpec(path=str(tmp_path / "a.vhd"), language="vhdl"),))
    with pytest.raises(client.WorkerError, match="SOCRTL_WORKER_TMP"):
        client.run_in_worker("ghdl", req)
    req_arg = seen[0][seen[0].index("--request") + 1]
    assert req_arg.startswith(str(shared))                                     # both hosts see the same path
    monkeypatch.setattr(client.subprocess, "run", real)
    monkeypatch.setenv("SOCRTL_GHDL_WORKER_CMD", "no-such-launcher-xyz python")
    with pytest.raises(client.WorkerError, match="cannot start the compile worker `no-such-launcher-xyz python`"):
        client.run_in_worker("ghdl", req)


def test_doctor_explains_a_missing_gnat_runtime(monkeypatch, tmp_path):
    monkeypatch.delenv("SOCRTL_GHDL_WORKER_CMD", raising=False)

    def boom():
        raise OSError("libgnat-13.so: cannot open shared object file: No such file or directory")

    monkeypatch.setattr(doctor, "load_libghdl", boom)
    rep = doctor.diagnose()
    assert not rep.ok
    byname = {c.name: c for c in rep.checks}
    assert byname["SystemVerilog: pyslang"].ok
    assert not byname["VHDL: load libghdl"].ok and "VHDL: test compile" not in byname   # no compile when it cannot load
    text = doctor.format_report(rep)
    assert "libgnat-13.so" in text and "SOCRTL_GHDL_LIBS" in text and ".tools" in text
    assert "rpm2cpio" in text and "SOCRTL_GHDL_WORKER_CMD" in text and "SystemVerilog is unaffected" in text


def test_doctor_glibc_too_old_is_not_a_copy_problem(monkeypatch):
    monkeypatch.delenv("SOCRTL_GHDL_WORKER_CMD", raising=False)

    def boom():
        raise OSError("/lib64/libc.so.6: version `GLIBC_2.38' not found (required by libghdl-6_1_0.so)")

    monkeypatch.setattr(doctor, "load_libghdl", boom)
    text = doctor.format_report(doctor.diagnose())
    assert "needs glibc 2.38" in text and "CANNOT fix that" in text


def test_doctor_tests_the_launcher_with_a_real_compile(monkeypatch):
    monkeypatch.setenv("SOCRTL_GHDL_WORKER_CMD", "no-such-launcher-xyz")
    rep = doctor.diagnose()
    c = {c.name: c for c in rep.checks}["VHDL: test compile"]
    assert not c.ok and "cannot start the compile worker" in c.detail
    assert any("SOCRTL_WORKER_TMP" in f for f in rep.fixes)


def test_doctor_cli_json():
    r = CliRunner().invoke(app, ["doctor", "--no-compile", "--json"])
    data = json.loads(r.output)
    assert r.exit_code == (0 if data["ok"] else 1)
    assert {c["name"] for c in data["checks"]} >= {"platform", "SystemVerilog: pyslang"}


@pytest.mark.skipif(not __import__("socrtl.frontends.ghdl.adapter", fromlist=["x"]).GhdlFrontend.available(),
                    reason="pyGHDL / libghdl not loadable here")
def test_doctor_vhdl_smoke_compile_really_compiles():
    ok, detail = doctor.smoke_vhdl()
    assert ok, detail
    assert "ports a, y" in detail


# real `ldd` output of pyghdl 6.0.0 on a RHEL 8 host (glibc 2.28): libgnat is missing AND glibc is too old
LDD_RHEL8 = """\tlinux-vdso.so.1 (0x00007ffd)
\tlibgnat-13.so => not found
/x/libghdl-6_0_0.so: /lib64/libm.so.6: version `GLIBC_2.38' not found (required by /x/libghdl-6_0_0.so)
/x/libghdl-6_0_0.so: /lib64/libm.so.6: version `GLIBC_2.29' not found (required by /x/libghdl-6_0_0.so)
/x/libghdl-6_0_0.so: /lib64/libc.so.6: version `GLIBC_2.34' not found (required by /x/libghdl-6_0_0.so)
"""


def test_parse_ldd():
    assert doctor.parse_ldd(LDD_RHEL8) == (["libgnat-13.so"], "2.38")
    assert doctor.parse_ldd("\tlibc.so.6 => /lib64/libc.so.6\n") == ([], None)


def test_doctor_does_not_send_you_after_libgnat_when_glibc_is_too_old(monkeypatch, tmp_path):
    monkeypatch.delenv("SOCRTL_GHDL_WORKER_CMD", raising=False)

    def boom():
        raise OSError("libgnat-13.so: cannot open shared object file: No such file or directory")   # what dlopen reports first

    lib = tmp_path / "libghdl-6_0_0.so"
    lib.write_bytes(b"x")
    monkeypatch.setattr(doctor, "load_libghdl", boom)
    monkeypatch.setattr(doctor, "libghdl_file", lambda: lib)
    monkeypatch.setattr(doctor, "ldd_check", lambda p: doctor.parse_ldd(LDD_RHEL8))
    monkeypatch.setattr(doctor, "glibc", lambda: "2.28")
    rep = doctor.diagnose()
    text = doctor.format_report(rep)
    assert {c.name: c for c in rep.checks}["glibc"].detail.endswith("needs glibc 2.38")
    assert "CANNOT fix that" in text and "will not help on this host" in text
    assert "copy the file(s) into" not in text                                   # the misleading libgnat advice is gone
    assert rep.fixes[0].startswith("glibc too old") and "SOCRTL_GHDL_WORKER_CMD" in text
