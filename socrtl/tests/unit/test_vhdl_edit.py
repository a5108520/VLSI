"""Semantic edits of VHDL (port clause, signals, port maps), validated by re-compiling.

Anchored on GHDL's locations / tokens; what stays unsupported is refused with the reason."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.frontends.ghdl import GhdlFrontend
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
pytestmark = pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")


@pytest.fixture
def vh(design, tmp_path):
    def make(name="vhdl_edit", edit=None):
        root = design(name)
        if edit:
            edit(root)
        db = tmp_path / f"w_{root.name}" / "design.db"
        db.parent.mkdir()
        with SnapshotStore(db) as st:
            CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / f"chg_{root.name}"))
        return root, c
    return make


def plan(c, *ops):
    return c.post("/api/edit/plan", json={"operations": list(ops)}).json()


def why(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def result(root, p, rel):
    """The file text after the plan's edits (applied here in memory: last offset first; at one offset, in plan order)."""
    data = (root / rel).read_bytes()
    mine = [(n, e) for n, e in enumerate(p["edits"]) if e["file"] == rel]
    for _, e in sorted(mine, key=lambda x: (x[1]["start_byte"], x[0]), reverse=True):
        data = data[:e["start_byte"]] + e["replacement"].encode() + data[e["end_byte"]:]
    return data.decode()


def ok(p):
    assert p["status"] == "VALIDATED", (why(p), [s for s in (p.get("validation") or {}).get("stages", []) if s["status"] == "FAIL"])
    return p


def test_add_ports_follow_the_layout_and_the_context_clause(vh):
    root, c = vh()
    p = ok(plan(c, {"operation": "add_port", "module": "leaf", "name": "o2", "direction": "output", "width": 2}))
    txt = result(root, p, "rtl/leaf.vhd")
    assert "    q      : out std_logic_vector(W-1 downto 0);  -- registered\n    o2 : out std_logic_vector(1 downto 0)\n  );" in txt
    # no port clause yet + std_logic not visible: the clause after `is`, `library ieee; use ...` before the entity
    p = ok(plan(c, {"operation": "add_port", "module": "stub", "name": "en", "direction": "input"},
                {"operation": "add_port", "module": "Stub", "name": "en2", "direction": "output"}))
    txt = result(root, p, "rtl/stub.vhd")
    assert txt.startswith("library ieee;\nuse ieee.std_logic_1164.all;\nentity stub is\n  port (\n"
                          "    en : in std_logic := '0';\n    en2 : out std_logic\n  );\nend entity stub;")
    p = ok(plan(c, {"operation": "add_signal", "module": "leaf", "name": "cnt", "type": "unsigned", "width": 3}))
    txt = result(root, p, "rtl/leaf.vhd")
    assert "use ieee.numeric_std.all;\nentity leaf is" in txt
    assert "  signal t1, t2 : std_logic;\n  signal cnt : unsigned(2 downto 0);\nbegin" in txt


def test_remove_port_also_removes_its_association(vh):
    root, c = vh()
    p = ok(plan(c, {"operation": "remove_port", "module": "leaf", "name": "dbg"}))
    assert "dbg" not in result(root, p, "rtl/leaf.vhd")
    assert "      d    => x,\n      q    => y\n    );" in result(root, p, "rtl/etop.vhd")
    together = plan(c, {"operation": "remove_port", "module": "leaf", "name": "e1"})
    assert together["status"] == "REJECTED" and "declared together with e2" in why(together)
    used = plan(c, {"operation": "remove_port", "module": "leaf", "name": "a"})
    assert used["status"] == "REJECTED" and "still used by 1 reference(s): rtl/leaf.vhd:27" in why(used)


def test_signals_remove_one_of_a_list_and_rename_every_use(vh):
    root, c = vh()
    p = ok(plan(c, {"operation": "remove_signal", "module": "leaf", "name": "t2"}))
    assert "  signal t1 : std_logic;\n" in result(root, p, "rtl/leaf.vhd")
    p = ok(plan(c, {"operation": "rename_local_signal", "module": "leaf", "old_name": "R", "new_name": "reg_q"}))
    txt = result(root, p, "rtl/leaf.vhd")
    assert "signal reg_q      :" in txt and "reg_q <= d;" in txt and "q  <= reg_q;" in txt and " r " not in txt
    bad = plan(c, {"operation": "add_signal", "module": "leaf", "name": "signal"})
    assert bad["status"] == "REJECTED" and "reserved" in why(bad)
    dup = plan(c, {"operation": "add_signal", "module": "leaf", "name": "T1"})
    assert dup["status"] == "REJECTED" and "ignore case" in why(dup)


def test_port_map_connect_reconnect_disconnect(vh):
    root, c = vh()
    txt = result(root, ok(plan(c, {"operation": "reconnect", "destination": "etop.u_a.b", "source": "1'b0"})), "rtl/etop.vhd")
    assert "      b    => '0',\n" in txt
    txt = result(root, ok(plan(c, {"operation": "reconnect", "destination": "etop.u_a.d", "source": 'x"5"'})), "rtl/etop.vhd")
    assert '      d    => "0101",\n' in txt
    txt = result(root, ok(plan(c, {"operation": "reconnect", "destination": "etop.u_a.b", "source": "x", "bits": "3"})), "rtl/etop.vhd")
    assert "      b    => x(3),\n" in txt
    txt = result(root, ok(plan(c, {"operation": "disconnect", "port": "etop.u_a.en_i"})), "rtl/etop.vhd")
    assert "      en_i => open,\n" in txt
    txt = result(root, ok(plan(c, {"operation": "connect", "destination": "etop.u_a.e1", "source": "'1'"})), "rtl/etop.vhd")
    assert "      q    => y,\n      e1 => '1'\n    );" in txt
    txt = result(root, ok(plan(c, {"operation": "add_signal", "module": "etop", "name": "w1"},
                               {"operation": "reconnect", "destination": "etop.u_a.b", "source": "w1"})), "rtl/etop.vhd")
    assert "  signal w1 : std_logic;\nbegin" in txt and "      b    => w1,\n" in txt


def test_what_vhdl_does_not_support_is_refused(vh):
    def positional(root):
        f = root / "rtl/etop.vhd"
        f.write_text(f.read_text().replace("  u_s : entity work.stub;",
                                           "  u_s : entity work.stub;\n  u_b : entity work.leaf port map (clk, '0', '1', '0', '0', '1', x, open, open);"))

    root, c = vh(edit=positional)
    p = plan(c, {"operation": "reconnect", "destination": "etop.u_b.a", "source": "'1'"})
    assert p["status"] == "REJECTED" and "positional associations" in why(p)
    p = plan(c, {"operation": "set_parameter", "instance": "etop.u_a", "name": "W", "value": "4"})
    assert p["status"] == "REJECTED" and "VHDL entity" in why(p) and "add / remove port" in why(p)
    p = plan(c, {"operation": "add_port", "module": "leaf", "name": "r1", "direction": "input", "type": "my_rec"})
    assert p["status"] == "REJECTED" and "std_logic" in why(p)


def test_vhdl_generate_copies_are_edited_once_in_bulk(vh):
    root, c = vh("mixed_vhdl_led")
    ports = [f"vsoc.g_ch[{i}].u_tx.rst" for i in range(2)]
    one = plan(c, {"operation": "reconnect", "destination": ports[0], "source": "go"})
    assert one["status"] == "REJECTED" and "AMBIGUOUS_LOCATION" in why(one)
    p = ok(plan(c, {"operation": "bulk_connect", "source": "go", "destinations": ports, "mode": "reconnect"}))
    assert len(p["edits"]) == 1 and "rst => go, data => pld" in result(root, p, "rtl/vsoc.vhd")
    route = plan(c, {"operation": "connect", "destination": "vsoc.u_crc.d", "source": "vsoc.g_ch[0].u_tx.sh",
                     "strategy": "PROMOTE_THROUGH_PORTS"})
    assert route["status"] == "REJECTED"
