"""Connect to a SoC Builder server on a remote (Linux) machine.

The design data stays on the remote machine: there, ``socbuilder serve`` compiles / serves the project; here, the GUI talks
to it through an SSH tunnel (``ssh -N -L <local>:127.0.0.1:<remote> user@host``) or directly by URL when the network
allows. This module only

* checks a server URL (``/api/health`` + ``/api/summary``) from the local server (no browser cross-origin limits), and
* one click (``Tunnels.connect``): starts ``socbuilder app PROJECT`` on the server inside an SSH session that forwards a
  local port to it - the user runs only the local app; the server side lives as long as the session, and
* opens / lists / closes SSH tunnels with the system OpenSSH client (``ssh``; Windows 10+ and Linux have it). Key-based
  login is required (``BatchMode=yes``: a password prompt cannot be answered from here - the error says so). Optionally a
  command is run on the remote side in the same SSH session (e.g. ``cd /proj/soc && socbuilder serve --port 8765``),
  so the server lives exactly as long as the tunnel.

Nothing is guessed: every failure returns ssh's own message.
"""

from __future__ import annotations

import atexit
import json
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HOST = re.compile(r"^[A-Za-z0-9._-]{1,253}$")
PROJECT = re.compile(r"^(/|~/)[^\0\n\r]+\.ya?ml$")
# the command that runs SoC Builder on the server: a path / words (incl. LSF/farm wrappers like
# `bs -os RHEL8 -M 64000 -R "rusage[mem=64000]" socbuilder`), no shell meta-syntax (; & | ` $ > < ( ) \n)
SOCBUILDER_CMD = re.compile(r"^[A-Za-z0-9_./~+=:@ ,\[\]\"'-]{1,500}$")
PORT_BUSY = 5          # `socbuilder app --port N` exit code when N is taken
USER = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# older servers (e.g. OpenSSH 5 / 6 on RHEL 6 / 7) only have ssh-rsa host keys and accept ssh-rsa user keys, which current
# clients (OpenSSH 8.8+, Windows 11) disable by default: allow them for these connections ("+" only adds to the list)
LEGACY_SSH = ["-o", "HostKeyAlgorithms=+ssh-rsa", "-o", "PubkeyAcceptedKeyTypes=+ssh-rsa"]


class RemoteError(ValueError):
    pass


def check(url: str, timeout: float = 6.0) -> dict[str, Any]:
    """Is there a SoC Builder server at ``url``? Its version, project, top and snapshot."""
    u = url.strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+(:\d+)?(/[^\s]*)?$", u):
        raise RemoteError("give a URL like http://127.0.0.1:8765 (an SSH tunnel) or http://host:8765")

    def get(path: str) -> Any:
        with urllib.request.urlopen(f"{u}/api/{path}", timeout=timeout) as r:   # noqa: S310 - a user-given http(s) URL
            return json.loads(r.read().decode("utf-8"))

    try:
        h = get("health")
    except urllib.error.HTTPError as exc:
        raise RemoteError(f"{u} answered HTTP {exc.code}: not a SoC Builder server?") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RemoteError(f"cannot reach {u}: {getattr(exc, 'reason', exc)}") from None
    if not isinstance(h, dict) or not h.get("ok"):
        raise RemoteError(f"{u} is not a SoC Builder server (no /api/health)")
    out: dict[str, Any] = {"url": u, "version": h.get("version")}
    try:
        s = get("summary")
        out.update(project=s.get("project_name") or s.get("project"), top=s.get("top"), snapshot=s.get("snapshot_id"))
    except Exception:  # noqa: BLE001 - a server without a design yet is still a server
        out.update(project=None)
    return out


def free_port(start: int = 8800) -> int:
    for p in range(start, start + 200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise RemoteError("no free local port in 8800-8999")


@dataclass
class Tunnel:
    id: str
    user: str
    host: str
    remote_port: int
    local_port: int
    command: str | None
    started: float
    url: str
    state: str = "starting"               # starting | open | failed | closed
    message: str = ""
    proc: Any = field(default=None, repr=False)
    project: str | None = None            # one-click connect: the project.yaml opened on the server
    log: list[str] = field(default_factory=list, repr=False)   # the remote side's output (progress, errors)
    server: dict[str, Any] | None = field(default=None, repr=False)   # its /api/health + /api/summary once open
    deployed: bool = False                # SoC Builder was copied by this app (nothing installed on the server)
    vhdl: str = ""                        # after a copy: "ok" / "unavailable" (VHDL on the server), "" = not checked now

    def public(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("id", "user", "host", "remote_port", "local_port", "command", "started",
                                               "url", "state", "message", "project", "deployed", "vhdl")}


class Tunnels:
    def __init__(self) -> None:
        self._t: dict[str, Tunnel] = {}
        self._lock = threading.Lock()

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            for t in self._t.values():
                if t.proc is not None and t.proc.poll() is not None and t.state in ("starting", "open"):
                    t.state, t.message = "closed", t.message or f"ssh exited ({t.proc.returncode})"
            return [t.public() for t in self._t.values()]

    def open(self, user: str, host: str, remote_port: int, local_port: int | None = None, command: str | None = None,
             wait_s: float = 25.0, ssh: list[str] | None = None) -> dict[str, Any]:
        if not HOST.match(host or ""):
            raise RemoteError("host: a name or address (letters, digits, . - _)")
        if user and not USER.match(user):
            raise RemoteError("user: letters, digits, . - _")
        if not (0 < int(remote_port) < 65536):
            raise RemoteError("remote port: 1-65535")
        exe = ssh or ([shutil.which("ssh")] if shutil.which("ssh") else None)
        if not exe:
            raise RemoteError("no OpenSSH client ('ssh') on this machine: install it (Windows: Settings > Optional features > "
                              "OpenSSH Client) or connect by URL")
        lp = int(local_port) if local_port else free_port()
        target = f"{user}@{host}" if user else host
        args = [*exe, "-o", "BatchMode=yes", *LEGACY_SSH, "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                "-o", "StrictHostKeyChecking=accept-new", "-L", f"{lp}:127.0.0.1:{int(remote_port)}", target]
        args += [command] if command else ["-N"]
        tid = f"t{int(time.time() * 1000) % 10**9}"
        url = f"http://127.0.0.1:{lp}"
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise RemoteError(f"cannot start ssh: {exc}") from None
        t = Tunnel(tid, user, host, int(remote_port), lp, command, time.time(), url, proc=proc)
        with self._lock:
            self._t[tid] = t
        deadline = time.time() + wait_s
        last = ""
        while time.time() < deadline:
            if proc.poll() is not None:
                err = (proc.stderr.read() if proc.stderr else "").strip()
                t.state = "failed"
                t.message = _explain(err) or f"ssh exited ({proc.returncode})"
                return t.public()
            try:
                info = check(url, timeout=2.0)
                t.state, t.message = "open", f"SoC Builder {info.get('version')} - {info.get('project') or 'no design'}"
                return {**t.public(), "server": info}
            except RemoteError as exc:
                last = str(exc)
            time.sleep(1.0)
        t.state = "starting"
        t.message = (f"the tunnel is up but no SoC Builder server answers on remote port {remote_port} yet ({last}); "
                     "start it there (socbuilder serve --port ...) or give the remote command")
        return t.public()

    def connect(self, user: str, host: str, project: str, socbuilder: str = "", wait_s: float = 20.0,
                ssh: list[str] | None = None, attempts: int = 4, base: str = "", runtime: str | None = None) -> dict[str, Any]:
        """One click: start SoC Builder on the server for ``project`` (``socbuilder app PROJECT --no-window --port P
        --exit-on-stdin-close``: compiled on the first open into the server user's app folder, reused later) inside an
        SSH session that also forwards a local port to it. The server stops when the session ends (close / app exit).

        ``socbuilder`` empty (default): nothing needs to be installed on the server - this app copies SoC Builder there
        first (``server_deploy``: a self-contained runtime once, its own code after each update, under ``base``, default
        ``~/.socbuilder-server``). Otherwise the command of an installed SoC Builder there.

        Returns after ``wait_s`` with ``state`` open, failed or starting (the first copy / compile takes longer: the work
        goes on in the background, ``message`` = the current step; poll ``list``)."""
        import random

        from socrtl.services import server_deploy as SD

        if not HOST.match(host or ""):
            raise RemoteError("host: a name or address (letters, digits, . - _)")
        if user and not USER.match(user):
            raise RemoteError("user: letters, digits, . - _")
        project = (project or "").strip()
        if not PROJECT.match(project):
            raise RemoteError("project: the full path of project.yaml ON THE SERVER, e.g. /proj/my_soc/project.yaml")
        socbuilder = (socbuilder or "").strip()
        if socbuilder and not SOCBUILDER_CMD.match(socbuilder):
            raise RemoteError("SoC Builder command on the server: a program path (and arguments), no shell syntax")
        base = (base or "").strip().rstrip("/") or SD.DEFAULT_BASE
        if not SD.BASE.match(base) or ".." in base.split("/"):
            raise RemoteError("folder on the server: ~/name or an absolute path (letters, digits, _ . - /)")
        exe = ssh or ([shutil.which("ssh")] if shutil.which("ssh") else None)
        if not exe:
            raise RemoteError("no OpenSSH client ('ssh') on this machine: install it (Windows: Settings > Optional features > "
                              "OpenSSH Client)")
        target = f"{user}@{host}" if user else host
        tid = f"t{int(time.time() * 1000) % 10**9}{random.randint(0, 99)}"
        t = Tunnel(tid, user, host, 0, 0, None, time.time(), "", project=project,
                   message=f"connecting to {host}...")
        with self._lock:
            self._t[tid] = t
        threading.Thread(target=self._run, args=(t, exe, target, project, socbuilder, base, attempts, runtime),
                         daemon=True).start()
        deadline = time.time() + wait_s
        while time.time() < deadline and t.state == "starting":
            time.sleep(0.3)
        return {**t.public(), **({"server": t.server} if t.server else {})}

    def _ssh(self, exe: list[str], target: str, *extra: str) -> list[str]:
        return [*exe, "-o", "BatchMode=yes", *LEGACY_SSH, "-o", "ServerAliveInterval=30", "-o", "StrictHostKeyChecking=accept-new",
                *extra, target]

    def _run(self, t: Tunnel, exe: list[str], target: str, project: str, socbuilder: str, base: str, attempts: int,
             runtime: str | None) -> None:
        try:
            if not socbuilder:
                socbuilder = self._deploy(t, exe, target, base, runtime)
                t.deployed = True
            self._start(t, exe, target, project, socbuilder, attempts)
        except RemoteError as exc:
            t.state, t.message = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001 - the dialog shows it
            t.state, t.message = "failed", f"{type(exc).__name__}: {exc}"

    # ---------------------------------------------------------------- copy SoC Builder to the server (nothing installed)
    def _remote(self, t: Tunnel, exe: list[str], target: str, command: str, data: bytes | Path | None = None,
                timeout: float = 900, what: str = "") -> str:
        """Run ``command`` on the server (stdin = ``data``: a script or a file to upload); returns its output.
        ``SB_STEP`` lines become the progress message."""
        proc = subprocess.Popen(self._ssh(exe, target) + [command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out: list[str] = []

        def read() -> None:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                out.append(line)
                if line.startswith("SB_STEP "):
                    t.message = f"{t.host}: {line[8:]}..."
        th = threading.Thread(target=read, daemon=True)
        th.start()
        try:
            if isinstance(data, Path):
                total, sent = data.stat().st_size, 0
                with open(data, "rb") as f:
                    while chunk := f.read(1 << 20):
                        proc.stdin.write(chunk)
                        sent += len(chunk)
                        t.message = f"{t.host}: copying {what} ({sent * 100 // max(1, total)}% of {total >> 20} MB)..."
            elif data is not None:
                proc.stdin.write(data)
            proc.stdin.close()
        except OSError:
            pass                                   # ssh ended early: its output says why
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise RemoteError(f"{t.host}: '{what or command}' took too long") from None
        th.join(5)
        text = "\n".join(out)
        if proc.returncode != 0:
            raise RemoteError(_explain(text.strip()) or f"ssh exited ({proc.returncode}) during {what or command}")
        return text

    def _deploy(self, t: Tunnel, exe: list[str], target: str, base: str, runtime: str | None) -> str:
        from socrtl.services import server_deploy as SD

        pack = Path(runtime) if runtime else SD.find_runtime()
        if pack is None:
            t.message = "preparing the Linux runtime once on this computer (downloads ~60 MB)..."
            try:
                pack = SD.build_runtime(say=lambda m: setattr(t, "message", f"preparing the Linux runtime once: {m}"))
            except Exception as exc:  # noqa: BLE001
                raise RemoteError(f"cannot prepare the Linux runtime here ({exc}). It needs internet access once on this "
                                  f"computer, or a release that ships server/{SD.PACK_NAME} (or set "
                                  "SOCBUILDER_SERVER_RUNTIME to that file).") from None
        rid, cid = SD.runtime_id(pack), SD.code_id()
        t.message = f"{t.host}: checking the server..."
        probe = self._remote(t, exe, target, "sh -s", SD.probe_script(base, rid, cid).encode(), 120, "the check")
        if "SB_OS=" in probe and not re.search(r"SB_OS=Linux SB_ARCH=(x86_64|amd64)", probe):
            raise RemoteError(f"{t.host} is not an x86_64 Linux server ({probe.split('SB_OS=')[1].splitlines()[0]}): "
                              "only that is supported; install SoC Builder there yourself and give its path under Advanced")
        old = SD.kernel_too_old(probe)
        if old:
            rel = re.search(r"SB_RELEASE=(.+)", probe)
            raise RemoteError(
                f"{t.host} runs Linux kernel {old}{' (' + rel.group(1).strip() + ')' if rel else ''}: too old for SoC Builder. "
                "Its SystemVerilog compiler needs glibc 2.27 or newer, which cannot run on a kernel before 3.2 (RHEL / "
                "CentOS 6 and older) - not even as a private copy, so installing it there by hand would not help either. "
                "Use a newer server that sees the same project folder (RHEL / CentOS 7 or newer: check with "
                "'cat /etc/redhat-release'), or open the project on this computer if its folder is reachable from here.")
        free = re.search(r"SB_FREE_KB=(\d+)", probe)
        have_rt, have_code = "SB_HAVE_RT" in probe, "SB_HAVE_CODE" in probe
        if not have_rt and free and int(free.group(1)) < 400_000:
            where = "your home" if base == SD.DEFAULT_BASE else base
            raise RemoteError(f"not enough free space in {where} on {t.host} ({int(free.group(1)) >> 10} MB; ~350 MB "
                              "needed): free some, or choose another folder under Advanced")
        if not have_rt:
            self._remote(t, exe, target, SD.upload_command(base, f"rt-{rid}.part"), pack, 3600, "the runtime (once)")
            self._remote(t, exe, target, "sh -s", SD.install_runtime_script(base, rid).encode(), 1800, "installing the runtime")
        if not have_code:
            t.message = f"{t.host}: copying SoC Builder {self._version()}..."
            data = SD.code_pack()
            tmp = Path(tempfile.mkdtemp(prefix="sbcode-")) / "code.tar.gz"
            try:
                tmp.write_bytes(data)
                self._remote(t, exe, target, SD.upload_command(base, f"code-{cid}.part"), tmp, 900, "SoC Builder")
            finally:
                shutil.rmtree(tmp.parent, ignore_errors=True)
            self._remote(t, exe, target, "sh -s", SD.install_code_script(base, cid).encode(), 600, "installing SoC Builder")
        if not (have_rt and have_code):
            out = self._remote(t, exe, target, "sh -s", SD.launcher_script(base, rid, cid).encode(), 300, "the launcher")
            t.vhdl = next((ln[8:] for ln in out.splitlines() if ln.startswith("SB_VHDL ")), "")
        return SD.launcher(base, rid, cid)

    @staticmethod
    def _version() -> str:
        import socrtl

        return socrtl.__version__

    # ---------------------------------------------------------------- start it and forward a port
    def _start(self, t: Tunnel, exe: list[str], target: str, project: str, socbuilder: str, attempts: int) -> None:
        import random
        import shlex

        qproj = project if project.startswith("~/") and " " not in project else shlex.quote(project)
        for _ in range(max(1, attempts)):
            if t.state != "starting":
                return                     # closed meanwhile
            rp = random.randint(20000, 60999)
            lp = free_port()
            cmd = f"{socbuilder} app {qproj} --no-window --port {rp} --exit-on-stdin-close"
            args = self._ssh(exe, target, "-o", "ExitOnForwardFailure=yes", "-L", f"{lp}:127.0.0.1:{rp}") + [cmd]
            try:
                proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                raise RemoteError(f"cannot start ssh: {exc}") from None
            t.remote_port, t.local_port, t.url, t.command, t.proc, t.log = rp, lp, f"http://127.0.0.1:{lp}", cmd, proc, []
            t.message = f"starting SoC Builder on {t.host}..."
            threading.Thread(target=self._pump, args=(t,), daemon=True).start()
            while t.state == "starting":
                if proc.poll() is not None:
                    time.sleep(0.3)        # let the pump read the last lines
                    break
                try:
                    info = check(t.url, timeout=2.0)
                    t.server = info
                    t.state, t.message = "open", f"SoC Builder {info.get('version')} - {info.get('project') or 'no design'}"
                    threading.Thread(target=self._watch, args=(t,), daemon=True).start()
                    return
                except RemoteError:
                    pass
                time.sleep(1.0)
            if t.state != "starting":
                return                     # closed meanwhile
            if proc.poll() == PORT_BUSY:
                continue                   # that remote port was taken: another one
            t.state, t.message = "failed", self._remote_failure(t, t.host, socbuilder)
            return
        raise RemoteError(f"no free port on {t.host} after {attempts} tries")

    @staticmethod
    def _pump(t: Tunnel) -> None:
        """The server's output (compile progress, errors) -> ``t.log`` / ``t.message`` while starting."""
        try:
            for line in t.proc.stdout:
                line = line.rstrip()
                if line:
                    t.log = (t.log + [line])[-40:]
                    if t.state == "starting":
                        t.message = line[:300]
        except (OSError, ValueError):
            pass

    def _watch(self, t: Tunnel) -> None:
        """Until the session ends: starting -> open when the server answers; open/starting -> failed/closed on exit."""
        while t.proc.poll() is None and t.state in ("starting", "open"):
            if t.state == "starting":
                try:
                    info = check(t.url, timeout=2.0)
                    t.state, t.message = "open", f"SoC Builder {info.get('version')} - {info.get('project') or 'no design'}"
                except RemoteError:
                    pass
            time.sleep(1.5)
        if t.state in ("starting", "open"):
            time.sleep(0.3)
            was_open = t.state == "open"
            t.state = "closed" if was_open else "failed"
            t.message = (f"the session ended ({t.proc.returncode})" if was_open
                         else self._remote_failure(t, t.host, (t.command or "").split(" app ")[0]))

    @staticmethod
    def _remote_failure(t: Tunnel, host: str, socbuilder: str) -> str:
        out = "\n".join(t.log[-12:])
        code = t.proc.returncode
        if t.deployed:
            return (f"the copy of SoC Builder on {host} did not start (exit {code}); remove its folder there to copy it "
                    f"again.\n{out}").strip()
        if code == 127 or "command not found" in out or "No such file" in out and socbuilder in out:
            return (f"SoC Builder is not installed on {host} (or '{socbuilder}' is not on the PATH of a non-interactive "
                    f"login there). Leave 'SoC Builder on the server' empty under Advanced: the app then copies it "
                    f"there by itself.\n{out}").strip()
        return (_explain(out) or f"ssh / SoC Builder exited ({code})").strip()

    def close(self, tid: str) -> dict[str, Any]:
        with self._lock:
            t = self._t.get(tid)
            if t is None:
                raise RemoteError(f"no tunnel {tid}")
            if t.proc is not None and t.proc.poll() is None:
                if t.proc.stdin is not None:
                    try:
                        t.proc.stdin.close()      # the remote server sees EOF and stops (--exit-on-stdin-close)
                    except OSError:
                        pass
                t.proc.terminate()
                try:
                    t.proc.wait(5)
                except subprocess.TimeoutExpired:
                    t.proc.kill()
            t.state = "closed"
            return t.public()

    def close_all(self) -> None:
        for tid in list(self._t):
            try:
                self.close(tid)
            except RemoteError:
                pass


def _explain(err: str) -> str:
    e = err.lower()
    if "permission denied" in e:
        return (f"{err}\nKey-based login is needed (a password cannot be typed here): run 'ssh-keygen -t rsa -b 4096' "
                "(Enter to accept; an RSA key works with old and new servers), then add the public key to "
                "~/.ssh/authorized_keys on the server. Windows PowerShell: "
                "type $env:USERPROFILE\\.ssh\\id_rsa.pub | ssh user@host \"cat >> ~/.ssh/authorized_keys\" "
                "(Linux / macOS: ssh-copy-id user@host). Or open the tunnel yourself in a terminal and connect by URL.")
    if "no matching" in e and "their offer" in e:
        return (f"{err}\nThe server only offers old SSH algorithms that this computer's ssh client does not accept. Ask the "
                "server's administrator to enable newer ones, or allow the offered one for this server in "
                "%USERPROFILE%\\.ssh\\config (Host <server> / HostKeyAlgorithms +<algorithm> / KexAlgorithms +<algorithm>).")
    if "could not resolve" in e or "name or service not known" in e:
        return f"{err}\nCheck the host name."
    if "address already in use" in e or "cannot listen" in e:
        return f"{err}\nThe local port is busy: leave it empty to pick a free one."
    return err


TUNNELS = Tunnels()
atexit.register(TUNNELS.close_all)   # a tunnel (and a server started through it) never outlives this process
