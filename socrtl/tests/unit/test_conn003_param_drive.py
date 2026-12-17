"""CONN003 must not fire when a net/output is driven by a PARAMETER (or any constant):
`assign o = PARAM;` is a real driver (the value is 2'b01, not X). Regression for the slang
adapter folding a parameter NamedValue to a CONSTANT so the connectivity summary sees a driver.
"""

from __future__ import annotations

import pytest

from socrtl.model.schema import EndpointKind
from socrtl.services.check_service import run_checks
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project


def _compile(tmp_path, store, sv: str, top: str = "top"):
    (tmp_path / "t.sv").write_text(sv)
    (tmp_path / "project.yaml").write_text(
        f'schema_version: "1.0"\nproject: {{name: t, top: {top}}}\n'
        'sources: [{language: systemverilog, files: [t.sv]}]\n')
    return CompilationManager(store).compile_project(load_project(tmp_path / "project.yaml")).model


def _summary(model, path):
    ep = next(e for e in model.endpoints if e.path == path)
    s = next((x for x in model.endpoint_summaries if x.endpoint_id == ep.id), None)
    return ep, s


def test_output_driven_by_parameter_is_not_undriven(tmp_path, store):
    sv = ("module top (output logic [1:0] resp);\n"
          "  parameter logic [1:0] SLVERR = 2'b01;\n"
          "  assign resp = SLVERR;\n"
          "endmodule\n")
    m = _compile(tmp_path, store, sv)
    ep, s = _summary(m, "top.resp")
    assert ep.kind == EndpointKind.PORT
    assert s is not None and s.in_edges >= 1, "parameter drive must count as a driver"
    assert s.fully_driven is True, "the whole width is driven by the constant"
    conn003 = [f for f in m.check_findings if f.check_id == "CONN003" and (f.endpoint_path or f.instance_path) == "top.resp"]
    assert not conn003, f"parameter-driven output wrongly reported undriven: {conn003}"


def test_localparam_and_expression_of_params_also_drive(tmp_path, store):
    sv = ("module top (output logic [3:0] y, output logic z);\n"
          "  localparam logic [3:0] A = 4'hA;\n"
          "  parameter int W = 2;\n"
          "  assign y = A;\n"
          "  assign z = (W == 2);\n"
          "endmodule\n")
    m = _compile(tmp_path, store, sv)
    for path in ("top.y", "top.z"):
        _, s = _summary(m, path)
        assert s is not None and s.in_edges >= 1, f"{path}: constant/param drive not counted"
    assert not [f for f in m.check_findings if f.check_id == "CONN003"], "no undriven findings expected"


def test_genuinely_undriven_output_still_reports_conn003(tmp_path, store):
    # negative control: the fix must NOT hide a real undriven output
    sv = ("module top (output logic [1:0] resp, output logic dead);\n"
          "  parameter logic [1:0] SLVERR = 2'b01;\n"
          "  assign resp = SLVERR;\n"   # driven
          "endmodule\n")               # 'dead' has no driver
    m = _compile(tmp_path, store, sv)
    ids = {(f.check_id, f.endpoint_path or f.instance_path) for f in m.check_findings}
    assert ("CONN003", "top.dead") in ids, "a truly undriven output must still be reported"
    assert ("CONN003", "top.resp") not in ids