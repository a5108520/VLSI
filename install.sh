#!/bin/bash
# Creates HDL_BOX/.tools/venv, installs socrtl ([dev,api] + the pure-python VHDL helpers) and, if it can, the GHDL
# Python bindings (pyGHDL / libghdl) that VHDL support needs.
#
#   bash install.sh                          # SystemVerilog always; VHDL when a pyghdl wheel loads on this machine
#   SKIP_VHDL=1 bash install.sh              # SystemVerilog only
#   PYGHDL_WHEEL=/path/or/url.whl bash install.sh    # your own pyghdl wheel (offline / custom build)
#   SKIP_TESTS=1 bash install.sh             # do not run the test-suite at the end
#   LIBGNAT_DIR=/dir/with/libgnat-13.so bash install.sh   # where the GNAT runtime lives (see below)
#   SOCRTL_GHDL_LIBS=/dir1:/dir2/libgnat-13.so bash install.sh   # same, any number of folders / files (no root needed)
#
# Afterwards `socbuilder doctor` says what works, what is missing and the fix (it compiles a tiny VHDL entity for real).
#
# VHDL: GHDL's newest wheels (manylinux_2_38) need glibc >= 2.38. On an older host (RHEL/Alma 8 has 2.28) the script
# tries the older releases, whose wheels carry the plain linux_x86_64 tag, and KEEPS one only if libghdl really loads
# (`from pyGHDL import libghdl`). If none loads, VHDL stays disabled with a clear message; nothing else is affected
# (a VHDL project then fails with "frontend 'ghdl' unavailable", never silently).
#
# libghdl is written in Ada and needs the GNAT runtime shared library `libgnat-13.so` (the wheels do not bundle it).
# The script looks for it in $LIBGNAT_DIR, $T/gnat/lib, the loader cache and the usual GCC / module locations; when it finds
# one it records the directory in $T/ghdl-env.sh, which activate.sh / activate.csh load (LD_LIBRARY_PATH), so the compile
# worker finds it too. socrtl itself also preloads libgnat*/libgnarl* from $SOCRTL_GHDL_LIBS, $LIBGNAT_DIR and $T/gnat/lib, so a
# file dropped into $T/gnat/lib later is enough (no root, no LD_LIBRARY_PATH). When only the GNAT runtime is missing the wheel
# is KEPT installed for that reason. To get the file without root: copy it from a machine that has it, or unpack the package
# (`rpm2cpio libgnat-13*.rpm | cpio -idm`, `dpkg-deb -x libgnat-13*.deb out/`); it must be built for this glibc or older.
set -e
R=/design03/rcarx5h2_usr3_vf/GPU/B/0/1/2/3/4/5/6/DISK/baophan/Daily_work/02_Design/HDL_BOX
T=$R/.tools
PY=python3.13          # or the full path that `which python3.13` printed

mkdir -p "$T"
"$PY" -m venv "$T/venv"
"$T/venv/bin/pip" install --upgrade pip
cd "$R"
"$T/venv/bin/pip" install -e ".[dev,api,vhdl,equiv]"

# ----------------------------------------------------------------------------------------------- VHDL (optional)
VPY="$T/venv/bin/python"
find_libgnat() {
    # prints the directory that holds libgnat-13.so, or nothing
    local d
    for d in "$LIBGNAT_DIR" "$T/gnat/lib" $(ldconfig -p 2>/dev/null | grep -E 'libgnat-13\.so' | sed -E 's|.* => (.*)/[^/]+$|\1|' | sort -u) \
             /usr/lib64 /usr/lib/x86_64-linux-gnu /opt/rh/gcc-toolset-13/root/usr/lib64 /opt/rh/gcc-toolset-13/root/usr/lib/gcc/x86_64-redhat-linux/13/adalib \
             /usr/lib/gcc/x86_64-linux-gnu/13/adalib /usr/lib/gcc/x86_64-redhat-linux/13/adalib; do
        [ -n "$d" ] && [ -e "$d/libgnat-13.so" ] && { echo "$d"; return 0; }
    done
    return 1
}

# loads libghdl exactly like the VHDL worker does (GNAT runtime preload first)
# highest GLIBC_x.y that libghdl of the installed wheel needs but this host lacks (empty = glibc is fine)
glibc_gap() {
    local lib
    lib=$(ls "$T"/venv/lib/python*/site-packages/pyGHDL/lib/libghdl-* 2>/dev/null | head -1)
    [ -n "$lib" ] || return 0
    ldd "$lib" 2>&1 | grep -oE "GLIBC_[0-9]+\.[0-9]+' not found" | grep -oE '[0-9]+\.[0-9]+' | sort -t. -k1,1n -k2,2n | tail -1
}

loads_ghdl() { "$VPY" -c "from socrtl.frontends.ghdl.adapter import _import, GhdlFrontend; _import(); print('libghdl', GhdlFrontend().version())" 2>&1; }

install_vhdl() {
    local tag base glibc
    tag=$("$VPY" -c "import sys; print(f'cp{sys.version_info[0]}{sys.version_info[1]}')")
    glibc=$(ldd --version 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+$' || echo "?")
    base=https://github.com/ghdl/ghdl/releases/download
    echo "VHDL: python tag $tag, glibc $glibc"

    if [ -n "$PYGHDL_WHEEL" ]; then
        candidates=("$PYGHDL_WHEEL")
    else
        candidates=(
            "$base/v6.1.0/pyghdl-6.1.0-$tag-$tag-manylinux_2_38_x86_64.whl"
            "$base/v6.0.0/pyghdl-6.0.0-$tag-$tag-linux_x86_64.whl"
            "$base/v5.1.1/pyghdl-5.1.1-$tag-$tag-linux_x86_64.whl"
        )
    fi
    for w in "${candidates[@]}"; do
        echo "VHDL: trying $w"
        if "$VPY" -m pip install --quiet --force-reinstall --no-deps "$w" 2>/dev/null; then
            out=$(loads_ghdl) || true
            gap=$(glibc_gap)
            if ! echo "$out" | grep -q '^libghdl' && [ -n "$gap" ]; then
                # libgnat may be missing too, but providing it cannot help: glibc itself is too old for this build
                echo "VHDL: this wheel's libghdl needs glibc $gap (this host: $glibc) - not usable here, trying an older one"
                "$VPY" -m pip uninstall -y pyghdl >/dev/null 2>&1 || true
                GLIBC_TOO_OLD="$gap"
                continue
            fi
            if ! echo "$out" | grep -q '^libghdl' && echo "$out" | grep -q 'libgnat'; then
                if gd=$(find_libgnat); then
                    echo "VHDL: GNAT runtime found in $gd"
                    export LD_LIBRARY_PATH="$gd${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
                    out=$(loads_ghdl) || true
                    if echo "$out" | grep -q '^libghdl'; then
                        printf 'export LD_LIBRARY_PATH="%s${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n' "$gd" > "$T/ghdl-env.sh"
                        printf 'if ( $?LD_LIBRARY_PATH ) then\n  setenv LD_LIBRARY_PATH "%s:${LD_LIBRARY_PATH}"\nelse\n  setenv LD_LIBRARY_PATH "%s"\nendif\n' "$gd" "$gd" > "$T/ghdl-env.csh"
                    fi
                else
                    echo "VHDL: libgnat-13.so (the GNAT runtime) is not on this machine: copy it to $T/gnat/lib (or set SOCRTL_GHDL_LIBS)."
                    echo "VHDL: the wheel stays installed, so VHDL starts working as soon as the file is there (check: socbuilder doctor)"
                    GNAT_ONLY=1
                    return 1
                fi
            fi
            if echo "$out" | grep -q '^libghdl'; then
                echo "VHDL: enabled ($out)"
                return 0
            fi
            echo "VHDL: installed but does not load here: $(echo "$out" | tail -1)"
            "$VPY" -m pip uninstall -y pyghdl >/dev/null 2>&1 || true
        else
            echo "VHDL: not installable on this platform (pip rejected the wheel or it could not be fetched)"
        fi
    done
    return 1
}

if [ -n "$SKIP_VHDL" ]; then
    echo "VHDL: skipped (SKIP_VHDL is set)"
elif ! install_vhdl; then
    cat <<'MSG'

VHDL support is NOT enabled on this machine (SystemVerilog is fully installed).
Run `.tools/venv/bin/socbuilder doctor` - it names what is missing and prints the fix. In short:
  * every available wheel needs a newer glibc than this host (see the lines above): copying libgnat will NOT help;
    use the container or another host for the VHDL worker only (README "VHDL", option 3 / 4).
  * libgnat-13.so missing: put it in .tools/gnat/lib (or export SOCRTL_GHDL_LIBS=<folder>); no root, no re-install needed.
  * glibc too old: run only the VHDL worker in a container or on another host (SOCRTL_GHDL_WORKER_CMD, see README "VHDL"),
    or compile VHDL projects on a newer machine and copy design.db, or re-run with PYGHDL_WHEEL=<wheel that loads here>.
MSG
fi

# ------------------------------------------------------------------------------------------------------- tests
if [ -z "$SKIP_TESTS" ]; then
    "$T/venv/bin/pytest" -q
fi
