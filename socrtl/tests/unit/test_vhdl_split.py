"""Split a VHDL instance input into bit ranges with their own sources."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

LEAF = """library ieee; use ieee.std_logic_1164.all;
entity leaf is port (d : in std_logic_vector(15 downto 0); q : out std_logic_vector(15 downto 0)); end entity;
architecture rtl of leaf is begin q <= d; end architecture;
"""
TOP = """library ieee; use ieee.std_logic_1164.all;
entity etop is port (a, b : in std_logic_vector(15 downto 0); y : out std_logic_vector(15 downto 0)); end entity;
architecture rtl of etop is begin
  u_leaf : entity work.leaf port map (d => a, q => y);
end architecture;
"""
PROJECT = """schema_version: "1.0"
project: {name: s, top: etop}
sources:
  - {language: vhdl, files: [leaf.vhd, etop.vhd]}
compiler: {ghdl: {std: "@STD@"}}
"""


@pytest.mark.parametrize("std,expected", [("08", "VALIDATED"), ("93c", "REJECTED")])
def test_split_a_vhdl_input(tmp_path, std, expected):
    root = tmp_path / "p"
    root.mkdir()
    (root / "leaf.vhd").write_text(LEAF, encoding="utf-8")
    (root / "etop.vhd").write_text(TOP, encoding="utf-8")
    (root / "project.yaml").write_text(PROJECT.replace("@STD@", std), encoding="utf-8")
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    client = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    op = {"operation": "reconnect", "source": "{8=etop.b[15:8], 8=etop.a[7:0]}", "destination": "etop.u_leaf.d"}
    plan = client.post("/api/edit/plan", json={"operations": [op]}).json()
    assert plan["status"] == expected, plan
    if expected == "VALIDATED":
        assert "d => b(15 downto 8) & a(7 downto 0)" in plan["patch"]
    else:
        assert any("VHDL-2008" in x["detail"] for x in plan["preconditions"] if not x["ok"])