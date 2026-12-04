"""The normalizer is tested with hand-built FrontendExports: no compiler involved,
which also proves the frontend/normalizer boundary is plain data."""

from __future__ import annotations

import hashlib

import pytest

from socrtl.frontends.base import (
    FrontendExport,
    RawConnection,
    RawDefinition,
    RawDiagnostic,
    RawFile,
    RawInstance,
    RawLocation,
    RawPort,
    RawSignal,
)
from socrtl.model.normalizer import ModelIntegrityError, ModelNormalizer, NormalizationContext
from socrtl.model.schema import Language, SnapshotStatus, SourceOrigin

ROOT = "/proj"
SRC = f"{ROOT}/rtl/a.sv"


def loc(origin="direct", s=0, e=3, file=SRC, macro=None):
    return RawLocation(file=file, start_byte=s, end_byte=e, start_line=1, start_col=s + 1,
                       end_line=1, end_col=e + 1, origin=origin, macro_name=macro)


def export(**over):
    base = dict(
        frontend="fake", frontend_version="1", succeeded=True,
        files=[RawFile(path=SRC, sha256="a" * 64, size_bytes=10, bytes_match_compiler_text=True,
                       included=False)],
        definitions=[RawDefinition(
            name="m", kind="module", language=Language.SYSTEMVERILOG, elaborated=True,
            location=loc(s=0, e=9),
            ports=[RawPort(name="clk", direction="input", type_text="logic", width=1,
                           signal_name="clk", location=loc(s=1, e=4))],
            signals=[RawSignal(name="clk", kind="net", type_text="logic", width=1,
                               port_name="clk", location=loc(s=1, e=4))])],
        instances=[RawInstance(path="m", name="m", definition_name="m", parent_path=None,
                               location=loc(s=0, e=9))],
        top_paths=["m"])
    base.update(over)
    return FrontendExport(**base)


def ctx(**over):
    base = dict(project_name="p", top="m", root_dir=ROOT, manifest_sha256="0" * 64,
                config={"k": 1}, source_origins={SRC: SourceOrigin.DIRECT_SOURCE},
                source_languages={SRC: Language.SYSTEMVERILOG}, tool_version="t",
                created_at="2026-01-01T00:00:00+00:00")
    base.update(over)
    return NormalizationContext(**base)


def norm(exp=None, c=None):
    return ModelNormalizer().normalize([exp or export()], c or ctx())


def test_normalization_is_deterministic():
    a, b = norm(), norm()
    assert a == b
    assert a.snapshot_id.startswith("snap-")


def test_snapshot_id_changes_with_each_input():
    base = norm().snapshot_id
    other_hash = export(files=[RawFile(path=SRC, sha256="b" * 64, size_bytes=10,
                                       bytes_match_compiler_text=True, included=False)])
    assert norm(other_hash).snapshot_id != base
    assert norm(c=ctx(config={"k": 2})).snapshot_id != base
    assert norm(c=ctx(tool_version="t2")).snapshot_id != base
    assert norm(export(frontend_version="2")).snapshot_id != base


def test_ids_and_relative_paths():
    m = norm()
    assert m.files[0].id == "file:rtl/a.sv" and m.files[0].rel_path == "rtl/a.sv"
    d = m.definitions[0]
    assert d.id == "def:sv:work:m"
    assert m.ports[0].id == "def:sv:work:m/port:clk" and m.ports[0].signal_id == "def:sv:work:m/sig:clk"
    assert m.signals[0].port_id == m.ports[0].id
    assert m.instances[0].id == "inst:m" and m.instances[0].is_top


def test_regions_are_deduplicated_and_carry_hash():
    m = norm()
    # port and its signal share the same location -> one region
    assert m.ports[0].region_id == m.signals[0].region_id
    assert len({r.id for r in m.regions}) == len(m.regions)
    assert all(r.source_sha256 == "a" * 64 for r in m.regions)


@pytest.mark.parametrize("raw_origin, declared, expected", [
    ("direct", SourceOrigin.DIRECT_SOURCE, SourceOrigin.DIRECT_SOURCE),
    ("direct", SourceOrigin.GENERATED_SOURCE, SourceOrigin.GENERATED_SOURCE),
    ("direct", SourceOrigin.VENDOR_SOURCE, SourceOrigin.VENDOR_SOURCE),
    ("included", SourceOrigin.DIRECT_SOURCE, SourceOrigin.INCLUDED_SOURCE),
    ("macro", SourceOrigin.GENERATED_SOURCE, SourceOrigin.MACRO_EXPANSION),
])
def test_origin_policy(raw_origin, declared, expected):
    d = export().definitions[0].model_copy(update={"location": loc(origin=raw_origin, s=5, e=8)})
    m = norm(export(definitions=[d]), ctx(source_origins={SRC: declared}))
    assert next(r for r in m.regions if r.id == m.definitions[0].region_id).origin == expected


def test_undeclared_file_is_included_source():
    m = norm(c=ctx(source_origins={}))
    assert m.files[0].origin == SourceOrigin.INCLUDED_SOURCE
    assert all(r.origin == SourceOrigin.INCLUDED_SOURCE for r in m.regions)


def test_location_in_unknown_file_falls_back_to_text():
    diag = RawDiagnostic(severity="warning", stage="elaborate", code="c", message="m",
                         location=loc(file="/elsewhere/x.sv"))
    m = norm(export(diagnostics=[diag]))
    d = m.diagnostics[0]
    assert d.region_id is None and d.location_text == "/elsewhere/x.sv:1:1"


def test_failed_export_gives_failed_snapshot_without_model():
    diag = RawDiagnostic(severity="error", stage="parse", code="x", message="boom",
                         location=loc(s=2, e=3))
    m = norm(export(succeeded=False, definitions=[], instances=[], top_paths=[],
                    diagnostics=[diag]))
    assert m.compilation.status == SnapshotStatus.FAILED and m.error_count == 1
    assert not m.definitions and m.diagnostics[0].region_id


def test_connections_and_expressions():
    inst = RawInstance(
        path="m.u", name="u", definition_name="m", parent_path="m",
        connections=[RawConnection(port_name="clk", expression_text="clk", expression_kind="NamedValue",
                                   location=loc(s=6, e=9)),
                     RawConnection(port_name="nope", expression_text=None)])
    e = export()
    m = norm(export(instances=[*e.instances, inst]))
    c = {x.port_name: x for x in m.port_connections}
    assert c["clk"].port_id == "def:sv:work:m/port:clk" and c["clk"].expression_id == "inst:m.u/conn:clk/expr"
    assert c["nope"].port_id is None and c["nope"].expression_id is None
    assert m.instances[1].parent_id == "inst:m"


def test_integrity_violations_are_errors_not_guesses():
    bad_inst = RawInstance(path="m.u", name="u", definition_name="ghost", parent_path="m")
    with pytest.raises(ModelIntegrityError, match="unknown definition"):
        norm(export(instances=[*export().instances, bad_inst]))

    orphan = RawInstance(path="x.y", name="y", definition_name="m", parent_path="x")
    with pytest.raises(ModelIntegrityError, match="missing parent"):
        norm(export(instances=[*export().instances, orphan]))

    dup_port = export().definitions[0]
    dup_port = dup_port.model_copy(update={"ports": dup_port.ports * 2})
    with pytest.raises(ModelIntegrityError, match="duplicate port"):
        norm(export(definitions=[dup_port]))


def test_hash_helper_sanity():  # guards the 64-hex assumption used by SourceFile.sha256
    assert len(hashlib.sha256(b"").hexdigest()) == 64
