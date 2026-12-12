"""e2e: the desktop app's server with NO project open (what `socbuilder app` starts), on 127.0.0.1:PORT.

usage: python app_server.py PORT SCRATCH_DIR
SCRATCH_DIR is wiped and gets: home/ (SOCBUILDER_APP_HOME), demo/showcase_soc (SOCBUILDER_DEMO), soc_v1/ (a project to
open), bad/project.yaml (a project that fails to load) and bbt/ (missing RTL: the black-box prompt).
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

port, scratch = int(sys.argv[1]), Path(sys.argv[2])
designs = Path(__file__).resolve().parents[2] / "socrtl" / "tests" / "regression_designs"
shutil.rmtree(scratch, ignore_errors=True)
skip = shutil.ignore_patterns(".socrtl", "__pycache__", "logs")
shutil.copytree(designs / "showcase_soc", scratch / "demo" / "showcase_soc", ignore=skip)
shutil.copytree(designs / "soc_v1", scratch / "soc_v1", ignore=skip)
(scratch / "bad").mkdir(parents=True)
(scratch / "bad" / "project.yaml").write_text(
    "schema_version: '1.0'\nproject: {name: bad, top: t}\nsources:\n  - langauge: systemverilog\n    files: [x.sv]\n",   # typo: invalid
    encoding="utf-8")
# missing RTL: a listed file that does not exist and two undefined modules (the black-box prompt)
(scratch / "bbt" / "rtl").mkdir(parents=True)
(scratch / "bbt" / "rtl" / "top.sv").write_text(
    "module top(input logic clk, input logic [7:0] a, output logic [3:0] y);\n  logic [3:0] w;\n"
    "  ip_missing u_ip (.clk(clk), .din(a), .dout(w));\n  ip_pos u_pos (clk, a[3:0]);\n  assign y = w;\nendmodule\n",
    encoding="utf-8")
(scratch / "bbt" / "project.yaml").write_text(
    "schema_version: '1.0'\nproject: {name: bbt, top: top}\nsources:\n  - language: systemverilog\n"
    "    files: [rtl/top.sv, rtl/gone.sv]\n", encoding="utf-8")
# VHDL-93 case statement GHDL rejects (option 1 / option 2 prompt)
(scratch / "cps").mkdir(parents=True)
(scratch / "cps" / "t.vhd").write_text(
    "library ieee; use ieee.std_logic_1164.all;\npackage p is function f(e : std_logic_vector) return std_logic; end p;\n"
    "package body p is\n  function f(e : std_logic_vector) return std_logic is\n  begin\n    case e(6 downto 0) is\n"
    "      when \"0000000\" => return '1';\n      when others => return '0';\n    end case;\n  end f;\nend p;\n"
    "library ieee; use ieee.std_logic_1164.all; use work.p.all;\n"
    "entity t is port (a : in std_logic_vector(15 downto 0); y : out std_logic); end t;\n"
    "architecture rtl of t is begin y <= f(a); end rtl;\n", encoding="utf-8")
(scratch / "cps" / "project.yaml").write_text(
    "schema_version: '1.0'\nproject: {name: cps, top: t}\ncompiler: {ghdl: {std: '93c'}}\n"
    "sources:\n  - {language: vhdl, files: [t.vhd]}\n", encoding="utf-8")
os.environ["SOCBUILDER_APP_HOME"] = str(scratch / "home")
os.environ["SOCBUILDER_DEMO"] = str(scratch / "demo" / "showcase_soc" / "project.yaml")

import uvicorn  # noqa: E402

from socrtl.apps.api import create_app  # noqa: E402

uvicorn.run(create_app(None, None, None, None, app_mode=True), host="127.0.0.1", port=port, log_level="warning")
