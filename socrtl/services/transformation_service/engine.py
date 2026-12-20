"""Transformation engine: semantic operations -> one atomic, reproducible plan.

    operations --(resolve + preconditions)--> text edits --(dry-run apply)--> unified diff

Nothing is written. A plan is *atomic*: if any operation fails a precondition, the whole plan
is REJECTED, carries every reason, and contains no edits. Edits from all operations are applied
together in memory (hash-checked, overlap-checked) so conflicts between operations are caught
at planning time, not by a half-applied workspace.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from socrtl.model.schema import DesignModel
from socrtl.source.patch_engine import (
    PatchError,
    apply_edits,
    make_patch,
    sha256_bytes,
)

from .context import PlanContext, Reject
from .models import (
    ABSENT,
    AddIP,
    AddPort,
    AddSignal,
    Connect,
    Disconnect,
    Operation,
    Precondition,
    Reconnect,
    ChangeIPVersion,
    RemoveIP,
    RemovePort,
    ReplaceIP,
    SetParameter,
    ExtractFilelist,
    EditFile,
    CreateFile,
    AddSources,
    RemoveSources,
    AddCatalog,
    ExtractHierarchy,
    BulkConnect,
    BulkDisconnect,
    BulkSetParameter,
    FlattenInstance,
    MoveInstance,
    MoveInstanceOut,
    ConvertNamed,
    RemoveSignal,
    RenameLocalSignal,
    TransformationPlan,
)
from .manifest_ops import plan_edit_file, plan_extract_filelist
from .workspace_ops import plan_add_catalog, plan_add_sources, plan_create_file, plan_remove_sources
from .models import CloneInstance, CreateModule, SetTop, WrapTop
from .structure_ops import plan_clone_instance, plan_create_module, plan_set_top, plan_wrap_top
from .restructure import plan_extract_hierarchy
from .restructure2 import plan_flatten_instance, plan_move_instance, plan_move_instance_out
from .rtlstyle import plan_convert_named
from .bulk import plan_bulk_connect, plan_bulk_disconnect, plan_bulk_set_parameter
from .operations import (
    plan_add_ip,
    plan_add_port,
    plan_add_signal,
    plan_connect,
    plan_disconnect,
    plan_change_ip_version,
    plan_remove_ip,
    plan_remove_port,
    plan_replace_ip,
    plan_set_parameter,
    plan_remove_signal,
    plan_rename,
)


def plan_id(base_snapshot: str, operations: list[Operation]) -> str:
    blob = json.dumps({"base": base_snapshot, "ops": [o.model_dump(mode="json") for o in operations]},
                      sort_keys=True)
    return "plan-" + hashlib.sha256(blob.encode()).hexdigest()[:16]


class TransformationEngine:
    def __init__(self, model: DesignModel, root: Path | None = None, project=None, catalog=None) -> None:
        self.model = model
        self.root = root
        self.project = project  # ResolvedProject: manifest path, IP catalogs (needed by add_ip)
        self.catalog = catalog  # IPCatalog override

    def plan(self, operations: list[Operation]) -> TransformationPlan:
        ctx = PlanContext(self.model, self.root, project=self.project, catalog=self.catalog)
        pid = plan_id(self.model.snapshot_id, operations)
        plan = TransformationPlan(plan_id=pid, base_snapshot=self.model.snapshot_id,
                                  operations=operations)
        if self.model.compilation.status.value != "ok":
            plan.status = "REJECTED"
            plan.preconditions = [Precondition(id="base-compiles", description="the base snapshot compiled",
                                               ok=False, detail="the base snapshot has errors")]
            return plan
        if not operations:
            plan.status = "REJECTED"
            plan.preconditions = [Precondition(id="has-operations", description="at least one operation",
                                               ok=False, detail="nothing requested")]
            return plan

        failed = False
        for n, op in enumerate(operations):
            before = len(ctx.preconditions)
            try:
                self._dispatch(ctx, op)
            except Reject as r:
                failed = True
                if not (ctx.preconditions and not ctx.preconditions[-1].ok):  # check() already recorded it
                    ctx.preconditions.append(Precondition(
                        id="rejected", description=f"operation {n} ({op.operation}) can be planned",
                        ok=False, detail=str(r)))
            except ValueError as exc:  # malformed request (e.g. bad bits)
                failed = True
                ctx.preconditions.append(Precondition(
                    id=f"op{n}-invalid", description=f"operation {n} ({op.operation}) is well-formed",
                    ok=False, detail=str(exc)))
            for p in ctx.preconditions[before:]:
                p.id = f"op{n}:{p.id}"
        plan.preconditions = ctx.preconditions
        if failed:
            plan.status = "REJECTED"
            return plan

        # all operations together: hashes, overlaps, range checks
        try:
            new = apply_edits(ctx.edits, ctx.read, ctx.creates, lambda rel: ctx.tree_path(rel).exists())
        except PatchError as exc:
            plan.status = "REJECTED"
            plan.preconditions.append(Precondition(
                id="edits-consistent", description="the combined edits apply cleanly", ok=False,
                detail=str(exc)))
            return plan
        plan.preconditions.append(Precondition(
            id="edits-consistent", description="the combined edits apply cleanly (hashes, overlaps)",
            ok=True))
        made = {c.file for c in ctx.creates}
        old = {rel: ctx.read(rel) for rel in new if rel not in made}
        plan.edits = sorted(ctx.edits, key=lambda e: (e.file, e.start_byte, e.end_byte))
        plan.creates = sorted(ctx.creates, key=lambda c: c.file)
        plan.files_affected = sorted(new)
        plan.original_hashes = {rel: (ABSENT if rel in made else sha256_bytes(old[rel])) for rel in sorted(new)}
        plan.result_hashes = {rel: sha256_bytes(b) for rel, b in sorted(new.items())}
        plan.patch = make_patch({rel: (None if rel in made else old[rel], new[rel]) for rel in new})
        plan.affected_objects = sorted(dict.fromkeys(ctx.affected))
        plan.expectations = ctx.expectations
        plan.report = {"summary": ctx.notes, "files": plan.files_affected,
                       "edit_count": len(plan.edits), "patch_lines": plan.patch.count("\n")}
        if ctx.promotions:
            plan.report["promotions"] = ctx.promotions
        plan.report.update(ctx.report_extra)
        plan.status = "PLANNED"
        return plan

    @staticmethod
    def _dispatch(ctx: PlanContext, op: Operation) -> None:
        if isinstance(op, AddPort):
            plan_add_port(ctx, op)
        elif isinstance(op, RemovePort):
            plan_remove_port(ctx, op)
        elif isinstance(op, AddSignal):
            plan_add_signal(ctx, op)
        elif isinstance(op, RemoveSignal):
            plan_remove_signal(ctx, op)
        elif isinstance(op, RenameLocalSignal):
            plan_rename(ctx, op)
        elif isinstance(op, Connect):
            plan_connect(ctx, op, "connect")
        elif isinstance(op, Reconnect):
            plan_connect(ctx, op, "reconnect")
        elif isinstance(op, Disconnect):
            plan_disconnect(ctx, op)
        elif isinstance(op, AddIP):
            plan_add_ip(ctx, op)
        elif isinstance(op, RemoveIP):
            plan_remove_ip(ctx, op)
        elif isinstance(op, ReplaceIP):
            plan_replace_ip(ctx, op)
        elif isinstance(op, ChangeIPVersion):
            plan_change_ip_version(ctx, op)
        elif isinstance(op, SetParameter):
            plan_set_parameter(ctx, op)
        elif isinstance(op, ExtractFilelist):
            plan_extract_filelist(ctx, op)
        elif isinstance(op, EditFile):
            plan_edit_file(ctx, op)
        elif isinstance(op, ExtractHierarchy):
            plan_extract_hierarchy(ctx, op)
        elif isinstance(op, BulkConnect):
            plan_bulk_connect(ctx, op)
        elif isinstance(op, BulkDisconnect):
            plan_bulk_disconnect(ctx, op)
        elif isinstance(op, BulkSetParameter):
            plan_bulk_set_parameter(ctx, op)
        elif isinstance(op, FlattenInstance):
            plan_flatten_instance(ctx, op)
        elif isinstance(op, MoveInstance):
            plan_move_instance(ctx, op)
        elif isinstance(op, MoveInstanceOut):
            plan_move_instance_out(ctx, op)
        elif isinstance(op, ConvertNamed):
            plan_convert_named(ctx, op)
        elif isinstance(op, CreateFile):
            plan_create_file(ctx, op)
        elif isinstance(op, AddSources):
            plan_add_sources(ctx, op)
        elif isinstance(op, RemoveSources):
            plan_remove_sources(ctx, op)
        elif isinstance(op, AddCatalog):
            plan_add_catalog(ctx, op)
        elif isinstance(op, CloneInstance):
            plan_clone_instance(ctx, op)
        elif isinstance(op, CreateModule):
            plan_create_module(ctx, op)
        elif isinstance(op, SetTop):
            plan_set_top(ctx, op)
        elif isinstance(op, WrapTop):
            plan_wrap_top(ctx, op)
        else:  # pragma: no cover - the discriminated union makes this unreachable
            raise Reject(f"unsupported operation {op!r}")
