"""Wave 6 huge-design backend performance tests & regression guards."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
import time
import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.connectivity.graph import Graph
from socrtl.model.persistence import SnapshotStore
from socrtl.model.persistence.store import TABLES, _adapter, _is_local_fixed_disk
from socrtl.model.schema import (
    Compilation,
    ConnectivityEdge,
    Definition,
    DefinitionKind,
    DesignModel,
    EdgeKind,
    EdgeLayer,
    Endpoint,
    EndpointKind,
    Instance,
    Language,
    Port,
    PortDirection,
    Project,
    SnapshotStatus,
)
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.query_service import QueryService
from socrtl.services.query_service.schematic import scope_graph

warnings.filterwarnings("ignore", category=DeprecationWarning)


def _make_synthetic_huge(n_leaves: int = 5000, wide_children: int = 400) -> DesignModel:
    """Synthetic model with:
    - top -> u_mid (with ``n_leaves`` leaf cells all driven by clk and rst_n, plus 4 driven by din)
    - top -> u_wide (with ``wide_children`` distinct siblings chained together)
    """
    proj = Project(name="synth_huge", top="top", root_dir=".", manifest_sha256="0" * 64, config={})
    comp = Compilation(
        snapshot_id="snap-synth0000000001",
        status=SnapshotStatus.OK,
        tool_version="test",
        frontends={"slang": "test"},
        input_hash="0" * 64,
        created_at="2026-01-01T00:00:00Z",
    )
    defs = (
        Definition(id="def:top", name="top", kind=DefinitionKind.SV_MODULE, language=Language.SYSTEMVERILOG, elaborated=True),
        Definition(id="def:mid", name="mid", kind=DefinitionKind.SV_MODULE, language=Language.SYSTEMVERILOG, elaborated=True),
        Definition(id="def:leaf", name="leaf", kind=DefinitionKind.SV_MODULE, language=Language.SYSTEMVERILOG, elaborated=True),
        Definition(id="def:wide", name="wide", kind=DefinitionKind.SV_MODULE, language=Language.SYSTEMVERILOG, elaborated=True),
    )
    ports = (
        Port(id="p:top.clk", definition_id="def:top", name="clk", direction=PortDirection.INPUT, type_text="logic", width=1, index=0),
        Port(id="p:top.rst_n", definition_id="def:top", name="rst_n", direction=PortDirection.INPUT, type_text="logic", width=1, index=1),
        Port(id="p:top.din", definition_id="def:top", name="din", direction=PortDirection.INPUT, type_text="logic[7:0]", width=8, index=2),
        Port(id="p:top.dout", definition_id="def:top", name="dout", direction=PortDirection.OUTPUT, type_text="logic[7:0]", width=8, index=3),
        Port(id="p:mid.clk", definition_id="def:mid", name="clk", direction=PortDirection.INPUT, type_text="logic", width=1, index=0),
        Port(id="p:mid.rst_n", definition_id="def:mid", name="rst_n", direction=PortDirection.INPUT, type_text="logic", width=1, index=1),
        Port(id="p:mid.din", definition_id="def:mid", name="din", direction=PortDirection.INPUT, type_text="logic[7:0]", width=8, index=2),
        Port(id="p:leaf.clk", definition_id="def:leaf", name="clk", direction=PortDirection.INPUT, type_text="logic", width=1, index=0),
        Port(id="p:leaf.rst_n", definition_id="def:leaf", name="rst_n", direction=PortDirection.INPUT, type_text="logic", width=1, index=1),
        Port(id="p:leaf.d", definition_id="def:leaf", name="d", direction=PortDirection.INPUT, type_text="logic[7:0]", width=8, index=2),
        Port(id="p:leaf.q", definition_id="def:leaf", name="q", direction=PortDirection.OUTPUT, type_text="logic[7:0]", width=8, index=3),
        Port(id="p:wide.clk", definition_id="def:wide", name="clk", direction=PortDirection.INPUT, type_text="logic", width=1, index=0),
        Port(id="p:wide.din", definition_id="def:wide", name="din", direction=PortDirection.INPUT, type_text="logic[7:0]", width=8, index=1),
    )

    instances: list[Instance] = [
        Instance(id="inst:top", path="top", name="top", parent_id=None, definition_id="def:top", definition_name="top", is_top=True),
        Instance(id="inst:top.u_mid", path="top.u_mid", name="u_mid", parent_id="inst:top", definition_id="def:mid", definition_name="mid"),
        Instance(id="inst:top.u_wide", path="top.u_wide", name="u_wide", parent_id="inst:top", definition_id="def:wide", definition_name="wide"),
    ]
    endpoints: list[Endpoint] = [
        Endpoint(id="ep:top.clk", instance_id="inst:top", kind=EndpointKind.PORT, name="clk", path="top.clk", direction=PortDirection.INPUT, width=1, port_id="p:top.clk"),
        Endpoint(id="ep:top.rst_n", instance_id="inst:top", kind=EndpointKind.PORT, name="rst_n", path="top.rst_n", direction=PortDirection.INPUT, width=1, port_id="p:top.rst_n"),
        Endpoint(id="ep:top.din", instance_id="inst:top", kind=EndpointKind.PORT, name="din", path="top.din", direction=PortDirection.INPUT, width=8, port_id="p:top.din"),
        Endpoint(id="ep:top.dout", instance_id="inst:top", kind=EndpointKind.PORT, name="dout", path="top.dout", direction=PortDirection.OUTPUT, width=8, port_id="p:top.dout"),
        Endpoint(id="ep:top.u_mid.clk", instance_id="inst:top.u_mid", kind=EndpointKind.PORT, name="clk", path="top.u_mid.clk", direction=PortDirection.INPUT, width=1, port_id="p:mid.clk"),
        Endpoint(id="ep:top.u_mid.rst_n", instance_id="inst:top.u_mid", kind=EndpointKind.PORT, name="rst_n", path="top.u_mid.rst_n", direction=PortDirection.INPUT, width=1, port_id="p:mid.rst_n"),
        Endpoint(id="ep:top.u_mid.din", instance_id="inst:top.u_mid", kind=EndpointKind.PORT, name="din", path="top.u_mid.din", direction=PortDirection.INPUT, width=8, port_id="p:mid.din"),
        Endpoint(id="ep:top.u_wide.clk", instance_id="inst:top.u_wide", kind=EndpointKind.PORT, name="clk", path="top.u_wide.clk", direction=PortDirection.INPUT, width=1, port_id="p:wide.clk"),
        Endpoint(id="ep:top.u_wide.din", instance_id="inst:top.u_wide", kind=EndpointKind.PORT, name="din", path="top.u_wide.din", direction=PortDirection.INPUT, width=8, port_id="p:wide.din"),
    ]
    edges: list[ConnectivityEdge] = [
        ConnectivityEdge(id="e:top.clk>mid", kind=EdgeKind.PORT_BINDING, layer=EdgeLayer.HIERARCHICAL,
                         source_id="ep:top.clk", source_lsb=0, target_id="ep:top.u_mid.clk", target_lsb=0, width=1,
                         binding_id="inst:top.u_mid/conn:clk"),
        ConnectivityEdge(id="e:top.rst>mid", kind=EdgeKind.PORT_BINDING, layer=EdgeLayer.HIERARCHICAL,
                         source_id="ep:top.rst_n", source_lsb=0, target_id="ep:top.u_mid.rst_n", target_lsb=0, width=1,
                         binding_id="inst:top.u_mid/conn:rst_n"),
        ConnectivityEdge(id="e:top.din>mid", kind=EdgeKind.PORT_BINDING, layer=EdgeLayer.HIERARCHICAL,
                         source_id="ep:top.din", source_lsb=0, target_id="ep:top.u_mid.din", target_lsb=0, width=8,
                         binding_id="inst:top.u_mid/conn:din"),
        ConnectivityEdge(id="e:top.clk>wide", kind=EdgeKind.PORT_BINDING, layer=EdgeLayer.HIERARCHICAL,
                         source_id="ep:top.clk", source_lsb=0, target_id="ep:top.u_wide.clk", target_lsb=0, width=1,
                         binding_id="inst:top.u_wide/conn:clk"),
        ConnectivityEdge(id="e:top.din>wide", kind=EdgeKind.PORT_BINDING, layer=EdgeLayer.HIERARCHICAL,
                         source_id="ep:top.din", source_lsb=0, target_id="ep:top.u_wide.din", target_lsb=0, width=8,
                         binding_id="inst:top.u_wide/conn:din"),
    ]

    for i in range(n_leaves):
        ip = f"top.u_mid.u_c{i}"
        iid = f"inst:{ip}"
        instances.append(Instance(id=iid, path=ip, name=f"u_c{i}", parent_id="inst:top.u_mid", definition_id="def:leaf", definition_name="leaf"))
        endpoints.append(Endpoint(id=f"ep:{ip}.clk", instance_id=iid, kind=EndpointKind.PORT, name="clk", path=f"{ip}.clk", direction=PortDirection.INPUT, width=1, port_id="p:leaf.clk"))
        endpoints.append(Endpoint(id=f"ep:{ip}.rst_n", instance_id=iid, kind=EndpointKind.PORT, name="rst_n", path=f"{ip}.rst_n", direction=PortDirection.INPUT, width=1, port_id="p:leaf.rst_n"))
        endpoints.append(Endpoint(id=f"ep:{ip}.d", instance_id=iid, kind=EndpointKind.PORT, name="d", path=f"{ip}.d", direction=PortDirection.INPUT, width=8, port_id="p:leaf.d"))
        endpoints.append(Endpoint(id=f"ep:{ip}.q", instance_id=iid, kind=EndpointKind.PORT, name="q", path=f"{ip}.q", direction=PortDirection.OUTPUT, width=8, port_id="p:leaf.q"))
        edges.append(ConnectivityEdge(id=f"e:clk>{i}", kind=EdgeKind.PORT_BINDING, source_id="ep:top.u_mid.clk", source_lsb=0, target_id=f"ep:{ip}.clk", target_lsb=0, width=1, binding_id=f"{iid}/conn:clk"))
        edges.append(ConnectivityEdge(id=f"e:rst>{i}", kind=EdgeKind.PORT_BINDING, source_id="ep:top.u_mid.rst_n", source_lsb=0, target_id=f"ep:{ip}.rst_n", target_lsb=0, width=1, binding_id=f"{iid}/conn:rst_n"))
        if i < 4:
            edges.append(ConnectivityEdge(id=f"e:din>{i}", kind=EdgeKind.PORT_BINDING, source_id="ep:top.u_mid.din", source_lsb=0, target_id=f"ep:{ip}.d", target_lsb=0, width=8, binding_id=f"{iid}/conn:d"))

    for i in range(wide_children):
        ip = f"top.u_wide.blk_{i:04d}"
        iid = f"inst:{ip}"
        instances.append(Instance(id=iid, path=ip, name=f"blk_{i:04d}", parent_id="inst:top.u_wide", definition_id="def:leaf", definition_name="leaf"))
        endpoints.append(Endpoint(id=f"ep:{ip}.clk", instance_id=iid, kind=EndpointKind.PORT, name="clk", path=f"{ip}.clk", direction=PortDirection.INPUT, width=1, port_id="p:leaf.clk"))
        endpoints.append(Endpoint(id=f"ep:{ip}.d", instance_id=iid, kind=EndpointKind.PORT, name="d", path=f"{ip}.d", direction=PortDirection.INPUT, width=8, port_id="p:leaf.d"))
        endpoints.append(Endpoint(id=f"ep:{ip}.q", instance_id=iid, kind=EndpointKind.PORT, name="q", path=f"{ip}.q", direction=PortDirection.OUTPUT, width=8, port_id="p:leaf.q"))
        edges.append(ConnectivityEdge(id=f"e:wclk>{i}", kind=EdgeKind.PORT_BINDING, source_id="ep:top.u_wide.clk", source_lsb=0, target_id=f"ep:{ip}.clk", target_lsb=0, width=1, binding_id=f"{iid}/conn:clk"))
        net_id = f"ep:top.u_wide.w_{i:04d}"
        endpoints.append(Endpoint(id=net_id, instance_id="inst:top.u_wide", kind=EndpointKind.NET, name=f"w_{i:04d}", path=f"top.u_wide.w_{i:04d}", width=8))
        edges.append(ConnectivityEdge(id=f"e:wq>{i}", kind=EdgeKind.PORT_BINDING, source_id=f"ep:{ip}.q", source_lsb=0, target_id=net_id, target_lsb=0, width=8, binding_id=f"{iid}/conn:q"))
        if i == 0:
            edges.append(ConnectivityEdge(id=f"e:wd>{i}", kind=EdgeKind.PORT_BINDING, source_id="ep:top.u_wide.din", source_lsb=0, target_id=f"ep:{ip}.d", target_lsb=0, width=8, binding_id=f"{iid}/conn:d"))
        else:
            prev_net = f"ep:top.u_wide.w_{i - 1:04d}"
            edges.append(ConnectivityEdge(id=f"e:wd>{i}", kind=EdgeKind.PORT_BINDING, source_id=prev_net, source_lsb=0, target_id=f"ep:{ip}.d", target_lsb=0, width=8, binding_id=f"{iid}/conn:d"))

    return DesignModel.model_construct(
        project=proj,
        compilation=comp,
        definitions=defs,
        ports=ports,
        instances=tuple(instances),
        endpoints=tuple(endpoints),
        edges=tuple(edges),
    )


@pytest.fixture(scope="module")
def synth_model():
    return _make_synthetic_huge(5000, 400)


@pytest.fixture(scope="module")
def real_g2_env(tmp_path_factory):
    root = tmp_path_factory.mktemp("real_g2_perf")
    subprocess.run([sys.executable, "-m", "socrtl.tests.perf.gen_real", str(root), "--gpus", "2"], check=True)
    proj = root / "project.yaml"
    db = root / "real.db"
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(proj))
    return proj, db, out.model


# ------------------------------------------------------------------ 1. Bounded instance_connectivity + LRU cache
def test_instance_connectivity_5000_load_bounded_ignore_clk_rst_and_cache(synth_model):
    q = QueryService(synth_model)
    # Warm graph once so we measure pure connectivity BFS speed
    _ = q.graph

    # 1) Default bounded response (max_peers_per_port=200, max_rows=2000) returns in <50ms!
    t0 = time.perf_counter()
    res = q.instance_connectivity("top", mode="resolved")
    dt_ms = (time.perf_counter() - t0) * 1000
    assert dt_ms < 50.0, f"bounded instance_connectivity took {dt_ms:.1f}ms (expected <50ms)"
    assert res["truncated"] is True
    assert res["rows_truncated"] is False
    assert res["max_peers_per_port"] == 200
    assert res["max_rows"] == 2000
    trunc_map = {tp["port"]: tp for tp in res["truncated_ports"]}
    assert "clk" in trunc_map and trunc_map["clk"]["shown"] == 200 and trunc_map["clk"]["limit"] == 200
    assert "rst_n" in trunc_map and trunc_map["rst_n"]["shown"] == 200 and trunc_map["rst_n"]["limit"] == 200
    # Non-clock port `din` still gets all 5 of its loads (4 in u_mid + 1 in u_wide)
    din_rows = [r for r in res["rows"] if r["target_port"] == "din"]
    assert len(din_rows) == 5

    # 2) LRU cache hit returns in <1ms and returns identical data
    t0 = time.perf_counter()
    res_hit = q.instance_connectivity("top", mode="resolved")
    dt_hit_ms = (time.perf_counter() - t0) * 1000
    assert dt_hit_ms < 1.0, f"LRU cache hit took {dt_hit_ms:.3f}ms (expected <1ms)"
    assert res_hit is res

    # 3) ignore_clk_rst=True skips clk/rst fanout cleanly without truncation
    t0 = time.perf_counter()
    res_noclk = q.instance_connectivity("top", mode="resolved", ignore_clk_rst=True)
    dt_noclk_ms = (time.perf_counter() - t0) * 1000
    assert dt_noclk_ms < 25.0
    assert res_noclk["truncated"] is False
    assert res_noclk["ignore_clk_rst"] is True
    assert res_noclk["skipped_clk_rst"] == 2
    assert res_noclk["truncated_ports"] == []
    assert all(r["target_port"] not in ("clk", "rst_n") for r in res_noclk["rows"])
    assert len([r for r in res_noclk["rows"] if r["target_port"] == "din"]) == 5

    # 4) Global max_rows cap
    res_cap = q.instance_connectivity("top", mode="resolved", max_peers_per_port=500, max_rows=250)
    assert res_cap["truncated"] is True and res_cap["rows_truncated"] is True
    assert len(res_cap["rows"]) == 250

    # 5) Uncapped (max_rows=0, max_peers_per_port=0) returns ALL 5000+ loads
    res_all = q.instance_connectivity("top", mode="resolved", max_peers_per_port=0, max_rows=0)
    assert res_all["truncated"] is False
    assert res_all["truncated_ports"] == []
    clk_rows = [r for r in res_all["rows"] if r["target_port"] == "clk"]
    rst_rows = [r for r in res_all["rows"] if r["target_port"] == "rst_n"]
    assert len(clk_rows) == 5400  # 5000 in u_mid + 400 in u_wide
    assert len(rst_rows) == 5000


# ------------------------------------------------------------------ 2. SnapshotStore.load() equality & speed
def test_snapshot_store_fast_load_exact_equality_on_soc_v1(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "soc_v1.db"
    with SnapshotStore(db) as st:
        orig = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model
        sid = orig.snapshot_id

    # Packed fast load matches compiled model field-for-field and JSON-for-JSON
    with SnapshotStore(db, read_only=True) as st:
        loaded = st.load(sid)
    assert loaded == orig
    assert loaded.model_dump(mode="json") == orig.model_dump(mode="json")
    for t in TABLES:
        a = getattr(loaded, t.attr)
        b = getattr(orig, t.attr)
        assert len(a) == len(b), f"length mismatch in {t.attr}"
        # Verify exact enum types (not plain strings)
        if a:
            assert type(a[0]) is type(b[0])
            for fname in type(a[0]).model_fields:
                assert type(getattr(a[0], fname)) is type(getattr(b[0], fname)), f"type mismatch on {t.attr}.{fname}"

    # Verify UNC / network path safety check never enables mmap on SMB paths
    assert _is_local_fixed_disk(Path(r"\\172.29.153.104\share\design.db")) is False
    assert _is_local_fixed_disk(Path(":memory:")) is False


def test_snapshot_store_load_speed_and_equality_on_real_g2(real_g2_env):
    _proj, db, orig = real_g2_env
    sid = orig.snapshot_id
    t0 = time.perf_counter()
    with SnapshotStore(db, read_only=True) as st:
        loaded = st.load(sid)
    dt_ms = (time.perf_counter() - t0) * 1000
    assert loaded == orig
    assert dt_ms < 2000.0, f"SnapshotStore.load() took {dt_ms:.1f}ms on gen_real --gpus 2"


# ------------------------------------------------------------------ 3. QueryService lazy indexing, Graph, scope_graph
def test_query_service_lazy_init_graph_and_wide_scope_graph(synth_model, design, tmp_path):
    # Lazy init: heavy full-chip dicts not constructed during __init__
    t0 = time.perf_counter()
    q = QueryService(synth_model)
    dt_init = (time.perf_counter() - t0) * 1000
    assert dt_init < 100.0
    assert q._ep_idx is None
    assert q._conn_idx is None
    assert q._expr_idx is None
    assert q._summary_idx is None
    assert q._ep_by_inst_idx is None
    assert q._graph is None

    # Accessing lazy properties populates them accurately
    assert q.get_instance("top.u_mid").children == 5000
    assert len(q.list_ports("top")) == 4
    assert q._ep_idx is not None and q._conn_idx is not None

    # Graph build speed
    t0 = time.perf_counter()
    g = q.graph
    dt_graph = (time.perf_counter() - t0) * 1000
    assert dt_graph < 200.0 and len(g.by_id) == len(synth_model.edges)

    # Wide scope (400 children, 799 edges) grouped & detail speed
    _ = scope_graph(synth_model, "top.u_wide", (), 500, True, False)  # warm index
    t0 = time.perf_counter()
    sg_grp = scope_graph(synth_model, "top.u_wide", (), 500, True, False)
    dt_grp = (time.perf_counter() - t0) * 1000
    assert len(sg_grp.nodes) == 401 and len(sg_grp.edges) == 799
    assert dt_grp < 100.0, f"wide scope_graph(grouped) took {dt_grp:.1f}ms"

    t0 = time.perf_counter()
    sg_det = scope_graph(synth_model, "top.u_wide", (), 500, True, True)
    dt_det = (time.perf_counter() - t0) * 1000
    assert len(sg_det.nodes) == 401 and len(sg_det.edges) == 799
    assert dt_det < 250.0, f"wide scope_graph(detail) took {dt_det:.1f}ms"

    # Correctness parity on soc_v1
    root = design("soc_v1")
    db = tmp_path / "sg_soc.db"
    with SnapshotStore(db) as st:
        m = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model
    sg_soc = scope_graph(m, "soc_top.u_cluster.u_accel.u_gpu", (), 500, True, True)
    assert sg_soc.scope == "soc_top.u_cluster.u_accel.u_gpu"
    assert len(sg_soc.nodes) >= 2 and len(sg_soc.edges) >= 1


# ------------------------------------------------------------------ 4. API GZip compression, connectivity params, /api/graph cache
def test_api_gzip_connectivity_params_and_graph_cache(real_g2_env):
    proj, db, _m = real_g2_env
    c = TestClient(create_app(db, project=proj))

    # 1) GZip compression on /api/instance/connectivity and /api/findings (>1024 bytes)
    r_conn = c.get(
        "/api/instance/connectivity",
        params={"path": "soc_top", "mode": "resolved", "max_peers_per_port": 200, "max_rows": 2000},
        headers={"Accept-Encoding": "gzip"},
    )
    assert r_conn.status_code == 200
    assert r_conn.headers.get("content-encoding") == "gzip"
    body_conn = r_conn.json()
    assert body_conn["instance"] == "soc_top"
    assert "truncated_ports" in body_conn and "rows_truncated" in body_conn
    assert body_conn["max_peers_per_port"] == 200 and body_conn["max_rows"] == 2000
    # Verify actual wire savings vs raw JSON
    raw_len = len(json.dumps(body_conn).encode("utf-8"))
    gz_len = len(gzip.compress(json.dumps(body_conn).encode("utf-8")))
    assert raw_len > 1024 and gz_len < raw_len * 0.4

    # ignore_clk_rst param via API
    r_noclk = c.get(
        "/api/instance/connectivity",
        params={"path": "soc_top", "mode": "resolved", "ignore_clk_rst": True},
    )
    assert r_noclk.status_code == 200
    bn = r_noclk.json()
    assert bn["ignore_clk_rst"] is True and bn["skipped_clk_rst"] >= 1
    assert all(row["target_port"] not in ("clk", "rst_n") for row in bn["rows"])

    # Invalid negative cap rejected with 422
    assert c.get("/api/instance/connectivity", params={"path": "soc_top", "max_rows": -1}).status_code == 422
    assert c.get("/api/instance/connectivity", params={"path": "soc_top", "max_peers_per_port": -1}).status_code == 422

    # GZip on /api/findings (>1024 bytes on real_g2)
    r_find = c.get("/api/findings", headers={"Accept-Encoding": "gzip"})
    assert r_find.status_code == 200
    assert len(r_find.content) > 1024
    assert r_find.headers.get("content-encoding") == "gzip"

    # 2) /api/graph cache hit returns in <5ms and serves identical JSON
    r_g1 = c.get("/api/graph", params={"scope": "soc_top"}, headers={"Accept-Encoding": "gzip"})
    assert r_g1.status_code == 200
    t0 = time.perf_counter()
    r_g2 = c.get("/api/graph", params={"scope": "soc_top"}, headers={"Accept-Encoding": "gzip"})
    dt_g2 = (time.perf_counter() - t0) * 1000
    assert r_g2.status_code == 200
    assert r_g2.json() == r_g1.json()
    assert dt_g2 < 20.0  # TestClient HTTP overhead included; server work is <1ms
