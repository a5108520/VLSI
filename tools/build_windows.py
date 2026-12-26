"""Build the self-contained Windows app: dist/SoCBuilder-Setup-<version>.exe (the portable zip only with --portable).

    python tools/build_windows.py            # (also run by tools/release.py unless --no-windows)

Users need nothing else - no Python, no internet, no admin rights: the app folder holds its own Python 3.12
(python-build-standalone, Windows x64) with SoC Builder installed in it (not editable) together with every dependency and
GHDL for VHDL (the Windows pyghdl wheel ships its GNAT runtime), the built GUI, the Linux server runtime that Connect to
Server copies to a server (server/), and the demo design (demo/). The Setup (Inno Setup) installs it per user into
%LOCALAPPDATA%\\Programs\\SoC Builder with Start menu / desktop icons (pythonw.exe -m socrtl.apps.winlaunch: no console),
an optional `socbuilder` command on PATH, and an uninstall entry in Settings > Apps; a newer Setup updates in place
(projects and settings in %LOCALAPPDATA%\\SoCBuilder are kept). The portable zip is the same folder: unzip anywhere and
double-click "SoC Builder.cmd".

Building needs internet on THIS machine (Python, wheels, Inno Setup are downloaded once into the build folder's cache).
The build folder is on the local disk (%TEMP%\\socbuilder-build-windows; --build-dir): thousands of small files.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PY_RELEASE = "20261201"
PY_ASSET = "cpython-3.12.16+20261201-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PY_BASE = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PY_RELEASE}"
PYGHDL = "https://github.com/ghdl/ghdl/releases/download/v6.1.0/pyghdl-6.1.0-cp312-cp312-win_amd64.whl"
INNO = "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe"
APP_ID = "{{6F1C2B7E-4D3A-4E8B-9A51-2C7D0E5B9F31}"     # stays the same forever: a newer Setup updates in place


def say(m: str) -> None:
    print(f"  windows: {m}", flush=True)


def fetch(url: str, cache: Path) -> Path:
    dst = cache / url.rsplit("/", 1)[-1].replace("%2B", "+")
    if not dst.is_file():
        say(f"downloading {dst.name}")
        req = urllib.request.Request(url, headers={"User-Agent": "socbuilder-build"})
        tmp = dst.with_suffix(dst.suffix + ".part")
        with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:   # noqa: S310 - fixed https URLs
            shutil.copyfileobj(r, f, 1 << 20)
        tmp.replace(dst)
    return dst


def clean_env() -> dict[str, str]:
    """This script may run from a venv: its __PYVENV_LAUNCHER__ would make the bundled python.exe act as that venv."""
    import os

    return {k: v for k, v in os.environ.items() if k not in ("__PYVENV_LAUNCHER__", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH")}


def run(cmd: list[str], **kw) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, env=kw.pop("env", None) or clean_env(), **kw)
    if r.returncode:
        sys.exit(f"failed: {' '.join(map(str, cmd))}\n{(r.stdout + r.stderr)[-3000:]}")


def stage(build: Path, cache: Path, version: str) -> Path:
    from socrtl.services import server_deploy as SD

    app = build / "SoC Builder"
    if app.exists():
        shutil.rmtree(app)
    app.mkdir(parents=True)
    # 1. Python (checksum from the release's SHA256SUMS)
    py_tgz = fetch(f"{PY_BASE}/{PY_ASSET.replace('+', '%2B')}", cache)
    sums = fetch(f"{PY_BASE}/SHA256SUMS", cache)
    want = next((ln.split()[0] for ln in sums.read_text().splitlines() if ln.strip().endswith(PY_ASSET)), None)
    if hashlib.sha256(py_tgz.read_bytes()).hexdigest() != want:
        sys.exit(f"{PY_ASSET}: checksum mismatch")
    say("unpacking Python")
    with tarfile.open(py_tgz) as tf:
        tf.extractall(app, filter="data")                # -> app/python/
    py = app / "python" / "python.exe"
    for marker in (app / "python" / "Lib").glob("EXTERNALLY-MANAGED"):   # it is ours to install into
        marker.unlink()
    # 2. SoC Builder (not editable) + dependencies + GHDL
    say("installing SoC Builder and its dependencies into it")
    shutil.rmtree(ROOT / "build", ignore_errors=True)
    wheels = build / "wheel"
    shutil.rmtree(wheels, ignore_errors=True)
    run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", str(wheels), str(ROOT)])
    whl = next(wheels.glob("socrtl-*.whl"))
    run([str(py), "-m", "pip", "install", "--quiet", "--no-warn-script-location", "--disable-pip-version-check",
         f"{whl}[api,vhdl,equiv]", str(fetch(PYGHDL, cache))])
    site = app / "python" / "Lib" / "site-packages"
    shutil.rmtree(site / "socrtl" / "tests", ignore_errors=True)   # the test suite is not part of the app
    for exe in (app / "python" / "Scripts").glob("*.exe"):       # pip's launchers hold this build's absolute path
        exe.unlink()
    r = subprocess.run([str(py), "-c", "from socrtl.frontends.ghdl.adapter import _import, GhdlFrontend; _import(); "
                        "print(GhdlFrontend().version())"], capture_output=True, text=True, env=clean_env())
    if r.returncode:
        sys.exit(f"VHDL (GHDL) does not load in the bundled Python:\n{r.stderr[-2000:]}")
    say(f"VHDL: libghdl {r.stdout.strip()}")
    # 3. the Linux server runtime (File > Connect to Server copies it to a server)
    pack = ROOT / "dist" / "server" / SD.PACK_NAME
    if not pack.is_file():
        SD.build_runtime(pack, say=say)
    (app / "server").mkdir()
    shutil.copy2(pack, app / "server" / SD.PACK_NAME)
    # 4. the demo design (+ its IP catalog), suggested by File > Open Project (the app starts with no project)
    demo = app / "demo"
    shutil.copytree(ROOT / "socrtl" / "tests" / "regression_designs" / "showcase_soc", demo / "showcase_soc",
                    ignore=shutil.ignore_patterns(".socrtl", "__pycache__"))
    for ip in ("uart", "timer"):
        shutil.copytree(ROOT / "socrtl" / "tests" / "ip_catalog" / ip, demo / "ip_catalog" / ip)
    with open(demo / "showcase_soc" / "project.yaml", "a", encoding="utf-8") as f:
        f.write("\nip:\n  catalogs:\n    - ../ip_catalog\n")
    # 5. launchers, icon, docs
    shutil.copy2(ROOT / "socrtl" / "assets" / "socbuilder.ico", app / "socbuilder.ico")
    (app / "bin").mkdir()
    (app / "bin" / "socbuilder.cmd").write_text('@"%~dp0..\\python\\python.exe" -m socrtl.apps.cli.main %*\r\n', encoding="ascii")
    (app / "SoC Builder.cmd").write_text(
        '@echo off\r\nrem Portable start (the installed app uses the Start menu / desktop icon). Drop a project.yaml here.\r\n'
        'start "" "%~dp0python\\pythonw.exe" -m socrtl.apps.winlaunch %*\r\n', encoding="ascii")
    for doc in ("README.md", "CHANGELOG.md"):
        shutil.copy2(ROOT / doc, app / doc)
    (app / "VERSION").write_text(version + "\n", encoding="ascii")
    return app


ISS = r"""
#define AppVer "{version}"
[Setup]
AppId={app_id}
AppName=SoC Builder
AppVersion={{#AppVer}}
AppVerName=SoC Builder {{#AppVer}}
AppPublisher=SoC Builder
DefaultDirName={{localappdata}}\Programs\SoC Builder
DefaultGroupName=SoC Builder
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={out}
OutputBaseFilename=SoCBuilder-Setup-{{#AppVer}}
SetupIconFile={app}\socbuilder.ico
UninstallDisplayIcon={{app}}\socbuilder.ico
UninstallDisplayName=SoC Builder {{#AppVer}}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ChangesEnvironment=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"
Name: "addtopath"; Description: "Add the 'socbuilder' command to PATH (for terminals / scripts)"; Flags: unchecked

[InstallDelete]
; an update replaces the bundled Python completely (no stale packages from the previous version)
Type: filesandordirs; Name: "{{app}}\python"
; the Start menu folder of the older script install (install_windows.ps1): this app replaces it
Type: filesandordirs; Name: "{{userprograms}}\SoC Builder"

[Files]
Source: "{app}\*"; DestDir: "{{app}}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{{autoprograms}}\SoC Builder"; Filename: "{{app}}\python\pythonw.exe"; Parameters: "-m socrtl.apps.winlaunch"; WorkingDir: "{{userdocs}}"; IconFilename: "{{app}}\socbuilder.ico"; Comment: "SoC Builder (drop a project.yaml on this icon to open it)"
Name: "{{autodesktop}}\SoC Builder"; Filename: "{{app}}\python\pythonw.exe"; Parameters: "-m socrtl.apps.winlaunch"; WorkingDir: "{{userdocs}}"; IconFilename: "{{app}}\socbuilder.ico"; Comment: "SoC Builder (drop a project.yaml on this icon to open it)"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{{olddata}};{{app}}\bin"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{{app}}\bin'))

[Run]
Filename: "{{app}}\python\pythonw.exe"; Parameters: "-m socrtl.apps.winlaunch"; WorkingDir: "{{userdocs}}"; Description: "Start SoC Builder"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{{app}}"

[Code]
// SoC Builder processes without a window (a server, a build) are not closed by the Restart Manager: stop every process
// that runs from this install before its files are replaced or removed
procedure StopAppProcesses();
var RC: Integer;
begin
  Exec('powershell.exe', '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "Get-Process | Where-Object {{ $_.Path -like ''' +
       ExpandConstant('{{app}}') + '\*'' }} | Stop-Process -Force"', '', SW_HIDE, ewWaitUntilTerminated, RC);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopAppProcesses();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  StopAppProcesses();
  Result := True;
end;

function NeedsAddPath(Dir: string): Boolean;
var Path: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then begin Result := True; exit; end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var Path, Dir: string; P: Integer;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  Dir := ExpandConstant('{{app}}\bin');
  if RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path) then begin
    P := Pos(';' + Uppercase(Dir), Uppercase(Path));
    if P > 0 then begin
      Delete(Path, P, Length(Dir) + 1);
      RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Path);
    end;
  end;
end;
"""


def inno(cache: Path, build: Path) -> Path:
    iscc = build / "innosetup" / "ISCC.exe"
    if not iscc.is_file():
        setup = fetch(INNO, cache)
        say("installing Inno Setup (build machine only)")
        run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/NOICONS",
             f"/DIR={build / 'innosetup'}"])
    if not iscc.is_file():
        sys.exit(f"Inno Setup compiler not found at {iscc}")
    return iscc


def main() -> None:
    import socrtl

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--portable", action="store_true", help="also build the portable zip (not part of a normal release)")
    ap.add_argument("--no-setup", action="store_true", help="skip the Setup (use with --portable)")
    ap.add_argument("--build-dir", type=Path, default=Path(tempfile.gettempdir()) / "socbuilder-build-windows")
    a = ap.parse_args()
    version = socrtl.__version__
    dist = ROOT / "dist"
    build = a.build_dir
    cache = build / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    app = stage(build, cache, version)
    # the portable zip is NOT part of a normal release (only the Setup is): --portable
    if a.portable:
        z = dist / f"SoCBuilder-{version}-portable.zip"
        say(f"writing {z.name}")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for f in sorted(app.rglob("*")):
                if f.is_file():
                    zf.write(f, f"SoC Builder/{f.relative_to(app).as_posix()}",
                             compress_type=zipfile.ZIP_STORED if f.suffix == ".tar" else zipfile.ZIP_DEFLATED)
        print(f"{z}  ({z.stat().st_size / 1e6:.1f} MB)")
    if a.no_setup:
        return
    iss = build / "socbuilder.iss"
    # compiled on the local disk, then copied: writing the .exe resources directly on a network share can fail
    # ("EndUpdateResource failed") while a virus scanner holds the half-written file; a failed build never leaves a
    # broken Setup in dist/
    local_out = build / "setup-out"
    shutil.rmtree(local_out, ignore_errors=True)
    local_out.mkdir(parents=True)
    iss.write_text(ISS.format(version=version, app_id=APP_ID, out=local_out, app=app), encoding="utf-8")
    say("compiling the Setup (a few minutes: maximum compression)")
    run([str(inno(cache, build)), "/Q", str(iss)])
    exe = dist / f"SoCBuilder-Setup-{version}.exe"
    tmp = exe.with_suffix(".exe.part")
    shutil.copyfile(local_out / exe.name, tmp)
    tmp.replace(exe)
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (dist / f"{exe.name}.sha256").write_text(f"{digest}  {exe.name}\n", encoding="utf-8")
    print(f"{exe}  ({exe.stat().st_size / 1e6:.1f} MB)\nsha256 {digest}")


if __name__ == "__main__":
    main()
