"""IO Studio: .io format, rules, generation, compare, connectivity, validation, export, IO recipes."""

from __future__ import annotations

from pathlib import Path

import pytest

from socrtl.iostudio import iofile as F
from socrtl.iostudio import rules as R
from socrtl.iostudio import studio as S
from socrtl.services import io_service as IO

EXAMPLES = Path(S.__file__).parent / "examples"
GPC = [f"soc_top.u_cluster.u_accel.u_gpu.g_gpc[{i}].u_gpc" for i in range(4)]


@pytest.fixture
def soc(compile_design):
    root, out = compile_design("soc_v1")
    return root, out.model


def _filled(model, inst):
    st = S.generate(model, inst)
    for c in st["columns"]:
        if c not in ("ATTR", "PORT"):
            S.fill_column(st, c, "-")
    return st


# ------------------------------------------------------------------ format
def test_port_spec_keeps_what_is_written():
    for t in ("sig", "sig[0]", "sig[0:0]", "bus[145:39]", "x[0:7]"):
        assert F.PortSpec.parse(t).text() == t
    assert F.PortSpec.parse("bus[145:39]").width == 107
    assert F.PortSpec.parse("sig[3]").bits() == {3}
    with pytest.raises(F.IoFormatError):
        F.PortSpec.parse("bad name")


def test_example_io_round_trips_byte_exact_and_comments_stay():
    text = (EXAMPLES / "bus_subrange_example.io").read_text(encoding="utf-8")
    doc = F.parse(text)
    assert doc.columns[:2] == ["ATTR", "PORT"] and len(doc.records) == 2 and not doc.problems
    assert F.write(doc) == text


def test_writer_never_invents_a_value():
    with pytest.raises(F.IoFormatError, match="no value for WLEN"):
        F.new_document(["ATTR", "PORT", "WLEN"], [{"ATTR": "IN", "PORT": "a", "WLEN": ""}])


# ------------------------------------------------------------------ rules
def test_all_shipped_rulesets_load_and_unknown_keys_fail():
    names = {r["builtin"] for r in IO.available_rulesets() if "error" not in r}
    assert {"baseline.yaml", "examples/x5h_gpu_example.yaml", "examples/shura_gpu_example.yaml",
            "examples/custom_example.yaml"} <= names
    with pytest.raises(R.RuleError, match="unknown"):
        R.load_ruleset({"ruleset": {"id": "x", "version": "1"}, "rules": [{"id": "a", "column": "WLEN", "bogus": 1,
                                                                             "action": {"allowed": ["-"]}}]})


def test_same_level_disagreement_is_a_conflict_and_higher_level_wins(soc):
    _, m = soc
    rs = [{"builtin": "baseline.yaml"},
          {"inline": {"ruleset": {"id": "p", "version": "1", "level": "project"},
                      "rules": [{"id": "a", "column": "WLEN", "action": {"set_if_empty": "1"}},
                                {"id": "b", "column": "WLEN", "action": {"set_if_empty": "2"}},
                                {"id": "c", "column": "WLOAD", "action": {"set_if_empty": "3"}}]}},
          {"inline": {"ruleset": {"id": "m", "version": "1", "level": "module"},
                      "rules": [{"id": "d", "column": "WLOAD", "action": {"set_if_empty": "4"}}]}}]
    st = S.generate(m, GPC[:1], rs)
    row = st["rows"][0]
    assert row["cells"]["WLEN"]["status"] == "conflict" and len(row["cells"]["WLEN"]["candidates"]) == 2
    assert row["cells"]["WLOAD"]["value"] == "4" and row["cells"]["WLOAD"]["rule"] == "m:d"


# ------------------------------------------------------------------ generate / edit / export
def test_generate_keeps_bus_ranges_and_guesses_nothing(soc):
    _, m = soc
    st = S.generate(m, GPC[:1])
    ports = [r["port"] for r in st["rows"]]
    assert ports == ["clk", "rst_n", "scan_en", "scan_mode_i", "data_i[7:0]", "hdr_i[15:0]", "mask_i[7:0]", "en_i", "done_o"]
    attr = {r["port"]: r["cells"]["ATTR"]["value"] for r in st["rows"]}
    assert attr["clk"] == "INCLK" and attr["done_o"] == "OUT"     # a clock input is INCLK
    assert all(r["cells"]["CLOCK"]["status"] == "unresolved" for r in st["rows"])     # never guessed from a name
    with pytest.raises(S.StudioError, match="no value"):
        S.export_text(st)                                                           # no implicit '-'
    assert S.fill_column(st, "CLOCK", "-") == len(ports)


def test_instance_columns_get_unique_suffixes_and_aliases(soc):
    _, m = soc
    st = S.generate(m, GPC)
    assert "NET_g_gpc_0_u_gpc" in st["columns"] and "NET" not in st["columns"]
    S.set_suffix(st, GPC[0], "gpc0")
    assert "NET_gpc0" in st["columns"]
    with pytest.raises(S.StudioError, match="already used"):
        S.set_suffix(st, GPC[1], "gpc0")
    with pytest.raises(S.StudioError, match="one module"):
        S.generate(m, [GPC[0], "soc_top.u_cpu"])


def test_loaded_file_round_trips_and_an_edit_changes_only_its_line(soc):
    _, m = soc
    text = S.export_text(_filled(m, GPC[:1])).replace("# gpc_top.io", "# my comment\n# gpc_top.io")
    st = S.load_io(m, GPC[:1], text, "gpc_top.io")
    assert S.export_text(st) == text
    S.set_cell(st, "hdr_i[15:0]", "WLEN", "3")
    out = S.export_text(st)
    diff = [(a, b) for a, b in zip(text.splitlines(), out.splitlines()) if a != b]
    assert len(diff) == 1 and "hdr_i[15:0]" in diff[0][1] and out.splitlines()[0] == "# my comment"
    with pytest.raises(S.StudioError, match="space"):
        S.set_cell(st, "en_i", "WLEN", "a b")


def test_sync_new_ports_never_hides_a_port_added_after_the_state(soc):
    _, m = soc
    st = _filled(m, GPC[:1])
    st["rows"].remove(next(r for r in st["rows"] if r["port"] == "en_i"))     # the state predates en_i
    assert [p["name"] for p in S.missing_ports(m, st)] == ["en_i"]
    assert S.sync_new_ports(m, st) == ["en_i"]
    row = next(r for r in st["rows"] if r["port"] == "en_i")
    assert row["new_in_rtl"] and row["in_rtl"] and row["cells"]["PORT"]["value"] == "en_i"
    assert S.sync_new_ports(m, st) == [] and S.missing_ports(m, st) == []     # once, never duplicated
    col = next(c for c in st["columns"] if c not in ("ATTR", "PORT"))
    S.set_cell(st, "en_i", col, "-")
    assert "new_in_rtl" not in next(r for r in st["rows"] if r["port"] == "en_i")   # edited: reviewed

def test_compare_reports_added_removed_rename_range_direction(soc):
    _, m = soc
    text = S.export_text(_filled(m, GPC[:1]))
    lines = text.splitlines()
    new = []
    for ln in lines:
        if ln.startswith("IN    en_i"):
            continue                                         # en_i: added (only in the RTL)
        ln = ln.replace("mask_i[7:0]", "mask_i[3:0]")       # range: bits 7:4 not described
        ln = ln.replace("hdr_i[15:0]", "hdr_x[15:0]")       # rename? hdr_i <-> hdr_x
        if ln.startswith("OUT   done_o"):
            ln = ln.replace("OUT   done_o", "IN    done_o")  # direction conflict
        new.append(ln)
    new.append(new[-1].replace("done_o", "gone_o"))          # removed (orphan)
    st = S.load_io(m, GPC[:1], "\n".join(new) + "\n", "x.io")
    d = S.compare(m, st)
    kinds = {(x["kind"], x["port"]) for x in d}
    assert ("added", "en_i") in kinds and ("removed", "gone_o") in kinds and ("removed", "hdr_x[15:0]") in kinds
    assert ("direction", "done_o") in kinds and ("range", "mask_i") in kinds
    ren = next(x for x in d if x["kind"] == "rename?")
    assert ren["port"] == "hdr_x[15:0]" and ren["to"] == "hdr_i[15:0]"
    rng = next(x for x in d if x["kind"] == "range")
    assert "7:4" in rng["message"]
    # accept: rename keeps the attributes, range follows the RTL, added gets a record
    S.resolve(m, st, ren, True)
    stale = next(x for x in d if x["kind"] == "added" and x["port"] == "hdr_i[15:0]")
    with pytest.raises(S.StudioError, match="no longer applies"):
        S.resolve(m, st, stale, True)                       # the rename already covered it
    S.resolve(m, st, rng, True)
    d = S.compare(m, st)
    S.resolve(m, st, next(x for x in d if x["kind"] == "added"), True)
    S.resolve(m, st, next(x for x in d if x["kind"] == "removed" and x["port"] == "gone_o"), True)
    left = {x["kind"] for x in S.compare(m, st)}
    assert left <= {"unchanged", "direction", "attribute"}
    v = S.validate(m, st)
    assert not v["ok"] and any("ATTR IN" in f["message"] for f in v["findings"] if f["layer"] == 2)


def test_slices_cover_bits_exactly_once(soc):
    _, m = soc
    st = S.load_io(m, GPC[:1], "!ATTR PORT\nIN data_i[7:4]\nIN data_i[4:0]\n", "x.io")
    msg = next(x["message"] for x in S.compare(m, st) if x["kind"] == "range")
    assert "described twice: 4" in msg


# ------------------------------------------------------------------ hierarchy
def test_connectivity_proposals_hinet_and_one_top_record_per_boundary(soc):
    _, m = soc
    st = S.generate(m, GPC)
    S.set_boundary(st, "soc_top.u_cluster.u_accel", "repeated")       # a real repeated parent: HI* suffixed with its name
    S.set_boundary(st, "soc_top.u_cluster", "custom")                 # after a repeated one: HIHI (no 2nd repeated needed)
    S.set_boundary(st, "soc_top", "custom")                           # beyond HIHI: TOP
    S.set_cell(st, "clk", "NET_g_gpc_1_u_gpc", "my_clk")                   # a user edit is never replaced
    res = S.propose_connectivity(m, st)
    row = {r["port"]: r for r in st["rows"]}
    c = row["scan_en"]["cells"]
    assert c["NET_g_gpc_0_u_gpc"]["value"] == "dft_in" and c["NET_g_gpc_0_u_gpc"]["status"] == "proposed"
    assert c["HINET_u_accel"]["value"] == "scan_enable" and c["HIUPTO_u_accel"]["value"] == "2"
    assert c["HIHINET_u_cluster"]["value"] == "test_mode" and "custom IO boundary" in c["HIHINET_u_cluster"]["note"]
    assert c["UPTO"]["value"] == "2" and not any(x.startswith("HINET_g_gpc") for x in st["columns"])
    assert row["data_i[7:0]"]["cells"]["UPTO"]["value"] == "1"
    assert row["clk"]["cells"]["NET_g_gpc_1_u_gpc"]["value"] == "my_clk"
    assert "connectivity suggests clk" in row["clk"]["cells"]["NET_g_gpc_1_u_gpc"]["note"]
    hs = [h for h in res["handoff"] if h["PORT"] == "clk"]
    assert len(hs) == 4 and {h["IO_BOUNDARY"] for h in hs} == {"soc_top"}
    assert hs[0]["DESTINATION_NET"] == "TBD" and hs[0]["REASON"] == "BEYOND_HIHINET"             # nothing above soc_top
    assert S.handoff_csv(st).splitlines()[0] == ",".join(S.HANDOFF_FIELDS)
    v = S.validate(m, st)
    assert v["layers"][5]["warning"] >= 4 and v["layers"][6]["unverified"] == 1


def test_clock_ports_are_inclk_and_outclk():
    rs = [R.read_ruleset(R.builtin_dir() / "baseline.yaml")]
    attr = lambda port, d: R.decide(R.candidates(rs, "ATTR", R.Facts(port=port, direction=d, width=1, msb=None, lsb=None,  # noqa: E731
                                                                     form="scalar", module="m", instance="i",
                                                                     instance_suffix="i"), {}))[0]
    for p in ("clk", "clk_i", "sys_clk", "aclk", "clk2x", "ref_clk_in", "clk_core"):
        assert attr(p, "input") == "INCLK" and attr(p, "output") == "OUTCLK", p
    for p in ("clk_en", "clk_sel", "clk_gate", "clk_req", "scan_en", "blkcnt"):
        assert attr(p, "input") == "IN" and attr(p, "output") == "OUT", p


def test_structure_rtl_parents_plus_a_virtual_repeated_level(soc):
    _, m = soc
    st = S.generate(m, GPC[:1])
    v = S.structure_view(st)
    assert v["mode"] == "rtl" and [lv["name"] for lv in v["levels"]] == ["u_gpu", "u_accel", "u_cluster", "soc_top"]
    assert v["levels"][0]["kind"] == "ordinary" and v["levels"][0]["columns"] == "NET / CONNECT / UPTO"
    lv = [dict(x) for x in S.structure(st)["levels"]]
    with pytest.raises(S.StudioError, match="every real parent"):
        S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + lv[2:]})              # a real level cannot be removed
    with pytest.raises(S.StudioError, match="needs its copies"):
        S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "repeated"}] + lv[1:]})
    with pytest.raises(S.StudioError, match="at most"):
        S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "big", "kind": "repeated",
                                                                   "copies": [f"c{i}" for i in range(600)]}] + lv[1:]})
    S.set_cell(st, "clk", "NET", "clk_mine")
    grp = lv[:1] + [{"name": "grp", "kind": "repeated", "copies": ["g0", "g1"]}] + lv[1:]
    S.set_structure(st, {"mode": "rtl", "levels": grp})
    # one target instance: NET without a suffix; the repeated parent: HI* per copy
    assert [i["suffix"] for i in st["instances"]] == ["u_gpc"] and "NET" in st["columns"]
    assert {"HINET_g0", "HINET_g1", "HICONNECT_g0", "HIUPTO_g1"} <= set(st["columns"])
    row = {r["port"]: r for r in st["rows"]}
    assert row["clk"]["cells"]["NET"]["value"] == "clk_mine"
    assert [p["columns"] for p in S.column_plan(st)] == ["NET / CONNECT / UPTO", "HINET / HICONNECT / HIUPTO"]
    S.propose_connectivity(m, st)
    c = row["scan_en"]["cells"]
    assert c["NET"]["value"] == "dft_in" and c["UPTO"]["value"] == "2"
    assert not (c.get("HINET_g0") or {}).get("value")                                 # virtual: yours to fill
    # the target itself repeated: copies of it (not in the RTL yet) -> NET_<copy>, the value goes to each copy
    S.set_structure(st, {"mode": "rtl", "levels": grp, "module_names": ["inst1", "inst2"]})
    assert [i["suffix"] for i in st["instances"]] == ["inst1", "inst2"] and "NET" not in st["columns"]
    assert row["clk"]["cells"]["NET_inst2"]["value"] == "clk_mine" and "HINET_g0" in st["columns"]
    # or more real instances of it
    S.set_structure(st, {"mode": "rtl", "levels": grp})
    S.set_real_instances(m, st, GPC[:2])
    assert [i["suffix"] for i in st["instances"]] == ["g_gpc_0_u_gpc", "g_gpc_1_u_gpc"]
    with pytest.raises(S.StudioError, match="instances of"):
        S.set_real_instances(m, st, ["soc_top.u_cpu"])
    S.set_real_instances(m, st, GPC[:1])
    # a real repeated parent with copy names: the RTL net proposed for each copy
    S.set_structure(st, {"mode": "rtl", "levels": [lv[0], {**lv[1], "kind": "repeated", "copies": ["x0", "x1"]}] + lv[2:]})
    S.propose_connectivity(m, st)
    assert row["scan_en"]["cells"]["HINET_x1"]["value"] == "scan_enable" and "emulated" in row["scan_en"]["cells"]["HINET_x1"]["note"]
    # back to the real parents only: the HI columns nobody wrote in are dropped
    S.set_structure(st, {"mode": "rtl", "levels": lv})
    assert [i["suffix"] for i in st["instances"]] == ["u_gpc"] and "NET" in st["columns"]
    assert not any(x.startswith("HI") for x in st["columns"])


def test_signal_reach_sets_upto_hiupto_dashes_and_top_records(soc):
    _, m = soc
    st = S.generate(m, GPC[:1])
    lv = [dict(x) for x in S.structure(st)["levels"]]
    S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "repeated", "copies": ["g0", "g1"]}]
                         + [{**lv[1], "kind": "ordinary"}, lv[2], {**lv[3], "kind": "custom"}]})
    levels = S.reach_levels(st)
    assert [(x["name"], x["cols"]) for x in levels] == [("u_gpu", "NET"), ("grp", "HI"), ("u_accel", "HIHI"),
                                                       ("soc_top", "TOP"), ("beyond", "")]
    real = S.rtl_reach(m, st)
    assert real["clk"]["level"] == 2 and not real["clk"]["exact"] and real["data_i"]["level"] == 1
    r = S.set_reach(st, ["data_i[7:0]"], 1)
    assert r["fill"] == ["NET", "CONNECT"]
    c = next(x for x in st["rows"] if x["port"] == "data_i[7:0]")["cells"]
    assert c["UPTO"]["value"] == "1" and c["HIUPTO_g0"]["value"] == "-" and c["HINET_g1"]["value"] == "-"
    r = S.set_reach(st, ["clk", "rst_n"], 3)                                  # inside u_accel: HIHI, no TOP record
    assert {"HINET_g0", "HIHINET_u_accel"} <= set(r["fill"]) and r["top"] == 0
    r = S.set_reach(st, ["clk", "rst_n"], 4)
    assert r["top"] == 2
    c = next(x for x in st["rows"] if x["port"] == "clk")["cells"]
    assert c["UPTO"]["value"] == "2" and c["HIUPTO_g1"]["value"] == "2" and c["UPTO"]["source"] == "user"
    assert {(h["PORT"], h["IO_BOUNDARY"]) for h in st["handoff"]} == {("clk", "soc_top"), ("rst_n", "soc_top")}
    S.set_reach(st, ["clk"], 2)                                               # less far: its TOP record goes
    assert {h["PORT"] for h in st["handoff"]} == {"rst_n"}
    with pytest.raises(S.StudioError, match="reach level"):
        S.set_reach(st, ["clk"], 9)


def test_structure_fully_virtual_with_names_and_copies(soc):
    _, m = soc
    st = S.generate(m, GPC[:1])
    with pytest.raises(S.StudioError, match="name the module"):
        S.set_structure(st, {"mode": "virtual", "levels": []})
    S.set_structure(st, {"mode": "virtual", "module_names": ["inst1", "inst2"],
                         "levels": [{"name": "par", "kind": "ordinary"}, {"name": "rep", "kind": "repeated",
                                                                          "copies": ["a", "b", "c"]},
                                    {"name": "lay", "kind": "layout"}, {"name": "top", "kind": "custom"}]})
    assert [i["suffix"] for i in st["instances"]] == ["inst1", "inst2"]
    assert all(i["real"] is None for i in st["instances"]) and S.proto(st) == GPC[0]
    assert [p["columns"] for p in S.column_plan(st)] == ["NET / CONNECT / UPTO", "HINET / HICONNECT / HIUPTO",
                                                         "HIHINET / HIHICONNECT"]  # no 2nd repeated level needed
    assert [c for c in st["columns"] if c.startswith("HIHINET_")] == ["HIHINET_top"]
    assert S.structure_view(st)["levels"][2]["columns"] == "layout annotation"
    i = st["columns"].index("NET_inst1")
    assert st["columns"][i:i + 2] == ["NET_inst1", "NET_inst2"]
    assert [c for c in st["columns"] if c.startswith("HINET_")] == ["HINET_a", "HINET_b", "HINET_c"]
    assert S.propose_connectivity(m, st)["paths"] == {}                              # nothing real to trace
    S.set_boundary(st, "v:rep", "none")
    assert not any(c.startswith("HI") for c in st["columns"])
    rtl = S.default_structure({**st, "boundaries": {}})                     # back to the RTL: the selected instance
    S.set_structure(st, rtl)
    assert [i["suffix"] for i in st["instances"]] == ["u_gpc"] and st["instances"][0]["real"] == GPC[0]


def test_port_links_peers_parent_tied_open_logic(soc):
    _, m = soc
    gpu = {r["name"]: r for r in S.port_links(m, "soc_top.u_cluster.u_accel.u_gpu")}
    assert gpu["scan_mode"]["status"] == ["open"]
    assert gpu["tie_lo"]["tied"] == "1'b0" and "tied" in gpu["tie_lo"]["status"]
    assert gpu["dft_in"]["parent_port"] == "scan_enable"
    gpc = {r["name"]: r for r in S.port_links(m, GPC[1])}
    assert gpc["clk"]["status"] == ["peers", "parent", "top"] and len(gpc["clk"]["peers"]) == 3
    assert gpc["scan_en"]["tied"] is None                                # enable = tie_lo | dft_in is not a tie
    assert "logic" in gpc["done_o"]["status"] and "unloaded" not in gpc["done_o"]["status"]
    assert gpc["data_i"]["net"] == "bus[15:8]" and gpc["data_i"]["tied"] is None   # a flop reset is not a tie
    assert "slices" in gpc["hdr_i"]["status"]
    # every level outward: to the top pin, to the instance that drives it further up, or to where it is open
    assert gpc["clk"]["levels"] == 5 and gpc["clk"]["top_pin"] == "clk_gpu" and "top" in gpc["clk"]["status"]
    assert [h["net"] for h in gpc["scan_en"]["trace"][:4]] == ["dft_in", "scan_enable", "test_mode", "dft_en"]
    assert "peers-up" in gpc["hdr_i"]["status"] and gpc["hdr_i"]["trace"][-1]["peers"][0]["port"] == "cfg_o"
    assert "open-up" in gpc["scan_mode_i"]["status"] and gpc["scan_mode_i"]["ends"] == ["open at soc_top.u_cluster.u_accel.u_gpu.scan_mode"]
    assert gpc["done_o"]["levels"] == 1
    st = S.generate(m, GPC[:1])
    S.bulk_set(st, ["WLEN"], "{top_pin}", ports=["clk"], links=S.port_links(m, GPC[0]))
    assert next(r for r in st["rows"] if r["port"] == "clk")["cells"]["WLEN"]["value"] == "clk_gpu"


def test_bulk_fill_by_regex_template_and_selection(soc):
    _, m = soc
    st = S.generate(m, GPC[:2])
    n = S.bulk_set(st, ["NET_g_gpc_0_u_gpc", "NET_g_gpc_1_u_gpc"], "w_{1}_{suffix}", match=r"^(\w+)_i$")
    row = {r["port"]: r["cells"] for r in st["rows"]}
    assert n == 10 and row["data_i[7:0]"]["NET_g_gpc_1_u_gpc"]["value"] == "w_data_g_gpc_1_u_gpc"
    assert row["data_i[7:0]"]["NET_g_gpc_1_u_gpc"]["source"] == "user"
    assert S.bulk_set(st, ["WLEN"], "{width}", ports=["hdr_i[15:0]", "clk"]) == 2
    assert row["hdr_i[15:0]"]["WLEN"]["value"] == "16" and row["clk"]["WLEN"]["value"] == "1"
    assert S.bulk_set(st, ["WLEN"], "-", match=".", only_empty=True) == 7
    assert row["clk"]["WLEN"]["value"] == "1"
    links = S.port_links(m, GPC[0])
    S.bulk_set(st, ["NET_g_gpc_0_u_gpc"], "{net}", ports=["clk"], links=links)
    assert row["clk"]["NET_g_gpc_0_u_gpc"]["value"] == "clk"
    for kw, msg in (({"template": "{bogus}", "match": "."}, "unknown field"), ({"template": "a b", "match": "."}, "spaces"),
                    ({"template": "x"}, "select records"), ({"template": "x", "match": "("}, "regular expression"),
                    ({"template": "", "match": "."}, "explicitly")):
        with pytest.raises(S.StudioError, match=msg):
            S.bulk_set(st, ["WLEN"], **kw)


def test_validation_never_passes_unknown_grammar(soc):
    _, m = soc
    st = _filled(m, GPC[:1])
    v = S.validate(m, st)
    assert v["ok"]
    assert v["layers"][6]["unverified"] == 1 and v["counts"]["unverified"] > 1     # ISO / DFTWrap / ASYNR unverified
    S.set_cell(st, "done_o", "CONNECT", "FLT")
    S.set_cell(st, "en_i", "CONNECT", "FLT")                                        # FLT on an input: forbidden
    assert any(f["row"] == "en_i" and f["column"] == "CONNECT" and f["severity"] == "error"
               for f in S.validate(m, st)["findings"])


# ------------------------------------------------------------------ project service
def test_state_files_overwrite_confirmation_and_recipe_reapply(soc):
    root, m = soc
    pf = root / "project.yaml"
    st = _filled(m, GPC[:1])
    S.set_cell(st, "hdr_i[15:0]", "WLEN", "3", "long route")
    IO.save_state(pf, st)
    assert IO.load_state(pf, "gpc_top")["rows"][5]["cells"]["WLEN"]["value"] == "3"
    assert IO.list_states(pf)[0]["module"] == "gpc_top"
    r = IO.write_io(pf, st)
    assert r["written"] and Path(r["path"]).name == "gpc_top.io"
    S.set_cell(st, "en_i", "WLEN", "2")
    with pytest.raises(IO.IoServiceError, match="overwrite"):
        IO.write_io(pf, st)
    dry = IO.write_io(pf, st, dry_run=True)
    assert "+IN" in dry["diff"] and not dry["written"]
    assert IO.write_io(pf, st, overwrite=True)["written"]
    rec = IO.capture(st, "gpc_io")
    rec["edits"].append({"port": "old_port", "column": "WLEN", "value": "1"})
    IO.save_recipe(pf, rec)
    assert IO.list_recipes(pf)[0]["edits"] == len(rec["edits"])
    pv = IO.preview_recipe(m, IO.load_recipe(pf, "gpc_io"))
    assert pv["counts"]["stale"] == 1 and pv["counts"]["applied"] >= 2
    row = next(x for x in pv["state"]["rows"] if x["port"] == "hdr_i[15:0]")
    assert row["cells"]["WLEN"]["value"] == "3" and row["cells"]["WLEN"]["source"] == "user"
    # the structure (with virtual copies) is part of the recipe and comes back with it
    lv = S.structure(st)["levels"]
    S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "repeated", "copies": ["g0", "g1"]}]
                         + lv[1:]})
    S.set_cell(st, "clk", "HINET_g1", "c1")
    IO.save_recipe(pf, IO.capture(st, "gpc_grp"))
    pv = IO.preview_recipe(m, IO.load_recipe(pf, "gpc_grp"))
    assert [i["suffix"] for i in pv["state"]["instances"]] == ["u_gpc"] and "HINET_g0" in pv["state"]["columns"]
    assert next(x for x in pv["state"]["rows"] if x["port"] == "clk")["cells"]["HINET_g1"]["value"] == "c1"
    assert pv["counts"]["stale"] == 0, pv["items"]



def test_regex_operations_are_recorded_and_replayed_by_an_io_recipe(soc):
    root, m = soc
    pf = root / "project.yaml"
    st = S.generate(m, GPC[:1])
    lv = [dict(x) for x in S.structure(st)["levels"]]
    S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "repeated", "copies": ["g0", "g1"]}] + lv[1:]})
    # chosen by a selector: recorded (an identical one replaces the older, keeping its id)
    n = S.run_op(st, {"op": "bulk", "columns": ["NET"], "template": "w_{1}", "match": r"^(\w+)_i$", "direction": "input"})
    assert n == 5 and len(st["ops"]) == 1
    S.run_op(st, {"op": "bulk", "columns": ["NET"], "template": "w_{1}", "match": r"^(\w+)_i$", "direction": "input"})
    assert [o["id"] for o in st["ops"]] == ["op1"]
    assert S.run_op(st, {"op": "reach", "level": 1, "match": "^data"})["set"] == 1
    S.run_op(st, {"op": "fill", "column": "WLEN", "value": "-"})
    rows = {r["port"]: r for r in st["rows"]}
    assert rows["data_i[7:0]"]["cells"]["NET"]["op"] == "op1" and rows["data_i[7:0]"]["reach"] == 1
    S.set_cell(st, "hdr_i[15:0]", "NET", "my_hdr")                     # a hand edit over it: an ordinary edit
    S.bulk_set(st, ["CONNECT"], "x", ports=["clk"])                    # explicit records: not recorded
    assert len(st["ops"]) == 3
    with pytest.raises(S.StudioError, match="no port matches"):
        S.run_op(st, {"op": "reach", "level": 1, "match": "^nothing"})
    with pytest.raises(S.StudioError, match="needs 'match'"):
        S.check_op({"op": "bulk", "columns": ["NET"], "template": "x"})

    rec = IO.capture(st, "rx")
    assert [o["op"] for o in rec["operations"]] == ["bulk", "reach", "fill"] and "id" not in rec["operations"][0]
    edited = {(e["port"], e["column"]) for e in rec["edits"]}
    assert ("hdr_i[15:0]", "NET") in edited and ("clk", "CONNECT") in edited
    assert ("data_i[7:0]", "NET") not in edited and ("data_i[7:0]", "UPTO") not in edited and ("clk", "WLEN") not in edited
    rec["operations"].append({"op": "bulk", "columns": ["WLEN"], "template": "1", "match": "^gone_"})
    IO.save_recipe(pf, rec, overwrite=True)
    d = IO.recipe_detail(pf, "rx")
    assert d["text"].startswith("name: rx") and "operations:" in d["text"] and "^gone_" in d["text"]
    assert d["operations"][1]["text"] == "reach level 1 for ports matching /^data/"

    # replayed on the (next) delivery: by the regex, before the per-cell edits; a regex that matches nothing is stale
    pv = IO.preview_recipe(m, IO.load_recipe(pf, "rx"))
    ops = [i for i in pv["items"] if i["kind"] == "operation"]
    assert [i["status"] for i in ops] == ["applied", "applied", "applied", "stale"], ops
    assert "5 cell(s)" in ops[0]["message"] and "data_i[7:0]" in ops[1]["message"]
    got = {r["port"]: r for r in pv["state"]["rows"]}
    assert got["data_i[7:0]"]["cells"]["NET"]["value"] == "w_data" and got["data_i[7:0]"]["reach"] == 1
    assert got["hdr_i[15:0]"]["cells"]["NET"]["value"] == "my_hdr" and got["clk"]["cells"]["WLEN"]["value"] == "-"
    assert len(pv["state"]["ops"]) == 3                                # kept: capturing again keeps the regexes


# ------------------------------------------------------------------ REST
def test_rest_state_syncs_new_ports_and_counts_other_differences(design, tmp_path):
    import json

    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("soc_v1")
    db = tmp_path / "design.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    assert c.post("/api/io/generate", json={"instances": GPC[:1]}).status_code == 200
    clean = c.get("/api/io/state", params={"module": "gpc_top"}).json()
    assert clean["new_ports"] == [] and clean["rtl_differences"] == {}
    f = IO.state_path(root / "project.yaml", "gpc_top")                 # an outdated saved state: en_i missing, gone_o extra
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["rows"] = [r for r in doc["rows"] if r["port"] != "en_i"]
    doc["rows"].append({**doc["rows"][0], "port": "gone_o", "cells": {**doc["rows"][0]["cells"]}})
    f.write_text(json.dumps(doc), encoding="utf-8")
    out = c.get("/api/io/state", params={"module": "gpc_top"}).json()
    assert out["new_ports"] == ["en_i"] and out["rtl_differences"].get("removed") == 1
    assert any(r["port"] == "en_i" and r["new_in_rtl"] for r in out["state"]["rows"])

def test_rest_flow_generate_edit_compare_validate_export_recipe(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("soc_v1")
    db = tmp_path / "design.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    assert any(r["builtin"] == "baseline.yaml" for r in c.get("/api/io/rulesets").json())
    guides = {g["name"] for g in c.get("/api/help").json()}
    assert {"project-yaml", "io-studio", "io-rulesets", "io-rules", "gui-index", "gui-edit", "gui-recipes"} <= guides
    for g in guides:
        assert c.get(f"/api/help/{g}").json()["markdown"].startswith("#")
    assert c.get("/api/help/nope").status_code == 404
    r = c.post("/api/io/generate", json={"instances": GPC[:1]})
    assert r.status_code == 200 and r.json()["summary"]["rows"] == 9
    assert c.get("/api/io/text", params={"module": "gpc_top"}).status_code == 422          # unresolved cells
    for col in r.json()["state"]["columns"]:
        if col not in ("ATTR", "PORT"):
            assert c.post("/api/io/fill", json={"module": "gpc_top", "column": col, "value": "-"}).status_code == 200
    r = c.post("/api/io/cell", json={"module": "gpc_top", "port": "en_i", "column": "WLEN", "value": "2"})
    assert r.json()["summary"]["cells"].get("unresolved", 0) == 0
    assert c.post("/api/io/cell", json={"module": "gpc_top", "port": "nope", "column": "WLEN", "value": "2"}).status_code == 422
    assert c.get("/api/io/validate", params={"module": "gpc_top"}).json()["ok"]
    assert all(d["kind"] == "unchanged" for d in c.get("/api/io/compare", params={"module": "gpc_top"}).json())
    e = c.post("/api/io/export", json={"module": "gpc_top"}).json()
    assert e["written"] and (root / "io" / "gpc_top.io").is_file()
    assert c.post("/api/io/cell", json={"module": "gpc_top", "port": "en_i", "column": "WLEN", "value": "3"}).status_code == 200
    assert c.post("/api/io/export", json={"module": "gpc_top"}).status_code == 422          # exists: confirm first
    assert c.post("/api/io/export", json={"module": "gpc_top", "dry_run": True}).json()["changed"]
    assert c.post("/api/io/export", json={"module": "gpc_top", "overwrite": True}).json()["written"]
    lo = c.post("/api/io/load", json={"instances": GPC[:1], "path": "io/gpc_top.io"}).json()
    assert lo["state"]["baseline"]["path"] == "io/gpc_top.io"
    assert c.post("/api/io/fill", json={"module": "gpc_top", "column": "WLEN", "value": "-"}).status_code == 200
    assert c.post("/api/io/recipes", json={"module": "gpc_top", "name": "r1"}).status_code == 200
    assert c.get("/api/io/recipes").json()["recipes"][0]["name"] == "r1"
    one = c.get("/api/io/recipes/r1").json()
    assert one["text"].startswith("name: r1") and [o["op"] for o in one["operations"]][:1] == ["fill"]   # /api/io/fill: recorded
    assert c.get("/api/recipes").json()["io"][0]["name"] == "r1"        # the sidebar lists IO recipes too
    assert c.get("/api/io/recipes/nope").status_code == 422
    t = one["text"].replace("description: ''", "description: hand edited")
    assert c.put("/api/io/recipes/r1", json={"text": t}).json()["description"] == "hand edited"
    bad = c.put("/api/io/recipes/r1", json={"text": t.replace("kind: io", "kind: rtl")})
    assert bad.status_code == 422 and c.get("/api/io/recipes/r1").json()["description"] == "hand edited"
    pv = c.post("/api/io/recipes/r1/run", json={}).json()
    assert pv["counts"]["stale"] == 0 and not pv["applied"]
    assert c.get("/api/io/states").json()["states"][0]["module"] == "gpc_top"
    b = c.post("/api/io/boundary", json={"module": "gpc_top", "path": "soc_top.u_cluster.u_accel", "kind": "repeated"})
    assert b.json()["state"]["boundaries"]["soc_top.u_cluster.u_accel"]["kind"] == "repeated"
    cn = c.post("/api/io/connectivity", json={"module": "gpc_top"}).json()
    assert "HINET_u_accel" in cn["state"]["columns"]
    sv = c.get("/api/io/structure", params={"module": "gpc_top"}).json()
    assert sv["mode"] == "rtl" and sv["levels"][1]["kind"] == "repeated"
    lv = sv["levels"]
    new = {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "repeated", "copies": ["g0", "g1", "g2"]}] + lv[1:]}
    r = c.post("/api/io/structure", json={"module": "gpc_top", "structure": new})
    assert r.status_code == 200 and len(r.json()["state"]["instances"]) == 1
    assert {"HINET_g2", "HIHINET_u_accel"} <= set(r.json()["state"]["columns"])     # 1st repeated: HI, 2nd: HIHI
    r = c.post("/api/io/structure", json={"module": "gpc_top", "structure": {**new, "instances": GPC[:2]}})
    assert [i["suffix"] for i in r.json()["state"]["instances"]] == ["g_gpc_0_u_gpc", "g_gpc_1_u_gpc"]
    assert len(c.get("/api/io/structure", params={"module": "gpc_top"}).json()["module_instances"]) == 4
    assert c.post("/api/io/structure", json={"module": "gpc_top", "structure": {"mode": "x"}}).status_code == 422
    assert c.post("/api/io/boundary", json={"module": "gpc_top", "path": "v:grp", "kind": "repeated"}).status_code == 200
    links = c.get("/api/io/links", params={"module": "gpc_top"}).json()
    assert {x["name"]: x for x in links}["clk"]["parent_port"] == "clk"
    r = c.post("/api/io/bulk", json={"module": "gpc_top", "columns": ["NET_g_gpc_0_u_gpc"], "template": "{net}",
                                     "ports": ["clk", "rst_n"]})
    assert r.json()["result"] == 2
    assert next(x for x in r.json()["state"]["rows"] if x["port"] == "rst_n")["cells"]["NET_g_gpc_0_u_gpc"]["value"] == "rst_n"
    assert c.post("/api/io/bulk", json={"module": "gpc_top", "columns": ["NOPE"], "template": "x",
                                        "match": "."}).status_code == 422
    rc = c.get("/api/io/reach", params={"module": "gpc_top"}).json()
    assert rc["levels"][0]["level"] == 1 and "clk" in rc["rtl"]
    r = c.post("/api/io/reach", json={"module": "gpc_top", "ports": ["clk"], "level": 2})
    assert r.status_code == 200 and "HINET_g0" in r.json()["result"]["fill"]
    assert c.get("/api/io/reach", params={"module": "gpc_top"}).json()["set"] == {"clk": 2}


# ------------------------------------------------------------------ ruleset guide
def test_ruleset_guide_example_loads_and_behaves_as_documented(soc):
    import re as _re

    import yaml

    _, m = soc
    doc = (Path(S.__file__).parent / "docs" / "RULESET_FORMAT.md").read_text(encoding="utf-8")
    blocks = [yaml.safe_load(b) for b in _re.findall(r"```yaml\n(.*?)```", doc, _re.S)]
    full = next(b for b in blocks if b["ruleset"]["id"] == "my_gpu_rules" and len(b["rules"]) > 5)
    assert R.load_ruleset(blocks[0])                                     # the layout example loads too
    st = S.generate(m, GPC[:1], [{"builtin": "baseline.yaml"}, {"inline": full}])
    c = {r["port"]: r["cells"] for r in st["rows"]}
    assert c["clk"]["ATTR"]["value"] == "INCLK" and c["clk"]["ATTR"]["rule"] == "my_gpu_rules:clock_inputs"
    assert c["rst_n"]["ACTIV"]["value"] == "N" and c["rst_n"]["ACTIV"]["status"] == "proposed"
    assert c["done_o"]["BBOX"]["value"] == "1'h0" and c["done_o"]["BBOX"]["status"] == "proposed"
    assert c["en_i"]["WLEN"]["value"] == "-"
    S.set_cell(st, "en_i", "CONNECT", "FLT")
    assert any(f["rule"] == "my_gpu_rules:no_float_on_inputs" for f in S.validate(m, st)["findings"])
    for bad, msg in (({"forbid": {"a": 1}}, "forbid"), ({"required": "yes"}, "required: true"),
                     ({"set_if_empty": None}, "one value")):
        with pytest.raises(R.RuleError, match=msg):
            R.load_ruleset({"ruleset": {"id": "x", "version": 1}, "rules": [{"id": "a", "column": "WLEN", "action": bad}]})
    one = R.load_ruleset({"ruleset": {"id": "x", "version": 1}, "rules": [{"id": "a", "column": "CONNECT", "action": {"forbid": "FLT"}}]})
    assert one.rules[0].arg == ["FLT"]                                   # a single value = a one-item list


def test_project_yaml_guide_examples_pass_the_schema():
    import re as _re

    import yaml

    from socrtl.guides import HELP, help_text
    from socrtl.services.project_service.loader import validate_manifest

    assert "project-yaml" in HELP and all(help_text(n).startswith("#") for n in HELP)
    blocks = [yaml.safe_load(b) for b in _re.findall(r"```yaml\n(.*?)```", help_text("project-yaml"), _re.S)]
    whole = [b for b in blocks if isinstance(b, dict) and "schema_version" in b]
    assert len(whole) == 2                                   # the smallest and the complete example
    for b in whole:
        assert validate_manifest(b) == [], b
    full = {"schema_version": "1.0", "project": {"name": "p", "top": "t"},
            "sources": [{"language": "systemverilog", "files": ["a.sv"]}]}
    for b in blocks:                                         # every fragment is valid inside a project
        if isinstance(b, dict) and "schema_version" not in b:
            assert validate_manifest({**full, **b}) == [], b


def test_state_survives_concurrent_saves_and_reads(tmp_path):
    import threading

    pf = tmp_path / "project.yaml"
    pf.write_text("x")
    st = {"version": S.STATE_VERSION, "module": "m", "instances": [], "columns": ["ATTR", "PORT"], "rows": [],
          "handoff": [], "rulesets": []}
    errors: list[BaseException] = []

    def work(i: int) -> None:
        try:
            for _ in range(20):
                IO.save_state(pf, {**st, "n": i})
                assert IO.load_state(pf, "m")["module"] == "m"
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
    ts = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    assert not list((tmp_path / "io").glob("*.tmp"))


def test_hi_columns_are_used_as_far_as_they_go_once_a_repeated_boundary_is_seen(soc):
    _, m = soc

    def plan(*kinds):
        st = S.generate(m, GPC[:1])
        lv = [{"name": f"l{i}", "kind": k, **({"copies": ["a", "b"]} if k == "repeated" else {})}
              for i, k in enumerate(kinds)]
        S.set_structure(st, {"mode": "virtual", "module_names": ["x"], "levels": lv})
        return [b["cols"] for b in S._bnd_plan(st)]

    assert plan("ordinary", "repeated", "ordinary", "custom") == ["NET", "HI", "HIHI", "TOP"]   # one repeated is enough
    assert plan("repeated", "ordinary", "ordinary") == ["NET", "HI", "HIHI"]                    # the first counts too
    assert plan("ordinary", "ordinary", "repeated", "ordinary") == ["NET", "TOP", "HI", "HIHI"]  # nothing repeated yet
    assert plan("ordinary", "repeated", "repeated", "repeated") == ["NET", "HI", "HIHI", "TOP"]


def test_multi_instance_level_multiplies_net_columns_instead_of_hi(soc):
    _, m = soc
    st = S.generate(m, GPC[:1])
    with pytest.raises(S.StudioError, match="instance names"):
        S.set_structure(st, {"mode": "virtual", "module_names": ["x"], "levels": [{"name": "grp", "kind": "multi"}]})
    # several instances, not repeated: NET_<instance>, no HI* per copy (and it does not start the HI* columns)
    S.set_structure(st, {"mode": "virtual", "module_names": ["x"],
                         "levels": [{"name": "grp", "kind": "multi", "copies": ["grp0", "grp1"]},
                                    {"name": "rep", "kind": "repeated", "copies": ["a", "b"]}]})
    assert [i["suffix"] for i in st["instances"]] == ["grp0", "grp1"]
    assert {"NET_grp0", "NET_grp1", "CONNECT_grp1", "HINET_a", "HINET_b"} <= set(st["columns"])
    assert not any(c.startswith("HINET_grp") for c in st["columns"])
    assert [b["cols"] for b in S._bnd_plan(st)] == ["NET", "HI"]
    S.set_structure(st, {"mode": "virtual", "module_names": ["inst1", "inst2"],
                         "levels": [{"name": "w", "kind": "ordinary"},
                                    {"name": "grp", "kind": "multi", "copies": ["g0", "g1"]},
                                    {"name": "top", "kind": "ordinary"}]})
    assert [i["suffix"] for i in st["instances"]] == ["g0_inst1", "g0_inst2", "g1_inst1", "g1_inst2"]
    assert [b["cols"] for b in S._bnd_plan(st)] == ["NET", "TOP", "TOP"]          # not repeated: no HI* started
    # RTL mode: a virtual multi level around the real parent - each of its instances gets the RTL net
    st = S.generate(m, GPC[:1])
    lv = [dict(x) for x in S.structure(st)["levels"]]
    S.set_structure(st, {"mode": "rtl", "levels": lv[:1] + [{"name": "grp", "kind": "multi", "copies": ["c0", "c1"]}]
                         + lv[1:]})
    assert [i["suffix"] for i in st["instances"]] == ["c0", "c1"] and "NET" not in st["columns"]
    S.propose_connectivity(m, st)
    c = next(r for r in st["rows"] if r["port"] == "scan_en")["cells"]
    assert c["NET_c0"]["value"] == c["NET_c1"]["value"] == "dft_in"
    S.set_structure(st, {"mode": "rtl", "levels": lv})                       # back: one instance, NET without suffix
    assert [i["suffix"] for i in st["instances"]] == ["u_gpc"] and "NET" in st["columns"]
