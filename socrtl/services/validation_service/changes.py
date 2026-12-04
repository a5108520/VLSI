"""Change sets on disk, replay, and apply.

    changes/
      change-plan.json    operations, preconditions, edits, expectations, hashes (reproducible)
      rtl-change.patch    the unified diff (standard: `patch -p1` / `git apply`)
      validation.json     the validation pipeline result
      backup/             (after apply) the original bytes of every file the apply wrote
      applied.json        (after apply) when, which files, which ones the change created

``revert`` restores the backup, but only while every written file is still exactly what the apply produced: an edit made
after it (by hand or by a later change set) makes the revert refuse instead of silently losing that edit.

``apply`` is the only step that touches the original tree, and only for a VALIDATED change set
whose base files are byte-identical to what was planned against.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import socrtl
from socrtl.model.schema import DesignModel
from socrtl.services.transformation_service import TransformationEngine
from socrtl.services.transformation_service.models import ABSENT, TransformationPlan, ValidationResult
from socrtl.source.patch_engine import apply_patch, sha256_bytes

PLAN, PATCH, VALIDATION = "change-plan.json", "rtl-change.patch", "validation.json"
BACKUP, APPLIED = "backup", "applied.json"


class ChangeSetError(Exception):
    pass


def write_change_set(plan: TransformationPlan, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = plan.model_dump(mode="json", exclude={"patch", "validation"})
    doc["tool_version"] = socrtl.__version__
    doc["created_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    (out_dir / PLAN).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    (out_dir / PATCH).write_bytes(plan.patch.encode("utf-8"))
    val = plan.validation.model_dump(mode="json") if plan.validation else None
    (out_dir / VALIDATION).write_text(json.dumps(
        val if val is not None else {"passed": False, "stages": [], "note": "not validated"}, indent=2),
        encoding="utf-8")
    return out_dir


def load_change_set(out_dir: Path) -> TransformationPlan:
    try:
        doc = json.loads((out_dir / PLAN).read_text("utf-8"))
        patch = (out_dir / PATCH).read_bytes().decode("utf-8")
        val = json.loads((out_dir / VALIDATION).read_text("utf-8"))
    except FileNotFoundError as exc:
        raise ChangeSetError(f"incomplete change set in {out_dir}: {exc.filename} is missing") from exc
    doc.pop("tool_version", None)
    doc.pop("created_at", None)
    plan = TransformationPlan.model_validate({**doc, "patch": patch})
    if val.get("stages"):
        plan.validation = ValidationResult.model_validate(val)
    return plan


def replay(plan: TransformationPlan, base: DesignModel, root: Path | None = None, project=None,
           catalog=None) -> list[str]:
    """Re-derive the plan from its operations and the base snapshot. Returns the differences
    (empty list == the change is reproducible from change-plan.json)."""
    if base.snapshot_id != plan.base_snapshot:
        return [f"base snapshot is {base.snapshot_id}, the plan was made against {plan.base_snapshot}"]
    again = TransformationEngine(base, root, project, catalog).plan(list(plan.operations))
    out = []
    if again.status != "PLANNED":
        out.append(f"re-planning is {again.status}: {[p.detail for p in again.failures()][:2]}")
        return out
    key = lambda p: ([(e.file, e.start_byte, e.end_byte, e.replacement, e.expected_original_hash)  # noqa: E731
                      for e in p.edits], [(c.file, c.content) for c in p.creates])
    if key(again) != key(plan):
        out.append("the regenerated edits differ from the recorded edits")
    if again.patch != plan.patch:
        out.append("the regenerated patch differs from the recorded patch")
    if again.plan_id != plan.plan_id:
        out.append("plan id differs")
    return out


def apply_change_set(plan: TransformationPlan, project_root: Path, record_dir: Path | None = None) -> list[str]:
    """Apply a validated change set to the real tree. Returns the files written.
    Refuses unless: validation passed, every base file is byte-identical to the plan's
    original, and the patch reproduces exactly the planned result hashes.
    ``record_dir`` (the change-set directory): keep a backup of the originals there, so it can be reverted."""
    if plan.validation is None or not plan.validation.passed:
        raise ChangeSetError("refusing to apply: the change set is not VALIDATED (validation.json did not pass)")
    root = project_root.resolve()
    cur: dict[str, bytes] = {}
    for rel, want in plan.original_hashes.items():
        p = root / rel
        if want == ABSENT:
            if p.exists():
                raise ChangeSetError(f"refusing to apply: {rel} now exists (the plan creates it)")
            continue
        if not p.is_file():
            raise ChangeSetError(f"refusing to apply: {rel} does not exist under {root}")
        cur[rel] = p.read_bytes()
        if sha256_bytes(cur[rel]) != want:
            raise ChangeSetError(f"refusing to apply: {rel} changed since the change was planned "
                                 "(re-plan against a fresh compile)")
    new = apply_patch(plan.patch, lambda rel: cur[rel])
    for rel, want in plan.result_hashes.items():
        if sha256_bytes(new[rel]) != want:
            raise ChangeSetError(f"refusing to apply: the patch does not reproduce the validated result of {rel}")
    if record_dir is not None:
        if (record_dir / APPLIED).is_file():
            raise ChangeSetError(f"refusing to apply: change set {plan.plan_id} is already applied (revert it first)")
        for rel, data in cur.items():
            b = record_dir / BACKUP / rel
            b.parent.mkdir(parents=True, exist_ok=True)
            b.write_bytes(data)
        created = sorted(rel for rel, want in plan.original_hashes.items() if want == ABSENT)
        (record_dir / APPLIED).write_text(json.dumps({
            "plan_id": plan.plan_id, "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "project_root": str(root), "files": sorted(new), "created": created,
            "summary": plan.report.get("summary", []), "operations": [o.operation for o in plan.operations],
        }, indent=2), encoding="utf-8")
    for rel, data in new.items():  # all verified: now write (temp file + replace per file)
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".socbuilder-tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    return sorted(new)


def applied_info(record_dir: Path) -> dict | None:
    f = record_dir / APPLIED
    return json.loads(f.read_text("utf-8")) if f.is_file() else None


def revert_change_set(record_dir: Path, project_root: Path | None = None) -> list[str]:
    """Undo an applied change set: restore the original bytes, delete the files it created. Refuses if any written
    file differs from what the apply produced (it was edited afterwards: revert the later change first)."""
    info = applied_info(record_dir)
    if info is None:
        raise ChangeSetError(f"change set in {record_dir} has not been applied (nothing to revert)")
    plan = load_change_set(record_dir)
    root = Path(project_root or info["project_root"]).resolve()
    for rel in info["files"]:
        p = root / rel
        if not p.is_file():
            raise ChangeSetError(f"refusing to revert: {rel} no longer exists under {root}")
        if sha256_bytes(p.read_bytes()) != plan.result_hashes.get(rel):
            raise ChangeSetError(f"refusing to revert: {rel} was changed after this change set was applied "
                                 "(revert the later change first, or restore the file by hand)")
    for rel in info["files"]:
        p = root / rel
        if rel in info["created"]:
            p.unlink()
            continue
        tmp = p.with_name(p.name + ".socbuilder-tmp")
        tmp.write_bytes((record_dir / BACKUP / rel).read_bytes())
        tmp.replace(p)
    done = dict(info, reverted_at=datetime.now(UTC).isoformat(timespec="seconds"))
    (record_dir / APPLIED).unlink()
    (record_dir / "reverted.json").write_text(json.dumps(done, indent=2), encoding="utf-8")
    return sorted(info["files"])


def change_history(changes_root: Path) -> list[dict]:
    """Applied and reverted change sets under ``changes_root``, newest first."""
    out = []
    if not changes_root.is_dir():
        return out
    for d in changes_root.iterdir():
        for name, state in ((APPLIED, "applied"), ("reverted.json", "reverted")):
            f = d / name
            if f.is_file():
                try:
                    info = json.loads(f.read_text("utf-8"))
                except ValueError:
                    continue
                out.append({**info, "state": state})
    return sorted(out, key=lambda x: x.get("reverted_at") or x.get("applied_at") or "", reverse=True)
