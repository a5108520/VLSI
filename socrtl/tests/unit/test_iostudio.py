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
    assert attr["clk"] == "IN" and attr["done_o"] == "OUT"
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
    S.set_boundary(st, "soc_top.u_cluster.u_accel", "repeated")
    S.set_boundary(st, "soc_top.u_cluster", "custom")
    S.set_cell(st, "clk", "NET_g_gpc_1_u_gpc", "my_clk")                   # a user edit is never replaced
    res = S.propose_connectivity(m, st)
    row = {r["port"]: r for r in st["rows"]}
    c = row["scan_en"]["cells"]
    assert c["NET_g_gpc_0_u_gpc"]["value"] == "dft_in" and c["NET_g_gpc_0_u_gpc"]["status"] == "proposed"
    assert c["HINET_g_gpc_0_u_gpc"]["value"] == "scan_enable" and c["UPTO"]["value"] == "2"
    assert row["data_i[7:0]"]["cells"]["UPTO"]["value"] == "1"
    assert row["clk"]["cells"]["NET_g_gpc_1_u_gpc"]["value"] == "my_clk"
    assert "connectivity suggests clk" in row["clk"]["cells"]["NET_g_gpc_1_u_gpc"]["note"]
    hs = [h for h in res["handoff"] if h["PORT"] == "clk"]
    assert len(hs) == 4 and {h["IO_BOUNDARY"] for h in hs} == {"soc_top.u_cluster"}
    assert hs[0]["DESTINATION_NET"] == "clk_gpu" and hs[0]["REASON"] == "BEYOND_HIHINET"
    assert S.handoff_csv(st).splitlines()[0] == ",".join(S.HANDOFF_FIELDS)
    v = S.validate(m, st)
    assert v["layers"][5]["warning"] >= 4 and v["layers"][6]["unverified"] == 1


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
