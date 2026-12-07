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
import urllib.request
from dataclasses import dataclass, field
from typing import Any

HOST = re.compile(r"^[A-Za-z0-9._-]{1,253}$")
PROJECT = re.compile(r"^(/|~/)[^\0\n\r]+\.ya?ml$")
# the command that runs SoC Builder on the server: a path / words, no shell syntax (it is run by the remote login shell)
SOCBUILDER_CMD = re.compile(r"^[A-Za-z0-9_./~+=:@ -]{1,300}$")
PORT_BUSY = 5          # `socbuilder app --port N` exit code when N is taken
USER = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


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

    def public(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("id", "user", "host", "remote_port", "local_port", "command", "started",
                                               "url", "state", "message", "project")}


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
        args = [*exe, "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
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

    def connect(self, user: str, host: str, project: str, socbuilder: str = "socbuilder", wait_s: float = 20.0,
                ssh: list[str] | None = None, attempts: int = 4) -> dict[str, Any]:
        """One click: start SoC Builder on the server for ``project`` (``socbuilder app PROJECT --no-window --port P
        --exit-on-stdin-close``: compiled on the first open into the server user's app folder, reused later) inside an
        SSH session that also forwards a local port to it. The server stops when the session ends (close / app exit).

        Returns after ``wait_s`` with ``state`` open, failed or starting (the first compile of a big design takes
        longer: a watcher keeps updating the state and ``message`` = the server's latest output line; poll ``list``)."""
        import random
        import shlex

        if not HOST.match(host or ""):
            raise RemoteError("host: a name or address (letters, digits, . - _)")
        if user and not USER.match(user):
            raise RemoteError("user: letters, digits, . - _")
        project = (project or "").strip()
        if not PROJECT.match(project):
            raise RemoteError("project: the full path of project.yaml ON THE SERVER, e.g. /proj/my_soc/project.yaml")
        socbuilder = (socbuilder or "socbuilder").strip()
        if not SOCBUILDER_CMD.match(socbuilder):
            raise RemoteError("SoC Builder command on the server: a program path (and arguments), no shell syntax")
        exe = ssh or ([shutil.which("ssh")] if shutil.which("ssh") else None)
        if not exe:
            raise RemoteError("no OpenSSH client ('ssh') on this machine: install it (Windows: Settings > Optional features > "
                              "OpenSSH Client)")
        target = f"{user}@{host}" if user else host
        qproj = project if project.startswith("~/") and " " not in project else shlex.quote(project)
        for _ in range(max(1, attempts)):
            rp = random.randint(20000, 60999)
            lp = free_port()
            cmd = f"{socbuilder} app {qproj} --no-window --port {rp} --exit-on-stdin-close"
            args = [*exe, "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                    "-o", "StrictHostKeyChecking=accept-new", "-L", f"{lp}:127.0.0.1:{rp}", target, cmd]
            try:
                proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                raise RemoteError(f"cannot start ssh: {exc}") from None
            tid = f"t{int(time.time() * 1000) % 10**9}{random.randint(0, 99)}"
            t = Tunnel(tid, user, host, rp, lp, cmd, time.time(), f"http://127.0.0.1:{lp}", proc=proc, project=project,
                       message=f"starting SoC Builder on {host}...")
            threading.Thread(target=self._pump, args=(t,), daemon=True).start()
            deadline = time.time() + wait_s
            while time.time() < deadline and t.state == "starting":
                if proc.poll() is not None:
                    time.sleep(0.3)        # let the pump read the last lines
                    break
                try:
                    info = check(t.url, timeout=2.0)
                    t.state, t.message = "open", f"SoC Builder {info.get('version')} - {info.get('project') or 'no design'}"
                    with self._lock:
                        self._t[tid] = t
                    threading.Thread(target=self._watch, args=(t,), daemon=True).start()
                    return {**t.public(), "server": info}
                except RemoteError:
                    pass
                time.sleep(1.0)
            if proc.poll() == PORT_BUSY:
                continue                   # that remote port was taken: another one
            with self._lock:
                self._t[tid] = t
            if proc.poll() is not None:
                t.state, t.message = "failed", self._remote_failure(t, host, socbuilder)
            else:
                threading.Thread(target=self._watch, args=(t,), daemon=True).start()
            return t.public()
        raise RemoteError(f"no free port on {host} after {attempts} tries")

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
        if code == 127 or "command not found" in out or "No such file" in out and socbuilder in out:
            return (f"SoC Builder is not installed on {host} (or '{socbuilder}' is not on the PATH of a non-interactive "
                    f"login there). Install it once on the server, or give its full path under Advanced "
                    f"(e.g. /tools/socbuilder/venv/bin/socbuilder).\n{out}").strip()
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
        return (f"{err}\nKey-based login is needed (a password cannot be typed here): run 'ssh-keygen' then "
                "'ssh-copy-id user@host' (or add your public key to ~/.ssh/authorized_keys on the server), or open the "
                "tunnel yourself in a terminal and connect by URL.")
    if "could not resolve" in e or "name or service not known" in e:
        return f"{err}\nCheck the host name."
    if "address already in use" in e or "cannot listen" in e:
        return f"{err}\nThe local port is busy: leave it empty to pick a free one."
    return err


TUNNELS = Tunnels()
atexit.register(TUNNELS.close_all)   # a tunnel (and a server started through it) never outlives this process
