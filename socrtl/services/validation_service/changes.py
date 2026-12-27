"""Change sets on disk, replay, and apply.

    changes/
      change-plan.json    operations, preconditions, edits, expectations, hashes (reproducible)
      rtl-change.patch    the unified diff (standard: `patch -p1` / `git apply`)
      validation.json     the validation pipeline result
      backup/             (after apply) the original bytes of every file the apply wrote
      applied.json        (after apply) when, which files, which ones the change created; trace: ECR numbers, reason, by
      trace-amend.json    (optional) later corrections of the ECR numbers (appended, services.trace_service)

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


# stages that must pass even for an override: the patched design must still build (never leave the project uncompilable)
MUST_PASS = ("patch_consistency", "workspace", "parse", "compile", "elaborate")


def override_blockers(plan: TransformationPlan) -> list[str]:
    """Why a FAILED change set cannot be applied even with an override (empty = it can, after review)."""
    v = plan.validation
    if v is None:
        return ["the change set was never validated (plan it with validation first)"]
    st = {s.name: s for s in v.stages}
    return [f"{n}: {st[n].detail or st[n].status}" if n in st else f"{n}: did not run"
            for n in MUST_PASS if n not in st or st[n].status != "PASS"]


def apply_change_set(plan: TransformationPlan, project_root: Path, record_dir: Path | None = None,
                     override_reason: str | None = None, trace: dict | None = None) -> list[str]:
    """Apply a validated change set to the real tree. Returns the files written.
    Refuses unless: validation passed, every base file is byte-identical to the plan's
    original, and the patch reproduces exactly the planned result hashes.
    ``record_dir`` (the change-set directory): keep a backup of the originals there, so it can be reverted.
    ``override_reason``: apply a FAILED change set after review - only when the patched design still parses, compiles
    and elaborates (:data:`MUST_PASS`); the reason and the failed stages are recorded with the apply.
    ``trace``: the request numbers / reason / author of the apply (services.trace_service.check), recorded with it."""
    override = None
    if plan.validation is None or not plan.validation.passed:
        if not (override_reason and override_reason.strip()):
            raise ChangeSetError("refusing to apply: the change set is not VALIDATED (validation.json did not pass); "
                                 "after review it can be applied with an override and a reason")
        blockers = override_blockers(plan)
        if blockers:
            raise ChangeSetError("refusing to apply even with an override: the patched design does not build ("
                                 + "; ".join(blockers) + ")")
        override = {"reason": override_reason.strip(),
                    "failed_stages": [f"{s.name}: {s.detail}" for s in plan.validation.stages if s.status == "FAIL"],
                    "new_errors": list(plan.validation.new_errors)}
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
        reverted_f = record_dir / "reverted.json"
        if reverted_f.is_file():
            reverted_f.unlink()  # redoing a previously reverted plan: avoid duplicate Applied + Reverted history entries
        (record_dir / APPLIED).write_text(json.dumps({
            "plan_id": plan.plan_id, "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "project_root": str(root), "files": sorted(new), "created": created,
            "summary": plan.report.get("summary", []), "operations": [o.operation for o in plan.operations],
            **({"override": override} if override else {}),
            **({"trace": trace} if trace else {}),
        }, indent=2), encoding="utf-8")
    for rel, data in new.items():  # all verified: now write (temp file + replace per file)
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".socbuilder-tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    return sorted(new)


def can_reapply(record_dir: Path, project_root: Path) -> tuple[bool, str]:
    """Check whether a change set on disk can be (re-)applied to ``project_root`` solely from its recorded
    ``original_hashes`` (does NOT require ``plan.base_snapshot`` to still exist in the snapshot DB)."""
    try:
        plan = load_change_set(record_dir)
    except ChangeSetError as exc:
        return False, str(exc)
    if (record_dir / APPLIED).is_file():
        return False, f"change set {plan.plan_id} is already applied"
    root = project_root.resolve()
    for rel, want in plan.original_hashes.items():
        p = root / rel
        if want == ABSENT:
            if p.exists():
                return False, f"{rel} now exists"
            continue
        if not p.is_file():
            return False, f"{rel} does not exist under {root}"
        if sha256_bytes(p.read_bytes()) != want:
            return False, f"{rel} changed since the change was planned"
    return True, ""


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
    """Applied and reverted change sets under ``changes_root``, newest first; ``trace`` = the ECR numbers / reason as
    reports show them (amendments applied)."""
    from socrtl.services.trace_service import effective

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
                out.append({**info, "state": state, "plan_dir": d.name, "trace": effective(d, info)})
    return sorted(out, key=lambda x: x.get("reverted_at") or x.get("applied_at") or "", reverse=True)
