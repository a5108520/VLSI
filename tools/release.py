"""Build a SoC Builder release: ONLY the Windows Setup (dist/SoCBuilder-Setup-<version>.exe) and the Linux install
(dist/SoCBuilder-<version>-linux-x86_64.tar), each with its .sha256. The source zip (--with-zip), the wheel (--with-wheel)
and the Windows portable zip (build_windows.py --portable) are built only when asked for.

    python tools/release.py                 # version from socrtl/__init__.py
    python tools/release.py --set 2026.12.32  # bump the version first (socrtl/__init__.py + pyproject.toml)

The zip is what users unpack and install from (install.sh / "Install SoC Builder.cmd"): the package with the built GUI
(socrtl/apps/api/static), the installers, docs, the demo designs and the IP catalog used by the demo. Development-only
material (GUI sources' node_modules, caches, databases, change sets) is left out. Checks before packing: the version
is YYYY.MM.NN, pyproject.toml agrees, the built GUI exists, and CHANGELOG.md has an entry for the version.

The zip also carries server/socbuilder-server-runtime-linux-x86_64.tar (~70 MB): what File > Connect to Server copies to a
Linux server that has nothing installed (socrtl/services/server_deploy.py). It is built once into dist/server/ (needs
internet; reused by later releases: --rebuild-server-runtime to refresh it) or left out with --no-server-runtime (the app
then builds it on first use, which needs internet on the user's computer).

On Windows it also builds the self-contained app for users (tools/build_windows.py): dist/SoCBuilder-Setup-<version>.exe
(--no-windows to skip; the portable zip only with build_windows.py --portable).

It also builds the self-contained Linux install (tools/build_linux.py): dist/SoCBuilder-<version>-linux-x86_64.tar
(+ .sha256): `sh install.sh FOLDER`, no root / internet, the native Qt window and every library it needs
(--no-linux to skip; downloads are cached in dist/linux-cache/).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "socrtl" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
CHANGELOG = ROOT / "CHANGELOG.md"
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".socrtl", "changes", "dist", "build", ".tools", ".git",
             "socrtl.egg-info", "test-results", "e2e-shots"}
SKIP_EXT = {".pyc", ".db", ".db-wal", ".db-shm"}
INCLUDE = ["socrtl", "gui", "bin", "docs", "containers", "README.md", "CHANGELOG.md", "pyproject.toml", "install.sh",
           "install_windows.ps1", "Install SoC Builder.cmd", "activate.sh", "activate.csh", "tools"]


def current() -> str:
    m = re.search(r'__version__ = "([^"]+)"', INIT.read_text(encoding="utf-8"))
    if not m:
        sys.exit("no __version__ in socrtl/__init__.py")
    return m.group(1)


def pep440(v: str) -> str:
    return ".".join(str(int(x)) for x in v.split("."))


def check_calendar(v: str) -> None:
    """YYYY.MM.NN: year, month and a release sequence number (not the day of the month)."""
    m = re.fullmatch(r"(\d{4})\.(\d{2})\.(\d{2,})", v)
    if not m or not 1 <= int(m.group(2)) <= 12 or int(m.group(3)) < 1:
        sys.exit(f"version {v!r} is not YYYY.MM.NN (year, month, release number)")


def set_version(v: str) -> None:
    check_calendar(v)
    INIT.write_text(re.sub(r'__version__ = "[^"]+"', f'__version__ = "{v}"', INIT.read_text(encoding="utf-8")), encoding="utf-8")
    t = PYPROJECT.read_text(encoding="utf-8")
    PYPROJECT.write_text(re.sub(r'^version = "[^"]+"', f'version = "{pep440(v)}"', t, count=1, flags=re.M), encoding="utf-8")
    print(f"version set to {v} (pyproject {pep440(v)})")


def files() -> list[Path]:
    out: list[Path] = []
    for name in INCLUDE:
        p = ROOT / name
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                rel = f.relative_to(ROOT).parts
                if f.is_file() and not (set(rel) & SKIP_DIRS) and f.suffix.lower() not in SKIP_EXT:
                    out.append(f)
    return out


def _prune_old_releases(dist: Path, pattern: str, keep: set[str]) -> list[str]:
    """Delete older release artifacts matching ``pattern`` in ``dist``, keeping only ``keep``."""
    removed: list[str] = []
    for p in sorted(dist.glob(pattern)):
        if p.is_file() and p.name not in keep:
            p.unlink()
            removed.append(p.name)
    if removed:
        print(f"pruned old release file(s): {', '.join(removed)}")
    return removed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", metavar="YYYY.MM.NN", help="bump the version first")
    ap.add_argument("--with-zip", action="store_true", help="also build dist/socbuilder-<version>.zip (not part of a normal release)")
    ap.add_argument("--with-wheel", action="store_true", help="also build the Python wheel (not part of a normal release)")
    ap.add_argument("--no-server-runtime", action="store_true", help="leave the Linux server runtime out of the zip")
    ap.add_argument("--rebuild-server-runtime", action="store_true", help="download the Linux server runtime again")
    ap.add_argument("--no-windows", action="store_true",
                    help="skip the Windows Setup / portable zip (tools/build_windows.py, a few minutes)")
    ap.add_argument("--no-linux", action="store_true",
                    help="skip the self-contained Linux install (tools/build_linux.py)")
    a = ap.parse_args()
    if a.set:
        set_version(a.set)
    v = current()
    check_calendar(v)
    m = re.search(r'^version = "([^"]+)"', PYPROJECT.read_text(encoding="utf-8"), flags=re.M)
    if not m or m.group(1) != pep440(v):
        sys.exit(f"pyproject.toml version {m.group(1) if m else '?'} != {pep440(v)} (run with --set {v})")
    if not (ROOT / "socrtl" / "apps" / "api" / "static" / "index.html").is_file():
        sys.exit("the GUI is not built (socrtl/apps/api/static): run gui/build.sh first")
    if f"## {v}" not in (CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.is_file() else ""):
        sys.exit(f"CHANGELOG.md has no '## {v}' entry")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    # the source zip is NOT part of a normal release (only the Windows Setup and the Linux install are): --with-zip
    if a.with_zip:
        name = f"socbuilder-{v}"
        zpath = dist / f"{name}.zip"
        fs = files()
        runtime = None
        if a.with_zip and not a.no_server_runtime:
            sys.path.insert(0, str(ROOT))
            from socrtl.services import server_deploy as SD

            runtime = dist / "server" / SD.PACK_NAME
            if a.rebuild_server_runtime or not runtime.is_file():
                SD.build_runtime(runtime, say=lambda m: print(f"  server runtime: {m}"))
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in fs:
                z.write(f, f"{name}/{f.relative_to(ROOT).as_posix()}")
            if runtime:
                z.write(runtime, f"{name}/server/{runtime.name}", compress_type=zipfile.ZIP_STORED)   # already compressed
                fs.append(runtime)
        digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
        (dist / f"{name}.zip.sha256").write_text(f"{digest}  {zpath.name}\n", encoding="utf-8")
        print(f"{zpath}  ({len(fs)} files, {zpath.stat().st_size / 1e6:.1f} MB)\nsha256 {digest}")
    if not a.no_windows and sys.platform == "win32":
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_windows.py")])
        if r.returncode:
            sys.exit("the Windows Setup was not built")
        _prune_old_releases(
            dist,
            "SoCBuilder-Setup-*.exe*",
            {f"SoCBuilder-Setup-{v}.exe", f"SoCBuilder-Setup-{v}.exe.sha256"},
        )
    if not a.no_linux:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "build_linux.py"), "--out", str(dist)])
        if r.returncode:
            sys.exit("the Linux install was not built")
        lin = dist / f"SoCBuilder-{v}-linux-x86_64.tar"
        h = hashlib.sha256()
        with open(lin, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        (dist / f"{lin.name}.sha256").write_text(f"{h.hexdigest()}  {lin.name}\n", encoding="utf-8")
        print(f"sha256 {h.hexdigest()}  {lin.name}")
        _prune_old_releases(
            dist,
            "SoCBuilder-*-linux-x86_64.tar*",
            {lin.name, f"{lin.name}.sha256"},
        )
    if a.with_wheel:
        import importlib.util

        if importlib.util.find_spec("setuptools") is None:   # --no-build-isolation builds with THIS environment's setuptools
            sys.exit("wheel not built: setuptools is not installed in this Python (pip install setuptools), "
                     "")
        r = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-w", str(dist), str(ROOT)],
                           capture_output=True, text=True)
        print(next((ln for ln in r.stdout.splitlines() if ".whl" in ln), r.stdout[-300:] or r.stderr[-300:]).strip())
        if r.returncode:
            sys.exit("wheel build failed")


if __name__ == "__main__":
    main()
