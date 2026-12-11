"""File > Connect to Server: URL check and SSH tunnels (with a stand-in for the ssh client)."""

from __future__ import annotations

import re
import sys
import textwrap
import threading
import time
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.remote_service import RemoteError, Tunnels, check, free_port

warnings.filterwarnings("ignore", category=DeprecationWarning)

# a fake "ssh": serves a SoC Builder-like /api/health on the -L local port (as the real tunnel + remote server would),
# or fails like ssh does without a key
FAKE_SSH = textwrap.dedent('''
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    args = sys.argv[1:]
    if any(a.endswith("@denied") or a == "denied" for a in args):
        sys.stderr.write("user@denied: Permission denied (publickey).\\n"); sys.exit(255)
    lp = int(args[args.index("-L") + 1].split(":")[0])
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = {"/api/health": {"ok": True, "version": "remote-1"},
                    "/api/summary": {"project": "far_soc", "top": "far_top", "snapshot_id": "snap-x"}}.get(self.path)
            self.send_response(200 if body else 404); self.end_headers()
            self.wfile.write(json.dumps(body or {}).encode())
        def log_message(self, *a): pass
    HTTPServer(("127.0.0.1", lp), H).serve_forever()
''')


@pytest.fixture
def fake_ssh(tmp_path):
    f = tmp_path / "fake_ssh.py"
    f.write_text(FAKE_SSH)
    return [sys.executable, str(f)]


def test_tunnel_opens_reports_the_remote_server_and_closes(fake_ssh):
    t = Tunnels()
    r = t.open("me", "farhost", 8765, None, None, wait_s=20, ssh=fake_ssh)
    assert r["state"] == "open", r["message"]
    assert r["server"]["project"] == "far_soc" and r["server"]["version"] == "remote-1"
    assert r["url"] == f"http://127.0.0.1:{r['local_port']}"
    assert [x["id"] for x in t.list()] == [r["id"]]
    assert t.close(r["id"])["state"] == "closed"
    with pytest.raises(RemoteError):
        check(r["url"], timeout=1)                                         # gone with the tunnel


def test_ssh_without_a_key_says_how_to_fix_it(fake_ssh):
    r = Tunnels().open("user", "denied", 8765, None, None, wait_s=10, ssh=fake_ssh)
    assert r["state"] == "failed" and "Permission denied" in r["message"] and "ssh-copy-id" in r["message"]


def test_bad_input_and_unreachable_url():
    with pytest.raises(RemoteError, match="host"):
        Tunnels().open("me", "bad host;rm", 8765, ssh=["x"])
    with pytest.raises(RemoteError, match="URL like"):
        check("ftp://x")
    with pytest.raises(RemoteError, match="cannot reach"):
        check(f"http://127.0.0.1:{free_port(9300)}", timeout=1)


def test_api_check_a_real_server(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    # the "remote" server: another SoC Builder on a local port
    import uvicorn
    port = free_port(9400)
    srv = uvicorn.Server(uvicorn.Config(create_app(db, project=root / "project.yaml"), host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    try:
        import time
        for _ in range(60):
            if srv.started:
                break
            time.sleep(0.25)
        c = TestClient(create_app(db, project=root / "project.yaml"))
        r = c.post("/api/remote/check", json={"url": f"http://127.0.0.1:{port}/"}).json()
        assert r["project"] == "soc_v1" and r["top"] == "soc_top" and r["version"] == r["local_version"]
        assert c.post("/api/remote/check", json={"url": "http://127.0.0.1:1"}).status_code == 422
        assert c.get("/api/remote/tunnels").json() == []
    finally:
        srv.should_exit = True
        th.join(5)


def test_remote_endpoints_refuse_other_machines(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"), client=("10.1.2.3", 5000))
    assert c.post("/api/remote/tunnels", json={"host": "x"}).status_code == 403
    assert c.post("/api/remote/check", json={"url": "http://x"}).status_code == 403


_ = (BaseHTTPRequestHandler, HTTPServer)


# a stand-in "ssh" that really runs the remote command on this machine (the "server") and forwards -L like ssh: the
# whole one-click chain is exercised - socbuilder app compiles and serves, the tunnel connects, closing stops it
RUN_SSH = textwrap.dedent('''
    import shlex, socket, subprocess, sys, threading
    args = sys.argv[1:]
    lp, _, rp = args[args.index("-L") + 1].split(":")
    cmd = args[-1]
    def pipe(a, b):
        try:
            while True:
                d = a.recv(65536)
                if not d: break
                b.sendall(d)
        except OSError: pass
        finally:
            for s in (a, b):
                try: s.close()
                except OSError: pass
    def forward():
        srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", int(lp))); srv.listen(16)
        while True:
            c, _ = srv.accept()
            try: r = socket.create_connection(("127.0.0.1", int(rp)))
            except OSError: c.close(); continue
            threading.Thread(target=pipe, args=(c, r), daemon=True).start()
            threading.Thread(target=pipe, args=(r, c), daemon=True).start()
    threading.Thread(target=forward, daemon=True).start()
    words = shlex.split(cmd)
    if words[0] == "socbuilder":
        words = [sys.executable, "-m", "socrtl.apps.cli.main"] + words[1:]
    try:
        sys.exit(subprocess.call(words))          # stdin is inherited: closing it stops the server
    except FileNotFoundError:
        sys.stderr.write(f"bash: {words[0]}: command not found\\n"); sys.exit(127)
''')


def test_one_click_connect_starts_the_server_remotely_and_stops_it_on_close(design, tmp_path, monkeypatch):
    import os
    import time
    from pathlib import Path

    root = design("soc_v1")
    f = tmp_path / "run_ssh.py"
    f.write_text(RUN_SSH)
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "server_home"))      # the server user's app folder
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[3]) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    t = Tunnels()
    with pytest.raises(RemoteError, match="ON THE SERVER"):
        t.connect("me", "farhost", "project.yaml", ssh=[sys.executable, str(f)])
    with pytest.raises(RemoteError, match="no shell syntax"):
        t.connect("me", "farhost", "/p/project.yaml", socbuilder="socbuilder; rm -rf /", ssh=[sys.executable, str(f)])
    loc = str((root / "project.yaml").resolve()).replace("\\", "/")   # the stand-in "server" is this machine
    r = _connect_local(t, loc, f)
    assert r["state"] == "open", r["message"]
    assert r["server"]["project"] == "soc_v1" and r["project"] == loc
    assert (root / "db" / "design.db").is_file()                                  # compiled on the "server", next to its project
    assert t.close(r["id"])["state"] == "closed"
    for _ in range(40):
        try:
            check(r["url"], timeout=1)
        except RemoteError:
            break
        time.sleep(0.5)
    else:
        raise AssertionError("the remote server kept running after the session closed")


def _connect_local(t, loc: str, f):
    """connect() with a local (Windows) path: the PROJECT check wants a server path, so pass the drive path as /C:/..."""
    import re
    from socrtl.services import remote_service as RS
    old = RS.PROJECT
    RS.PROJECT = re.compile(r"^.+\.ya?ml$")
    try:
        return t.connect("me", "farhost", loc, socbuilder="socbuilder", wait_s=240, ssh=[sys.executable, str(f)])
    finally:
        RS.PROJECT = old


def test_one_click_connect_explains_a_missing_install(tmp_path):
    f = tmp_path / "run_ssh.py"
    f.write_text(RUN_SSH)
    r = Tunnels().connect("me", "farhost", "/proj/soc/project.yaml", socbuilder="/nowhere/socbuilder", wait_s=15,
                          ssh=[sys.executable, str(f)])
    assert r["state"] == "failed" and "not installed" in r["message"] and "Advanced" in r["message"], r


# a stand-in "ssh" for the nothing-installed connect: runs the remote command with a POSIX sh on this machine (Git Bash on
# Windows) exactly like a login shell would, logs it, forwards -L like ssh
SH_SSH = textwrap.dedent('''
    import os, socket, subprocess, sys, threading
    args = sys.argv[1:]
    cmd = args[-1]
    with open(os.environ["FAKE_SSH_LOG"], "a") as log:
        log.write(cmd.splitlines()[0] + "\\n")
    def pipe(a, b):
        try:
            while True:
                d = a.recv(65536)
                if not d: break
                b.sendall(d)
        except OSError: pass
        finally:
            for s in (a, b):
                try: s.close()
                except OSError: pass
    if "-L" in args:
        lp, _, rp = args[args.index("-L") + 1].split(":")
        def forward():
            srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", int(lp))); srv.listen(16)
            while True:
                c, _ = srv.accept()
                try: r = socket.create_connection(("127.0.0.1", int(rp)))
                except OSError: c.close(); continue
                threading.Thread(target=pipe, args=(c, r), daemon=True).start()
                threading.Thread(target=pipe, args=(r, c), daemon=True).start()
        threading.Thread(target=forward, daemon=True).start()
    sh = os.environ["FAKE_SH"]
    sys.exit(subprocess.call([sh, "-s"] if cmd == "sh -s" else [sh, "-c", cmd]))
''')


def _sh_path(p) -> str:
    s = str(p).replace("\\", "/")
    return f"/{s[0].lower()}{s[2:]}" if len(s) > 1 and s[1] == ":" else s


def _fake_runtime(path, python: str) -> None:
    """A runtime pack whose python3 is this machine's interpreter (the real one is a Linux CPython)."""
    import io
    import tarfile

    def add(tf, name, data: bytes, mode=0o644):
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode = len(data), mode
        tf.addfile(ti, io.BytesIO(data))
    inner = io.BytesIO()
    with tarfile.open(fileobj=inner, mode="w:gz") as tf:
        add(tf, "python/bin/python3", f'#!/bin/sh\nexec "{python}" "$@"\n'.encode(), 0o755)
    with tarfile.open(path, "w") as tf:
        add(tf, "RUNTIME_ID", b"rtfake000001\n")
        add(tf, "requirements.txt", b"")
        add(tf, "python.tar.gz", inner.getvalue())


def test_connect_with_nothing_installed_copies_soc_builder_once_and_after_an_update(design, tmp_path, monkeypatch):
    import os
    import re
    import shutil
    import time
    from pathlib import Path

    from socrtl.services import remote_service as RSV
    from socrtl.services import server_deploy as SD

    sh = shutil.which("sh")
    if not sh:
        pytest.skip("needs a POSIX sh (Git Bash on Windows)")
    root = design("soc_v1")
    f = tmp_path / "sh_ssh.py"
    f.write_text(SH_SSH)
    log = tmp_path / "ssh.log"
    log.write_text("")
    pack = tmp_path / "runtime.tar"
    _fake_runtime(pack, _sh_path(sys.executable))
    monkeypatch.setenv("FAKE_SH", sh)
    monkeypatch.setenv("FAKE_SSH_LOG", str(log))
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "server_home"))
    monkeypatch.delenv("PYTHONPATH", raising=False)            # the copied code must be the one that runs
    real_probe = SD.probe_script
    monkeypatch.setattr(SD, "probe_script", lambda *a: real_probe(*a).replace("$(uname -s)", "Linux")
                        .replace("$(uname -m)", "x86_64").replace("ldd --version", "echo 'ldd (GNU libc) 2.28'"))
    monkeypatch.setattr(RSV, "PROJECT", re.compile(r"^.+\.ya?ml$"))
    base = _sh_path(tmp_path / "srv")
    loc = str((root / "project.yaml").resolve()).replace("\\", "/")
    t = Tunnels()

    def connect():
        log.write_text("")
        r = t.connect("me", "farhost", loc, wait_s=0, ssh=[sys.executable, str(f)], base=base, runtime=str(pack))
        for _ in range(600):
            x = next(y for y in t.list() if y["id"] == r["id"])
            if x["state"] != "starting":
                return x, log.read_text().splitlines()
            time.sleep(0.5)
        raise AssertionError(f"still starting: {x}")

    r, cmds = connect()
    assert r["state"] == "open" and r["deployed"], r["message"]
    assert any(c.endswith(".part") and "/rt-rtfake000001" in c for c in cmds)          # the runtime was copied
    assert any(c.endswith(".part") and "/code-" in c for c in cmds)                    # and the code
    srv = tmp_path / "srv"
    code = next(srv.glob("code-*"))
    assert (code / "socrtl" / "apps" / "api" / "static" / "index.html").is_file()   # the GUI travels with it
    assert not (code / "socrtl" / "tests").exists()
    assert "/socbuilder-rtfake000001 app " in r["command"]
    assert check(r["url"])["project"] == "soc_v1"
    t.close(r["id"])

    r2, cmds2 = connect()                                                               # again: nothing copied
    assert r2["state"] == "open", r2["message"]
    assert not any(c.endswith(".part") for c in cmds2), cmds2
    t.close(r2["id"])

    monkeypatch.setattr(SD, "code_id", lambda: "newversion01")                          # this app was updated
    r3, cmds3 = connect()
    assert r3["state"] == "open", r3["message"]
    parts = [c for c in cmds3 if c.endswith(".part")]
    assert len(parts) == 1 and "/code-newversion01" in parts[0], cmds3                  # only the code, not the runtime
    t.close(r3["id"])
    assert (srv / "rt-rtfake000001" / "OK").is_file() and not list(srv.glob("*.tmp"))

    # no runtime pack here and no internet: said plainly
    monkeypatch.setattr(SD, "find_runtime", lambda: None)
    monkeypatch.setattr(SD, "build_runtime", lambda **k: (_ for _ in ()).throw(OSError("offline")))
    bad = t.connect("me", "farhost", loc, wait_s=10, ssh=[sys.executable, str(f)], base=base)
    assert bad["state"] == "failed" and "internet" in bad["message"], bad
    with pytest.raises(RemoteError, match="folder on the server"):
        t.connect("me", "farhost", loc, ssh=["x"], base="~/a b;rm")
    _ = os


def test_server_deploy_scripts_need_nothing_from_the_server(tmp_path, monkeypatch):
    from socrtl.services import server_deploy as SD

    assert SD.parse_glibc("SB_GLIBC=2.17\n") == (2, 17)
    rt = SD.install_runtime_script("~/.sb", "r1")
    assert "--library-path" in rt and "--argv0" in rt and "SB_LIBC server" in rt     # own C runtime, fallback to the server's
    assert set(SD.GLIBC_FILES["libc6"]) >= {"ld-linux-x86-64.so.2", "libc.so.6", "libm.so.6"}
    assert SD._deb_data(b"!<arch>\n" + b"data.tar.xz/    " + b" " * 32 + b"3         " + b"`\n" + b"abc") == ("xz", b"abc")
    assert SD.sh_base("~/.socbuilder-server") == "$HOME/.socbuilder-server"
    assert SD.upload_command("~/.sb", "x.part") == "mkdir -p ~/.sb/tmp && cat > ~/.sb/tmp/x.part"   # no quotes: csh too
    assert len(SD.code_id()) == 12


def test_a_rhel6_server_is_explained_after_the_first_check_and_nothing_is_copied(monkeypatch, tmp_path):
    import shutil

    from socrtl.services import remote_service as RSV
    from socrtl.services import server_deploy as SD

    sh = shutil.which("sh")
    if not sh:
        pytest.skip("needs a POSIX sh (Git Bash on Windows)")
    f = tmp_path / "sh_ssh.py"
    f.write_text(SH_SSH)
    log = tmp_path / "ssh.log"
    log.write_text("")
    pack = tmp_path / "runtime.tar"
    _fake_runtime(pack, _sh_path(sys.executable))
    monkeypatch.setenv("FAKE_SH", sh)
    monkeypatch.setenv("FAKE_SSH_LOG", str(log))
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "server_home"))
    real_probe = SD.probe_script
    monkeypatch.setattr(SD, "probe_script", lambda *a: real_probe(*a).replace("$(uname -s)", "Linux")
                        .replace("$(uname -m)", "x86_64").replace("$(uname -r)", "2.6.32-573.el6.x86_64")
                        .replace("[ -r /etc/redhat-release ] && echo \"SB_RELEASE=$(head -1 /etc/redhat-release)\"",
                                 "echo 'SB_RELEASE=Red Hat Enterprise Linux Workstation release 6.7 (Santiago)'"))
    monkeypatch.setattr(RSV, "PROJECT", re.compile(r"^.+\.ya?ml$"))
    t = Tunnels()
    r = t.connect("me", "oldhost", "/proj/p/project.yaml", wait_s=0, ssh=[sys.executable, str(f)],
                  base=_sh_path(tmp_path / "srv"), runtime=str(pack))
    for _ in range(120):
        x = next(y for y in t.list() if y["id"] == r["id"])
        if x["state"] != "starting":
            break
        time.sleep(0.5)
    assert x["state"] == "failed"
    assert "kernel 2.6.32-573.el6.x86_64" in x["message"] and "release 6.7" in x["message"]
    assert "glibc 2.27" in x["message"] and "newer server" in x["message"]
    assert not any(c.endswith(".part") for c in log.read_text().splitlines())       # nothing was copied
