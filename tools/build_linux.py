"""Build the self-contained SoC Builder for Linux x86_64: dist/SoCBuilder-<version>-linux-x86_64.tar

    python tools/build_linux.py              # (tools/release.py calls it)

Everything is inside - nothing is installed from the network or with root on the target, because IT often refuses::

    SoCBuilder-<version>-linux-x86_64/
      install.sh          sh install.sh /folder/you/choose        (no root, no internet, any login shell)
      README-LINUX.txt
      runtime.tar         CPython 3.12 + the dependencies' wheels + GHDL for VHDL + Yosys (yowasp-yosys, equivalence check) + its own C runtime
                          (the same pack File > Connect to Server uses: socrtl/services/server_deploy.py)
      code.tar.gz         this SoC Builder (socrtl + the built GUI)
      gui/wheels/         PySide6 (Qt 6 + Qt WebEngine) for the native window (manylinux_2_28: RHEL 8 and newer)
      gui/qtlibs.tar.gz   EVERY library the window needs that is not glibc / libstdc++ / libgcc_s (X11, xcb, xkbcommon,
                          NSS, fontconfig, freetype, glib, dbus, EGL / GL loaders, gbm, ALSA, krb5, ...) and the DejaVu
                          fonts: from Debian 10 "buster", which is built on glibc 2.28 = RHEL 8, so each one loads there

The library list is not written by hand: the ELF ``NEEDED`` entries of the Qt parts the window uses are followed
(through the packages that provide them, Debian's Contents index) until nothing is missing; every library is checked
to need glibc 2.28 or older. Downloads are cached in dist/linux-cache/ (reused by later releases).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import lzma
import os
import xml.etree.ElementTree as ET
import re
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from socrtl.services import server_deploy as SD  # noqa: E402

CACHE = ROOT / "dist" / "linux-cache"
PYSIDE = ["PySide6-Essentials>=6.5,<7", "PySide6-Addons>=6.5,<7"]
GLIBC_MAX = (2, 28)                 # RHEL 8
ARCHIVE = "http://archive.debian.org"
# Debian 10 first; Debian 11 only for what 10 lacks (e.g. libxcb-util.so.1), accepted only if it needs glibc <= 2.28
DISTROS = [
    ("debian10", [f"{ARCHIVE}/debian-security/dists/buster/updates/main", f"{ARCHIVE}/debian/dists/buster/main"],
     f"{ARCHIVE}/debian/dists/buster/main/Contents-amd64.gz"),
    ("debian11", [f"{ARCHIVE}/debian-security/dists/bullseye-security/main", f"{ARCHIVE}/debian/dists/bullseye/main"],
     f"{ARCHIVE}/debian/dists/bullseye/main/Contents-amd64.gz"),
]
# always on the machine (glibc itself, and the C++ runtime every RHEL has): never bundled
SYSTEM = {"ld-linux-x86-64.so.2", "libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libresolv.so.2",
          "libutil.so.1", "libcrypt.so.1", "libnsl.so.1", "libanl.so.1", "libgcc_s.so.1", "libstdc++.so.6",
          "libnss_files.so.2", "libnss_dns.so.2"}
EXTRA_PACKAGES = ["fonts-dejavu-core"]
# libraries whose Debian 10 / 11 build is too old for what Qt calls: taken from AlmaLinux 8 (rebuilt from RHEL 8, so built
# for glibc 2.28). libgbm: Qt WebEngine 6.9 calls gbm_bo_get_fd_for_plane (Mesa >= 21.1; Debian 10 has Mesa 18.3).
ALMA8 = ["https://repo.almalinux.org/almalinux/8/AppStream/x86_64/os", "https://repo.almalinux.org/almalinux/8/BaseOS/x86_64/os"]
PIN = {"libgbm.so.1": "mesa-libgbm"}
RPM_LIBDIR = re.compile(r"^\.?/?(?:usr/)?lib64/([^/]+\.so[.\d]*)$")
# the Qt parts the window loads (the closure of these inside the wheels gives the rest)
ROOTS = re.compile(r"/Qt/lib/libQt6(Core|Gui|Widgets|Network|OpenGL|WebEngineCore|WebEngineWidgets|WebChannel|Positioning|Qml|"
                   r"QmlModels|Quick|QuickWidgets|PrintSupport|DBus|XcbQpa|Svg)\.so|/plugins/platforms/libq(xcb|offscreen)\.so|"
                   r"/plugins/(xcbglintegrations|tls|imageformats|iconengines|platforminputcontexts)/|QtWebEngineProcess$|PySide6/Qt(Core|Gui|Widgets|Network|"
                   r"WebEngineCore|WebEngineWidgets|WebChannel|PrintSupport)\.abi3\.so|libpyside6\.abi3|libshiboken6")
LIBDIR = re.compile(r"^\.?/?(?:usr/)?lib/x86_64-linux-gnu/(.+)$")


def say(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------------------------------------------- ELF
def elf_needed(data: bytes) -> list[str] | None:
    """The DT_NEEDED entries of a 64-bit little-endian ELF file (None: not one)."""
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        return None
    shoff = struct.unpack_from("<Q", data, 0x28)[0]
    shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    dyn = next((s for s in secs if s[1] == 6), None)            # SHT_DYNAMIC
    if dyn is None:
        return []
    strtab = secs[dyn[6]][4]
    out = []
    for i in range(0, dyn[5], 16):
        tag, val = struct.unpack_from("<qQ", data, dyn[4] + i)
        if tag == 0:
            break
        if tag == 1:                                            # DT_NEEDED
            end = data.index(b"\0", strtab + val)
            out.append(data[strtab + val:end].decode())
    return out


def glibc_need(data: bytes) -> tuple[int, int]:
    return max([(2, int(m)) for m in re.findall(rb"GLIBC_2\.(\d+)", data)], default=(2, 0))


def elf_symbols(d):
    """(needed, undefined {name: verfile|None} strong only, defined set) of an ELF64 LE shared object."""
    if d[:4] != b"\x7fELF" or d[4] != 2: return None
    shoff = struct.unpack_from("<Q", d, 0x28)[0]; es, n = struct.unpack_from("<HH", d, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i*es) for i in range(n)]
    def cstr(off):
        return d[off:d.index(b"\0", off)].decode()
    dynsym = next((s for s in secs if s[1] == 11), None)
    if not dynsym: return [], {}, set()
    stro = secs[dynsym[6]][4]
    versym = next((s for s in secs if s[1] == 0x6fffffff), None)
    verneed = next((s for s in secs if s[1] == 0x6ffffffe), None)
    vfile = {}
    if verneed:
        vstr = secs[verneed[6]][4]; off = verneed[4]
        while True:
            _v, cnt, file_, aux, nxt = struct.unpack_from("<HHIII", d, off)
            a = off + aux
            for _ in range(cnt):
                _h, _f, other, name, anext = struct.unpack_from("<IHHII", d, a)
                vfile[other] = cstr(vstr + file_)
                if not anext: break
                a += anext
            if not nxt: break
            off += nxt
    und, dfn = {}, set()
    count = dynsym[5] // 24
    for i in range(1, count):
        st_name, st_info, _o, shndx, _v, _s = struct.unpack_from("<IBBHQQ", d, dynsym[4] + i*24)
        name = cstr(stro + st_name)
        if not name: continue
        bind = st_info >> 4
        if shndx == 0:
            if bind == 1:
                vi = struct.unpack_from("<H", d, versym[4] + i*2)[0] & 0x7fff if versym else 1
                und[name] = vfile.get(vi)
        else:
            dfn.add(name)
    return und, dfn


def missing_symbols(files: dict[str, bytes]) -> list[str]:
    """Every strong symbol a file imports that the library it is bound to (or, unversioned, any of these files) does not
    define - what makes the loader fail with "undefined symbol" (glibc / libstdc++ / libgcc and Python's own excluded)."""
    info = {k: r for k, d in files.items() if (r := elf_symbols(d))}
    by_soname: dict[str, set[str]] = {}
    for k, (_u, dfn) in info.items():
        by_soname.setdefault(k.rsplit("/", 1)[-1], set()).update(dfn)
    every = set().union(*(v[1] for v in info.values())) if info else set()

    def exports(soname: str) -> set[str]:
        return set().union(*[v for n, v in by_soname.items() if n.startswith(soname)] or [set()])

    out = []
    for k, (und, _d) in sorted(info.items()):
        for sym, vfile in sorted(und.items()):
            if vfile in SYSTEM or sym.startswith(("Py", "_Py")):
                continue
            if (vfile is None and sym in every) or (vfile is not None and sym in exports(vfile)):
                continue
            out.append(f"{k.rsplit('/', 1)[-1]} needs {sym}" + (f" from {vfile}" if vfile else ""))
    return out


# ------------------------------------------------------------------------------------------------------- rpm (AlmaLinux 8)
def _hdr(d, off):
    assert d[off:off+3] == b"\x8e\xad\xe8", "bad rpm header"
    n, size = struct.unpack_from(">II", d, off + 8)
    idx = off + 16; store = idx + 16 * n
    tags = {}
    for i in range(n):
        tag, typ, o, cnt = struct.unpack_from(">IIII", d, idx + 16 * i)
        if typ == 6:  # STRING
            tags[tag] = d[store + o: d.index(b"\0", store + o)].decode()
    return tags, store + size
def rpm_files(data: bytes) -> dict[str, tuple[str, bytes | str]]:
    """{path: ("file", bytes) | ("link", target)} of an rpm (newc cpio payload, xz / zstd / gzip)."""
    assert data[:4] == b"\xed\xab\xee\xdb", "not an rpm"
    _sig, end = _hdr(data, 96)
    end = (end + 7) & ~7
    tags, end = _hdr(data, end)
    comp = tags.get(1125, "gzip")
    payload = data[end:]
    if comp == "xz" or payload[:6] == b"\xfd7zXZ\x00": raw = lzma.decompress(payload)
    elif comp == "gzip": raw = gzip.decompress(payload)
    elif comp == "zstd":
        import zstandard; raw = zstandard.ZstdDecompressor().decompressobj().decompress(payload)
    else: raise ValueError(comp)
    out, p = {}, 0
    while True:
        h = raw[p:p+110]; assert h[:6] in (b"070701", b"070702"), "bad cpio"
        f = [int(h[6+8*i:14+8*i], 16) for i in range(13)]
        mode, fsize, nsize = f[1], f[6], f[11]
        name = raw[p+110:p+110+nsize-1].decode(); p = (p + 110 + nsize + 3) & ~3
        body = raw[p:p+fsize]; p = (p + fsize + 3) & ~3
        if name == "TRAILER!!!": break
        name = name.lstrip("./")
        if (mode & 0o170000) == 0o120000: out[name] = ("link", body.decode())
        elif (mode & 0o170000) == 0o100000: out[name] = ("file", body)
    return out
def primary(base: str, fetch=None) -> dict[str, dict]:
    """name -> {href, sha256, ver} (newest x86_64 / noarch) from a yum repo."""
    fetch = fetch or globals()["fetch"]
    md = ET.fromstring(fetch(f"{base}/repodata/repomd.xml"))
    ns = {"r": "http://linux.duke.edu/metadata/repo"}
    href = next(d.find("r:location", ns).get("href") for d in md.findall("r:data", ns) if d.get("type") == "primary")
    raw = fetch(f"{base}/{href}")
    raw = gzip.decompress(raw) if href.endswith(".gz") else (lzma.decompress(raw) if href.endswith(".xz") else raw)
    c = "{http://linux.duke.edu/metadata/common}"
    out = {}
    for pk in ET.fromstring(raw).iter(c + "package"):
        arch = pk.findtext(c + "arch")
        if arch not in ("x86_64", "noarch"): continue
        name = pk.findtext(c + "name"); v = pk.find(c + "version")
        t = int(pk.find(c + "time").get("build"))
        if name in out and out[name]["time"] >= t: continue
        out[name] = {"href": pk.find(c + "location").get("href"), "sha256": pk.findtext(c + "checksum"),
                     "ver": f"{v.get('ver')}-{v.get('rel')}", "time": t}
    return out


# ------------------------------------------------------------------------------------------------------- downloads
def fetch(url: str, sha256: str | None = None) -> bytes:
    """``url`` (cached in dist/linux-cache/), checked against ``sha256`` when given."""
    name = hashlib.sha256(url.encode()).hexdigest()[:16] + "-" + url.rsplit("/", 1)[-1]
    f = CACHE / "dl" / name
    if f.is_file() and (sha256 is None or hashlib.sha256(f.read_bytes()).hexdigest() == sha256):
        return f.read_bytes()
    say(f"  downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "socbuilder-release"})
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f"checksum mismatch: {url}")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return data


def packages_index(sources: list[str]) -> dict[str, dict[str, str]]:
    """package -> {Filename, SHA256, Version, base} (the security archive overrides the release)."""
    out: dict[str, dict[str, str]] = {}
    for src in sources:
        base = src.split("/dists/")[0]
        try:
            raw = fetch(f"{src}/binary-amd64/Packages.xz")
        except OSError as exc:
            if "security" in src:          # the security archive is a bonus (newer fixes), the release is enough
                say(f"  (skipped {src}: {exc})")
                continue
            raise
        text = lzma.decompress(raw).decode("utf-8", "replace")
        for block in text.split("\n\n"):
            f = dict(ln.split(": ", 1) for ln in block.splitlines() if ": " in ln and not ln.startswith(" "))
            if f.get("Architecture") in ("amd64", "all") and f.get("Package") and f["Package"] not in out:
                out[f["Package"]] = {"Filename": f["Filename"], "SHA256": f["SHA256"], "Version": f["Version"], "base": base}
    return out


def contents_index(url: str) -> dict[str, list[tuple[str, str]]]:
    """library file name (under lib/x86_64-linux-gnu/, any sub folder) -> [(package, path under that folder)]."""
    out: dict[str, list[tuple[str, str]]] = {}
    for ln in gzip.decompress(fetch(url)).decode("utf-8", "replace").splitlines():
        path, _sp, pkgs = ln.rpartition(" ")
        m = LIBDIR.match(path.strip())
        if not m or ".so" not in m.group(1):
            continue
        for p in pkgs.split(","):
            out.setdefault(m.group(1).rsplit("/", 1)[-1], []).append((p.rsplit("/", 1)[-1], m.group(1)))
    return out


def pick(cands: list[tuple[str, str]]) -> str | None:
    """The package that ships the library where the loader looks (directly in lib/x86_64-linux-gnu/, not a private copy
    in a sub folder like nxagent's nx/X11/), a runtime package (not -dbg / -dev), preferably a lib* one."""
    top = [(pk, rel) for pk, rel in cands if "/" not in rel and not re.search(r"-(dbg|dbgsym|dev|udeb)$", pk)]
    if not top:
        return None
    return sorted(top, key=lambda c: (not c[0].startswith("lib"), len(c[0]), c[0]))[0][0]


def deb_libs(deb: bytes) -> dict[str, tuple[str, bytes | str]]:
    """The shared libraries of a .deb under lib/x86_64-linux-gnu/: relpath -> ("file", bytes) | ("link", target)."""
    comp, data = SD._deb_data(deb)
    out: dict[str, tuple[str, bytes | str]] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode=f"r:{comp}") as tf:
        for m in tf.getmembers():
            g = LIBDIR.match(m.name)
            if not g or ".so" not in g.group(1).rsplit("/", 1)[-1]:
                continue
            rel = g.group(1)
            if m.issym():
                out[rel] = ("link", m.linkname)
            elif m.isfile():
                out[rel] = ("file", tf.extractfile(m).read())
    return out


_ALMA: dict[str, dict] = {}


def alma_index() -> dict[str, dict]:
    if not _ALMA:
        for base in reversed(ALMA8):                  # AppStream wins over BaseOS
            for name, info in primary(base).items():
                _ALMA[name] = {**info, "base": base}
    return _ALMA


def deb_fonts(deb: bytes) -> dict[str, bytes]:
    comp, data = SD._deb_data(deb)
    with tarfile.open(fileobj=io.BytesIO(data), mode=f"r:{comp}") as tf:
        return {m.name.rsplit("/", 1)[-1]: tf.extractfile(m).read() for m in tf.getmembers()
                if m.isfile() and m.name.endswith(".ttf")}


# ------------------------------------------------------------------------------------------------------- the build
def pyside_wheels() -> list[Path]:
    d = CACHE / "wheels"
    d.mkdir(parents=True, exist_ok=True)
    say("PySide6 for Linux (manylinux_2_28)")
    r = subprocess.run([sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:", "--python-version", "3.12",
                        "--implementation", "cp", "--abi", "abi3", "--abi", "cp312", "--abi", "none",
                        "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux_2_17_x86_64",
                        "--platform", "manylinux2014_x86_64", "-d", str(d), *PYSIDE], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"pip download PySide6 failed: {(r.stderr or r.stdout)[-800:]}")
    wheels = sorted(d.glob("*.whl"))
    # keep only the newest version of each project (the cache can hold older ones)
    newest: dict[str, Path] = {}
    for w in wheels:
        proj = w.name.split("-")[0].lower()
        if proj not in newest or w.stat().st_mtime > newest[proj].stat().st_mtime:
            newest[proj] = w
    return sorted(newest.values())


def qt_libraries(wheels: list[Path]) -> tuple[dict[str, tuple[str, bytes | str]], dict[str, bytes], list[str]]:
    """(relpath -> file / link of every library the window needs, fonts, package=version list)."""
    inside: dict[str, bytes] = {}
    for w in wheels:
        with zipfile.ZipFile(w) as z:
            for n in z.namelist():
                if re.search(r"\.so(\.\d+)*$", n) or n.endswith("QtWebEngineProcess"):
                    inside[n] = z.read(n)
    by_name = {n.rsplit("/", 1)[-1]: n for n in inside}
    dists = [(name, packages_index(srcs), contents_index(cont)) for name, srcs, cont in DISTROS]
    libs: dict[str, tuple[str, bytes | str]] = {}
    provided: set[str] = set()
    used: list[str] = []
    todo = [n for n in inside if ROOTS.search(n)]
    seen_wheel: set[str] = set()
    want: list[str] = []

    def need(data: bytes, what: str) -> None:
        g = glibc_need(data)
        if g > GLIBC_MAX:
            raise SystemExit(f"{what} needs glibc {g[0]}.{g[1]} (> {GLIBC_MAX[0]}.{GLIBC_MAX[1]}: RHEL 8 cannot load it)")
        for s in elf_needed(data) or []:
            if s in by_name:
                todo.append(by_name[s])
            elif s not in SYSTEM and s not in provided:
                want.append(s)

    while todo or want:
        while todo:
            n = todo.pop()
            if n not in seen_wheel:
                seen_wheel.add(n)
                need(inside[n], n)
        while want:
            s = want.pop()
            if s in provided or s in SYSTEM:
                continue
            if s in PIN:
                pkg = PIN[s]
                alma = alma_index()
                if pkg not in alma:
                    raise SystemExit(f"{s}: AlmaLinux 8 has no package {pkg}")
                info = alma[pkg]
                used.append(f"alma8:{pkg}={info['ver']}")
                for path, item in rpm_files(fetch(f"{info['base']}/{info['href']}", info["sha256"])).items():
                    m = RPM_LIBDIR.match(path)
                    if not m or m.group(1) in libs:
                        continue
                    libs[m.group(1)] = item
                    provided.add(m.group(1))
                    if item[0] == "file":
                        need(item[1], f"alma8:{pkg}:{m.group(1)}")
                if s not in provided:
                    raise SystemExit(f"alma8:{pkg} did not provide {s}")
                continue
            hit = next(((dn, pk, pick(ct[s])) for dn, pk, ct in dists if s in ct and pick(ct[s])), None)
            if hit is None:
                raise SystemExit(f"no Debian 10 / 11 package ships {s} (needed by the Qt window)")
            dname, pkgs, pkg = hit
            if pkg not in pkgs:
                raise SystemExit(f"{s}: package {pkg} is not in the {dname} index")
            info = pkgs[pkg]
            used.append(f"{dname}:{pkg}={info['Version']}")
            for rel, item in deb_libs(fetch(f"{info['base']}/{info['Filename']}", info["SHA256"])).items():
                if rel in libs:
                    continue
                libs[rel] = item
                if "/" not in rel:                 # only the top folder is on the loader's path
                    provided.add(rel)
                if item[0] == "file":
                    need(item[1], f"{pkg}:{rel}")
            if s not in provided:
                raise SystemExit(f"{pkg} did not provide {s}")
    gaps = missing_symbols({**{k: inside[k] for k in seen_wheel},
                            **{rel: item[1] for rel, item in libs.items() if item[0] == "file" and "/" not in rel}})
    if gaps:
        raise SystemExit("the Qt window would not load on RHEL 8 (a bundled library is too old):\n  " + "\n  ".join(gaps[:40]))
    fonts: dict[str, bytes] = {}
    for pkg in EXTRA_PACKAGES:
        dname, pkgs, _ct = dists[0]
        info = pkgs[pkg]
        used.append(f"{dname}:{pkg}={info['Version']}")
        fonts.update(deb_fonts(fetch(f"{info['base']}/{info['Filename']}", info["SHA256"])))
    return libs, fonts, sorted(set(used))


def install_sh(version: str, rid: str, cid: str, gid: str) -> str:
    rt = SD.install_runtime_script("/__SB_BASE__", rid).replace('B="/__SB_BASE__"', 'B="$SB_BASE"')
    code = SD.install_code_script("/__SB_BASE__", cid).replace('B="/__SB_BASE__"', 'B="$SB_BASE"')
    # both scripts start with `set -e` and cd around: run each in a subshell so this script keeps its own state
    return f"""#!/bin/sh
# SoC Builder {version} for Linux x86_64 (RHEL / Alma / Rocky 8 and newer): install into a folder you choose.
#
#   sh install.sh /path/to/folder
#
# No root, no internet, nothing from the system's package manager: Python, the dependencies, GHDL (VHDL), the Qt window
# and every library it needs are in this package. Installing a newer version into the same folder updates it (the
# previous runtime is kept until the one after). Afterwards:  /path/to/folder/bin/socbuilder -gui
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -z "$1" ]; then echo "usage: sh install.sh /path/to/folder"; exit 2; fi
mkdir -p "$1"
SB_BASE=$(cd "$1" && pwd)
case "$SB_BASE" in *" "*|*'"'*|*'$'*|*"'"*) echo "error: the folder must not contain spaces, quotes or \\$: $SB_BASE"; exit 2;; esac
[ -w "$SB_BASE" ] || {{ echo "error: cannot write to $SB_BASE"; exit 2; }}
echo "SoC Builder {version}: installing into $SB_BASE"
mkdir -p "$SB_BASE/tmp"

# 1. the runtime: Python 3.12, the dependencies, GHDL, its own C runtime
cp "$HERE/runtime.tar" "$SB_BASE/tmp/rt-{rid}.part"
( SB_BASE="$SB_BASE"
{rt}
)

# 2. this SoC Builder
cp "$HERE/code.tar.gz" "$SB_BASE/tmp/code-{cid}.part"
( SB_BASE="$SB_BASE"
{code}
)

# 3. the window: Qt (PySide6) in its own folder, with every library and font it needs
echo "SB_STEP the window (Qt)"
G="$SB_BASE/gui-{gid}"
rm -rf "$G.tmp"; mkdir -p "$G.tmp/site" "$G.tmp/lib"
"$SB_BASE/rt-{rid}/python/bin/python3" -m pip install --quiet --no-index --no-deps --no-compile --no-warn-script-location \\
    --target "$G.tmp/site" "$HERE"/gui/wheels/*.whl
( cd "$G.tmp" && tar xzf "$HERE/gui/qtlibs.tar.gz" )
cat > "$G.tmp/fonts.conf" <<SB_EOF
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>
  <dir>$G/fonts</dir>
  <cachedir>$G/fontcache</cachedir>
  <cachedir prefix="xdg">socbuilder-fontconfig</cachedir>
</fontconfig>
SB_EOF
rm -rf "$G"; mv "$G.tmp" "$G"
sed -i "s#$G.tmp#$G#g" "$G/fonts.conf"
ls -dt "$SB_BASE"/gui-* 2>/dev/null | grep -v '\\.tmp$' | tail -n +3 | while read -r old; do rm -rf "$old"; done

# 4. the command: bin/socbuilder
mkdir -p "$SB_BASE/bin"
cat > "$SB_BASE/bin/socbuilder" <<SB_EOF
#!/bin/sh
# SoC Builder {version} (written by install.sh). socbuilder -gui [-project P.yaml]  |  socbuilder --help
B="$SB_BASE"
R="\\$B/rt-{rid}"
SOCRTL_GHDL_LIBS="\\${{SOCRTL_GHDL_LIBS:+\\$SOCRTL_GHDL_LIBS:}}\\$B/gnat/lib"; export SOCRTL_GHDL_LIBS
W="\\$R/python/bin/python3.12.real"; [ -x "\\$W" ] || W="\\$R/python/bin/python3.12"
SOCBUILDER_WINDOW_PY="\\$W"; SOCBUILDER_QTSITE="\\$B/gui-{gid}/site"; SOCBUILDER_QTLIBS="\\$B/gui-{gid}/lib"
SOCBUILDER_FONTCONFIG="\\$B/gui-{gid}/fonts.conf"; SOCBUILDER_INSTALL="\\$B"
export SOCBUILDER_WINDOW_PY SOCBUILDER_QTSITE SOCBUILDER_QTLIBS SOCBUILDER_FONTCONFIG SOCBUILDER_INSTALL
PYTHONPATH="\\$B/code-{cid}\\${{PYTHONPATH:+:\\$PYTHONPATH}}"; export PYTHONPATH
exec "\\$R/python/bin/python3" -m socrtl.apps.cli.main "\\$@"
SB_EOF
chmod 755 "$SB_BASE/bin/socbuilder"
rmdir "$SB_BASE/tmp" 2>/dev/null || true

# 5. check it for real: SystemVerilog, VHDL and the window (offscreen: no display needed)
echo "SB_STEP checking the installation"
"$SB_BASE/bin/socbuilder" doctor --gui --no-compile || echo "(some checks failed: see above)"
echo
echo "Installed: $SB_BASE/bin/socbuilder"
echo "  bash/sh:  export PATH=$SB_BASE/bin:\\$PATH        csh/tcsh:  setenv PATH $SB_BASE/bin:\\$PATH"
echo "  start:    socbuilder -gui -project /path/project.yaml"
echo "  LSF:      bs -os RHEL8 -M 64000 socbuilder -gui -project /path/project.yaml   (like Verdi)"
echo "            the window needs RHEL 8 (-os RHEL8, not \"RHEL7 RHEL8\"); -batch commands also run on RHEL 7"
"""


README = """SoC Builder {version} for Linux x86_64 (RHEL / Alma / Rocky 8 and newer)
===================================================================

Install (no root, no internet, nothing to ask IT for):

    tar xf SoCBuilder-{version}-linux-x86_64.tar
    sh SoCBuilder-{version}-linux-x86_64/install.sh /folder/you/choose

Start (like Verdi):

    /folder/you/choose/bin/socbuilder -gui                          # the window; File > Open Project
    /folder/you/choose/bin/socbuilder -gui -project /path/project.yaml
    bs -os RHEL8 -M 64000 /folder/you/choose/bin/socbuilder -gui -project /path/project.yaml
    /folder/you/choose/bin/socbuilder -batch compile -project /path/project.yaml   # no window (LSF jobs)

The window is a native Qt window (no browser) and needs RHEL 8 or newer (in LSF: bs -os RHEL8, not "RHEL7 RHEL8";
commands without a window, socbuilder -batch ..., also run on RHEL 7). It needs a display: run it from your desktop's terminal (ETX, VNC,
ssh -X) or in an LSF job with the display forwarded, the same way you start Verdi. Closing the window stops SoC Builder.
Check the installation any time:  socbuilder doctor --gui

Inside: Python 3.12, SoC Builder's dependencies, GHDL (VHDL), Yosys (yowasp-yosys, equivalence check), Qt {qt} (PySide6) and every library the window
needs except glibc / libstdc++ (from Debian 10, built on glibc 2.28 = RHEL 8; a few from Debian 11, each checked to
need glibc 2.28 or older), and the DejaVu fonts.
Bundled packages: see qt-packages.txt.
"""


def build(out_dir: Path, version: str) -> Path:
    cached = ROOT / "dist" / "server" / SD.PACK_NAME          # built once by tools/release.py, reused
    pack = (cached if cached.is_file() and SD.expected_requirements() <= SD.runtime_requirements(cached)
            else SD.build_runtime(cached, say=say))
    rid = SD.runtime_id(pack)
    cid = SD.code_id()
    wheels = pyside_wheels()
    say(f"  {', '.join(w.name for w in wheels)}")
    say("libraries of the Qt window (Debian 10, glibc 2.28)")
    libs, fonts, used = qt_libraries(wheels)
    qt = next((w.name.split("-")[1] for w in wheels if w.name.lower().startswith("pyside6_essentials")), "?")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, compresslevel=6) as tf:
        for rel, (kind, item) in sorted(libs.items()):
            ti = tarfile.TarInfo(f"lib/{rel}")
            ti.mtime = 0
            if kind == "link":
                ti.type, ti.linkname = tarfile.SYMTYPE, str(item)
                tf.addfile(ti)
            else:
                ti.size, ti.mode = len(item), 0o755
                tf.addfile(ti, io.BytesIO(item))
        for name, data in sorted(fonts.items()):
            ti = tarfile.TarInfo(f"fonts/{name}")
            ti.size, ti.mode, ti.mtime = len(data), 0o644, 0
            tf.addfile(ti, io.BytesIO(data))
    qtlibs = buf.getvalue()
    gid = hashlib.sha256(b"".join([w.name.encode() for w in wheels] + [hashlib.sha256(qtlibs).digest()])).hexdigest()[:12]
    top = f"SoCBuilder-{version}-linux-x86_64"
    out = out_dir / f"{top}.tar"
    part = out.with_suffix(".part")
    out_dir.mkdir(parents=True, exist_ok=True)

    def add(tf: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
        ti = tarfile.TarInfo(f"{top}/{name}")
        ti.size, ti.mode, ti.mtime = len(data), mode, int(__import__("time").time())
        tf.addfile(ti, io.BytesIO(data))

    with tarfile.open(part, "w", format=tarfile.PAX_FORMAT) as tf:
        add(tf, "install.sh", install_sh(version, rid, cid, gid).encode(), 0o755)
        add(tf, "README-LINUX.txt", README.format(version=version, qt=qt).encode())
        add(tf, "qt-packages.txt", ("\n".join(used) + "\n").encode())
        tf.add(pack, f"{top}/runtime.tar")
        add(tf, "code.tar.gz", SD.code_pack())
        for w in wheels:
            tf.add(w, f"{top}/gui/wheels/{w.name}")
        add(tf, "gui/qtlibs.tar.gz", qtlibs)
    os.replace(part, out)
    files = sum(1 for k, _v in libs.values() if k == "file")
    say(f"{out} ({out.stat().st_size >> 20} MB): runtime {rid}, code {cid}, Qt {qt}, {files} libraries from "
        f"{len(used)} packages, {len(fonts)} fonts")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    a = ap.parse_args()
    import socrtl

    build(a.out, socrtl.__version__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
