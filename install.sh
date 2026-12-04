#!/bin/bash
# Creates HDL_BOX/.tools/venv, installs socrtl ([dev,api] + the pure-python VHDL helpers) and, if it can, the GHDL
# Python bindings (pyGHDL / libghdl) that VHDL support needs.
#
#   bash install.sh                          # SystemVerilog always; VHDL when a pyghdl wheel loads on this machine
#   SKIP_VHDL=1 bash install.sh              # SystemVerilog only
#   PYGHDL_WHEEL=/path/or/url.whl bash install.sh    # your own pyghdl wheel (offline / custom build)
#   SKIP_TESTS=1 bash install.sh             # do not run the test-suite at the end
#   LIBGNAT_DIR=/dir/with/libgnat-13.so bash install.sh   # where the GNAT runtime lives (see below)
#
# VHDL: GHDL's newest wheels (manylinux_2_38) need glibc >= 2.38. On an older host (RHEL/Alma 8 has 2.28) the script
# tries the older releases, whose wheels carry the plain linux_x86_64 tag, and KEEPS one only if libghdl really loads
# (`from pyGHDL import libghdl`). If none loads, VHDL stays disabled with a clear message; nothing else is affected
# (a VHDL project then fails with "frontend 'ghdl' unavailable", never silently).
#
# libghdl is written in Ada and needs the GNAT runtime shared library `libgnat-13.so` (the wheels do not bundle it).
# The script looks for it in $LIBGNAT_DIR, $T/gnat/lib, the loader cache and the usual GCC / module locations; when it finds
# one it records the directory in $T/ghdl-env.sh, which activate.sh / activate.csh load (LD_LIBRARY_PATH), so the compile
# worker finds it too. Without such a file, ask your admin for the package that ships libgnat-13.so (a "libgnat-13" /
# "gcc-gnat" / GCC 13 toolset package) or drop the file into $T/gnat/lib.
set -e
R=/design03/rcarx5h2_usr3_vf/GPU/B/0/1/2/3/4/5/6/DISK/baophan/Daily_work/02_Design/HDL_BOX
T=$R/.tools
PY=python3.13          # or the full path that `which python3.13` printed

mkdir -p "$T"
"$PY" -m venv "$T/venv"
"$T/venv/bin/pip" install --upgrade pip
cd "$R"
"$T/venv/bin/pip" install -e ".[dev,api,vhdl]"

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

loads_ghdl() { "$VPY" -c "from pyGHDL import libghdl; print('libghdl', libghdl.ghdlVersion())" 2>&1; }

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
                    echo "VHDL: libgnat-13.so (the GNAT runtime) is not on this machine: set LIBGNAT_DIR or copy it to $T/gnat/lib"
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
If the message above says libgnat-13.so is missing: find it (find / -name 'libgnat*' 2>/dev/null), or ask for the package that
ships it, put it in .tools/gnat/lib (or set LIBGNAT_DIR) and re-run. Otherwise: compile VHDL projects on a newer machine and
copy the design.db here, or run the compile step in a container, or re-run with PYGHDL_WHEEL=<wheel that loads here>.
MSG
fi

# ------------------------------------------------------------------------------------------------------- tests
if [ -z "$SKIP_TESTS" ]; then
    "$T/venv/bin/pytest" -q
fi
