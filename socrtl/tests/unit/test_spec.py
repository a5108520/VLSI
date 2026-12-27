"""Spec Studio: spec new and spec export."""

from __future__ import annotations

import pytest
import yaml

from socrtl.services.spec_export import export_spec, markdown
from socrtl.services.spec_service import SpecError, check_spec, new_spec, refresh_spec

from .test_export import soc  # noqa: F401  (fixture: a compiled design)


def test_new_spec_takes_ports_and_refuses_an_existing_one(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    folder = new_spec(m, tmp_path, "top")
    data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8"))
    top = next(i for i in m.instances if i.path == m.project.top)
    ports = {e.name for e in m.endpoints if e.instance_id == top.id and str(getattr(e.kind, "value", e.kind)).lower() == "port"}
    assert {p["name"] for p in data["ports"]} == ports
    assert "### Operation" in (folder / "sections" / "blocks.md").read_text(encoding="utf-8")
    with pytest.raises(SpecError):
        new_spec(m, tmp_path, "top")


def test_export_shows_written_text_and_never_overwrites(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    folder = new_spec(m, tmp_path, "top")
    (folder / "sections" / "function.md").write_text("# Functional description\n\nRound-robin <arbiter>.\n",
                                                     encoding="utf-8")
    out = export_spec(m, tmp_path, "top")
    h = out.read_text(encoding="utf-8")
    assert out.parent.name == "spec" and "Round-robin &lt;arbiter&gt;." in h and 'id="sec-operation"' in h
    assert "<!--" not in h.split("<body>", 1)[1]
    with pytest.raises(SpecError):
        export_spec(m, tmp_path, "top", out)


def test_check_and_refresh_keep_descriptions_and_delete_nothing(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    f = new_spec(m, tmp_path, "top") / "spec.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    first = data["ports"][0]
    first.update(width="99", description="mine")
    data["ports"].append({"name": "gone", "state": "real"})
    data["ports"].append({"name": "later", "state": "planned"})
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    problems = check_spec(m, tmp_path, "top")
    assert any(f"port {first['name']}: width: 99" in p for p in problems)
    assert "port gone: in the spec, not in the RTL" in problems and not any("later" in p for p in problems)
    assert any(p.startswith("section blocks:") for p in problems)
    refresh_spec(m, tmp_path, "top")
    ports = {p["name"]: p for p in yaml.safe_load(f.read_text(encoding="utf-8"))["ports"]}
    assert ports[first["name"]]["description"] == "mine" and ports[first["name"]]["width"] != "99"
    assert ports["gone"]["missing"] and ports["later"]["state"] == "planned"


def test_markdown_table_and_code():
    h = markdown("| A | B |\n|---|---|\n| 1 | `x` |\n\n```\n<raw>\n```\n")
    assert "<th>A</th>" in h and "<td><code>x</code></td>" in h and "&lt;raw&gt;" in h