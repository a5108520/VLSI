"""Run SoC Builder on a Linux server with NOTHING installed there beforehand (like VS Code's remote server).

On the first connect the local app copies two things over the SSH session into the server user's home (no root, no
admin, no internet needed on the server):

* the **runtime** (``<base>/rt-<id>/``): a self-contained CPython 3.12 for x86_64 Linux (python-build-standalone) + the
  Linux wheels of SoC Builder's dependencies, installed there offline, + the GHDL bindings for VHDL + its **own C runtime**
  (glibc 2.41, libgcc_s, libstdc++ from Debian 13, ``glibc/``): Python is started through that glibc's loader
  (``ld-linux-x86-64.so.2 --library-path glibc --argv0 ...``), so nothing of the server's libraries is needed - GHDL's
  libghdl (built for glibc 2.38) and pyslang (2.28) run on RHEL 7 / 8 / 9 alike (only a Linux kernel >= 3.2). Should
  that loader not run on a server, the runtime falls back to the server's own glibc. ~70 MB, copied once.
* the **code** (``<base>/code-<id>/``): this app's own ``socrtl`` package and built GUI (~3 MB), copied again only after an
  update of the local app - so the server always runs exactly the local version.

Then ``<base>/code-<id>/socbuilder-<rt>`` (a small launcher) is started like an installed ``socbuilder``. Old versions are
pruned (the last 3 codes, 2 runtimes are kept). The default base is ``~/.socbuilder-server``.

Everything goes through plain commands that every login shell (sh, bash, csh, tcsh, zsh) runs the same way:
``sh -s`` with the script on stdin, and ``mkdir -p B/tmp && cat > B/tmp/NAME`` for uploads.

The runtime pack is ``socbuilder-server-runtime-linux-x86_64.tar``: shipped in the release zip (``server/``), or built
once on this machine (downloads ~60 MB; ``build_runtime``) into the per-user app folder.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Callable

_PKG = Path(__file__).resolve().parents[1]           # the socrtl package
PACK_NAME = "socbuilder-server-runtime-linux-x86_64.tar"
PY_RELEASE = "20261201"
PY_ASSET = "cpython-3.12.16+20261201-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
PY_BASE = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PY_RELEASE}"
REQUIREMENTS = ["pydantic>=2.6", "typer>=0.12", "pyyaml>=6.0", "jsonschema>=4.20", "pyslang>=12,<13", "fastapi>=0.110",
                "uvicorn>=0.29", "pyTooling", "pyVHDLModel", "yowasp-yosys>=0.71"]
PLATFORMS = ["manylinux_2_28_x86_64", "manylinux_2_27_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64",
             "manylinux_2_12_x86_64", "manylinux2010_x86_64", "manylinux_2_5_x86_64", "manylinux1_x86_64"]
_GHDL = "https://github.com/ghdl/ghdl/releases/download"
PYGHDL = [f"{_GHDL}/v6.1.0/pyghdl-6.1.0-cp312-cp312-manylinux_2_38_x86_64.whl"]      # libghdl + its libgnat (glibc 2.38)
# the private C runtime (Debian 13 "trixie": glibc 2.41): package -> files taken from /usr/lib/x86_64-linux-gnu/
DEBIAN = "https://deb.debian.org/debian"
DEBIAN_INDEX = f"{DEBIAN}/dists/trixie/main/binary-amd64/Packages.xz"
GLIBC_FILES = {"libc6": ["ld-linux-x86-64.so.2", "libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "libutil.so.1",
                         "librt.so.1", "libresolv.so.2", "libnss_files.so.2", "libnss_dns.so.2", "libanl.so.1"],
               "libgcc-s1": ["libgcc_s.so.1"], "libstdc++6": ["libstdc++.so.6"]}
BASE = re.compile(r"^(~/|/)[A-Za-z0-9_./-]{1,200}$")
DEFAULT_BASE = "~/.socbuilder-server"


class DeployError(RuntimeError):
    pass


def app_home() -> Path:
    if os.environ.get("SOCBUILDER_APP_HOME"):
        return Path(os.environ["SOCBUILDER_APP_HOME"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "SoCBuilder"
    return Path.home() / ".cache" / "socbuilder"


# ------------------------------------------------------------------------------------------------ local packs
def find_runtime() -> Path | None:
    """The runtime pack: ``$SOCBUILDER_SERVER_RUNTIME``, the release's ``server/`` folder (source install), the installed
    Windows app's ``server/`` folder (next to its ``python/``), or one built before."""
    for p in (os.environ.get("SOCBUILDER_SERVER_RUNTIME"), _PKG.parent / "server" / PACK_NAME,
              Path(sys.prefix).parent / "server" / PACK_NAME, app_home() / "server" / PACK_NAME):
        if p and Path(p).is_file():
            return Path(p)
    return None


def runtime_id(pack: Path) -> str:
    with tarfile.open(pack) as tf:
        f = tf.extractfile("RUNTIME_ID")
        if f is None:
            raise DeployError(f"{pack}: not a SoC Builder server runtime (no RUNTIME_ID)")
        return f.read().decode().strip()


def expected_requirements() -> set[str]:
    return {re.split(r"[<>=]", r)[0] for r in REQUIREMENTS}


def runtime_requirements(pack: Path) -> set[str]:
    try:
        with tarfile.open(pack) as tf:
            f = tf.extractfile("requirements.txt")
            if f is None:
                return set()
            return {ln.strip() for ln in f.read().decode("utf-8", "replace").splitlines() if ln.strip()}
    except (OSError, tarfile.TarError):
        return set()


def _download(url: str, dst: Path, say: Callable[[str], None]) -> None:
    say(f"downloading {url.rsplit('/', 1)[-1]}")
    req = urllib.request.Request(url, headers={"User-Agent": "socbuilder"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dst, "wb") as f:   # noqa: S310 - fixed https URLs
        while chunk := r.read(1 << 20):
            f.write(chunk)


def build_runtime(out: Path | None = None, say: Callable[[str], None] = print) -> Path:
    """Build the runtime pack (needs internet on THIS machine, once): python-build-standalone + Linux wheels."""
    out = Path(out) if out else app_home() / "server" / PACK_NAME
    with tempfile.TemporaryDirectory(prefix="sbrt-") as td:
        tmp = Path(td)
        py = tmp / "python.tar.gz"
        _download(f"{PY_BASE}/{PY_ASSET.replace('+', '%2B')}", py, say)
        sums = tmp / "SHA256SUMS"
        _download(f"{PY_BASE}/SHA256SUMS", sums, say)
        want = next((ln.split()[0] for ln in sums.read_text().splitlines() if ln.strip().endswith(PY_ASSET)), None)
        got = hashlib.sha256(py.read_bytes()).hexdigest()
        if want != got:
            raise DeployError(f"{PY_ASSET}: checksum mismatch ({got} != {want})")
        wheels = tmp / "wheels"
        say("downloading the Linux wheels of the dependencies")
        cmd = [sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:", "--python-version", "3.12",
               "--implementation", "cp", "--abi", "cp312", "--abi", "abi3", "--abi", "none",
               *[a for p in PLATFORMS for a in ("--platform", p)], "--platform", "any", "-d", str(wheels), *REQUIREMENTS]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise DeployError(f"pip download failed: {(r.stderr or r.stdout).strip()[-800:]}")
        vhdl = tmp / "vhdl"
        vhdl.mkdir()
        for i, url in enumerate(PYGHDL):
            try:
                _download(url, vhdl / f"{i}-{url.rsplit('/', 1)[-1]}", say)
            except OSError as exc:
                say(f"  (VHDL wheel not available: {exc})")
        glibc = tmp / "glibc"
        _private_glibc(glibc, tmp, say)
        names = (sorted(p.name for p in wheels.iterdir()) + sorted(p.name for p in vhdl.iterdir())
                 + [f"glibc/{x}" for x in sorted(p.name for p in glibc.iterdir())] + [(tmp / "glibc.version").read_text()])
        rid = hashlib.sha256("\n".join([PY_ASSET, *names]).encode()).hexdigest()[:12]
        req = "\n".join(sorted({re.split(r"[<>=]", r)[0] for r in REQUIREMENTS})) + "\n"
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".part")
        with tarfile.open(part, "w", format=tarfile.PAX_FORMAT) as tf:
            _add_bytes(tf, "RUNTIME_ID", rid.encode() + b"\n")      # first: runtime_id() reads only the start
            _add_bytes(tf, "requirements.txt", req.encode())
            tf.add(py, "python.tar.gz")
            for d in (wheels, vhdl):
                for p in sorted(d.iterdir()):
                    tf.add(p, f"{d.name}/{p.name}")
            for p in sorted(glibc.iterdir()):
                ti = tf.gettarinfo(str(p), f"glibc/{p.name}")
                ti.mode = 0o755
                with open(p, "rb") as f:
                    tf.addfile(ti, f)
        os.replace(part, out)
    say(f"runtime {rid}: {out} ({out.stat().st_size // (1 << 20)} MB)")
    return out


def _private_glibc(out: Path, tmp: Path, say: Callable[[str], None]) -> None:
    """The C runtime files of ``GLIBC_FILES`` from Debian's packages (checksums from the signed-index's Packages file)."""
    import lzma

    idx = tmp / "Packages.xz"
    _download(DEBIAN_INDEX, idx, say)
    pkgs: dict[str, dict[str, str]] = {}
    for block in lzma.decompress(idx.read_bytes()).decode("utf-8", "replace").split("\n\n"):
        f = dict(ln.split(": ", 1) for ln in block.splitlines() if ": " in ln and not ln.startswith(" "))
        if f.get("Package") in GLIBC_FILES and f.get("Architecture") == "amd64":
            pkgs[f["Package"]] = f
    out.mkdir()
    versions = []
    for name, files in GLIBC_FILES.items():
        if name not in pkgs:
            raise DeployError(f"Debian index: no package {name}")
        deb = tmp / f"{name}.deb"
        _download(f"{DEBIAN}/{pkgs[name]['Filename']}", deb, say)
        if hashlib.sha256(deb.read_bytes()).hexdigest() != pkgs[name]["SHA256"]:
            raise DeployError(f"{name}: checksum mismatch")
        versions.append(f"{name}={pkgs[name]['Version']}")
        data = _deb_data(deb.read_bytes())
        with tarfile.open(fileobj=io.BytesIO(data[1]), mode=f"r:{data[0]}") as tf:
            members = {m.name.lstrip("./"): m for m in tf.getmembers()}
            for fn in files:
                key = next((k for k in (f"usr/lib/x86_64-linux-gnu/{fn}", f"lib/x86_64-linux-gnu/{fn}") if k in members), None)
                if key is None:
                    raise DeployError(f"{name}: {fn} not in the package")
                m = members[key]
                for _ in range(8):            # follow symlinks inside the package
                    if not m.issym():
                        break
                    tgt = m.linkname if m.linkname.startswith("/") else f"{key.rsplit('/', 1)[0]}/{m.linkname}"
                    key = os.path.normpath(tgt).replace("\\", "/").lstrip("/")
                    m = members[key]
                (out / fn).write_bytes(tf.extractfile(m).read())
    (tmp / "glibc.version").write_text(" ".join(versions))


def _deb_data(deb: bytes) -> tuple[str, bytes]:
    """(compression, bytes) of a .deb's data.tar.* (an ``ar`` archive)."""
    if not deb.startswith(b"!<arch>\n"):
        raise DeployError("not a .deb")
    pos = 8
    while pos < len(deb):
        name = deb[pos:pos + 16].decode().strip().rstrip("/")
        size = int(deb[pos + 48:pos + 58].decode().strip())
        body = deb[pos + 60:pos + 60 + size]
        if name.startswith("data.tar"):
            comp = name.rsplit(".", 1)[-1]
            if comp == "zst":
                raise DeployError("zstd-compressed .deb: not supported")
            return {"xz": "xz", "gz": "gz", "bz2": "bz2", "tar": ""}.get(comp, comp), body
        pos += 60 + size + (size & 1)
    raise DeployError("no data.tar in the .deb")


def _add_bytes(tf: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
    ti = tarfile.TarInfo(name)
    ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
    tf.addfile(ti, io.BytesIO(data))


_CODE_SKIP = {"tests", "__pycache__", "node_modules"}


def code_files() -> list[Path]:
    out = []
    for d, dirs, names in os.walk(_PKG):
        dirs[:] = sorted(x for x in dirs if x not in _CODE_SKIP and not x.startswith("."))
        out += [Path(d, n) for n in sorted(names) if not n.endswith((".pyc", ".pyo"))]
    return out


def code_id() -> str:
    from socrtl.buildinfo import code_fingerprint

    static = sorted(p.relative_to(_PKG).as_posix() for p in code_files() if "static" in p.relative_to(_PKG).parts)
    return hashlib.sha256("\n".join([code_fingerprint(), *static]).encode()).hexdigest()[:12]


def code_pack() -> bytes:
    """This app's socrtl package (+ the built GUI) as .tar.gz, for ``<base>/code-<id>/socrtl``."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, compresslevel=6) as tf:
        for p in code_files():
            ti = tf.gettarinfo(str(p), "socrtl/" + p.relative_to(_PKG).as_posix())
            ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = 0o644, 0, 0, "", ""
            with open(p, "rb") as f:
                tf.addfile(ti, f)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------ remote scripts
def sh_base(base: str) -> str:
    """``base`` for a POSIX sh script ("~/x" -> "$HOME/x"), double-quotable (BASE allows no quote / $ / space)."""
    return "$HOME/" + base[2:] if base.startswith("~/") else base


def probe_script(base: str, rid: str, cid: str) -> str:
    b = sh_base(base)
    return f"""B="{b}"
echo "SB_OS=$(uname -s) SB_ARCH=$(uname -m)"
echo "SB_KERNEL=$(uname -r)"
[ -r /etc/redhat-release ] && echo "SB_RELEASE=$(head -1 /etc/redhat-release)"
echo "SB_GLIBC=$(ldd --version 2>&1 | head -1 | grep -oE '[0-9]+\\.[0-9]+$')"
[ -f "$B/rt-{rid}/OK" ] && echo SB_HAVE_RT
[ -f "$B/code-{cid}/OK" ] && echo SB_HAVE_CODE
P="$B"; while [ ! -e "$P" ] && [ "$P" != "/" ] && [ "$P" != "." ]; do P=$(dirname "$P"); done
[ -e "$P" ] || P="$HOME"
df -Pk "$P" 2>/dev/null | tail -1 | awk '{{print "SB_FREE_KB=" $4}}'
exit 0
"""


def kernel_too_old(probe: str) -> str | None:
    """The server's Linux kernel when it is older than 3.2 (e.g. RHEL / CentOS 6: 2.6.32), else None. The SystemVerilog
    compiler (pyslang) needs glibc 2.27+, and no glibc that new runs on a kernel before 3.2 - not even a private one."""
    import re

    m = re.search(r"SB_KERNEL=(\d+)\.(\d+)", probe)
    if m and (int(m.group(1)), int(m.group(2))) < (3, 2):
        return re.search(r"SB_KERNEL=(\S+)", probe).group(1)
    return None


def upload_command(base: str, name: str) -> str:
    """Store stdin as ``<base>/tmp/<name>`` (no quotes / variables: the same in sh and csh)."""
    return f"mkdir -p {base}/tmp && cat > {base}/tmp/{name}"


def install_runtime_script(base: str, rid: str) -> str:
    b = sh_base(base)
    return f"""set -e
B="{b}"; D="$B/rt-{rid}"
echo "SB_STEP unpacking the runtime"
rm -rf "$D.tmp"; mkdir -p "$D.tmp"; cd "$D.tmp"
tar xf "$B/tmp/rt-{rid}.part"
tar xzf python.tar.gz; rm -f python.tar.gz
rm -f python/lib/python3*/EXTERNALLY-MANAGED          # this Python is ours to install into (pip refuses otherwise)
if [ -x glibc/ld-linux-x86-64.so.2 ] && [ -f python/bin/python3.12 ] && [ ! -L python/bin/python3.12 ]; then
  # run Python through the bundled C runtime: nothing of the server's libraries is used (any glibc, RHEL 7 / 8 / 9)
  mv python/bin/python3.12 python/bin/python3.12.real
  cat > python/bin/python3.12 <<'SB_EOF'
#!/bin/sh
D=$(dirname "$0")
G="$D/../../glibc"
exec "$G/ld-linux-x86-64.so.2" --library-path "$G" --argv0 "$0" "$D/python3.12.real" "$@"
SB_EOF
  chmod 755 python/bin/python3.12
  if ./python/bin/python3 -c "import ssl, sqlite3, ctypes; print('ok')" >/dev/null 2>&1; then
    echo "SB_LIBC private"
  else                                         # that loader does not run here: use the server's glibc
    mv -f python/bin/python3.12.real python/bin/python3.12
    echo "SB_LIBC server"
  fi
fi
echo "SB_STEP installing the dependencies (offline)"
if [ -s requirements.txt ]; then
  ./python/bin/python3 -m pip install --quiet --no-index --find-links wheels --no-warn-script-location -r requirements.txt
fi
echo "SB_STEP VHDL support (GHDL)"
# the wheels are stored as <n>-<wheel name> (n = the order to try them in); pip needs the real wheel name
mkdir -p vhdl.try; ok=""
for w in vhdl/*.whl; do
  [ -f "$w" ] || continue
  n=$(basename "$w"); n=${{n#[0-9]-}}; n=${{n#[0-9][0-9]-}}
  rm -f vhdl.try/*; cp "$w" "vhdl.try/$n"
  if ./python/bin/python3 -m pip install --quiet --no-index --no-deps --force-reinstall "vhdl.try/$n" >vhdl.log 2>&1; then
    ok="$n"; break
  fi
  echo "SB_WARN VHDL wheel $n did not install: $(tail -n 1 vhdl.log)"
done
[ -n "$ok" ] && echo "SB_VHDL_WHEEL $ok"
rm -rf wheels vhdl vhdl.try vhdl.log
cd "$B"; rm -rf "$D"; mv "$D.tmp" "$D"; rm -f "$B/tmp/rt-{rid}.part"; echo ok > "$D/OK"
ls -dt "$B"/rt-* 2>/dev/null | grep -v '\\.tmp$' | tail -n +3 | while read -r old; do rm -rf "$old"; done
echo "SB_DONE runtime"
"""


def install_code_script(base: str, cid: str) -> str:
    b = sh_base(base)
    return f"""set -e
B="{b}"; D="$B/code-{cid}"
echo "SB_STEP unpacking SoC Builder"
rm -rf "$D.tmp"; mkdir -p "$D.tmp"; cd "$D.tmp"
tar xzf "$B/tmp/code-{cid}.part"
cd "$B"; rm -rf "$D"; mv "$D.tmp" "$D"; rm -f "$B/tmp/code-{cid}.part"; echo ok > "$D/OK"
ls -dt "$B"/code-* 2>/dev/null | grep -v '\\.tmp$' | tail -n +4 | while read -r old; do rm -rf "$old"; done
echo "SB_DONE code"
"""


def launcher_script(base: str, rid: str, cid: str) -> str:
    """Write ``<base>/code-<cid>/socbuilder-<rid>``: starts the copied SoC Builder with the copied runtime. VHDL: the
    GNAT runtime (libgnat-13.so) is also looked up in ``<base>/gnat/lib`` (drop it there if the server lacks it)."""
    b = sh_base(base)
    return f"""set -e
B="{b}"; L="$B/code-{cid}/socbuilder-{rid}"
cat > "$L" <<'SB_EOF'
#!/bin/sh
D=$(cd "$(dirname "$0")" && pwd)
B=$(dirname "$D")
SOCRTL_GHDL_LIBS="${{SOCRTL_GHDL_LIBS:+$SOCRTL_GHDL_LIBS:}}$B/gnat/lib"; export SOCRTL_GHDL_LIBS
PYTHONPATH="$D${{PYTHONPATH:+:$PYTHONPATH}}" exec "$B/rt-{rid}/python/bin/python3" -m socrtl.apps.cli.main "$@"
SB_EOF
chmod 755 "$L"
if PYTHONPATH="$B/code-{cid}" "$B/rt-{rid}/python/bin/python3" -c "from socrtl.frontends.ghdl.adapter import _import; _import()" >/dev/null 2>&1; then
  echo "SB_VHDL ok"
else
  echo "SB_VHDL unavailable"
fi
echo "SB_DONE launcher"
"""


def launcher(base: str, rid: str, cid: str) -> str:
    """The command the login shell runs (``~`` / absolute path: the same in sh and csh)."""
    return f"{base}/code-{cid}/socbuilder-{rid}"


def parse_glibc(text: str) -> tuple[int, int] | None:
    """The server's own glibc (informational: SoC Builder brings its own)."""
    m = re.search(r"SB_GLIBC=(\d+)\.(\d+)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None
