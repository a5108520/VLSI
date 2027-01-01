import json

import pytest

from socrtl.services.ecr_service import EcrError, export_ecr, new_ecr


def test_ecr_new_and_export_lists_its_applied_changes(tmp_path):
    folder = new_ecr(tmp_path, "ecr0001", "Add <Q-channel>")
    assert folder == tmp_path / "spec" / "ecr" / "ECR0001"
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "ECR0001")
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "../x1")
    for name, ref in (("c1", "ECR0001"), ("c2", "ECR0002")):
        (tmp_path / "changes" / name).mkdir(parents=True)
        (tmp_path / "changes" / name / "applied.json").write_text(json.dumps(
            {"applied_at": "2026-12-31T00:00:00+00:00", "summary": [f"edit of {name}"], "trace": {"refs": [ref]}}))
    page = export_ecr(tmp_path, "ECR0001", tmp_path / "changes").read_text(encoding="utf-8")
    assert "Add &lt;Q-channel&gt;" in page and "not decided" in page and "Background / Problem" in page
    assert "edit of c1" in page and "edit of c2" not in page


def test_ecr_export_refuses_a_broken_file(tmp_path):
    (new_ecr(tmp_path, "ECR0003") / "ecr.yaml").write_text("collaterals: [RTL]\n")
    with pytest.raises(EcrError):
        export_ecr(tmp_path, "ECR0003")


def test_ecr_follows_trace_settings_and_embeds_pictures(tmp_path):
    (tmp_path / "project.yaml").write_text('trace:\n  links:\n    RM: "http://redmine/issues/{n}"\n')
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "ECR1")
    folder = new_ecr(tmp_path, "ECR0004")
    spec = folder / "ecr.yaml"
    spec.write_text(spec.read_text().replace("redmine: ''", "redmine: RM304108"))
    (folder / "images").mkdir()
    (folder / "images" / "a.png").write_bytes(b"png")
    (folder / "rationale.md").write_text("![shot](images/a.png)\n")
    page = export_ecr(tmp_path, "ECR0004").read_text(encoding="utf-8")
    assert 'href="http://redmine/issues/304108"' in page and "data:image/png;base64," in page


def test_ecr_shows_in_the_spec_of_its_ips_and_a_broken_one_is_said(tmp_path):
    from socrtl.services.ecr_service import record, records_of
    from socrtl.services.spec_export import render_spec
    from socrtl.services.spec_service import new_spec

    folder = new_ecr(tmp_path, "ECR0005", "Widen <cfg>")
    spec = folder / "ecr.yaml"
    spec.write_text(spec.read_text().replace("ips: []", "ips: [dma]"))
    (folder / "rationale.md").write_text("# Rationale\n\n## Background\n\nToo narrow.\n")
    assert record(tmp_path, "ECR0005")["why"] == "Too narrow." and record(tmp_path, "ECR0009") is None
    new_spec(None, tmp_path, "dma")
    page = render_spec(None, tmp_path, "dma")
    assert "ECR history" in page and "Widen &lt;cfg&gt;" in page and "Too narrow." in page
    spec.write_text("collaterals: [RTL]\n")
    assert "cannot be read" in record(tmp_path, "ECR0005")["title"] and records_of(tmp_path, "dma") == []
