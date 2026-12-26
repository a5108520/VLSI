"""socbuilder -gui on Linux: Verdi-style command lines, the native Qt window and the self-contained install.

Also: the window's own process with the bundled libraries, an explicit error without a display, doctor --gui."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps import desktop
from socrtl.apps.cli.main import app, verdi_argv

ROOT = Path(__file__).resolve().parents[3]


def _working_bash() -> str | None:
    candidates: list[str] = []
    found = shutil.which("bash")
    if found:
        candidates.append(found)
    if sys.platform == "win32":
        candidates.extend([
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        ])
    for cand in candidates:
        if not Path(cand).is_file():
            continue
        try:
            r = subprocess.run([cand, "-c", "true"], capture_output=True, timeout=10)
            if r.returncode == 0:
                return cand
        except OSError:
            continue
    return None


def test_verdi_style_command_lines():
    assert verdi_argv(["-gui"]) == ["app"]
    assert verdi_argv(["-gui", "-project", "p.yaml", "-rebuild"]) == ["app", "--project", "p.yaml", "--rebuild"]
    assert verdi_argv(["-gui", "p.yaml"]) == ["app", "p.yaml"]
    assert verdi_argv(["-batch", "compile", "p.yaml", "-force", "-log=c.log"]) == ["compile", "p.yaml", "--force", "--log=c.log"]
    assert verdi_argv(["-version"]) == ["--version"]
    # short options and values are left alone; unknown single-dash words too; nothing after --
    assert verdi_argv(["review", "-t", "Title", "-o", "out"]) == ["review", "-t", "Title", "-o", "out"]
    assert verdi_argv(["search", "-nosuchoption"]) == ["search", "-nosuchoption"]
    assert verdi_argv(["search", "--", "-project"]) == ["search", "--", "-project"]
    assert verdi_argv([]) == []
    # after a command, -gui is that command's option (the installer runs "doctor --gui --no-compile")
    assert verdi_argv(["doctor", "--gui", "--no-compile"]) == ["doctor", "--gui", "--no-compile"]
    assert verdi_argv(["doctor", "-gui"]) == ["doctor", "--gui"]
    assert verdi_argv(["p.yaml", "-gui"]) == ["app", "p.yaml"]
    assert verdi_argv(["app", "-gui", "p.yaml"]) == ["app", "p.yaml"]


def test_gui_project_option_is_checked(tmp_path):
    r = CliRunner().invoke(app, verdi_argv(["-gui", "-project", str(tmp_path / "missing.yaml")]))
    assert r.exit_code == 2 and "project file not found" in r.output
    (tmp_path / "a.yaml").write_text("x")
    (tmp_path / "b.yaml").write_text("x")
    r = CliRunner().invoke(app, ["app", str(tmp_path / "a.yaml"), "--project", str(tmp_path / "b.yaml")])
    assert r.exit_code == 2 and "two projects given" in r.output


def test_linux_without_a_display_says_so_and_starts_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(desktop, "app_home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "running_server", lambda: None)
    started = []
    monkeypatch.setattr(desktop, "free_port", lambda: started.append(1) or 1)
    said: list[str] = []
    assert desktop.run_app(None, say=said.append) == desktop.NO_WINDOW
    assert not started and "DISPLAY is not set" in said[-1] and "bs" in said[-1]
    with pytest.raises(desktop.NoWindow):
        desktop.open_window("http://127.0.0.1:1/", tmp_path)


def test_linux_opens_the_qt_window_with_the_bundled_libraries(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", "etx:12")
    monkeypatch.delenv("SOCBUILDER_WINDOW", raising=False)
    py = tmp_path / "python3.12.real"
    py.write_text("")
    conf = tmp_path / "fonts.conf"
    conf.write_text("<fontconfig/>")
    monkeypatch.setenv("SOCBUILDER_WINDOW_PY", str(py))
    monkeypatch.setenv("SOCBUILDER_QTSITE", "/i/gui/site")
    monkeypatch.setenv("SOCBUILDER_QTLIBS", "/i/gui/lib")
    monkeypatch.setenv("SOCBUILDER_FONTCONFIG", str(conf))
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/old")
    monkeypatch.delenv("FONTCONFIG_FILE", raising=False)
    monkeypatch.setattr(desktop, "app_browser", lambda: "/usr/bin/chromium")       # Qt still comes first on Linux
    monkeypatch.setattr(desktop, "system_glibc", lambda _py: (2, 28))              # RHEL 8
    seen = {}

    class FakeProc:
        def __init__(self, cmd, env=None):
            seen.update(cmd=cmd, env=env)

    monkeypatch.setattr(desktop.subprocess, "Popen", FakeProc)
    kind, _p = desktop.open_window("http://127.0.0.1:5/?open=x", tmp_path)
    assert kind == "qt"
    assert seen["cmd"][:4] == [str(py), "-m", "socrtl.apps.qtwindow", "http://127.0.0.1:5/?open=x"]
    env = seen["env"]
    assert env["LD_LIBRARY_PATH"].split(":")[0] == "/i/gui/lib" and env["LD_LIBRARY_PATH"].endswith("/opt/old")
    assert env["PYTHONPATH"].split(desktop.os.pathsep)[0] == "/i/gui/site" and env["FONTCONFIG_FILE"] == str(conf)
    # Windows: Edge / Chrome first unless SOCBUILDER_WINDOW=qt
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    assert desktop.window_order() == ["browser", "qt"]
    monkeypatch.setenv("SOCBUILDER_WINDOW", "qt")
    assert desktop.window_order() == ["qt", "browser"]


def test_the_window_fails_explicitly_without_qt():
    """In an environment without PySide6 the window program says so (exit 3) instead of crashing."""
    import importlib.util

    if importlib.util.find_spec("PySide6") is not None:
        pytest.skip("PySide6 is installed here")
    r = subprocess.run([sys.executable, "-m", "socrtl.apps.qtwindow", "--self-test"], capture_output=True, text=True,
                       cwd=ROOT, timeout=60)
    assert r.returncode == 3 and "Qt cannot start here" in r.stderr and "doctor --gui" in r.stderr


def test_doctor_gui_without_the_window_gives_the_fix(monkeypatch):
    from socrtl.services import doctor

    monkeypatch.setattr(desktop, "window_python", lambda: None)
    rep = doctor.Report()
    doctor.check_gui(rep)
    assert not rep.ok and rep.checks[0].name == "GUI: Qt window"
    assert any("linux-x86_64.tar" in f and "install.sh" in f for f in rep.fixes)


def test_linux_install_picks_real_library_packages_and_writes_a_valid_installer():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import build_linux as BL
    finally:
        sys.path.pop(0)
    # a private copy in a sub folder (nxagent's nx/X11/libX11.so.6) never wins over the real library package
    assert BL.pick([("nxagent", "nx/X11/libX11.so.6"), ("libx11-6", "libX11.so.6")]) == "libx11-6"
    assert BL.pick([("libnss3-dbg", "libnss3.so"), ("libnss3", "libnss3.so")]) == "libnss3"
    assert BL.pick([("nxagent", "nx/X11/libX11.so.6")]) is None
    assert {"libc.so.6", "libstdc++.so.6", "ld-linux-x86-64.so.2"} <= BL.SYSTEM
    sh = BL.install_sh("2099.01.01", "r" * 12, "c" * 12, "g" * 12)
    assert 'B="$SB_BASE"' in sh and "/__SB_BASE__" not in sh
    assert "doctor --gui --no-compile" in sh and "gui-gggggggggggg/lib" in sh and 'exec "\\$R/python/bin/python3"' in sh
    bash = _working_bash()
    if bash:
        r = subprocess.run([bash, "-n"], input=sh, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_elf_needed_reads_the_dynamic_section():
    """A tiny hand-made ELF64 with one DT_NEEDED entry."""
    import struct

    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import build_linux as BL
    finally:
        sys.path.pop(0)
    strtab = b"\0libfoo.so.1\0"
    dyn = struct.pack("<qQ", 1, 1) + struct.pack("<qQ", 0, 0)
    body_off = 64
    str_off, dyn_off = body_off, body_off + len(strtab)
    sh_off = dyn_off + len(dyn)
    hdr = bytearray(64)
    hdr[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<Q", hdr, 0x28, sh_off)
    struct.pack_into("<HH", hdr, 0x3A, 64, 3)
    null = bytes(64)
    s_str = struct.pack("<IIQQQQIIQQ", 0, 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0)
    s_dyn = struct.pack("<IIQQQQIIQQ", 0, 6, 0, 0, dyn_off, len(dyn), 1, 0, 8, 16)
    data = bytes(hdr) + strtab + dyn + null + s_str + s_dyn
    assert BL.elf_needed(data) == ["libfoo.so.1"]
    assert BL.elf_needed(b"MZ not an elf") is None
    assert BL.glibc_need(b"..GLIBC_2.17..GLIBC_2.28..") == (2, 28)


def test_a_rhel7_host_says_to_use_rhel8(monkeypatch, tmp_path):
    """bs -os "RHEL7 RHEL8" may land on RHEL 7 (glibc 2.17): the window needs 2.28, said plainly, nothing started."""
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", "etx:12")
    monkeypatch.delenv("SOCBUILDER_WINDOW", raising=False)
    py = tmp_path / "python3.12.real"
    py.write_text("")
    monkeypatch.setenv("SOCBUILDER_WINDOW_PY", str(py))
    monkeypatch.setattr(desktop, "system_glibc", lambda _py: (2, 17))
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **k: pytest.fail("no window may be started"))
    with pytest.raises(desktop.NoWindow) as e:
        desktop.open_window("http://127.0.0.1:5/", tmp_path)
    assert "glibc 2.17" in str(e.value) and "bs -os RHEL8" in str(e.value) and "-batch" in str(e.value)
    monkeypatch.setattr(desktop, "system_glibc", lambda _py: (2, 28))
    assert desktop.too_old_for_window(str(py)) is None


def test_the_build_stops_on_a_symbol_no_bundled_library_provides(monkeypatch):
    """The 2026.12.17 bug: Debian 10's libgbm (Mesa 18) lacks gbm_bo_get_fd_for_plane, which Qt WebEngine imports."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import build_linux as BL
    finally:
        sys.path.pop(0)
    syms = {  # file -> (imported {symbol: version file or None}, defined symbols)
        "lib/libQt6WebEngineCore.so.6": ({"gbm_bo_get_fd_for_plane": None, "gbm_create_device": None,
                                          "memcpy": "libc.so.6", "PyErr_Clear": None}, {"qt_web"}),
        "lib/libgbm.so.1.0.0": ({}, {"gbm_create_device"}),
        "lib/libnss3.so": ({"PR_Now": "libnspr4.so"}, set()),
        "lib/libnspr4.so": ({}, {"PR_Now"}),
    }
    monkeypatch.setattr(BL, "elf_symbols", lambda d: syms[d.decode()])
    gaps = BL.missing_symbols({k: k.encode() for k in syms})
    assert gaps == ["libQt6WebEngineCore.so.6 needs gbm_bo_get_fd_for_plane"]
    syms["lib/libgbm.so.1.0.0"][1].add("gbm_bo_get_fd_for_plane")  # AlmaLinux 8's Mesa 23 libgbm
    assert BL.missing_symbols({k: k.encode() for k in syms}) == []
    assert BL.PIN["libgbm.so.1"] == "mesa-libgbm"


def test_the_linux_window_draws_in_software_with_a_utf8_locale(monkeypatch):
    """No OpenGL on ETX / VNC / LSF: Qt Quick (the web view) must use its software backend, or the window stays empty."""
    from socrtl.apps import qtwindow

    for k in ("QT_QUICK_BACKEND", "QT_XCB_GL_INTEGRATION", "QT_QPA_PLATFORM", "QT_LOGGING_RULES", "LC_ALL", "LC_CTYPE",
              "QTWEBENGINE_CHROMIUM_FLAGS", "QTWEBENGINE_DISABLE_SANDBOX"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LANG", "C")
    monkeypatch.setattr(qtwindow.sys, "platform", "linux")
    qtwindow._prepare_env(False)
    import os
    assert os.environ["QT_QUICK_BACKEND"] == "software" and os.environ["QT_XCB_GL_INTEGRATION"] == "none"
    assert os.environ["QT_QPA_PLATFORM"] == "xcb" and os.environ["LC_ALL"] == "C.UTF-8"
    assert "--disable-gpu" in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
    monkeypatch.delenv("LC_ALL")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    qtwindow._utf8_locale()
    assert "LC_ALL" not in os.environ          # a UTF-8 locale is kept


def test_the_vhdl_wheel_is_installed_under_its_real_name(tmp_path):
    """The runtime pack stores vhdl/0-pyghdl-...whl (the order to try); pip rejects that name ("invalid wheel filename"),
    so the 2026.12.18 install had no pyGHDL. The installer now gives pip the real name and shows pip's error."""
    from socrtl.services import server_deploy as SD

    bash = _working_bash()
    if not bash:
        pytest.skip("no bash")
    sh = SD.install_runtime_script("/x", "r" * 12)
    part = sh[sh.index('echo "SB_STEP VHDL support'):sh.index("rm -rf wheels vhdl")]
    (tmp_path / "vhdl").mkdir()
    (tmp_path / "vhdl" / "0-pyghdl-6.1.0-cp312-cp312-manylinux_2_38_x86_64.whl").write_bytes(b"w")
    (tmp_path / "vhdl" / "1-pyghdl-5.0.0-cp312-cp312-manylinux_2_28_x86_64.whl").write_bytes(b"w")
    (tmp_path / "python" / "bin").mkdir(parents=True)
    stub = tmp_path / "python" / "bin" / "python3"      # pip: refuses the 6.1.0 wheel, takes the next one
    stub.write_text('#!/bin/sh\nfor a; do last=$a; done\necho "$last" >> pip.args\n'
                    'case "$last" in *6.1.0*) echo "ERROR: not a supported wheel on this platform"; exit 1;; esac\n')
    stub.chmod(0o755)
    r = subprocess.run([bash, "-c", part], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    args = (tmp_path / "pip.args").read_text().split()
    assert args == ["vhdl.try/pyghdl-6.1.0-cp312-cp312-manylinux_2_38_x86_64.whl",
                    "vhdl.try/pyghdl-5.0.0-cp312-cp312-manylinux_2_28_x86_64.whl"]
    assert "SB_WARN VHDL wheel pyghdl-6.1.0" in r.stdout and "not a supported wheel" in r.stdout
    assert "SB_VHDL_WHEEL pyghdl-5.0.0" in r.stdout


def test_linux_runtime_includes_yowasp_yosys_and_detects_stale_pack(tmp_path):
    import io
    import tarfile

    from socrtl.services import server_deploy as SD

    exp = SD.expected_requirements()
    assert "yowasp-yosys" in exp

    def _make_pack(name: str, reqs: set[str]) -> Path:
        p = tmp_path / name
        data = ("\n".join(sorted(reqs)) + "\n").encode("utf-8")
        with tarfile.open(p, "w") as tf:
            ti = tarfile.TarInfo("requirements.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        return p

    stale = _make_pack("stale.tar", exp - {"yowasp-yosys"})
    fresh = _make_pack("fresh.tar", exp)
    assert not (exp <= SD.runtime_requirements(stale))
    assert exp <= SD.runtime_requirements(fresh)
