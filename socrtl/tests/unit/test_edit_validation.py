"""Phase G: validation pipeline, change sets, apply, replay (library level)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import (
    AddPort,
    AddSignal,
    Connect,
    Disconnect,
    RenameLocalSignal,
    TransformationEngine,
)
from socrtl.services.validation_service import (
    ChangeSetError,
    apply_change_set,
    diff_snapshots,
    load_change_set,
    replay,
    validate_plan,
    write_change_set,
)
from socrtl.source.patch_engine import TextEdit, apply_edits, make_patch, sha256_bytes

from .test_edit_planner import build, reasons


def tree_hash(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def setup(compile_design):
    root, out = compile_design("edit_usecase")
    return root, out.model, load_project(root / "project.yaml")


def make_plan(root, model, *ops):
    return TransformationEngine(model, root).plan(list(ops))


def forge(plan, root, edits):
    """A plan whose edits/patch/hashes are self-consistent but NOT what its operations promise."""
    read = lambda rel: (root / rel).read_bytes()  # noqa: E731
    new = apply_edits(edits, read)
    old = {r: read(r) for r in new}
    return plan.model_copy(update=dict(
        edits=edits, files_affected=sorted(new),
        original_hashes={r: sha256_bytes(b) for r, b in sorted(old.items())},
        result_hashes={r: sha256_bytes(b) for r, b in sorted(new.items())},
        patch=make_patch({r: (old[r], new[r]) for r in new})))


def stage(res, name):
    return next(s for s in res.stages if s.name == name)


# -------------------------------------------------------------------- the spec flow
def test_spec_flow_add_port_then_connect_port_each_validated(compile_design, store):
    root, base, proj = setup(compile_design)
    before = tree_hash(root)

    p1 = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input", type="logic"))
    res1 = validate_plan(p1, base, proj)
    assert res1.passed, [(s.name, s.detail) for s in res1.stages]
    assert [s.status for s in res1.stages] == ["PASS"] * 9
    assert res1.delta["findings_before"] == 1  # the unconnected gpc_top.scan_mode
    assert tree_hash(root) == before  # the original tree is untouched

    p1.validation, p1.status = res1, "VALIDATED"
    out = root.parent / "changes1"
    write_change_set(p1, out)
    apply_change_set(load_change_set(out), root)

    # the real recompile yields EXACTLY the snapshot the temp workspace validated
    proj2 = load_project(root / "project.yaml")
    after = CompilationManager(store).compile_project(proj2).model
    assert after.snapshot_id == res1.result_snapshot
    assert "input logic scan_mode" in (root / "rtl" / "gpu_top.sv").read_text()

    p2 = make_plan(root, after, Connect(source="scan_mode", destination="gpu_top.u_gpc0.scan_mode"))
    assert p2.patch.count("+        .scan_mode(scan_mode)\n") == 1 and "+        .rst_n(rst_n),\n" in p2.patch
    res2 = validate_plan(p2, after, proj2)
    assert res2.passed, [(s.name, s.detail) for s in res2.stages]
    assert res2.delta["findings_resolved"] == ["CONN001 gpu_top.u_gpc0.scan_mode (error)"]
    assert res2.delta["edges"]["added"] == 1 and res2.delta["findings_added"] == []


def test_validation_snapshot_never_leaks_into_the_users_database(compile_design, store):
    root, base, proj = setup(compile_design)
    store.save(base)
    n = len(store.list_snapshots())
    res = validate_plan(make_plan(root, base, AddSignal(module="gpu_top", name="spare")), base, proj)
    assert res.passed and len(store.list_snapshots()) == n  # a throwaway store was used


# ------------------------------------------------------------ validation can FAIL
def test_compile_failure_is_caught_and_later_stages_are_skipped(compile_design):
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    i = next(n for n, x in enumerate(plan.edits) if "scan_mode" in x.replacement)  # the port text
    e = plan.edits[i].model_copy(update={"replacement": plan.edits[i].replacement.replace("scan_mode", "???")})
    bad = forge(plan, root, [*plan.edits[:i], e, *plan.edits[i + 1:]])
    res = validate_plan(bad, base, proj)
    assert not res.passed
    assert stage(res, "patch_consistency").status == "PASS" and stage(res, "workspace").status == "PASS"
    assert stage(res, "compile").status == "FAIL" and stage(res, "elaborate").status == "FAIL"
    assert [s.status for s in res.stages if s.name in ("semantic", "unexpected_changes", "diagnostics")] == ["SKIPPED"] * 3
    assert res.result_snapshot and res.new_errors  # the diagnostics explain why


def test_compilation_success_alone_is_not_enough(compile_design):
    """The edit compiles, but it is not the change the plan promised: semantic stage must FAIL."""
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input", width=1))
    lie = plan.model_copy(update={"expectations": [{**plan.expectations[0], "width": 8}]})
    res = validate_plan(lie, base, proj)
    assert stage(res, "compile").status == "PASS" and stage(res, "semantic").status == "FAIL"
    assert not res.passed and res.semantic_failures == ["port 'scan_mode' is 1 bit(s), expected 8"]


def test_unrelated_changes_are_detected(compile_design):
    """A plan that also sneaks in a second change (an extra signal) must not pass."""
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    extra = make_plan(root, base, AddSignal(module="gpu_top", name="sneaky")).edits
    sneaky = forge(plan, root, [*plan.edits, *extra])
    res = validate_plan(sneaky, base, proj)
    assert stage(res, "semantic").status == "PASS"  # the requested port IS there...
    assert stage(res, "unexpected_changes").status == "FAIL" and not res.passed  # ...but so is something else
    assert any("sneaky" in u for u in res.unexpected_changes)


def test_a_new_error_finding_fails_validation(tmp_path, store):
    leaf = "module leaf (input logic [3:0] d, output logic q);\n    assign q = ^d;\nendmodule\n"
    top = "module top (input logic [7:0] a);\n    logic o;\n    leaf u(.d(), .q(o));\nendmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    proj = load_project(root / "project.yaml")
    plan = make_plan(root, m, Connect(source="a", destination="top.u.d", allow_width_mismatch=True))
    assert plan.status == "PLANNED"
    res = validate_plan(plan, m, proj)
    assert stage(res, "semantic").status == "PASS"
    assert stage(res, "diagnostics").status == "FAIL" and not res.passed
    assert any(x.startswith("CONN005") for x in res.new_errors)  # 8 bits truncated into a 4-bit port


def test_tampered_patch_and_stale_tree_fail_patch_consistency(compile_design):
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    res = validate_plan(plan.model_copy(update={"patch": plan.patch.replace("scan_mode", "scan_modeX")}), base, proj)
    assert stage(res, "patch_consistency").status == "FAIL" and not res.passed
    assert [s.status for s in res.stages[1:]] == ["SKIPPED"] * 8
    f = root / "rtl" / "gpu_top.sv"
    f.write_text(f.read_text() + "\n// touched after planning\n")
    res2 = validate_plan(plan, base, proj)
    assert stage(res2, "patch_consistency").status == "FAIL" and "changed since" in stage(res2, "patch_consistency").detail


def test_only_a_planned_plan_can_be_validated(tmp_path, store):
    root, m = build(tmp_path, store, {"top.sv": "module top (input logic a); endmodule\n"}, "top")
    plan = make_plan(root, m, AddPort(module="top", name="a", direction="input"))  # name taken
    assert plan.rejected
    res = validate_plan(plan, m, load_project(root / "project.yaml"))
    assert not res.passed and stage(res, "plan").status == "FAIL"


def test_semantic_verification_of_connect_disconnect_rename(tmp_path, store):
    leaf = "module leaf (input logic clk, input logic d, output logic q);\n    logic r;\n    always_ff @(posedge clk) r <= d;\n    assign q = r;\nendmodule\n"
    top = ("module top (input logic clk, input logic a);\n    logic w, o;\n    logic b;\n"
           "    leaf u (\n        .clk(clk),\n        .d(),\n        .q(o)\n    );\n    assign w = a & b;\nendmodule\n")
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    proj = load_project(root / "project.yaml")
    for ops in ([Connect(source="w", destination="top.u.d")],
                [RenameLocalSignal(module="leaf", old_name="r", new_name="state")],
                [RenameLocalSignal(module="top", old_name="w", new_name="w2")],
                [AddSignal(module="top", name="z", width=3)]):
        plan = make_plan(root, m, *ops)
        assert plan.status == "PLANNED", reasons(plan)
        res = validate_plan(plan, m, proj)
        assert res.passed, (ops[0].operation, [(s.name, s.detail) for s in res.stages])
    plan = make_plan(root, m, Connect(source="w", destination="top.u.d"))
    p2 = validate_plan(plan, m, proj)
    assert p2.delta["edges"]["added"] >= 1


def test_disconnect_validates_and_the_new_unconnected_input_is_the_expected_consequence(compile_design):
    root, base, proj = setup(compile_design)
    c = make_plan(root, base, Connect(source="rst_n", destination="gpu_top.u_gpc0.scan_mode",
                                      allow_width_mismatch=True))
    assert c.status == "PLANNED"
    # disconnect an existing connection
    d = make_plan(root, base, Disconnect(port="gpu_top.u_gpc0.rst_n"))
    res = validate_plan(d, base, proj)
    assert res.passed, [(s.name, s.detail) for s in res.stages]
    assert "CONN001 gpu_top.u_gpc0.rst_n (error)" in res.delta["findings_added"]  # expected, not a failure


def test_files_outside_the_project_root_are_never_edited(tmp_path, store):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "leaf.sv").write_text("module leaf (input logic a);\nendmodule\n")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "top.sv").write_text("module top; leaf u(.a(1'b0)); endmodule\n")
    (proj / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: t, top: top}\nsources:\n  - language: systemverilog\n'
        "    files: [../shared/leaf.sv, top.sv]\n")
    m = CompilationManager(store).compile_project(load_project(proj / "project.yaml")).model
    assert m.compilation.status.value == "ok"
    bad = make_plan(proj, m, AddPort(module="leaf", name="x", direction="input"))
    assert bad.rejected and "outside the project root" in reasons(bad)
    ok = make_plan(proj, m, AddSignal(module="top", name="s"))
    res = validate_plan(ok, m, load_project(proj / "project.yaml"))
    assert res.passed, [(s.name, s.detail) for s in res.stages]  # the outside file is referenced in place


def test_workspace_is_cleaned_up_and_original_untouched_even_on_failure(compile_design, tmp_path):
    root, base, proj = setup(compile_design)
    work = tmp_path / "work"
    work.mkdir()
    before = tree_hash(root)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="x", direction="input"))
    e = plan.edits[0].model_copy(update={"replacement": "???"})
    validate_plan(forge(plan, root, [e]), base, proj, work_parent=work)
    assert tree_hash(root) == before and list(work.iterdir()) == []


# ---------------------------------------------------------------- snapshot diff
def test_snapshot_diff_reports_exactly_the_change(compile_design, store):
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, Connect(source="rst_n", destination="gpu_top.u_gpc0.scan_mode", allow_width_mismatch=True)) \
        if False else make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    res = validate_plan(plan, base, proj, store)
    after = store.load(res.result_snapshot)
    d = diff_snapshots(base, after)
    assert d.ports_added == {("gpu_top", "scan_mode")} and d.endpoints_added == {"gpu_top.scan_mode"}
    assert d.files_changed == {"rtl/gpu_top.sv"} and not d.edges_added and not d.instances_added


# ------------------------------------------------------------------ change sets
@pytest.fixture
def validated(compile_design):
    root, base, proj = setup(compile_design)
    plan = make_plan(root, base, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    plan.validation = validate_plan(plan, base, proj)
    plan.status = "VALIDATED"
    return root, base, proj, plan


def test_change_set_roundtrip_and_layout(validated):
    root, base, proj, plan = validated
    out = root.parent / "changes"
    write_change_set(plan, out)
    assert sorted(p.name for p in out.iterdir()) == ["change-plan.json", "rtl-change.patch", "validation.json"]
    back = load_change_set(out)
    assert back.plan_id == plan.plan_id and back.edits == plan.edits and back.patch == plan.patch
    assert back.validation and back.validation.passed and back.status == "VALIDATED"
    assert back.operations == plan.operations
    with pytest.raises(ChangeSetError, match="incomplete"):
        (out / "validation.json").unlink()
        load_change_set(out)


def test_apply_writes_exactly_the_validated_bytes(validated):
    root, base, proj, plan = validated
    new = apply_edits(plan.edits, lambda r: (root / r).read_bytes())
    written = apply_change_set(plan, root)
    assert written == ["rtl/gpu_top.sv"] and (root / "rtl" / "gpu_top.sv").read_bytes() == new["rtl/gpu_top.sv"]
    assert not list(root.rglob("*.socbuilder-tmp"))


def test_apply_refuses_unvalidated_failed_and_drifted(validated):
    root, base, proj, plan = validated
    with pytest.raises(ChangeSetError, match="not VALIDATED"):
        apply_change_set(plan.model_copy(update={"validation": None}), root)
    failed = plan.validation.model_copy(update={"passed": False})
    with pytest.raises(ChangeSetError, match="not VALIDATED"):
        apply_change_set(plan.model_copy(update={"validation": failed}), root)
    f = root / "rtl" / "gpu_top.sv"
    original = f.read_bytes()
    f.write_bytes(original + b"// drift\n")
    with pytest.raises(ChangeSetError, match="changed since the change was planned"):
        apply_change_set(plan, root)
    assert f.read_bytes() == original + b"// drift\n"  # refused: nothing written


def test_apply_refuses_a_patch_that_does_not_reproduce_the_validated_result(validated):
    root, base, proj, plan = validated
    sneaky = plan.model_copy(update={"patch": plan.patch.replace("+    input logic scan_mode",
                                                                 "+    input logic scan_mode_evil")})
    before = tree_hash(root)
    with pytest.raises(ChangeSetError, match="does not reproduce the validated result"):
        apply_change_set(sneaky, root)
    assert tree_hash(root) == before


def test_apply_preserves_crlf(tmp_path, store):
    leaf = "module leaf (\r\n    input logic a\r\n);\r\nendmodule\r\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf.encode(), "top.sv": "module top; leaf u(.a(1'b0)); endmodule\n"}, "top")
    plan = make_plan(root, m, AddPort(module="leaf", name="b", direction="input"))
    plan.validation = validate_plan(plan, m, load_project(root / "project.yaml"))
    assert plan.validation.passed
    apply_change_set(plan, root)
    assert (root / "leaf.sv").read_bytes() == b"module leaf (\r\n    input logic a,\r\n    input logic b\r\n);\r\nendmodule\r\n"


def test_replay_reproduces_and_detects_a_different_base(validated, compile_design):
    root, base, proj, plan = validated
    assert replay(plan, base, root) == []
    other_root, other = compile_design("param_generate")
    other_model = other.model
    assert "base snapshot" in replay(plan, other_model, other_root)[0]
    tampered = plan.model_copy(update={"edits": [plan.edits[0].model_copy(update={"replacement": "X"}), *plan.edits[1:]]})
    assert any("edits differ" in p for p in replay(tampered, base, root))


def test_text_edit_model_is_the_only_thing_the_patch_engine_sees(validated):
    _, _, _, plan = validated
    assert all(isinstance(e, TextEdit) for e in plan.edits)
    assert {"file", "start_byte", "end_byte", "replacement", "expected_original_hash", "reason"} == set(
        TextEdit.model_fields)
