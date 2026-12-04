#!/bin/bash
# Usage (bash):  source activate.sh
# Activates the socrtl virtualenv created by install.sh (HDL_BOX/.tools/venv).
# csh/tcsh users: source activate.csh

_HDLBOX_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_HDLBOX_VENV="$_HDLBOX_ROOT/.tools/venv"

if [ ! -f "$_HDLBOX_VENV/bin/activate" ]; then
    echo "activate.sh: no virtualenv at $_HDLBOX_VENV - run 'bash install.sh' first" >&2
    return 1 2>/dev/null || exit 1
fi

# shellcheck disable=SC1091
source "$_HDLBOX_VENV/bin/activate"
export HDLBOX_ROOT="$_HDLBOX_ROOT"

# Database: by default each workspace keeps its own at ./.socrtl/design.db (the current directory).
# Override with --db FILE, or export SOCBUILDER_DB=FILE before/after sourcing.
# NOTE: SQLite locking is unreliable on NFS/SMB; if you see "database is locked" or corruption, point
# SOCBUILDER_DB at a local disk (e.g. /tmp/$USER/design.db).

# GNAT runtime for VHDL (written by install.sh when it found libgnat-13.so)
[ -f "$_HDLBOX_ROOT/.tools/ghdl-env.sh" ] && source "$_HDLBOX_ROOT/.tools/ghdl-env.sh"

# Launcher folder on PATH too, so socbuilder also works from scripts and sub-shells.
export PATH="$HDLBOX_ROOT/bin:$PATH"

# The venv's `socrtl` launcher can fail with "Permission denied" (e.g. noexec mount).
# Running through the interpreter always works, so make `socrtl` an alias for it.
alias socrtl='python -m socrtl.apps.cli.main'
alias socbuilder='python -m socrtl.apps.cli.main'

echo "socrtl ready: $(python -m socrtl.apps.cli.main --version)  (repo: $HDLBOX_ROOT, database: ${SOCBUILDER_DB:-./.socrtl/design.db in the current directory})"
echo "example: socbuilder compile \$HDLBOX_ROOT/socrtl/tests/regression_designs/soc_v1/project.yaml"

unset _HDLBOX_ROOT _HDLBOX_VENV
