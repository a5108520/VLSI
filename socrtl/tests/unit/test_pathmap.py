"""Path style for files written outside their original place: relative / absolute / ${VAR} from project.yaml env:."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from socrtl.services.project_service.models import ProjectError, norm_path
from socrtl.services.project_service.pathmap import (
    add_env_variables,
    declared_variables,
    propose,
    render,
    suggest_variable,
)

HEAD = 'schema_version: "1.0"\nproject: {name: t, top: top}\nsources:\n  - language: systemverilog\n    files: [rtl/top.sv]\n'


def manifest(tmp_path: Path, extra: str = "", nl: str = "\n") -> Path:
    m = tmp_path / "proj" / "project.yaml"
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_bytes((HEAD + extra).replace("\n", nl).encode())
    return norm_path(m)


# ------------------------------------------------------------------------------ declared variables
def test_declared_variables_resolve_relative_to_the_project_and_chain(tmp_path):
    m = manifest(tmp_path, "env:\n  IP_ROOT: ip\n  GPUBASE: ${IP_ROOT}/gpu\n")
    v = declared_variables(m, env={})
    assert v["IP_ROOT"] == norm_path(m.parent / "ip")
    assert v["GPUBASE"] == norm_path(m.parent / "ip" / "gpu")


def test_the_environment_wins_over_the_default(tmp_path):
    m = manifest(tmp_path, "env:\n  GPUBASE: ip/gpu\n")
    other = norm_path(tmp_path / "elsewhere")
    assert declared_variables(m, env={"GPUBASE": str(other)})["GPUBASE"] == other


def test_no_env_section_means_no_variables_and_the_shell_is_never_offered(tmp_path):
    m = manifest(tmp_path)
    assert declared_variables(m, env={"HOME": str(tmp_path), "PATH": str(tmp_path)}) == {}


# ------------------------------------------------------------------------------ propose / render
def test_the_deepest_variable_wins(tmp_path):
    m = manifest(tmp_path, "env:\n  IP_ROOT: ip\n  GPUBASE: ${IP_ROOT}/gpu\n")
    v = declared_variables(m, env={})
    f = norm_path(m.parent / "ip" / "gpu" / "rtl" / "a.sv")
    p = propose(f, m.parent / "filelists", v)
    assert [x.text for x in p.variables] == ["${GPUBASE}/rtl/a.sv", "${IP_ROOT}/gpu/rtl/a.sv"]
    assert p.recommended == "variable"
    assert render(p, "variable") == "${GPUBASE}/rtl/a.sv"
    assert render(p, "variable", "IP_ROOT") == "${IP_ROOT}/gpu/rtl/a.sv"
    assert render(p, "relative") == "../ip/gpu/rtl/a.sv"
    assert render(p, "absolute") == f.as_posix()


def test_a_variable_does_not_match_a_sibling_folder_with_the_same_prefix(tmp_path):
    m = manifest(tmp_path, "env:\n  GPU: ip/gpu\n")
    v = declared_variables(m, env={})
    p = propose(norm_path(m.parent / "ip" / "gpu2" / "a.sv"), m.parent, v)
    assert p.variables == [] and p.recommended == "relative"


def test_a_file_outside_every_variable_has_only_relative_and_absolute(tmp_path):
    p = propose(norm_path(tmp_path / "x" / "a.sv"), tmp_path / "out", {})
    assert p.variables == [] and p.relative == "../x/a.sv"
    with pytest.raises(ProjectError, match="no variable"):
        render(p, "variable")


def test_render_refuses_a_wrong_variable_and_an_unknown_style(tmp_path):
    m = manifest(tmp_path, "env:\n  GPU: ip/gpu\n")
    v = declared_variables(m, env={})
    p = propose(norm_path(m.parent / "ip" / "gpu" / "a.sv"), m.parent, v)
    with pytest.raises(ProjectError, match="does not contain"):
        render(p, "variable", "OTHER")
    with pytest.raises(ProjectError, match="unknown path style"):
        render(p, "logical")


# ------------------------------------------------------------------------------ suggest_variable
def test_suggest_variable_uses_the_common_folder_and_avoids_taken_names(tmp_path):
    a = tmp_path / "vendor" / "rtl" / "a.sv"
    b = tmp_path / "vendor" / "inc" / "b.svh"
    name, folder = suggest_variable([a, b], set())
    assert name == "VENDOR_ROOT" and folder == norm_path(tmp_path / "vendor")
    assert suggest_variable([a, b], {"VENDOR_ROOT"})[0] == "VENDOR_ROOT_2"


def test_suggest_variable_for_one_file_names_its_folder(tmp_path):
    name, folder = suggest_variable([tmp_path / "ipx" / "a.sv"], set())
    assert name == "IPX_ROOT" and folder == norm_path(tmp_path / "ipx")


# ------------------------------------------------------------------------------ add_env_variables
def test_add_to_a_project_without_env_appends_a_section_and_keeps_the_rest(tmp_path):
    m = manifest(tmp_path, "# my comment\n")
    before = m.read_text(encoding="utf-8")
    got = add_env_variables(m, {"VENDOR_ROOT": m.parent / "vendor"})
    assert got == {"VENDOR_ROOT": "vendor"}
    after = m.read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\n"))      # nothing before was touched, comments included
    assert yaml.safe_load(after)["env"] == {"VENDOR_ROOT": "vendor"}
    assert declared_variables(m, env={})["VENDOR_ROOT"] == norm_path(m.parent / "vendor")


def test_add_to_an_existing_env_block_keeps_comments_and_indent(tmp_path):
    m = manifest(tmp_path, "env:\n    IP_ROOT: ip   # the ips\n    # a note\nwaivers: []\n")
    add_env_variables(m, {"NEW_ROOT": m.parent / "new"})
    text = m.read_text(encoding="utf-8")
    assert "    IP_ROOT: ip   # the ips" in text and "    # a note" in text
    assert '    NEW_ROOT: "new"' in text
    data = yaml.safe_load(text)
    assert data["env"] == {"IP_ROOT": "ip", "NEW_ROOT": "new"} and data["waivers"] == []


def test_a_folder_outside_the_project_is_written_absolute(tmp_path):
    m = manifest(tmp_path)
    outside = norm_path(tmp_path / "shared" / "ip")
    add_env_variables(m, {"SHARED": outside})
    assert yaml.safe_load(m.read_text(encoding="utf-8"))["env"]["SHARED"] == outside.as_posix()


def test_the_same_value_is_skipped_and_another_value_is_never_overwritten(tmp_path):
    m = manifest(tmp_path, "env:\n  IP_ROOT: ip\n")
    before = m.read_bytes()
    assert add_env_variables(m, {"IP_ROOT": m.parent / "ip"}) == {}
    assert m.read_bytes() == before
    with pytest.raises(ProjectError, match="already defines IP_ROOT"):
        add_env_variables(m, {"IP_ROOT": m.parent / "other"})
    assert m.read_bytes() == before


def test_crlf_line_endings_are_kept(tmp_path):
    m = manifest(tmp_path, "env:\n  A: a\n", nl="\r\n")
    add_env_variables(m, {"B": m.parent / "b"})
    raw = m.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert yaml.safe_load(raw)["env"] == {"A": "a", "B": "b"}


def test_a_flow_mapping_is_not_rewritten_and_the_error_says_what_to_add(tmp_path):
    m = manifest(tmp_path, "env: {A: a}\n")
    before = m.read_bytes()
    with pytest.raises(ProjectError, match="flow mapping"):
        add_env_variables(m, {"B": m.parent / "b"})
    assert m.read_bytes() == before


def test_a_bad_name_writes_nothing(tmp_path):
    m = manifest(tmp_path)
    before = m.read_bytes()
    with pytest.raises(ProjectError, match="not a valid variable name"):
        add_env_variables(m, {"1BAD": m.parent / "b"})
    assert m.read_bytes() == before