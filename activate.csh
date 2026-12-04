# Usage (csh or tcsh):  source activate.csh   or   source /full/path/to/HDL_BOX/activate.csh
# This file deliberately contains no quote characters and no backticks except two readlink calls.

set _hf = ( $_ )
if ( $#_hf < 2 ) then
    echo activate.csh: this file must be SOURCED, for example: source /full/path/to/HDL_BOX/activate.csh
    unset _hf
    exit 1
endif

set _hs = $_hf[2]
set _hd = $_hs:h
if ( $_hd == $_hs ) set _hd = .
set _hr = `readlink -f $_hd`
set _hv = $_hr/.tools/venv

if ( ! -f $_hv/bin/activate.csh ) then
    echo activate.csh: no virtualenv at $_hv - run: bash install.sh
    unset _hf _hs _hd _hr _hv
    exit 1
endif

source $_hv/bin/activate.csh
setenv HDLBOX_ROOT $_hr
if ( -f $_hr/.tools/ghdl-env.csh ) source $_hr/.tools/ghdl-env.csh
set path = ( $HDLBOX_ROOT/bin $path )
alias socrtl python -m socrtl.apps.cli.main
alias socbuilder python -m socrtl.apps.cli.main
rehash

echo socbuilder ready, repo: $HDLBOX_ROOT
python -m socrtl.apps.cli.main --version
echo database: ./.socrtl/design.db in the current directory, unless --db or SOCBUILDER_DB is given

unset _hf _hs _hd _hr _hv
