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