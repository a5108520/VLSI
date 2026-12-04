"""Editor semantic navigation from the compiled model: definition, references, rename support."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def env(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml"))


def find(root, rel, needle, nth=0):
    """(line, col) of the nth occurrence of ``needle`` in the file, 1-based, pointing inside it."""
    n = 0
    for i, line in enumerate((root / rel).read_text().splitlines(), 1):
        c = line.find(needle)
        while c >= 0:
            if n == nth:
                return i, c + 2
            n += 1
            c = line.find(needle, c + 1)
    raise AssertionError(needle)


def sym(c, root, rel, needle, nth=0):
    ln, col = find(root, rel, needle, nth)
    return c.get("/api/symbol", params={"rel_path": rel, "line": ln, "col": col})


def test_module_name_at_an_instantiation_goes_to_its_definition_and_lists_instantiations(env):
    root, c = env
    r = sym(c, root, "rtl/gpu_top.sv", "gpc_top u_gpc").json()
    assert r["symbol"] == {"kind": "module", "name": "gpc_top", "module": "gpc_top"}
    assert r["declaration"]["rel_path"] == "rtl/gpc_top.sv"
    assert [x["role"] for x in r["references"]] == ["instantiation"]           # one statement, four copies
    assert r["rename"]["supported"] is False and "module" in r["rename"]["reason"]


def test_signal_reference_resolves_to_its_declaration_and_all_uses(env):
    root, c = env
    r = sym(c, root, "rtl/gpu_top.sv", "payload", 1).json()                       # a use, not the declaration
    assert r["symbol"]["kind"] == "signal" and r["symbol"]["module"] == "gpu_top"
    assert r["declaration"] and r["declaration"]["rel_path"] == "rtl/gpu_top.sv"
    assert len(r["references"]) >= 1 and all(x["rel_path"] == "rtl/gpu_top.sv" for x in r["references"])
    assert r["rename"]["supported"] is True and r["rename"]["module"] == "gpu_top" and r["rename"]["name"] == "payload"
    # the declaration itself answers with the same symbol
    d = r["declaration"]
    again = c.get("/api/symbol", params={"rel_path": d["rel_path"], "line": d["line"], "col": d["col"]}).json()
    assert again["symbol"] == r["symbol"] and again["at"]["role"] == "declaration"


def test_port_is_navigable_but_not_renameable_and_connection_names_resolve_to_the_child_port(env):
    root, c = env
    r = sym(c, root, "rtl/gpu_top.sv", ".scan_en").json()                          # `.scan_en(` of an instance
    assert r["symbol"] == {"kind": "port", "name": "scan_en", "module": "gpc_top"}
    assert r["declaration"]["rel_path"] == "rtl/gpc_top.sv"
    assert any(x["role"] == "connection" for x in r["references"])
    assert any(x["rel_path"] == "rtl/gpc_top.sv" and x["role"] == "reference" for x in r["references"])
    assert r["rename"]["supported"] is False and "interface" in r["rename"]["reason"]


def test_instance_name_and_no_symbol(env):
    root, c = env
    r = sym(c, root, "rtl/soc_top.sv", "u_ddr").json()
    assert r["symbol"]["kind"] == "instance" and r["symbol"]["module"] == "soc_top" and r["rename"]["supported"] is False
    ln, _ = find(root, "rtl/soc_top.sv", "module soc_top")
    assert c.get("/api/symbol", params={"rel_path": "rtl/soc_top.sv", "line": ln, "col": 200}).status_code == 404
    assert c.get("/api/symbol", params={"rel_path": "rtl/none.sv", "line": 1, "col": 1}).status_code == 404


def test_files_endpoint_lists_the_compiled_sources(env):
    root, c = env
    r = c.get("/api/files").json()
    paths = [f["rel_path"] for f in r]
    assert paths == sorted(paths) and "rtl/soc_top.sv" in paths
    f = next(x for x in r if x["rel_path"] == "rtl/soc_top.sv")
    assert f["language"] == "systemverilog" and f["writable"] and f["size_bytes"] > 0
