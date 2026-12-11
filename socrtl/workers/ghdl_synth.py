"""VHDL -> Verilog netlist with GHDL's synthesizer (inside libghdl), for the equivalence check.

    python -m socrtl.workers.ghdl_synth OUT.v [ghdl synth arguments...]

The arguments are those of ``ghdl --synth``: options (``--std=08``, ``-fsynopsys``, ``-gW=8``), ``--work=LIB`` followed by
that library's files (in analysis order), then ``-e TOP``. The netlist is written to OUT.v (GHDL's own Verilog writer:
signal names kept, ``(* src *)`` attributes). Exit 0 = written; 1 = GHDL refused (its messages are on stderr); 2 = usage.
Run in its own process (like the VHDL compile worker): a libghdl crash cannot take SoC Builder down.
"""

from __future__ import annotations

import ctypes
import os
import sys


def _flush_c() -> None:
    try:
        (ctypes.CDLL("msvcrt") if sys.platform == "win32" else ctypes.CDLL(None)).fflush(None)
    except OSError:
        pass


def main(argv: list[str]) -> int:
    if len(argv) < 3 or "-e" not in argv[1:]:
        print("usage: python -m socrtl.workers.ghdl_synth OUT.v [options] [--work=LIB files...] -e TOP", file=sys.stderr)
        return 2
    out, args = argv[0], argv[1:]
    from pyGHDL import libghdl

    lib = libghdl.libghdl
    c_args = (ctypes.c_char_p * len(args))(*[a.encode() for a in args])
    synth = lib.ghdlsynth__ghdl_synth
    synth.restype = ctypes.c_uint32
    synth.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
    disp = lib.netlists__disp_verilog__disp_verilog
    disp.restype = None
    disp.argtypes = [ctypes.c_uint32, ctypes.c_uint8]
    sys.stdout.flush()
    module = synth(1, len(args), c_args)
    if not module:
        print("GHDL synthesis failed (see the messages above)", file=sys.stderr)
        return 1
    # the writer prints on the C stdout: point file descriptor 1 at OUT.v while it runs
    sys.stdout.flush()
    _flush_c()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    saved = os.dup(1)
    try:
        os.dup2(fd, 1)
        disp(module, 1)
        _flush_c()
    finally:
        os.dup2(saved, 1)
        os.close(fd)
        os.close(saved)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
