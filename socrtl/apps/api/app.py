"""REST API (FastAPI; OpenAPI at /openapi.json, docs at /docs).

Read-only over the normalized model. The GUI and any other client talk to this; nobody
sends raw RTL. Edit endpoints (semantic operations only) are added in later phases.

All object identifiers are passed as *query parameters* (paths contain ``[0]`` and ``.``),
all graph endpoints take ``max_nodes`` (default 500) so a client can never pull the whole
design. Errors: unknown object -> 404 with a suggestion; invalid request -> 422.
"""

from __future__ import annotations

import os
import re
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from threading import RLock
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.gzip import GZipMiddleware

import socrtl
from socrtl.model.persistence import SnapshotStore, StoreError
from socrtl.model.schema import Severity, SnapshotStatus
from socrtl.services.check_service import filter_findings, sort_for_display
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.connection_service import propose_draw, rank_candidates
from socrtl.services.interface_service import find_links
from socrtl.services.ip_service import IPCatalog, IPError
from socrtl.services.project_service import load_project
from socrtl.services import trace_service as TR
from socrtl.services.query_service import DEFAULT_MAX_NODES, QueryError, QueryService
from socrtl.services.query_service.portgroups import GROUPS, port_group
from socrtl.services.query_service.schematic import SchGraph, prune_schematic_index, scope_graph
from socrtl.services.transformation_service import Operation, TransformationEngine
from socrtl.services.validation_service import (
    ChangeSetError,
    apply_change_set,
    change_history,
    revert_change_set,
    load_change_set,
    validate_plan,
    write_change_set,
)

STATIC_DIR = Path(__file__).parent / "static"
class ExportBody(BaseModel):
    include_patch: bool = True
    include_provenance: bool = True
    top_strategy: str = "GENERATED_WRAPPER"
    closure_mode: str | None = None
    include_binds: bool = False
    selection: list[str] = []
    selection_set: str | None = None
    mode: str = "SELECTION"
    materialization: str = "COPY"
    output_directory: str = ""
    run: str | None = None                 # the output run this export belongs to (recorded in run.yaml)
    wrapper_name: str | None = None
    boundary_actions: dict[str, dict[str, str]] = {}
    boundary_reviewed: bool = False
    baseline_snapshot_id: str | None = None
    baseline_directory: str | None = None
    overwrite_policy: str = "FAIL"
    path_style: str | None = None
    new_variables: dict[str, str] = {}
    apply_variables: bool = False
    snapshot: str | None = None

class DossierBody(BaseModel):
    snapshot: str | None = None
    scope: str | None = None               # None = the whole design; else the selected instance / wrapper path
    scope_kind: str = "real"               # real | virtual (a wrapper / virtual-system structure)
    schematic: dict[str, Any] | None = None  # the laid-out schematic the GUI is showing (nodes/edges/size)
    include_filelist: bool = True
    include_changes: bool = True
    since: str | None = None               # change record since this snapshot (default: the baseline)
    output_path: str | None = None         # when given, the HTML is also written there
    run: str | None = None                 # add to this output run (folder name or path); None = a new run
    save: bool = True                      # also write it into the run: out/out_<scope>_<date>/dossier/


class RunIn(BaseModel):
    what: str = ""
    scope: str | None = None


class FilelistBody(BaseModel):
    run: str | None = None   # an output run (out/out_..../): the filelist is also written to <run>/filelist/
    top_strategy: str | None = None
    include_binds: bool = False
    selection: list[str] = []
    selection_set: str | None = None
    output_format: str = "F_FILELIST"
    closure_mode: str = "COMPILATION"
    path_style: str = "RELATIVE"
    new_variables: dict[str, str] = {}   # VARIABLE style: new env: variables (name -> folder) proposed for the files no variable contains
    apply_variables: bool = False        # write new_variables to project.yaml env: (otherwise only previewed)
    wrapper_name: str | None = None
    boundary_actions: dict[str, dict[str, str]] = {}
    boundary_reviewed: bool = False
    snapshot: str | None = None


class GroupNetsIn(BaseModel):
    instances: list[str]
    snapshot: str | None = None


class ImpactBody(BaseModel):
    paths: list[str]
    snapshot: str | None = None


class BulkBody(BaseModel):
    name: str
    paths: list[str]
    query: str | None = None


class SetBody(BaseModel):
    name: str
    entries: list[str]
    snapshot: str | None = None


PLAN_ID = re.compile(r"^plan-[0-9a-f]{16}$")

# module level: FastAPI resolves postponed annotations against module globals
Snap = Annotated[str | None, Query(description="Snapshot id (default: latest)")]


class EditRequest(BaseModel):
    operations: list[Operation]
    snapshot: str | None = None
    validate_plan: bool = True
    accept_new_findings: bool = False  # new error findings are accepted (listed, not blocking): e.g. a net left floating
    validation_scope: Literal["auto", "full"] = "auto"


class DrawRequest(BaseModel):
    from_pin: str
    to_pin: str
    net_name: str | None = None
    bits: str | None = None
    new_pin: dict[str, Any] | None = None  # {name, width} when one end is the "+ new pin" placeholder
    scope: str | None = None  # the instance whose schematic the wire was drawn in
    snapshot: str | None = None


class WorkspacePathIn(BaseModel):
    path: str
    text: str | None = None


class WorkspaceSaveIn(BaseModel):
    path: str
    text: str
    base_sha256: str


class SearchExportIn(BaseModel):
    query: str
    format: str = "csv"
    paths: list[str] | None = None
    filename: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,80}$")
    snapshot: str | None = None


class SearchGroupPathsIn(BaseModel):
    query: str
    group: str
    snapshot: str | None = None


class RemoteCheckIn(BaseModel):
    url: str


class ConnectIn(BaseModel):
    host: str
    project: str                      # project.yaml path ON THE SERVER
    user: str = ""
    socbuilder: str = ""              # "" = nothing installed there: this app copies SoC Builder over; else an installed one
    folder: str = ""                  # where the copy goes on the server ("" = ~/.socbuilder-server)


class TunnelIn(BaseModel):
    host: str
    user: str = ""
    remote_port: int = 8765
    local_port: int | None = None
    command: str | None = None     # run on the remote side in the same session (e.g. start socbuilder serve)


class RecipeSaveIn(BaseModel):
    name: str
    description: str = ""
    plan_ids: list[str] | None = None       # from change sets (History), oldest first
    steps: list[dict[str, Any]] | None = None  # or explicit steps [{title, operations}]
    variables: dict[str, Any] | None = None
    overwrite: bool = False


class RecipeRunIn(BaseModel):
    from_step: int = 1
    to_step: int | None = None
    variables: dict[str, Any] | None = None
    apply: bool = True                      # False: dry run (plan + validate the first runnable step only)
    skip_done: bool = True
    continue_on_error: bool = False
    refs: list[str] | str | None = None     # ECR numbers for every step of this run (else the step's / recipe's refs:)
    reason: str | None = None               # why, when there is no ECR


class TraceAmendIn(BaseModel):
    plan_id: str
    refs: list[str] | str | None = None
    reason: str | None = None


class TraceReportIn(BaseModel):
    ref: str | None = None                  # only this request (e.g. ECR0001; "(no ECR)": the changes without one)


class ReviewIn(BaseModel):
    since: str | None = None                # snapshot to compare from (default: the first build = baseline)
    title: str | None = None                # also names the report folder
    out: str | None = None                  # folder for the report folder (default: review.reports_dir / reports/review)
    structure: bool = True                  # include the design structure comparison
    equiv: bool = False                     # also check the equivalence of the changed modules and include it
    ref: str | None = None                  # only the changes of this ECR (e.g. ECR0001)
    run: str | None = None                 # an output run (folder name or path): the report goes to <run>/changes/


class EquivIn(BaseModel):
    scope: str | None = None                # instance path (default: the whole design)
    since: str | None = None                # snapshot to compare with: default the previous build; "baseline"; an id
    depth: int = 8                          # clock cycles the proof looks at
    run: str | None = None                 # an output run (folder name or path): the check goes to <run>/equiv/


class ProjectRecipesRunIn(BaseModel):
    dry_run: bool = False                   # plan + validate only, even for apply: auto


class RecipeFileRunIn(RecipeRunIn):
    path: str                               # a recipe .yaml anywhere (on the machine running the server)


class RecipeFileIn(BaseModel):
    path: str
    overwrite: bool = False


class RecipeSettingsIn(BaseModel):
    auto_apply: bool                        # 'socbuilder recipe run NAME' applies without --yes


class RecompileIn(BaseModel):
    checkpoint: bool = False


class SnapSettingsIn(BaseModel):
    auto: bool


class SnapCleanIn(BaseModel):
    keep_last: int = 0
    older_than_days: float | None = None
    include_checkpoints: bool = False
    keep_auto: bool = False
    snapshot_ids: list[str] | None = None   # exactly these (picked in the GUI); the rules above are then ignored
    dry_run: bool = True
    compact: bool = True


class ApplyRequest(BaseModel):
    plan_id: str
    confirm: bool = False
    override_reason: str | None = None  # apply a FAILED change set after review (the patched design must still build)
    refs: list[str] | str | None = None  # ECR / RFQ numbers this change implements (project.yaml trace:)
    reason: str | None = None            # why (needed when there is no ECR and trace.required)


class Summary(BaseModel):
    snapshot_id: str
    project: str
    top: str
    status: str
    compile_pass: bool
    created_at: str
    counts: dict[str, int]
    issues: dict[str, int]
    version: str
    waived: int = 0
    built_by_older: bool = False   # this snapshot was built by an older SoC Builder: Build & Check refreshes the results
    project_dir: str = ""        # the folder of project.yaml: export folders default to <project_dir>/out/...
    outputs_dir: str = ""        # <project>/out: every output run (out_<what>_<date_time>/) goes there


class OpenProjectIn(BaseModel):
    project: str
    rebuild: bool = False


class CompatIn(BaseModel):
    project: str


class BlackboxIn(BaseModel):
    project: str
    modules: list[str] = []
    missing_files: list[str] = []


class NewEmptyIn(BaseModel):
    folder: str            # an empty (or new) folder: the project layout is created in it
    name: str | None = None
    top: str | None = None  # default: top


class NewProjectIn(BaseModel):
    filelist: str
    top: str
    name: str | None = None
    folder: str | None = None  # where project.yaml is written (default: the filelist's folder)


class WaiverFileIn(BaseModel):
    path: str
    idempotent: bool = False


class WaiverIn(BaseModel):
    check: str
    reason: str
    where: str | None = None
    fingerprint: str | None = None
    by: str | None = None
    until: str | None = None
    file: str | None = None


class WaiverUpdateIn(BaseModel):
    reason: str | None = None
    where: str | None = None
    until: str | None = None
    by: str | None = None


class SourceRef(BaseModel):
    object: str
    rel_path: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    origin: str
    text: str
    stale: bool


class FileText(BaseModel):
    rel_path: str
    text: str
    language: str
    stale: bool
    origin: str
    writable: bool


class PortGroupDetail(BaseModel):
    group: str
    ports: list[dict[str, Any]]


class InstanceDetail(BaseModel):
    path: str
    name: str
    definition: str
    definition_kind: str
    parameters: dict[str, str]
    children: int
    port_count: int
    is_top: bool
    port_groups: list[PortGroupDetail]
    issues: dict[str, int]
    source: SourceRef | None


class IoModuleIn(BaseModel):
    module: str


class IoGenerateIn(BaseModel):
    instances: list[str]
    rulesets: list[dict[str, Any]] | None = None
    connectivity: bool = False


class IoLoadIn(BaseModel):
    instances: list[str]
    path: str = ""                       # a file on the server machine (project-relative or absolute)
    text: str | None = None              # or the file's content (an upload from the browser)


class IoResolveIn(IoModuleIn):
    diff: dict[str, Any]
    accept: bool = True


class IoCellIn(IoModuleIn):
    port: str
    column: str
    value: str | None = None
    reason: str = ""


class IoFillIn(IoModuleIn):
    column: str
    value: str
    all: bool = False


class IoBulkFillIn(IoModuleIn):
    value: str = "-"
    columns: list[str] | None = None
    all: bool = False


class IoAcceptIn(IoModuleIn):
    column: str | None = None


class IoBoundaryIn(IoModuleIn):
    path: str
    kind: str | None = None


class IoStructureIn(IoModuleIn):
    structure: dict[str, Any]


class IpNewIn(BaseModel):
    """New IP wizard: ``files`` (project-relative or absolute RTL paths; none = an empty template IP), its top
    ``module``, identity, and optionally the user's edited ip.yaml (``manifest_text``)."""
    files: list[str] = Field(default_factory=list)
    module: str
    name: str
    version: str = "1.0.0"
    vendor: str | None = None
    description: str = ""
    manifest_text: str | None = None
    catalog: str | None = None      # POST /api/ip/new: the catalog directory (default: the first one of the project)
    rtl_text: str | None = None     # RTL typed in the wizard (no files given): written as <module>.sv, the manifest is inferred from it


class EditorLintIn(BaseModel):
    rel_path: str
    text: str
    compile: bool = False     # also compile the design with this buffer (slower; hints alone are instant)


class VsysIn(BaseModel):
    spec: dict[str, Any]
    overwrite: bool = False
    rename_from: str | None = None


class VsysWrapIn(BaseModel):
    spec: dict[str, Any] | None = None
    prefix: str | None = None
    directory: str | None = None
    expose_outputs: bool = True
    plan: bool = False   # True: also plan + validate (recompile) the change set; it is applied with /api/edit/apply
    run: str | None = None   # an existing output run folder to add to (else a new out/out_<system>_rtl_<time>/)


class VsysProjectIn(BaseModel):
    spec: dict[str, Any] | None = None
    folder: str
    inherit: bool = False   # False: start from scratch (only what the draft uses); True: the whole current design + the wrappers
    prefix: str | None = None
    validate: bool = True


class VsysAutoIn(BaseModel):
    spec: dict[str, Any] | None = None
    accept: list[str] | None = None       # decision ids to write into the draft
    min_confidence: float | None = None   # or: every proposal at / above this (0.8 = the high-confidence ones)


class VsysDeriveIn(BaseModel):
    spec: dict[str, Any] | None = None
    overwrite: bool = False
    dry_run: bool = False
    modules: list[str] | None = None


class RecipeTextIn(BaseModel):
    text: str


class IoBulkIn(IoModuleIn):
    columns: list[str]
    template: str
    ports: list[str] | None = None
    match: str | None = None
    direction: str | None = None
    only_empty: bool = False


class IoReachIn(IoModuleIn):
    ports: list[str] | None = None
    level: int
    match: str | None = None
    direction: str | None = None


class IoSuffixIn(IoModuleIn):
    path: str
    suffix: str


class IoColumnsIn(IoModuleIn):
    columns: list[str]


class IoRulesetsIn(IoModuleIn):
    rulesets: list[dict[str, Any]]
    reapply: bool = False


class IoExportIn(IoModuleIn):
    run: str | None = None   # an output run (out/out_..../) to write the .io into: <run>/io/<module>.io
    path: str = ""
    overwrite: bool = False
    dry_run: bool = False


class IoHandoffIn(IoModuleIn):
    run: str | None = None   # an output run to write the handoff into: <run>/io/
    format: str = "csv"
    path: str = ""


class IoRecipeIn(IoModuleIn):
    name: str
    description: str = ""
    overwrite: bool = False


class IoRecipeRunIn(BaseModel):
    instances: list[str] | None = None
    apply: bool = False


def create_app(db_path: str | Path | None = None, project: str | Path | None = None,
               changes_dir: str | Path | None = None, ip_catalogs: list[str | Path] | None = None,
               app_mode: bool = False) -> FastAPI:
    """``app_mode`` (``socbuilder app``): adds ``/api/app/*`` - open / create projects and browse the local disk. Only the
    desktop launcher sets it: it listens on 127.0.0.1 for its own user. ``serve`` never exposes these endpoints."""
    import threading

    from socrtl.buildinfo import code_fingerprint

    # warm the code fingerprint (reads the package's sources: slow on a network install) so the first page does not wait
    threading.Thread(target=code_fingerprint, name="code-fingerprint", daemon=True).start()
    app = FastAPI(title="SoC Builder API", version=socrtl.__version__,
                  description="Compiler-backed SoC query/check API over immutable design snapshots.")
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.exception_handler(StoreError)
    async def _store_error(_request: Request, exc: StoreError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": f"database error: {exc}"})

    lock = RLock()
    cache: dict[tuple[str, str], QueryService] = {}
    graph_cache: OrderedDict[tuple, bytes] = OrderedDict()
    graph_cache_lock = RLock()
    _GRAPH_CACHE_PER_SNAP = 64
    explicit = Path(db_path) if db_path else None
    explicit_project = Path(project) if project else None
    explicit_changes = Path(changes_dir) if changes_dir else None
    explicit_catalogs = [Path(c) for c in (ip_catalogs or [])]

    def db() -> Path:
        from socrtl.apps.cli.dbpath import resolve_db
        if app_mode and explicit is None:   # the desktop app started with no project
            raise HTTPException(409, "no project open: File > Open Project")
        p = resolve_db(explicit)
        if not p.exists():
            raise HTTPException(503, f"database not found: {p} (run 'compile' first)")
        return p

    # the latest snapshot id of each database, keyed on the file's (mtime, size): while design.db is unchanged a request
    # does not open SQLite at all (opening runs the schema setup: slow on a network share, and the GUI makes many requests)
    latest_memo: dict[str, tuple[tuple[int, int], str | None]] = {}
    # what a running Preview & validate is doing: read by GET /api/edit/progress WITHOUT the lock
    vprogress: dict[str, Any] = {"running": False, "started": None, "stage": "", "lines": []}

    def latest_sid(path: Path) -> str | None:
        import time as _time

        try:
            st = path.stat()
            stamp: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
            # a file written in the last 2 s is always re-read: network file systems have coarse timestamps
            if _time.time_ns() - st.st_mtime_ns < 2_000_000_000:
                stamp = None
        except OSError:
            stamp = None
        hit = latest_memo.get(str(path))
        if stamp is not None and hit is not None and hit[0] == stamp:
            return hit[1]
        try:
            store = SnapshotStore(path, read_only=True)
        except StoreError as exc:
            raise HTTPException(409, f"database error: {exc}") from exc
        try:
            sid = store.latest_snapshot_id()
        except StoreError as exc:
            raise HTTPException(409, f"database error: {exc}") from exc
        finally:
            store.close()
        if stamp is not None:
            latest_memo[str(path)] = (stamp, sid)
        else:
            latest_memo.pop(str(path), None)
        return sid

    def svc(snapshot: str | None = None) -> QueryService:
        path = db()
        with lock:
            sid = snapshot or latest_sid(path)
            if sid is None:
                raise HTTPException(404, "no snapshots in the database")
            key = (str(path), sid)
            if key in cache:
                cache[key] = cache.pop(key)   # most recently used last: no database access at all
                return cache[key]
            try:
                store = SnapshotStore(path, read_only=True)
            except StoreError as exc:
                raise HTTPException(409, f"database error: {exc}") from exc
            try:
                if key not in cache:
                    # a design's model takes GBs: keep the two last used (latest + one being compared / viewed)
                    while len(cache) >= 2:
                        cache.pop(next(iter(cache)))
                    cache[key] = QueryService.from_store(store, sid)
                    prune_search()
                else:
                    cache[key] = cache.pop(key)   # most recently used last
                return cache[key]
            except QueryError as exc:
                raise HTTPException(404, str(exc)) from exc
            except StoreError as exc:
                raise HTTPException(409, f"database error: {exc}") from exc
            finally:
                store.close()

    def light(snapshot: str | None):
        """The per-block view while the design is not in memory yet; None = use the full model."""
        from socrtl.services.query_service.light import LightView

        if snapshot:   # an explicitly chosen (older) snapshot is loaded as before
            return None
        path = db()
        sid = latest_sid(path)
        return None if sid is None or (str(path), sid) in cache else LightView(path, sid)

    def prune_search() -> None:
        """Search lookup contexts, schematic response cache, and logic caches only for the designs the model cache still holds (GBs)."""
        keep = {k[1] for k in cache}
        with graph_cache_lock:
            for gk in [gk for gk in graph_cache if gk[0] not in keep]:
                graph_cache.pop(gk, None)
        try:
            prune_schematic_index(keep)
        except Exception:  # noqa: BLE001 - only memory housekeeping
            pass
        try:
            from socrtl.services import search_service as _SS

            with _SS._CTX_LOCK:
                for s in [s for s in _SS._CTX_CACHE if s not in keep]:
                    _SS._CTX_CACHE.pop(s, None)
        except Exception:  # noqa: BLE001 - only memory housekeeping
            pass
        try:
            from socrtl.services.logic_service import service as _LS

            _LS.prune_cache(keep)
            _LS.prune_index(keep)
        except Exception:  # noqa: BLE001 - only memory housekeeping
            pass

    def seed(model) -> None:
        """After a compile (caller holds ``lock``, the cache was just cleared): the model the compile built in memory becomes
        the cache entry of its snapshot, so the next request does not load it again from design.db (a minute on a big
        design, on a network share). Same steps as QueryService.from_store. Best effort: on any error the next request
        loads it as before."""
        from socrtl.model.gc_pause import collect_before_load, freeze, paused

        try:
            collect_before_load()
            with paused():
                q = QueryService(model)
            freeze()
            cache[(str(db()), model.snapshot_id)] = q
            prune_search()
        except Exception:  # noqa: BLE001 - only an optimisation
            cache.pop((str(db()), getattr(model, "snapshot_id", "")), None)

    # ---- waivers: applied when findings are viewed (snapshots stay immutable); re-read when the file changes
    wcache: dict[tuple, Any] = {}

    def waivers_file(q: QueryService) -> Path | None:
        from socrtl.services.waiver_service import default_path

        if os.environ.get("SOCBUILDER_WAIVERS") or not explicit_project:
            return default_path(q.model.project.root_dir)
        return default_path(explicit_project.parent)

    def waiver_paths(q: QueryService) -> list[Path]:
        """Every waivers file in effect: those of project.yaml ``waivers:`` plus the default one."""
        from socrtl.services.waiver_service import sources

        if os.environ.get("SOCBUILDER_WAIVERS") or not explicit_project:
            return sources(q.model.project.root_dir)
        return sources(explicit_project.parent, explicit_project)

    def waiver_view(q: QueryService) -> dict[str, Any]:
        """{file, waivers, applied, error, model}: ``model`` is the snapshot with only ACTIVE (not waived) findings."""
        from socrtl.services.waiver_service import WaiverError, apply, load_all

        wf = waivers_file(q)
        try:
            paths = waiver_paths(q)
        except WaiverError:
            paths = []
        try:
            stamp = tuple(p.stat().st_mtime_ns if p.is_file() else None for p in [*paths, *([wf] if wf else [])])
        except OSError:
            stamp = None
        key = (id(q.model), str(wf), tuple(map(str, paths)), stamp)
        hit = wcache.get(key)
        if hit is None:
            err = None
            try:
                ws = load_all(waiver_paths(q))
            except WaiverError as exc:
                ws, err = [], str(exc)
            ap = apply(q.model.check_findings, ws)
            model = q.model if not ap.waived else q.model.model_copy(update={"check_findings": tuple(ap.active)})
            inst_issues: dict[str, dict[str, int]] = {}
            for f in ap.active:
                ip = f.instance_path or ""
                if not ip:
                    continue
                sev = f.severity.value
                parts = ip.split(".")
                for k in range(1, len(parts) + 1):
                    anc = ".".join(parts[:k])
                    bucket = inst_issues.get(anc)
                    if bucket is None:
                        inst_issues[anc] = {sev: 1}
                    else:
                        bucket[sev] = bucket.get(sev, 0) + 1
            hit = {"file": wf, "waivers": ws, "applied": ap, "error": err, "model": model, "inst_issues": inst_issues}
            wcache.clear()
            wcache[key] = hit
        return hit

    def active_model(q: QueryService):
        return waiver_view(q)["model"]

    def guard(fn):
        try:
            return fn()
        except QueryError as exc:
            raise HTTPException(404, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, f"unknown object {exc}") from exc

    # activity log (<project folder>/logs/socbuilder.log) for the other actions that write files; apply / revert / build /
    # open / compile / black boxes write their own, more detailed lines
    _ACTIVITY = {"/api/workspace/save": "file saved in the editor", "/api/workspace/file": "file created",
                 "/api/workspace/folder": "folder created", "/api/recipe-files/run": "recipe file run",
                 "/api/io/export": "IO files exported", "/api/io/handoff": "IO handoff written",
                 "/api/export/run": "design exported", "/api/ip/new": "new IP created", "/api/waivers": "waiver added",
                 "/api/snapshots/clean": "snapshots cleaned", "/api/filelist": "filelist written"}

    @app.middleware("http")
    async def _activity(request: Request, call_next):  # noqa: ANN001
        resp = await call_next(request)
        path = request.url.path
        label = _ACTIVITY.get(path) or ("recipe run" if path.startswith("/api/recipes/") and path.endswith("/run") else None)
        if request.method == "POST" and label and resp.status_code < 400 and explicit_project is not None:
            from socrtl.apps import desktop as _desktop

            _desktop.activity(Path(explicit_project).parent, f"{label} ({path})")
        return resp

    @app.get("/api/health", tags=["meta"])
    def health() -> dict[str, Any]:
        return {"ok": True, "version": socrtl.__version__}

    @app.get("/api/snapshots", tags=["meta"])
    def snapshots() -> list[dict[str, Any]]:
        """Every snapshot (oldest first) with ``kind``: ``checkpoint`` (Build & Check, first build, end of a recipe run),
        ``auto`` (an applied change while auto snapshot is on) or ``working`` (an applied change otherwise: replaced by the
        next compile), and ``protected`` (why it is never cleaned up, or null)."""
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(db(), read_only=True) as s:
            return SS.listing(s)

    @app.get("/api/snapshots/usage", tags=["meta"])
    def snapshots_usage() -> dict[str, Any]:
        """Database size, free space inside it, the auto-snapshot setting, and every snapshot with an estimated size."""
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(db(), read_only=True) as s:
            return {**s.file_usage(), "database": str(db()), "settings": SS.settings(s), "snapshots": SS.listing(s, sizes=True)}

    @app.get("/api/snapshots/settings", tags=["meta"])
    def snapshots_settings() -> dict[str, Any]:
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(db(), read_only=True) as s:
            return SS.settings(s)

    @app.post("/api/snapshots/settings", tags=["meta"])
    def snapshots_settings_set(b: SnapSettingsIn) -> dict[str, Any]:
        """``auto``: keep a snapshot of every applied change (otherwise only Build & Check makes one to keep)."""
        from socrtl.services import snapshot_service as SS

        with lock, SnapshotStore(db()) as s:
            return SS.set_auto(s, b.auto)

    @app.post("/api/snapshots/clean", tags=["meta"])
    def snapshots_clean(b: SnapCleanIn) -> dict[str, Any]:
        """Remove old snapshots: ``snapshot_ids`` (exactly these, any kind; refused if one is protected), or by rule:
        working and auto ones (``keep_auto``: not auto; ``include_checkpoints``: checkpoints too), never the latest, the
        first or one an artifact uses; ``keep_last`` newest candidates kept; ``older_than_days``.
        ``dry_run`` (default) only lists them; otherwise they are discarded and the file compacted (``compact``)."""
        from socrtl.services import snapshot_service as SS

        kw = {"keep_last": b.keep_last, "older_than_days": b.older_than_days,
              "include_checkpoints": b.include_checkpoints, "keep_auto": b.keep_auto, "ids": b.snapshot_ids}
        with lock, SnapshotStore(db(), read_only=b.dry_run) as s:
            try:
                p = SS.plan_clean(s, **kw) if b.dry_run else SS.clean(s, compact=b.compact, **kw)
            except SS.SnapshotPolicyError as exc:
                raise HTTPException(422, str(exc)) from exc
        if not b.dry_run:
            cache.clear()
            prune_search()
        return p.as_dict()

    @app.get("/api/summary", response_model=Summary, tags=["meta"])
    def summary(snapshot: Snap = None) -> Summary:
        lv = light(snapshot)
        quick = lv.summary() if lv else None
        if quick is not None:
            from socrtl.services import outputs as OUT
            return Summary(**quick, outputs_dir=str(OUT.root(quick["project_dir"])), version=socrtl.__version__,
                           built_by_older=older(lv.sid))
        q = svc(snapshot)
        m = q.model
        issues: dict[str, int] = {"error": 0, "warning": 0, "note": 0}
        wv = waiver_view(q)
        for f in wv["applied"].active:
            issues[f.severity.value] = issues.get(f.severity.value, 0) + 1
        from socrtl.services import outputs as OUT
        return Summary(
            snapshot_id=m.snapshot_id, project=m.project.name, top=m.project.top,
            status=m.compilation.status.value, compile_pass=m.compilation.status.value == "ok",
            created_at=m.compilation.created_at,
            counts={"instances": len(m.instances), "endpoints": len(m.endpoints),
                    "edges": len(m.edges), "findings": len(m.check_findings),
                    "errors": m.error_count, "warnings": m.warning_count},
            project_dir=str(m.project.root_dir),
            outputs_dir=str(OUT.root(m.project.root_dir)),
            issues=issues, version=socrtl.__version__, waived=len(wv["applied"].waived), built_by_older=older(m.snapshot_id))

    def older(sid: str) -> bool:
        from socrtl.buildinfo import built_by_older

        try:
            with SnapshotStore(db(), read_only=True) as s:
                return built_by_older(s, sid)
        except Exception:  # noqa: BLE001 - informational only
            return False

    @app.get("/api/hierarchy", tags=["query"])
    def hierarchy(root: str | None = None, depth: Annotated[int, Query(ge=0, le=64)] = 3,
                  group: bool = True, snapshot: Snap = None) -> list[dict]:
        lv = light(snapshot)
        rows = lv.hierarchy(depth, root, group) if lv else None
        if rows is not None:
            return rows
        return guard(lambda: svc(snapshot).hierarchy(depth=depth, root=root, group_replicated=group))

    @app.get("/api/hierarchy/search", tags=["query"])
    def hierarchy_search(q: str, limit: Annotated[int, Query(ge=1, le=2000)] = 300,
                         snapshot: Snap = None) -> dict[str, Any]:
        from socrtl.services.pattern import PatternError

        try:
            return guard(lambda: svc(snapshot).hierarchy_search(q, limit=limit))
        except PatternError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/children", tags=["query"])
    def children(path: str, snapshot: Snap = None) -> list[dict]:
        q = svc(snapshot)
        return guard(lambda: [{"path": c.path, "name": c.name, "definition": c.definition_name,
                               "children": len(q._children.get(c.id, ()))}
                              for c in q.list_children(path)])

    @app.get("/api/instance", response_model=InstanceDetail, tags=["query"])
    def instance(path: str, snapshot: Snap = None) -> InstanceDetail:
        q = svc(snapshot)

        def build() -> InstanceDetail:
            info = q.get_instance(path)
            ports = q.list_ports(path)
            buckets: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
            for p in ports:
                buckets[port_group(p.name, p.direction)].append(p.model_dump())
            issues = dict(waiver_view(q)["inst_issues"].get(path, {}))
            try:
                s = q.get_source(info.instance.id)
                src = SourceRef(object=path, rel_path=s.rel_path, start_line=s.start_line,
                                start_col=s.start_col, end_line=s.end_line, end_col=s.end_col,
                                origin=s.origin.value, text=s.text, stale=s.stale)
            except Exception:  # noqa: BLE001 - source is optional for display
                src = None
            return InstanceDetail(
                path=path, name=info.instance.name, definition=info.definition.name,
                definition_kind=info.definition.kind.value, parameters=info.parameters,
                children=info.children, port_count=info.ports, is_top=info.instance.is_top,
                port_groups=[PortGroupDetail(group=g, ports=buckets[g]) for g in GROUPS if buckets[g]],
                issues=issues, source=src)

        return guard(build)

    @app.get("/api/instance/connectivity", tags=["query"])
    def instance_connectivity(
        path: str,
        mode: str = "resolved",
        max_peers_per_port: Annotated[int, Query(ge=0)] = 200,
        max_rows: Annotated[int, Query(ge=0)] = 2000,
        ignore_clk_rst: bool = False,
        snapshot: Snap = None,
    ) -> dict[str, Any]:
        """All instances/cells connected to ``path``, with a per-port net / from / to detail table."""
        if mode not in ("resolved", "direct"):
            raise HTTPException(422, "mode must be 'resolved' or 'direct'")
        return guard(lambda: svc(snapshot).instance_connectivity(
            path,
            mode=mode,
            max_peers_per_port=max_peers_per_port,
            max_rows=max_rows,
            ignore_clk_rst=ignore_clk_rst,
        ))

    @app.get("/api/endpoint", tags=["query"])
    def endpoint(path: str, snapshot: Snap = None) -> dict[str, Any]:
        info = guard(lambda: svc(snapshot).get_endpoint(path))
        return {"endpoint": info.endpoint.model_dump(mode="json"),
                "summary": info.summary.model_dump(mode="json") if info.summary else None,
                "instance": info.instance_path}

    @app.get("/api/graph", response_model=SchGraph, tags=["schematic"])
    def graph(scope: str, expand: str = "", max_nodes: Annotated[int, Query(ge=1, le=5000)] = DEFAULT_MAX_NODES,
              group: bool = True, detail: bool = False, snapshot: Snap = None) -> Response:
        """`detail=true`: every port as a pin with its exact bit range, every wire unbundled."""
        exp = tuple(x for x in expand.split(",") if x)
        lv = light(snapshot)
        quick = lv.graph(scope, exp, max_nodes, group, detail) if lv else None
        if quick is not None:
            return Response(content=quick.model_dump_json().encode("utf-8"), media_type="application/json")
        q = svc(snapshot)
        wv = waiver_view(q)
        act_findings = wv["applied"].active
        sid = q.model.snapshot_id
        gkey = (sid, id(act_findings), scope, exp, max_nodes, group, detail)
        with graph_cache_lock:
            cached = graph_cache.get(gkey)
            if cached is not None:
                graph_cache.move_to_end(gkey)
                return Response(content=cached, media_type="application/json")
        sg = guard(lambda: scope_graph(
            q.model, scope, exp, max_nodes, group, detail,
            active_findings=act_findings, query_service=q,
        ))
        payload = sg.model_dump_json().encode("utf-8")
        with graph_cache_lock:
            graph_cache[gkey] = payload
            graph_cache.move_to_end(gkey)
            snap_keys = [k for k in graph_cache if k[0] == sid]
            while len(snap_keys) > _GRAPH_CACHE_PER_SNAP:
                graph_cache.pop(snap_keys.pop(0), None)
        return Response(content=payload, media_type="application/json")

    @app.get("/api/logic", tags=["logic"])
    def logic(instance: str, max_ops: Annotated[int, Query(ge=1, le=5000)] = 200, only: str = "", skip: str = "",
              snapshot: Snap = None) -> dict[str, Any]:
        """The operator-level logic graph of one instance, extracted on demand and cached. `only` / `skip`: comma separated
        driver ids (continue after a boundary: pass its `pending` as `only`). `graph.partial` says logic is still behind a
        boundary node; `cached` / `ms` say what this request cost."""
        from socrtl.services.logic_service.service import logic_graph, region_table

        q = svc(snapshot)
        only_t = tuple(x for x in only.split(",") if x) or None
        skip_t = tuple(x for x in skip.split(",") if x)
        g, info = guard(lambda: logic_graph(active_model(q), instance, max_ops=max_ops, only=only_t, skip=skip_t))
        return {"graph": g.model_dump(mode="json"), "regions": region_table(active_model(q), g), **info}

    @app.get("/api/logic/stats", tags=["logic"])
    def logic_stats() -> dict[str, Any]:
        from socrtl.services.logic_service.service import cache_stats

        return cache_stats()

    def _parse_bits(bits: str | None, name: str = "bits") -> tuple[int, int] | None:
        if not bits or not bits.strip():
            return None
        text = bits.strip()
        try:
            if ":" in text:
                hi_s, lo_s = text.split(":", 1)
                hi, lo = int(hi_s), int(lo_s)
                if hi < lo or lo < 0:
                    raise ValueError
                return (lo, hi - lo + 1)
            b = int(text)
            if b < 0:
                raise ValueError
            return (b, 1)
        except ValueError:
            raise HTTPException(422, f"{name} must be 'msb:lsb' or 'bit'") from None

    @app.get("/api/trace", tags=["query"])
    def trace(endpoint: str, direction: str = "both", depth: Annotated[int, Query(ge=0, le=64)] = 10,
              max_nodes: Annotated[int, Query(ge=1, le=5000)] = DEFAULT_MAX_NODES,
              collapse: bool = False, resolved: bool = False, bits: str | None = None,
              stop_at_ff: bool = False, ignore_clk_rst: bool = False,
              snapshot: Snap = None) -> dict[str, Any]:
        rng = _parse_bits(bits, "bits")
        t = guard(lambda: svc(snapshot).trace_connectivity(
            endpoint, direction=direction, max_depth=depth, max_nodes=max_nodes,
            preserve_hierarchy=not resolved, collapse_passthrough=collapse, bits=rng,
            stop_at_ff=stop_at_ff, ignore_clk_rst=ignore_clk_rst))
        return t.model_dump(mode="json")

    @app.get("/api/drivers", tags=["query"])
    def drivers(endpoint: str, resolved: bool = False, snapshot: Snap = None) -> list[dict]:
        return [h.model_dump() for h in guard(lambda: svc(snapshot).find_drivers(endpoint, None, resolved))]

    @app.get("/api/loads", tags=["query"])
    def loads(endpoint: str, resolved: bool = False, snapshot: Snap = None) -> list[dict]:
        return [h.model_dump() for h in guard(lambda: svc(snapshot).find_loads(endpoint, None, resolved))]

    @app.get("/api/path", tags=["query"])
    def path(src: str, dst: str, src_bits: str | None = None, dst_bits: str | None = None,
             mode: Annotated[str, Query(pattern="^(resolved|direct)$")] = "resolved",
             max_depth: Annotated[int, Query(ge=1, le=256)] = 64,
             max_paths: Annotated[int | None, Query(ge=1, le=2000)] = None,
             snapshot: Snap = None) -> dict[str, Any]:
        """Shortest connection path. ``src`` / ``dst`` may be patterns (glob ``*`` ``**`` ``?``, regex ``re:...`` or
        ``/.../``): then every matching pair is searched and the answer is ``{"paths": [...], ...}`` (see /api/paths).
        ``mode="direct"`` restricts traversal to wire/port-only edges; ``max_paths > 1`` returns K-shortest simple paths."""
        from socrtl.services.pattern import PatternError, is_pattern

        sb = _parse_bits(src_bits, "src_bits")
        db_rng = _parse_bits(dst_bits, "dst_bits")
        if is_pattern(src) or is_pattern(dst):
            try:
                return guard(lambda: svc(snapshot).find_paths(
                    src, dst, max_depth=max_depth, max_paths=(max_paths if max_paths is not None else 200), mode=mode))
            except PatternError as exc:
                raise HTTPException(422, str(exc)) from exc
        k = min(max_paths, 50) if max_paths is not None else 1
        if k <= 1:
            return guard(lambda: svc(snapshot).get_connection_path(
                src, dst, max_depth=max_depth, src_bits=sb, dst_bits=db_rng, mode=mode)).model_dump(mode="json")
        results = guard(lambda: svc(snapshot).get_connection_paths(
            src, dst, max_depth=max_depth, src_bits=sb, dst_bits=db_rng, mode=mode, max_paths=k))
        if not results:
            empty = guard(lambda: svc(snapshot).get_connection_path(
                src, dst, max_depth=max_depth, src_bits=sb, dst_bits=db_rng, mode=mode)).model_dump(mode="json")
            empty["paths"] = []
            return empty
        out = results[0].model_dump(mode="json")
        out["paths"] = [r.model_dump(mode="json") for r in results]
        return out

    @app.get("/api/paths", tags=["query"])
    def paths(src: str, dst: str, max_paths: Annotated[int, Query(ge=1, le=2000)] = 200,
              mode: Annotated[str, Query(pattern="^(resolved|direct)$")] = "resolved",
              max_depth: Annotated[int, Query(ge=1, le=256)] = 64,
              snapshot: Snap = None) -> dict[str, Any]:
        """Path finder over patterns: shortest path for every (source, destination) pair matching ``src`` / ``dst``."""
        from socrtl.services.pattern import PatternError

        try:
            return guard(lambda: svc(snapshot).find_paths(src, dst, max_depth=max_depth, max_paths=max_paths, mode=mode))
        except PatternError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/definitions", tags=["query"])
    def definitions(snapshot: Snap = None) -> list[dict[str, Any]]:
        """Every definition (module / entity / black box) with its instance count, port count and source location."""
        q = svc(snapshot)
        m = q.model
        count: dict[str, int] = {}
        for i in m.instances:
            count[i.definition_id] = count.get(i.definition_id, 0) + 1
        nports: dict[str, int] = {}
        for pt in m.ports:
            nports[pt.definition_id] = nports.get(pt.definition_id, 0) + 1
        regions = {r.id: r for r in m.regions}
        files = {f.id: f.rel_path for f in m.files}
        issues: dict[str, int] = {}
        inst_def = {i.path: i.definition_id for i in m.instances}
        for f in active_model(q).check_findings:
            did = inst_def.get(f.instance_path or "")
            if did:
                issues[did] = issues.get(did, 0) + 1
        out = []
        for d in m.definitions:
            r = regions.get(d.region_id) if d.region_id else None
            out.append({"name": d.name, "kind": d.kind.value, "language": d.language.value, "library": d.library,
                        "elaborated": d.elaborated, "instances": count.get(d.id, 0), "ports": nports.get(d.id, 0),
                        "issues": issues.get(d.id, 0), "representative": d.representative_instance,
                        "file": files.get(r.file_id) if r else None, "line": r.start_line if r else None})
        return sorted(out, key=lambda x: (-x["instances"], x["name"]))

    @app.get("/api/snapshots/diff", tags=["meta"])
    def snapshots_diff(a: str, b: str, limit: Annotated[int, Query(ge=1, le=5000)] = 500) -> dict[str, Any]:
        """What changed from snapshot ``a`` to snapshot ``b`` (ECO review): hierarchy, ports, connections, parameters,
        instance parameters, endpoints, edges, files and findings. Lists are sorted and capped at ``limit``."""
        from socrtl.services.validation_service.diff import diff_snapshots

        with SnapshotStore(db(), read_only=True) as st:
            ids = {x["snapshot_id"] for x in st.list_snapshots()}
            for sid in (a, b):
                if sid not in ids:
                    raise HTTPException(404, f"unknown snapshot '{sid}'")
            ma, mb = st.load(a), st.load(b)
        d = diff_snapshots(ma, mb)

        def cap(xs):
            xs = sorted(xs, key=str)
            return xs[:limit]

        def _edge_key(e: tuple) -> tuple:
            return (str(e[1]), str(e[3]), str(e[0]), -1 if e[2] is None else int(e[2]),
                    -1 if e[4] is None else int(e[4]), -1 if e[5] is None else int(e[5]))

        def _edge_row(e: tuple) -> dict[str, Any]:
            return {"kind": e[0], "source": e[1], "source_lsb": e[2], "target": e[3], "target_lsb": e[4],
                    "width": e[5], "target_width": e[6], "mapping": e[7]}

        def _ep_fmt(t: tuple) -> str:
            parts = [str(t[0])]
            if t[1]:
                parts.append(str(t[1]))
            if t[2] is not None:
                parts.append(f"{t[2]}b")
            return " ".join(parts)

        totals = {
            "instances_added": len(d.instances_added),
            "instances_removed": len(d.instances_removed),
            "definitions_added": len(d.definitions_added),
            "definitions_removed": len(d.definitions_removed),
            "ports_added": len(d.ports_added),
            "ports_removed": len(d.ports_removed),
            "ports_changed": len(d.ports_changed),
            "connections_changed": len(d.connections_changed),
            "parameters_changed": len(d.parameters_changed),
            "instance_parameters_changed": len(d.instance_parameters_changed),
            "signals_added": len(d.signals_added),
            "signals_removed": len(d.signals_removed),
            "endpoints_changed": len(d.endpoints_changed),
            "edges_added": len(d.edges_added),
            "edges_removed": len(d.edges_removed),
            "files_changed": len(d.files_changed),
            "findings_added": len(d.findings_added),
            "findings_removed": len(d.findings_removed),
        }
        truncated = {k: n > limit for k, n in totals.items()}
        return {
            "a": a, "b": b, "summary": d.summary(),
            "totals": totals, "truncated": truncated,
            "instances_added": cap(d.instances_added), "instances_removed": cap(d.instances_removed),
            "definitions_added": cap(d.definitions_added), "definitions_removed": cap(d.definitions_removed),
            "ports_added": [f"{m}.{n}" for m, n in cap(d.ports_added)],
            "ports_removed": [f"{m}.{n}" for m, n in cap(d.ports_removed)],
            "ports_changed": [{"port": f"{k[0]}.{k[1]}", "old": f"{v[0][0]} {v[0][1]}b", "new": f"{v[1][0]} {v[1][1]}b"}
                              for k, v in sorted(d.ports_changed.items())[:limit]],
            "connections_changed": [{"port": k, "old": (v[0][1] if v[0] and v[0][0] else None),
                                     "new": (v[1][1] if v[1] and v[1][0] else None)}
                                    for k, v in sorted(d.connections_changed.items())[:limit]],
            "parameters_changed": [{"parameter": f"{k[0]}.{k[1]}", "old": v[0], "new": v[1]}
                                   for k, v in sorted(d.parameters_changed.items(), key=lambda kv: str(kv[0]))[:limit]],
            "instance_parameters_changed": [{"instance": k[0], "parameter": k[1], "old": v[0], "new": v[1]}
                                            for k, v in sorted(d.instance_parameters_changed.items(),
                                                               key=lambda kv: (kv[0][0], kv[0][1]))[:limit]],
            "signals_added": [f"{m}.{n}" for m, n in cap(d.signals_added)],
            "signals_removed": [f"{m}.{n}" for m, n in cap(d.signals_removed)],
            "endpoints_changed": [{"endpoint": k, "old": _ep_fmt(v[0]), "new": _ep_fmt(v[1])}
                                  for k, v in sorted(d.endpoints_changed.items())[:limit]],
            "edges_added": [_edge_row(e) for e in sorted(d.edges_added, key=_edge_key)[:limit]],
            "edges_removed": [_edge_row(e) for e in sorted(d.edges_removed, key=_edge_key)[:limit]],
            "files_changed": cap(d.files_changed),
            "findings_added": [{"check": v[0], "endpoint": v[1], "severity": v[2], "instance": v[3], "message": v[4]}
                               for v in cap(d.findings_added.values())],
            "findings_removed": [{"check": v[0], "endpoint": v[1], "severity": v[2], "instance": v[3], "message": v[4]}
                                 for v in cap(d.findings_removed.values())],
        }

    @app.get("/api/source", response_model=SourceRef, tags=["source"])
    def source(object: str, snapshot: Snap = None) -> SourceRef:
        s = guard(lambda: svc(snapshot).get_source(object))
        return SourceRef(object=object, rel_path=s.rel_path, start_line=s.start_line,
                         start_col=s.start_col, end_line=s.end_line, end_col=s.end_col,
                         origin=s.origin.value, text=s.text, stale=s.stale)

    @app.get("/api/file", response_model=FileText, tags=["source"])
    def file(rel_path: str, snapshot: Snap = None) -> FileText:
        """Full text of one *compiled* source file (only files of the snapshot are served)."""
        import hashlib

        q = svc(snapshot)
        f = next((x for x in q.model.files if x.rel_path == rel_path), None)
        if f is None:
            raise HTTPException(404, f"'{rel_path}' is not a file of this snapshot")
        data = Path(f.path).read_bytes()
        return FileText(rel_path=f.rel_path, text=data.decode("utf-8", "replace"),
                        language="vhdl" if f.rel_path.lower().endswith((".vhd", ".vhdl")) else "systemverilog", stale=hashlib.sha256(data).hexdigest() != f.sha256,
                        origin=f.origin.value, writable=f.writable)

    @app.get("/api/files", tags=["source"])
    def files(snapshot: Snap = None) -> list[dict[str, Any]]:
        """The compiled source files of the snapshot (Explorer)."""
        q = svc(snapshot)
        return [{"rel_path": f.rel_path, "origin": f.origin.value, "writable": f.writable, "size_bytes": f.size_bytes,
                 "language": "vhdl" if f.rel_path.lower().endswith((".vhd", ".vhdl")) else "systemverilog"}
                for f in sorted(q.model.files, key=lambda x: x.rel_path)]

    @app.get("/api/symbol", tags=["source"])
    def symbol(rel_path: str, line: Annotated[int, Query(ge=1)], col: Annotated[int, Query(ge=1)],
               snapshot: Snap = None) -> dict[str, Any]:
        """Editor navigation from the compiled model: the symbol at (line, col) of a compiled file, its declaration
        (go to definition), every reference, and whether a safe rename exists. 404 = no recorded symbol there."""
        from socrtl.services.navigation_service import symbol_at

        r = symbol_at(svc(snapshot).model, rel_path, line, col)
        if r is None:
            raise HTTPException(404, f"no compiled symbol at {rel_path}:{line}:{col}")
        return r

    @app.get("/api/completions", tags=["source"])
    def completions(rel_path: str | None = None, snapshot: Snap = None) -> dict[str, Any]:
        """Editor completion from the compiled model: every module with its ports / parameters (instantiation snippets)
        and, for ``rel_path``, the modules declared there with their line range, ports, signals and parameters."""
        from socrtl.services.navigation_service.completion import completions as comp

        return comp(svc(snapshot).model, rel_path)

    @app.post("/api/editor/lint", tags=["source"])
    def editor_lint(b: EditorLintIn) -> dict[str, Any]:
        """Live checking of the buffer being edited (nothing written): ``hints`` from the compiler's syntax tree with quick
        fixes (L001 blocking '=' in a clocked block, L002 '<=' in a combinational block, L003 case without default, L004
        always @* -> always_comb, L005 always @(posedge) -> always_ff); with ``compile``: the design compiled in memory
        with this buffer - this file's errors / warnings (``diagnostics``) and ``other_files`` (errors elsewhere)."""
        from socrtl.services.navigation_service.lint import buffer_diagnostics, style_hints

        out: dict[str, Any] = {"hints": [], "diagnostics": [], "compiled": False}
        if b.rel_path.lower().endswith((".sv", ".svh", ".v", ".vh")):
            try:
                out["hints"] = style_hints(b.text, b.rel_path)
            except Exception as exc:  # noqa: BLE001 - hints are advisory: never block editing
                out["hints_error"] = str(exc)
        if b.compile:
            m = svc().model
            out.update(buffer_diagnostics(project_for(m), b.rel_path, b.text))
        return out

    @app.get("/api/search", tags=["query"])
    def search(q: str, limit: Annotated[int, Query(ge=1, le=20000)] = 3000, snapshot: Snap = None) -> dict[str, Any]:
        """Pattern search (kind:port name:scan_* scope:... dir:input state:open width:1 def:module), grouped by hierarchy group."""
        from socrtl.services.search_service import SearchError, run_search

        try:
            return run_search(svc(snapshot).model, q, limit)
        except SearchError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/search/export", tags=["query"])
    def search_export(b: SearchExportIn) -> Response:
        """Write the results of a pattern search to a file (every hit, never truncated, or only the selected ``paths``):
        csv / tsv (path, name, kind, direction, width, range, module, state, driver, declaration and statement
        locations), txt (one path per line) or json. E.g. ``kind:signal driver:ff`` = the flip-flop list."""
        from socrtl.services.search_service import SearchError, export_search

        try:
            text, n = export_search(svc(b.snapshot).model, b.query, b.format, b.paths or None)
        except SearchError as exc:
            raise HTTPException(422, str(exc)) from exc
        media = {"csv": "text/csv", "tsv": "text/tab-separated-values", "txt": "text/plain", "json": "application/json"}[b.format]
        name = (b.filename or "search") + "." + b.format
        return Response(text, media_type=media + "; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Row-Count": str(n)})

    @app.post("/api/search/impact", tags=["query"])
    def search_impact(b: ImpactBody) -> dict[str, Any]:
        """Which RTL statements the selected ports come from, and how many elaborated objects each one drives."""
        from socrtl.services.search_service import SearchError, template_impact

        try:
            return template_impact(svc(b.snapshot).model, b.paths)
        except SearchError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/search/group-paths", tags=["query"])
    def search_group_paths(b: SearchGroupPathsIn) -> dict[str, Any]:
        """Return all matching paths for a single hierarchy group without the 200-path preview cap."""
        from socrtl.services.search_service import SearchError, group_paths

        try:
            return group_paths(svc(b.snapshot).model, b.query, b.group)
        except SearchError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/group/nets", tags=["edit"])
    def group_nets(b: GroupNetsIn) -> dict[str, Any]:
        """The nets that cross or sit inside a group of sibling instances: INBOUND / OUTBOUND ones become ports of a new module
        anyway; INTERNAL ones (only the group uses them) can be promoted to output ports (extract_hierarchy ``expose``)."""
        from socrtl.services.export_service.boundary import extract_boundary

        m = svc(b.snapshot).model
        by = {i.path: i for i in m.instances}
        unknown = [p for p in b.instances if p not in by]
        if unknown or not b.instances:
            raise HTTPException(422, f"unknown instance(s): {', '.join(unknown) or '(none given)'}")
        bd = extract_boundary(m, [by[p] for p in b.instances], {})
        return {"nets": [{"net": i.net, "direction": i.direction, "width": i.width, "pins": i.pins[:6], "kind": i.kind,
                          "promotable": i.direction == "INTERNAL"} for i in bd.items], "blockers": list(bd.blockers)}

    @app.get("/api/bulk_selections", tags=["query"])
    def bulk_selections() -> list[dict[str, Any]]:
        with SnapshotStore(db(), read_only=True) as st:
            return st.list_artifacts("bulk_selection")

    @app.post("/api/bulk_selections", tags=["query"])
    def bulk_selection_save(b: BulkBody) -> dict[str, Any]:
        import re as _re

        if not _re.match(r"^[A-Za-z0-9_.-]{1,64}$", b.name) or not b.paths:
            raise HTTPException(422, "give a name (letters, digits, _ . -) and at least one object")
        with SnapshotStore(db()) as st:
            st.put_artifact("bulk_selection", b.name, {"paths": b.paths, "query": b.query})
        return {"name": b.name, "count": len(b.paths)}

    @app.delete("/api/bulk_selections/{name}", tags=["query"])
    def bulk_selection_delete(name: str) -> dict[str, Any]:
        with SnapshotStore(db()) as st:
            if not st.delete_artifact("bulk_selection", name):
                raise HTTPException(404, f"no bulk selection {name!r}")
        return {"deleted": name}

    # IDE sync, polled every few seconds: never re-read a big design's files on each poll (3000+ files on a share took
    # minutes, and overlapping polls then held every server thread). One scan at a time, in the background; a file is
    # hashed again only when its modification time or size changed; the poll gets the last result at once.
    stale_cache: dict[str, dict[str, Any]] = {}
    stale_guard = threading.Lock()

    def _stale_scan(files_list: Any, ent: dict[str, Any]) -> None:
        import hashlib
        import os as _os
        import time as _t
        from concurrent.futures import ThreadPoolExecutor

        try:
            stat: dict[str, tuple] = ent["stat"]
            if len(files_list) > 200:
                def _stat_one(path: str) -> tuple[int, int] | None:
                    try:
                        st = _os.stat(path)
                        return (st.st_mtime_ns, st.st_size)
                    except OSError:
                        return None

                with ThreadPoolExecutor(max_workers=8) as pool:
                    stat_results = list(pool.map(_stat_one, (f.path for f in files_list)))
            else:
                stat_results = []
                for f in files_list:
                    try:
                        st = _os.stat(f.path)
                        stat_results.append((st.st_mtime_ns, st.st_size))
                    except OSError:
                        stat_results.append(None)

            changed = []
            for f, key in zip(files_list, stat_results):
                if key is None:
                    stat.pop(f.path, None)
                    changed.append({"rel_path": f.rel_path, "state": "missing"})
                    continue
                old = stat.get(f.path)
                if old is not None and old[0] == key:
                    state = old[1]
                else:
                    try:
                        state = None if hashlib.sha256(Path(f.path).read_bytes()).hexdigest() == f.sha256 else "changed"
                    except OSError:
                        state = "missing"
                    stat[f.path] = (key, state)
                if state:
                    changed.append({"rel_path": f.rel_path, "state": state})
            ent["changed"], ent["at"] = changed, _t.time()
        finally:
            ent["running"] = False

    @app.get("/api/stale", tags=["source"])
    def stale(snapshot: Snap = None) -> dict[str, Any]:
        """IDE sync: compiled files whose bytes on disk differ from the snapshot (edited outside the GUI). Answers at
        once with the last scan (``checking``: a scan is running; the first answer of a big design may be empty)."""
        import time as _t

        lv = light(snapshot)
        files = lv.files() if lv else None   # nothing loaded yet: the file records alone are enough
        if files is not None:
            sid = lv.sid
        else:
            model = svc(snapshot).model
            sid, files = model.snapshot_id, model.files
        with stale_guard:
            ent = stale_cache.setdefault(sid, {"stat": {}, "changed": None, "running": False, "at": 0.0})
            recent = (
                not ent["running"]
                and ent["changed"] is not None
                and len(files) > 500
                and (_t.time() - ent["at"]) < 10.0
            )
            start = (not ent["running"]) and (not recent)
            if start:
                ent["running"] = True
                th = threading.Thread(target=_stale_scan, args=(files, ent), daemon=True, name="stale-scan")
                th.start()
        if start:
            th.join(5)   # a small design: the answer of this very poll; a big one: the last result, the scan goes on
        return {"snapshot_id": sid, "changed": list(ent["changed"] or []), "checking": bool(ent["running"])}

    def compile_error_rows(m: Any) -> list[dict[str, Any]]:
        """The compile errors of a FAILED build as Problems rows (check COMPILE, with file / line to open)."""
        import re as _re

        if m.compilation.status == SnapshotStatus.OK:
            return []
        regions = {r.id: r for r in m.regions}
        files = {f.id: f for f in m.files}
        out = []
        for d in m.diagnostics:
            if d.severity.value not in ("error", "fatal"):
                continue
            file = line = col = None
            r = regions.get(d.region_id) if d.region_id else None
            if r is not None:
                f = files.get(r.file_id)
                file, line, col = (f.rel_path if f else None), r.start_line, r.start_col
            elif d.location_text:
                mt = _re.match(r"^(.*?):(\d+)(?::(\d+))?$", d.location_text)
                if mt:
                    file, line, col = mt.group(1), int(mt.group(2)), int(mt.group(3)) if mt.group(3) else None
            out.append({"id": d.id, "check_id": "COMPILE", "severity": "error", "category": "compile",
                        "instance_path": None, "endpoint_path": None, "title": f"compile error {d.code}",
                        "message": d.message, "file": file, "line": line, "column": col, "region_id": d.region_id,
                        "evidence": {"code": d.code, "stage": d.stage.value}, "suggested_actions": [],
                        "fingerprint": f"compile:{d.code}:{file}:{line}:{d.message}", "waived": False})
        return out

    @app.get("/api/findings", tags=["checks"])
    def findings(severity: str | None = None, instance: str | None = None,
                 check: str | None = None, waived: bool = True, snapshot: Snap = None) -> list[dict]:
        """Findings, each with ``waived`` (and the ``waiver`` with its reason); ``waived=false`` lists only active ones."""
        from socrtl.services.waiver_service import finding_row

        sev = None
        if severity:
            try:
                sev = Severity(severity.lower())
            except ValueError:
                raise HTTPException(422, "severity must be note, warning or error") from None
        lv = light(snapshot) if sev is None and instance is None and check is None else None
        everything = lv.findings() if lv else None
        if everything is not None:
            return [finding_row(f, None) for f in sort_for_display(everything)]
        q = svc(snapshot)
        shown = sort_for_display(filter_findings(q.model.check_findings, sev, instance, None, check))
        by_id = {f.id: w for f, w in waiver_view(q)["applied"].rows}
        rows = [finding_row(f, by_id.get(f.id)) for f in shown if waived or by_id.get(f.id) is None]
        # a build that failed has no design checks (they need an elaborated design) but has its compile errors: those
        # are what Problems must show ("Show the errors" on the empty-design banner)
        if sev in (None, Severity.ERROR) and (check in (None, "COMPILE")) and instance is None:
            rows = compile_error_rows(q.model) + rows
        return rows

    # Problems pages: the finding rows are made once per snapshot (and again when a waiver file changes)
    light_rows: dict[str, dict[str, Any]] = {}

    def finding_rows(snapshot: str | None) -> dict[str, Any]:
        """{rows, summary} of every finding, waived ones included, in display order."""
        from socrtl.services.findings_page import display_order, summarize
        from socrtl.services.waiver_service import finding_row

        def pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
            ordered = display_order(rows)
            return {"rows": ordered, "summary": summarize(ordered)}

        lv = light(snapshot)
        if lv and lv.usable():
            hit = light_rows.get(lv.sid)
            if hit is None:
                everything = lv.findings()
                if everything is not None:
                    hit = pack([finding_row(f, None) for f in everything])
                    light_rows.clear()
                    light_rows[lv.sid] = hit
            if hit is not None:
                return hit
        q = svc(snapshot)
        wv = waiver_view(q)
        if "pages" not in wv:
            by_id = {f.id: w for f, w in wv["applied"].rows}
            wv["pages"] = pack(compile_error_rows(q.model)
                               + [finding_row(f, by_id.get(f.id)) for f in q.model.check_findings])
        return wv["pages"]

    @app.get("/api/findings/summary", tags=["checks"])
    def findings_summary(snapshot: Snap = None) -> dict[str, Any]:
        """Counts of the findings: totals, per check, and per instance (with everything below it)."""
        return finding_rows(snapshot)["summary"]

    @app.get("/api/findings/page", tags=["checks"])
    def findings_page(offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=2000)] = 200,
                      severity: str | None = None, instance: str | None = None, scope: str | None = None,
                      check: str | None = None, category: str | None = None, q: str = "", waived: bool = False,
                      group: str | None = None, fid: Annotated[str | None, Query(alias="id")] = None,
                      snapshot: Snap = None) -> dict[str, Any]:
        """One filtered page of findings (see ``services/findings_page.py``)."""
        from socrtl.services.findings_page import page
        from socrtl.services.pattern import PatternError

        try:
            return page(finding_rows(snapshot)["rows"], offset=offset, limit=limit, severity=severity,
                        instance=instance, scope=scope, check=check, category=category, q=q, waived=waived, group=group,
                        fid=fid)
        except PatternError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/checks", tags=["checks"])
    def checks() -> list[dict[str, str]]:
        """Every check: id, title, category, what it detects, why it matters, how to fix."""
        from socrtl.services.check_service.explain import all_checks

        return all_checks()

    def waivers_payload(q: QueryService) -> dict[str, Any]:
        wv = waiver_view(q)
        ap = wv["applied"]
        counts: dict[int, int] = {}
        for _, w in ap.waived:
            counts[w.index] = counts.get(w.index, 0) + 1
        return {"file": str(wv["file"]) if wv["file"] else None, "files": [str(x) for x in waiver_paths(q)], "error": wv["error"],
                "waivers": [{**w.as_dict(), "index": w.index, "file": w.file, "file_index": w.file_index,
                             "covers": counts.get(w.index, 0), "expired": w.expired}
                            for w in wv["waivers"]],
                "waived": len(ap.waived), "stale": [w.index for w in ap.stale], "expired": [w.index for w in ap.expired]}

    @app.get("/api/waivers", tags=["checks"])
    def waivers(snapshot: Snap = None) -> dict[str, Any]:
        """The waivers file in effect: entries with how many findings each covers, stale / expired ones, parse error."""
        return waivers_payload(svc(snapshot))

    @app.post("/api/waivers", tags=["checks"])
    def add_waiver(req: WaiverIn, snapshot: Snap = None) -> dict[str, Any]:
        """Append a waiver (reason required) to the waivers file. Refused if it is malformed or covers no finding."""
        from socrtl.services.waiver_service import WaiverError, _make, add, apply

        q = svc(snapshot)
        wv = waiver_view(q)
        if wv["error"]:
            raise HTTPException(409, f"fix the waivers file first: {wv['error']}")
        target_file = wv["file"]
        if req.file and req.file.strip():
            cand = Path(req.file.strip())
            if not cand.is_absolute():
                base_dir = explicit_project.parent if explicit_project else Path(q.model.project.root_dir)
                cand = base_dir / cand
            allowed = {Path(p).resolve() for p in waiver_paths(q)}
            if wv["file"] is not None:
                allowed.add(Path(wv["file"]).resolve())
            if cand.resolve() not in allowed:
                raise HTTPException(422, f"waiver file '{req.file}' is not an active waiver file of this project")
            target_file = cand
        if target_file is None:
            raise HTTPException(409, "no waivers file: start the server with --project")
        entry = req.model_dump(exclude={"file"})
        try:
            w = _make(len(wv["waivers"]), {k: v for k, v in entry.items() if v})
        except WaiverError as exc:
            raise HTTPException(422, str(exc)) from None
        if w.expired:
            raise HTTPException(422, f"waiver expiry date {w.until} is already in the past")
        covered = [f for f, x in apply(q.model.check_findings, [w]).rows if x is not None]
        if not covered:
            raise HTTPException(422, "this waiver covers no finding of the snapshot")
        already = {f.id for f, x in wv["applied"].rows if x is not None}
        if all(f.id in already for f in covered):
            raise HTTPException(422, f"already waived: the {len(covered)} finding(s) it covers are waived by waivers.yaml")
        with lock:
            try:
                add(target_file, entry)
            except WaiverError as exc:
                raise HTTPException(422, str(exc)) from None
            wcache.clear()   # never trust the file's time stamp right after writing it (network shares cache it)
        return {**waivers_payload(q), "covered": len(covered)}

    @app.post("/api/waivers/prune", tags=["checks"])
    def prune_waivers(snapshot: Snap = None) -> dict[str, Any]:
        """Remove all stale waivers (waivers covering zero findings in this snapshot) across their files."""
        from socrtl.services.waiver_service import WaiverError, prune_stale

        q = svc(snapshot)
        wv = waiver_view(q)
        if wv["error"]:
            raise HTTPException(409, f"fix the waivers file first: {wv['error']}")
        by_file: dict[str, list[int]] = {}
        for w in wv["applied"].stale:
            if w.file is not None and w.file_index is not None:
                by_file.setdefault(w.file, []).append(w.file_index)
        removed = 0
        with lock:
            try:
                for fpath, indices in by_file.items():
                    removed += len(prune_stale(Path(fpath), indices))
            except WaiverError as exc:
                raise HTTPException(422, str(exc)) from None
            if removed:
                wcache.clear()
        if removed and explicit_project is not None:
            log_activity(explicit_project.parent, f"pruned {removed} stale waiver(s)")
        return {**waivers_payload(q), "removed": removed}

    @app.post("/api/waivers/files", tags=["checks"])
    def add_waiver_file(b: WaiverFileIn, request: Request) -> dict[str, Any]:
        """Add a waiver file to project.yaml ``waivers:`` (it must exist and parse). The next view applies it, no recompile."""
        from socrtl.services.transformation_service.projectfile import ProjectFileError, waivers_file_edit
        from socrtl.services.waiver_service import WaiverError, load

        if not explicit_project:
            raise HTTPException(409, "no project.yaml: open the design as a project first")
        pf = explicit_project
        raw = b.path.strip()
        if not raw:
            raise HTTPException(422, "give the path of a waiver file")
        if "${" in raw:
            raise HTTPException(422, "a ${VAR} path cannot be checked here: add it to project.yaml waivers: by hand")
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = pf.parent / p
        try:
            p.resolve().relative_to(pf.parent.resolve())
        except ValueError:
            local_only(request)
        if not p.is_file():
            raise HTTPException(422, f"waiver file not found: {p}")
        try:
            load(p)
        except WaiverError as exc:
            raise HTTPException(422, f"not added, the file is not a valid waivers file: {exc}") from None
        try:
            rel = p.resolve().relative_to(pf.parent.resolve()).as_posix()
        except ValueError:
            rel = p.resolve().as_posix()
        text = pf.read_bytes().decode("utf-8")
        try:
            edit = waivers_file_edit(text, rel)
        except ProjectFileError as exc:
            raise HTTPException(409, f"project.yaml cannot be edited safely: {exc}") from None
        if edit is None:
            if b.idempotent:
                with lock:
                    wcache.clear()
                return {**waivers_payload(svc(None)), "added": rel, "already_listed": True}
            raise HTTPException(409, f"{rel} is already listed under waivers:")
        a, z, ins = edit
        if "\r\n" in text:
            ins = ins.replace("\n", "\r\n")
        with lock:
            pf.write_bytes((text[:a] + ins + text[z:]).encode("utf-8"))
            wcache.clear()   # never trust the file's time stamp right after writing it (network shares cache it)
        log_activity(pf.parent, f"waiver file added to project.yaml waivers: {rel}")
        return {**waivers_payload(svc(None)), "added": rel}

    @app.delete("/api/waivers/files", tags=["checks"])
    def remove_waiver_file(path: str, snapshot: Snap = None) -> dict[str, Any]:
        """Remove a waiver file entry from project.yaml ``waivers:`` preserving comments and layout."""
        import yaml as _yaml
        from yaml.nodes import ScalarNode, SequenceNode
        from socrtl.services.transformation_service.projectfile import (
            ProjectFileError, _get, _leaf_end, _line_span, _line_start, _root,
        )

        if not explicit_project:
            raise HTTPException(409, "no project.yaml: open the design as a project first")
        pf = explicit_project
        raw = path.strip()
        if not raw:
            raise HTTPException(422, "give the path of a waiver file to remove")
        text = pf.read_bytes().decode("utf-8")
        try:
            root_node = _root(text)
        except ProjectFileError as exc:
            raise HTTPException(409, f"project.yaml cannot be edited safely: {exc}") from None
        lst = _get(root_node, "waivers")
        if not isinstance(lst, SequenceNode) or not lst.value:
            raise HTTPException(404, f"waiver file '{raw}' is not listed under waivers: in project.yaml")
        raw_p = Path(raw)
        raw_res = (raw_p if raw_p.is_absolute() else pf.parent / raw_p).resolve()
        env_map: dict[str, str] | None = None

        def _matches_entry(val: str) -> bool:
            nonlocal env_map
            if val == raw or val.replace("\\", "/") == raw.replace("\\", "/"):
                return True
            cand_str = val
            if "$" in val:
                try:
                    from types import SimpleNamespace
                    from socrtl.services.project_service.filelist import _expand
                    from socrtl.services.project_service.loader import manifest_env

                    if env_map is None:
                        env_map = manifest_env(SimpleNamespace(manifest_path=pf))
                    cand_str = _expand(val, str(pf), env_map)
                except Exception:  # noqa: BLE001
                    return False
            cp = Path(cand_str)
            try:
                return (cp if cp.is_absolute() else pf.parent / cp).resolve() == raw_res
            except OSError:
                return False

        gone = [n for n in lst.value if isinstance(n, ScalarNode) and _matches_entry(n.value)]
        if not gone:
            raise HTTPException(404, f"waiver file '{raw}' is not listed under waivers: in project.yaml")
        matched_val = gone[0].value
        key = next(k for k, v in root_node.value if v is lst)
        if len(gone) == len(lst.value):
            end_pos = max(_leaf_end(lst), lst.end_mark.index) if lst.flow_style else _leaf_end(lst)
            a, b = _line_span(text, key.start_mark.index, end_pos)
            if a > 0 and not text[b:].strip():
                pa = _line_start(text, a - 1)
                if not text[pa:a].strip():
                    a = pa
            new_text = text[:a] + text[b:]
        elif lst.flow_style:
            kept = [n for n in lst.value if n not in gone]
            items_src = ", ".join(text[n.start_mark.index:n.end_mark.index] for n in kept)
            new_text = text[:lst.start_mark.index] + f"[{items_src}]" + text[lst.end_mark.index:]
        else:
            spans = sorted((_line_span(text, n.start_mark.index, n.end_mark.index) for n in gone), reverse=True)
            new_text = text
            for a, b in spans:
                new_text = new_text[:a] + new_text[b:]
        try:
            _yaml.safe_load(new_text)
        except _yaml.YAMLError as exc:
            raise HTTPException(409, f"refusing to edit project.yaml: result is not valid YAML ({exc})") from None
        with lock:
            pf.write_bytes(new_text.encode("utf-8"))
            wcache.clear()
        log_activity(pf.parent, f"waiver file removed from project.yaml waivers: {matched_val}")
        return {**waivers_payload(svc(snapshot)), "removed": matched_val}

    @app.put("/api/waivers/{index}", tags=["checks"])
    def update_waiver_ep(index: int, req: WaiverUpdateIn, snapshot: Snap = None) -> dict[str, Any]:
        """Update fields (reason, where, until, by) on the waiver at global ``index``."""
        from socrtl.services.waiver_service import WaiverError, update_waiver

        q = svc(snapshot)
        wv = waiver_view(q)
        if wv["error"]:
            raise HTTPException(409, f"fix the waivers file first: {wv['error']}")
        target = next((w for w in wv["waivers"] if w.index == index), None)
        if target is None or target.file is None or target.file_index is None:
            raise HTTPException(404, f"no waiver at index {index}")
        patch = req.model_dump(exclude_unset=True)
        with lock:
            try:
                update_waiver(Path(target.file), target.file_index, patch)
            except WaiverError as exc:
                raise HTTPException(422, str(exc)) from None
            wcache.clear()
        if explicit_project is not None:
            log_activity(explicit_project.parent, f"waiver #{index} ({target.check}) updated")
        return waivers_payload(q)

    @app.delete("/api/waivers/{index}", tags=["checks"])
    def delete_waiver_ep(index: int, snapshot: Snap = None) -> dict[str, Any]:
        """Remove the waiver at global ``index`` from its waivers file."""
        from socrtl.services.waiver_service import WaiverError, remove_waiver

        q = svc(snapshot)
        wv = waiver_view(q)
        if wv["error"]:
            raise HTTPException(409, f"fix the waivers file first: {wv['error']}")
        target = next((w for w in wv["waivers"] if w.index == index), None)
        if target is None or target.file is None or target.file_index is None:
            raise HTTPException(404, f"no waiver at index {index}")
        with lock:
            try:
                remove_waiver(Path(target.file), target.file_index)
            except WaiverError as exc:
                raise HTTPException(422, str(exc)) from None
            wcache.clear()
        if explicit_project is not None:
            log_activity(explicit_project.parent, f"waiver #{index} ({target.check}) removed")
        return waivers_payload(q)

    @app.get("/api/report", tags=["checks"])
    def report(format: str = "html", snapshot: Snap = None) -> Response:  # noqa: A002 - query parameter name
        """The findings report as a download: ``html`` (self-contained, filterable), ``csv`` or ``json``."""
        from socrtl.services import report_service as R

        fmt = format.lower()
        if fmt not in ("html", "csv", "json"):
            raise HTTPException(422, "format must be html, csv or json")
        q = svc(snapshot)
        wv = waiver_view(q)
        rep = R.build(q.model, wv["applied"], str(wv["file"]) if wv["waivers"] else None)
        body = {"html": R.render_html, "csv": R.render_csv, "json": R.render_json}[fmt](rep)
        media = {"html": "text/html", "csv": "text/csv", "json": "application/json"}[fmt]
        name = f"findings-{q.model.project.name}-{q.model.snapshot_id[:8]}.{fmt}"
        return Response(body, media_type=f"{media}; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/interfaces", tags=["interfaces"])
    def interfaces(instance: str | None = None, protocol: str | None = None,
                   snapshot: Snap = None) -> list[dict[str, Any]]:
        q = svc(snapshot)
        inst = {i.id: i.path for i in q.model.instances}
        out = []
        for g in q.model.interface_groups:
            p = inst[g.instance_id]
            if instance and not (p == instance or p.startswith(instance + ".")):
                continue
            if protocol and g.protocol.lower() != protocol.lower():
                continue
            d = g.model_dump(mode="json")
            d["instance_path"] = p
            out.append(d)
        return out

    @app.get("/api/interface_links", tags=["interfaces"])
    def interface_links(snapshot: Snap = None) -> list[dict[str, Any]]:
        """Connected interface pairs with the compatibility table (protocol, roles, widths, members)."""
        q = svc(snapshot)
        return [{"source": l.a.id, "target": l.b.id, "protocol": l.a.protocol, "status": l.status,
                 "connected_members": len(l.connected),
                 "rows": [{"check": r.check, "left": r.left, "right": r.right, "status": r.status,
                           "detail": r.detail} for r in l.rows]}
                for l in find_links(q.model)]

    @app.get("/api/references", tags=["query"])
    def references(object: str, snapshot: Snap = None) -> dict[str, list[str]]:
        return guard(lambda: svc(snapshot).find_references(object))

    # ------------------------------------------------------------------ connection assistance
    @app.get("/api/candidates", tags=["connect"])
    def candidates(port: str, limit: Annotated[int, Query(ge=1, le=200)] = 20, promote: bool = True,
                   q: str | None = None, snapshot: Snap = None) -> dict[str, Any]:
        """Ranked, *advisory* sources for an instance input port, each with its reasons.
        Nothing is connected: a chosen candidate is turned into a plan via POST /api/edit/plan."""
        try:
            res = rank_candidates(svc(snapshot).model, port, limit=limit, include_promotion=promote, q=q)
        except KeyError:
            raise HTTPException(404, f"unknown port '{port}'") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return asdict(res)

    # ------------------------------------------------------------------ IP catalog
    def ip_catalog() -> IPCatalog:
        roots: list[Path] = list(explicit_catalogs)
        if not roots and os.environ.get("SOCBUILDER_IP_PATH"):
            roots = [Path(p) for p in os.environ["SOCBUILDER_IP_PATH"].split(os.pathsep) if p]
        if not roots:
            with SnapshotStore(db(), read_only=True) as store:
                sid = store.latest_snapshot_id()
                if sid is not None:
                    try:
                        roots = list(project_for(store.load_head(sid)).ip_catalogs)
                    except HTTPException:
                        roots = []
        return IPCatalog.scan_cached(roots)

    def ip_summary(lm) -> dict[str, Any]:
        m = lm.manifest
        return {"name": m.ip.name, "version": m.ip.version, "vendor": m.ip.vendor, "module": m.module,
                "description": m.ip.description, "interfaces": [i.protocol or i.kind for i in m.interfaces],
                "parameters": [p.name for p in m.parameters]}

    @app.get("/api/ip", tags=["ip"])
    def ip_list(search: str | None = None) -> dict[str, Any]:
        """The IP catalog (newest version first) and any manifests that could not be loaded."""
        cat = ip_catalog()
        rows = cat.search(search) if search else cat.list()
        return {"ips": [ip_summary(r) for r in rows],
                "problems": [{"path": p.path, "message": p.message} for p in cat.problems]}

    # ---- New IP wizard (an IP that is not in any catalog yet: from RTL of this design / any files, or a template)
    def ip_project_root() -> Path:
        with SnapshotStore(db(), read_only=True) as store:
            sid = store.latest_snapshot_id()
            if sid is None:
                raise HTTPException(503, "no design compiled yet")
            return Path(project_for(store.load_head(sid)).root_dir)

    def ip_catalog_dirs() -> list[Path]:
        if explicit_catalogs:
            return list(explicit_catalogs)
        with SnapshotStore(db(), read_only=True) as store:
            sid = store.latest_snapshot_id()
            return list(project_for(store.load_head(sid)).ip_catalogs) if sid is not None else []

    def ip_rel(root: Path, p: Path) -> str:
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.resolve().as_posix()

    def ip_path(root: Path, s: str, request: Request) -> Path:
        p = Path(s) if Path(s).is_absolute() else root / s
        try:
            p.resolve().relative_to(root.resolve())
        except ValueError:
            local_only(request)          # a path outside the project folder: clients on this machine only
        return p

    @app.get("/api/ip/new/context", tags=["ip"])
    def ip_new_context() -> dict[str, Any]:
        """Where a new IP can go: the catalogs of the project (``configured``), the default one (the first, else
        ``catalog/`` of the project folder, to register afterwards), and the modules of the design."""
        root = ip_project_root()
        cats = [ip_rel(root, c) for c in ip_catalog_dirs()]
        m = svc().model
        mods = sorted({d.name for d in m.definitions if d.elaborated and d.kind.value == "SV_MODULE"})
        return {"root": root.as_posix(), "catalogs": cats, "default_catalog": cats[0] if cats else "catalog",
                "modules": mods}

    @app.get("/api/ip/new/module-files", tags=["ip"])
    def ip_new_module_files(module: str) -> dict[str, Any]:
        """The files defining ``module`` and every module below it in the design (project-relative): the RTL of an
        IP made from it. Packages / include files it needs are not guessed - add them to the list."""
        m = svc().model
        defs = {d.name: d for d in m.definitions}
        d = defs.get(module)
        if d is None or not d.elaborated:
            raise HTTPException(404, f"module '{module}' is not an elaborated module of the design")
        regions = {r.id: r for r in m.regions}
        files = {f.id: f for f in m.files}
        insts = [i for i in m.instances if i.definition_id == d.id]
        names = {module}
        if insts:
            top = insts[0].path
            names |= {i.definition_name for i in m.instances if i.path.startswith(top + ".")}
        out: list[str] = []
        langs: set[str] = set()
        for n in sorted(names, key=lambda x: (x != module, x)):
            dd = defs.get(n)
            r = regions.get(dd.region_id) if dd and dd.region_id else None
            f = files.get(r.file_id) if r else None
            if f is not None and f.rel_path not in out:
                out.append(f.rel_path)
                langs.add(dd.language.value)
        return {"module": module, "files": out, "languages": sorted(langs)}

    def ip_new_args(b: IpNewIn, request: Request) -> tuple[list[Path], Path]:
        root = ip_project_root()
        return [ip_path(root, f, request) for f in b.files if f.strip()], root

    def ip_rtl_files(b: IpNewIn, files: list[Path]) -> tuple[list[Path], Path | None]:
        """RTL typed in the wizard (and no files): a temporary <module>.sv the IP is built from (the caller removes the folder)."""
        import re as _re
        import tempfile

        if files or not (b.rtl_text or "").strip():
            return files, None
        if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", b.module or ""):
            raise HTTPException(422, f"'{b.module}' is not a valid module name")
        d = Path(tempfile.mkdtemp(prefix="ip-rtl-"))
        f = d / f"{b.module}.sv"
        f.write_text(b.rtl_text or "", encoding="utf-8")
        return [f], d

    @app.post("/api/ip/new/preview", tags=["ip"])
    def ip_new_preview(b: IpNewIn, request: Request) -> dict[str, Any]:
        """The ip.yaml the wizard would write (inferred from the RTL, or ``manifest_text`` as edited) and its
        verification against the RTL. Nothing is written."""
        from socrtl.services.ip_service import preview_import
        import shutil

        files, _ = ip_new_args(b, request)
        files, tmpd = ip_rtl_files(b, files)
        try:
            return preview_import(files, b.module, b.name, b.version, b.vendor, b.description, b.manifest_text)
        except IPError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            if tmpd is not None:
                shutil.rmtree(tmpd, ignore_errors=True)

    @app.post("/api/ip/new", tags=["ip"])
    def ip_new_create(b: IpNewIn, request: Request) -> dict[str, Any]:
        """Create the IP in ``catalog`` as <catalog>/<name>/<version>/ (verified first: refused, nothing written, if it
        does not verify or that version exists). ``registered``: the catalog is one of the project's; if not,
        register it (change set: add_catalog) to use the IP."""
        from socrtl.services.ip_service import create_ip
        import shutil

        files, root = ip_new_args(b, request)
        files, tmpd = ip_rtl_files(b, files)
        cats = ip_catalog_dirs()
        cat_s = b.catalog or (ip_rel(root, cats[0]) if cats else "catalog")
        cat = ip_path(root, cat_s, request)
        try:
            dest, info = create_ip(files, b.module, b.name, b.version, cat, b.vendor, b.description, b.manifest_text)
        except IPError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            if tmpd is not None:
                shutil.rmtree(tmpd, ignore_errors=True)
        registered = any(cat.resolve() == c.resolve() for c in cats)
        return {**info, "dest": ip_rel(root, dest), "catalog": ip_rel(root, cat), "registered": registered}

    @app.get("/api/ip/{name}", tags=["ip"])
    def ip_get(name: str, version: str | None = None) -> dict[str, Any]:
        cat = ip_catalog()
        try:
            lm = cat.get(name, version)
        except IPError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"manifest": lm.manifest.model_dump(mode="json"), "versions": cat.versions(name)}

    @app.post("/api/connect/propose", tags=["connect"])
    def connect_propose(req: DrawRequest) -> dict[str, Any]:
        """A wire drawn from one pin to another -> the semantic operations that realise it (nothing is
        changed: send them to /api/edit/plan to preview and validate)."""
        q = svc(req.snapshot)
        try:
            return propose_draw(q.model, req.from_pin, req.to_pin, req.net_name, req.bits, req.new_pin, req.scope)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    # ------------------------------------------------------------------ safe editing
    def changes_root() -> Path:
        return explicit_changes or (db().resolve().parent / "changes")

    def log_activity(root: Path | None, text: str) -> None:
        from socrtl.apps import desktop as _desktop

        _desktop.activity(root, text)

    def project_for(base) -> Any:
        cands = [explicit_project] if explicit_project else (
            [Path(os.environ["SOCBUILDER_PROJECT"])] if os.environ.get("SOCBUILDER_PROJECT") else
            [Path(base.project.root_dir) / "project.yaml"])
        for c in cands:
            if c is not None and Path(c).is_file():
                return load_project(c)
        raise HTTPException(503, "cannot find project.yaml of the design (start the server with --project)")

    def plan_dir(plan_id: str) -> Path:
        if not PLAN_ID.match(plan_id):
            raise HTTPException(422, "invalid plan id")
        return changes_root() / plan_id

    # ------------------------------------------------------------------ workspace (Explorer)
    @app.get("/api/workspace", tags=["workspace"])
    def workspace(snapshot: Snap = None) -> dict[str, Any]:
        """Every file / folder of the project tree with its role in the build (listed in project.yaml, compiled,
        include, filelist, IP catalog); ``manifest_changed``: project.yaml differs from the compiled one; ``not_in_project``:
        HDL files the build does not list. Changing the build = a change set (create_file / add_sources / remove_sources / add_catalog)."""
        from socrtl.services.project_service.workspace import tree

        m = svc(snapshot).model
        return tree(project_for(m), {f.rel_path for f in m.files}, m.project.manifest_sha256)

    @app.post("/api/workspace/folder", tags=["workspace"])
    def workspace_folder(b: WorkspacePathIn) -> dict[str, Any]:
        """Create a folder in the project tree (no build effect)."""
        from socrtl.services.project_service.workspace import WorkspaceError, create_folder

        try:
            return {"created": create_folder(Path(project_for(svc(None).model).root_dir), b.path)}
        except WorkspaceError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/workspace/file", tags=["workspace"])
    def workspace_file(b: WorkspacePathIn) -> dict[str, Any]:
        """Create a file that is NOT a source (never overwrites); ``text`` null = a skeleton named after the file.
        To create AND list it, plan create_file + add_sources instead (validated like every edit)."""
        from socrtl.services.project_service.workspace import WorkspaceError, create_file, skeleton

        try:
            return {"created": create_file(Path(project_for(svc(None).model).root_dir), b.path,
                                           skeleton(b.path) if b.text is None else b.text)}
        except WorkspaceError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/workspace/text", tags=["workspace"])
    def workspace_text(path: str) -> dict[str, Any]:
        """Text of any file of the project tree (viewing; ``in_build``: listed / compiled, so edited through Validate & Review)."""
        from socrtl.services.project_service.workspace import WorkspaceError, read_text

        m = svc(None).model
        proj = project_for(m)
        try:
            r = read_text(Path(proj.root_dir), path)
        except WorkspaceError as exc:
            raise HTTPException(404, str(exc)) from exc
        listed = {proj.rel(s.path) for s in proj.sources}
        r["in_build"] = r["rel_path"] in listed or r["rel_path"] in {f.rel_path for f in m.files}
        return r

    @app.post("/api/workspace/save", tags=["workspace"])
    def workspace_save(b: WorkspaceSaveIn) -> dict[str, Any]:
        """Save a workspace file that is NOT part of the build (refused for build files and on a stale base)."""
        from socrtl.services.project_service.workspace import WorkspaceError, save_text

        m = svc(None).model
        proj = project_for(m)
        build = {proj.rel(s.path) for s in proj.sources} | {f.rel_path for f in m.files}
        try:
            return {"saved": save_text(Path(proj.root_dir), b.path, b.text, b.base_sha256, build)}
        except WorkspaceError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/workspace/skeleton", tags=["workspace"])
    def workspace_skeleton(path: str) -> dict[str, str]:
        """The starting text the GUI proposes for a new HDL file."""
        from socrtl.services.project_service.workspace import skeleton

        return {"path": path, "text": skeleton(path)}

    @app.post("/api/edit/plan", tags=["edit"])
    def edit_plan(req: EditRequest) -> dict[str, Any]:
        """Semantic operations -> atomic plan -> (optionally) validation in a temporary workspace.
        Nothing in the project is modified. The change set is stored for review/apply."""
        with lock, SnapshotStore(db(), read_only=True) as store:
            sid = req.snapshot or store.latest_snapshot_id()
            if sid is None:
                raise HTTPException(404, "no snapshots in the database")
            if not store.exists(sid):
                raise HTTPException(404, f"unknown snapshot {sid}")
            base = svc(sid).model   # the design in memory (loading it again took a minute on a 125k-instance design)
            from socrtl.services.compilation_service import CompilationError, UnsupportedProjectError
            from socrtl.services.project_service import ProjectError

            # project / filelist / compile errors (e.g. an unset $VAR in a filelist of the validation copy) are the
            # engineer's to fix: say what they are instead of a bare "Internal Server Error"
            try:
                project = project_for(base)
                plan = TransformationEngine(base, project.root_dir, project, ip_catalog()).plan(list(req.operations))
                if plan.status == "PLANNED" and req.validate_plan:
                    # validation builds a second full design: only the base one stays cached (frees GBs first)
                    for k in [k for k in cache if k != (str(db()), sid)]:
                        cache.pop(k, None)
                    prune_search()
                    from socrtl.model.gc_pause import collect_before_load
                    collect_before_load()
                    import time as _vt

                    def _vsay(line: str) -> None:
                        vprogress["stage"] = line
                        vprogress["lines"] = [*vprogress["lines"][-199:], line]

                    vprogress.update(running=True, started=_vt.time(), stage="starting", lines=[])
                    try:
                        plan.validation = validate_plan(plan, base, project, accept_new_findings=req.accept_new_findings,
                                                        progress=_vsay, scope=req.validation_scope)
                    finally:
                        vprogress.update(running=False)
                    plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
                    if plan.validation.accepted_findings:
                        plan.report["accepted_findings"] = plan.validation.accepted_findings
            except HTTPException:
                raise
            except (ProjectError, CompilationError, UnsupportedProjectError) as exc:
                raise HTTPException(422, f"cannot plan / validate: {exc}") from exc
            except Exception as exc:  # noqa: BLE001 - a bug: the message to the GUI, the traceback to the server log
                import traceback

                traceback.print_exc()
                raise HTTPException(500, f"{type(exc).__name__}: {exc} (full traceback in the server output)") from exc
            write_change_set(plan, plan_dir(plan.plan_id))
            return plan.model_dump(mode="json")

    @app.get("/api/edit/progress", tags=["edit"])
    def edit_progress() -> dict[str, Any]:
        """What a running Preview & validate is doing (no lock: it answers while the validation runs)."""
        import time as _t

        p = dict(vprogress)
        p["elapsed"] = round(_t.time() - p["started"], 1) if p["started"] else None
        p["lines"] = list(p["lines"])[-20:]
        return p

    @app.get("/api/edit/plans/{plan_id}", tags=["edit"])
    def edit_plan_get(plan_id: str) -> dict[str, Any]:
        try:
            return load_change_set(plan_dir(plan_id)).model_dump(mode="json")
        except ChangeSetError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/edit/apply", tags=["edit"])
    def edit_apply(req: ApplyRequest) -> dict[str, Any]:
        """The ONLY endpoint that writes project files: needs an explicit confirmation and a
        VALIDATED change set whose base files are unchanged. Recompile afterwards."""
        if not req.confirm:
            raise HTTPException(400, "not applied: send confirm=true after reviewing the patch")
        pdir = plan_dir(req.plan_id)
        try:
            plan = load_change_set(pdir)
        except ChangeSetError as exc:
            raise HTTPException(404, str(exc)) from exc
        with lock, SnapshotStore(db(), read_only=True) as store:
            if store.exists(plan.base_snapshot):
                project = project_for(store.load_head(plan.base_snapshot))
            else:
                from socrtl.services.validation_service.changes import can_reapply

                latest = store.latest_snapshot_id()
                if latest is None:
                    raise HTTPException(404, f"base snapshot {plan.base_snapshot} is not in the database")
                project = project_for(store.load_head(latest))
                ok, reason = can_reapply(pdir, project.root_dir)
                if not ok:
                    raise HTTPException(
                        409, f"base snapshot {plan.base_snapshot} is not in the database and change set cannot be reapplied: {reason}")
            try:
                trace = TR.check(TR.settings(project), req.refs, req.reason or req.override_reason)
            except TR.TraceError as exc:
                raise HTTPException(422, str(exc)) from exc
            try:
                written = apply_change_set(plan, project.root_dir, pdir, override_reason=req.override_reason,
                                           trace=trace)
            except ChangeSetError as exc:
                raise HTTPException(409, str(exc)) from exc
        forced = bool(req.override_reason) and not (plan.validation and plan.validation.passed)
        log_activity(project.root_dir, f"change set {plan.plan_id} applied ({len(written)} file(s): "
                     + ", ".join(str(w) for w in written[:20]) + (" ..." if len(written) > 20 else "") + ")"
                     + (f"; validation overridden: {req.override_reason}" if forced else "")
                     + (f"; {' '.join(trace['refs']) or 'no ECR: ' + trace['reason']}" if trace else ""))
        return {"applied": True, "files": written, "plan_id": plan.plan_id, "recompile_required": True, "override": forced,
                "trace": trace}

    # ------------------------------------------------------------------ traceability (ECR / RFQ numbers)
    def trace_settings() -> Any:
        try:
            return TR.settings(project_for(svc(None).model))
        except HTTPException:
            return TR.TraceSettings()

    @app.get("/api/ecr", tags=["ecr"])
    def trace_record(ref: str | None = None) -> dict[str, Any]:
        """The change record: every applied / reverted change set with its ECR numbers, reason and author, a summary
        per request, the counts, the project's trace settings and ``files``: file -> the ECRs of its applied changes."""
        rec = TR.change_record(changes_root(), trace_settings(), ref)
        return {**rec, "files": TR.files_by_ref(rec)}

    @app.post("/api/ecr/report", tags=["ecr"])
    def trace_report(b: TraceReportIn, request: Request) -> dict[str, Any]:
        """Write the change report (the same as POST /api/review): one report.html with the change log, the diffs and
        the rest, change-log.csv, report.yaml in reports/changes/changes_<what>_<date_time>/."""
        r = review_report(ReviewIn(ref=b.ref), request)
        f = Path(r["folder"])
        files = {"html": r["html"], "csv": (f / "change-log.csv").as_posix(), "yaml": (f / "report.yaml").as_posix(),
                 "folder": r["folder"]}
        return {"files": files, "counts": (r.get("record") or {}).get("counts", {})}

    @app.post("/api/ecr/amend", tags=["ecr"])
    def trace_amend(b: TraceAmendIn) -> dict[str, Any]:
        """Correct the ECR numbers / reason of an applied change set (appended as an amendment, never rewritten)."""
        d = plan_dir(b.plan_id)
        if not d.is_dir():
            raise HTTPException(404, f"no change set {b.plan_id}")
        try:
            t = TR.amend(trace_settings(), d, b.refs, b.reason)
        except TR.TraceError as exc:
            raise HTTPException(422, str(exc)) from exc
        log_activity(None, f"change set {b.plan_id}: ECR set to {' '.join(t['refs']) or 'none (' + t['reason'] + ')'}")
        return {"plan_id": b.plan_id, "trace": t}

    @app.get("/api/edit/plans/{plan_id}/override", tags=["edit"])
    def edit_override_check(plan_id: str) -> dict[str, Any]:
        """Can this change set be applied after review although validation failed? (blockers: stages that must pass)"""
        from socrtl.services.validation_service.changes import override_blockers

        try:
            plan = load_change_set(plan_dir(plan_id))
        except ChangeSetError as exc:
            raise HTTPException(404, str(exc)) from exc
        passed = bool(plan.validation and plan.validation.passed)
        blockers = [] if passed else override_blockers(plan)
        return {"validated": passed, "allowed": passed or not blockers, "blockers": blockers}

    @app.post("/api/edit/revert", tags=["edit"])
    def edit_revert(req: ApplyRequest) -> dict[str, Any]:
        """Undo an applied change set (original bytes restored, created files deleted). Refuses if a file was edited
        after the apply. Recompile afterwards."""
        if not req.confirm:
            raise HTTPException(400, "not reverted: send confirm=true")
        with lock:
            try:
                files = revert_change_set(plan_dir(req.plan_id))
            except ChangeSetError as exc:
                raise HTTPException(409, str(exc)) from exc
        log_activity(explicit_project.parent if explicit_project else None,
                     f"change set {req.plan_id} reverted ({len(files)} file(s): " + ", ".join(str(f) for f in files[:20]) + ")")
        return {"reverted": True, "files": files, "plan_id": req.plan_id, "recompile_required": True}

    @app.get("/api/edit/history", tags=["edit"])
    def edit_history() -> list[dict[str, Any]]:
        """Change sets applied (and reverted) through this server, newest first."""
        return change_history(changes_root())

    # ------------------------------------------------------------------ review reports (History > Review report)
    def review_root() -> tuple[Path, Path]:
        from socrtl.services import review_service as RV

        proj = project_for(svc(None).model)
        return Path(proj.root_dir), RV.default_out(Path(proj.root_dir), proj.reports_dir)

    def inside(p: Path, root: Path) -> bool:
        try:
            p.resolve().relative_to(root.resolve())
            return True
        except ValueError:
            return False

    @app.post("/api/review", tags=["review"])
    def review_report(b: ReviewIn, request: Request) -> dict[str, Any]:
        """Write a review report of every change since the baseline build (``since``: another snapshot), each file's
        changes labelled by SoC Builder (change sets, recipe steps) or outside SoC Builder: review.html, changes.patch,
        before/ + after/, review.yaml, README.txt. A folder outside the project: clients on this machine only."""
        from socrtl.services import review_service as RV

        root, default = review_root()
        out = Path(b.out) if b.out else default
        run_used = None
        if b.run and not b.out:
            from socrtl.services import outputs as OUT
        
            run_used = OUT.run_dir(root, b.run, b.title or b.ref or "changes")
            out = OUT.part(run_used, "changes")
        if b.out and not inside(out if out.is_absolute() else root / out, root):
            local_only(request)
        out = out if out.is_absolute() else root / out
        eq = run_equiv(EquivIn(since=b.since or "baseline")) if b.equiv else None   # the report's own baseline
        try:
            with lock:
                r = RV.report(root, db(), changes_root(), out, since=b.since, title=b.title, structure=b.structure,
                              equiv=eq, ref=b.ref, trace=trace_settings())
        except RV.ReviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        s = r["summary"]
        if run_used is not None:
            OUT.record(run_used, "changes", r["folder"], b.title or "")
        log_activity(root, f"change report written: {r['folder']} ({s['files']} file(s): {s['by_socbuilder']} by SoC "
                           f"Builder, {s['outside_socbuilder']} outside SoC Builder)")
        return r

    def run_equiv(b: EquivIn) -> dict[str, Any]:
        from socrtl.services import equiv_service as EQ

        proj = project_for(svc(None).model)
        try:
            with lock:
                from socrtl.services import outputs as OUT
                
                run_used = OUT.run_dir(proj.root_dir, b.run, b.scope or "design") if b.run else None
                r = EQ.check(proj, db(), changes_root(), scope=b.scope, since=b.since, depth=max(1, min(b.depth, 64)),
                             out_root=OUT.part(run_used, "equiv") if run_used is not None else None)
        except EQ.EquivError as exc:
            raise HTTPException(422, str(exc)) from exc
        s = r["summary"]
        if run_used is not None:
            OUT.record(run_used, "equiv", r["folder"], r["scope"] or "")
        log_activity(Path(proj.root_dir), f"equivalence check of {r['scope']}: {s['EQUIVALENT']} equivalent, "
                                          f"{s['NOT PROVEN']} not proven, {s['INTERFACE CHANGED']} interface changed, "
                                          f"{s['NOT CHECKED']} not checked ({r['folder']})")
        return r

    @app.post("/api/equiv", tags=["review"])
    def equiv_check(b: EquivIn) -> dict[str, Any]:
        """Equivalence check of every module that changed since the previous build (``since``: "baseline" = the first
        build, or another snapshot) in
        ``scope`` (an instance path; default the whole design): each changed module compared before / now on its own,
        its sub-instances as black boxes. Per module: EQUIVALENT, NOT PROVEN (signals listed), INTERFACE CHANGED,
        NOT CHECKED (reason). Written to reports/equiv/equiv_<scope>_<date_time>/."""
        return run_equiv(b)

    equiv_lock = threading.Lock()
    equiv_state: dict[str, Any] = {
        "job_id": None,
        "running": False,
        "done": False,
        "progress": [],
        "result": None,
        "error": None,
        "cancelled": False,
        "started": None,
        "finished": None,
        "cancel": threading.Event(),
    }

    @app.post("/api/equiv/start", tags=["review"])
    def equiv_start(b: EquivIn) -> dict[str, Any]:
        """Start an equivalence check in a background thread without holding the global API lock. Poll
        ``GET /api/equiv/progress`` and cancel with ``POST /api/equiv/cancel``."""
        import time as _t
        import uuid

        from socrtl.services import equiv_service as EQ
        from socrtl.services import outputs as OUT

        proj = project_for(svc(None).model)
        dbp = db()
        ch_root = changes_root()
        run_used = OUT.run_dir(proj.root_dir, b.run, b.scope or "design") if b.run else None
        job_id = uuid.uuid4().hex[:12]
        cancel_ev = threading.Event()
        with equiv_lock:
            if equiv_state["running"]:
                raise HTTPException(409, "an equivalence check is already running (cancel it first)")
            equiv_state.update(
                job_id=job_id,
                running=True,
                done=False,
                progress=[],
                result=None,
                error=None,
                cancelled=False,
                started=_t.time(),
                finished=None,
                cancel=cancel_ev,
            )

        def _say(msg: str) -> None:
            with equiv_lock:
                equiv_state["progress"] = [*equiv_state["progress"][-199:], str(msg)]

        def _worker() -> None:
            try:
                r = EQ.check(
                    proj, dbp, ch_root,
                    scope=b.scope, since=b.since, depth=max(1, min(b.depth, 64)),
                    out_root=OUT.part(run_used, "equiv") if run_used is not None else None,
                    say=_say, cancel=cancel_ev,
                )
                if run_used is not None:
                    OUT.record(run_used, "equiv", r["folder"], r["scope"] or "")
                s = r["summary"]
                log_activity(Path(proj.root_dir),
                             f"equivalence check of {r['scope']}: {s['EQUIVALENT']} equivalent, "
                             f"{s['NOT PROVEN']} not proven, {s['INTERFACE CHANGED']} interface changed, "
                             f"{s['NOT CHECKED']} not checked ({r['folder']})")
                with equiv_lock:
                    equiv_state["result"] = r
                    equiv_state["cancelled"] = cancel_ev.is_set()
            except EQ.EquivError as exc:
                with equiv_lock:
                    equiv_state["error"] = str(exc)
                    equiv_state["cancelled"] = cancel_ev.is_set()
            except Exception as exc:  # noqa: BLE001
                with equiv_lock:
                    equiv_state["error"] = f"{type(exc).__name__}: {exc}"
                    equiv_state["cancelled"] = cancel_ev.is_set()
            finally:
                with equiv_lock:
                    equiv_state["running"] = False
                    equiv_state["done"] = True
                    equiv_state["finished"] = _t.time()

        threading.Thread(target=_worker, name=f"equiv-{job_id}", daemon=True).start()
        return {"job_id": job_id}

    @app.get("/api/equiv/progress", tags=["review"])
    def equiv_progress() -> dict[str, Any]:
        """Status, log lines, and result/error of the running (or last) async equivalence check."""
        import time as _t

        with equiv_lock:
            st = equiv_state
            end = st["finished"] or _t.time()
            return {
                "job_id": st["job_id"],
                "running": st["running"],
                "done": st["done"],
                "progress": list(st["progress"]),
                "result": st["result"],
                "error": st["error"],
                "cancelled": st["cancelled"],
                "elapsed": round(end - st["started"], 1) if st["started"] else None,
            }

    @app.post("/api/equiv/cancel", tags=["review"])
    def equiv_cancel() -> dict[str, Any]:
        """Request cancellation of the running async equivalence check."""
        with equiv_lock:
            if not equiv_state["running"]:
                return {"cancelled": False, "running": False}
            equiv_state["cancel"].set()
            equiv_state["cancelled"] = True
            return {"cancelled": True, "running": True}

    @app.get("/api/review/reports", tags=["review"])
    def review_reports() -> dict[str, Any]:
        """Earlier change reports in the default folder (and the older reports/review), newest first."""
        import yaml as _yaml

        from socrtl.services import review_service as RV

        root, default = review_root()
        dirs = [p for base in dict.fromkeys([default, root / "reports" / "review"]) if base.is_dir()
                for p in [*base.glob("changes_*"), *base.glob("all-changes_*")] if p.is_dir()]
        rows = []
        for d in sorted(dirs, key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
            try:
                y = _yaml.safe_load(RV.data_of(d).read_text("utf-8")) or {}
            except (OSError, _yaml.YAMLError):
                continue
            rows.append({"name": d.name, "folder": d.as_posix(), "title": y.get("title"), "created": y.get("created"),
                         "summary": y.get("summary", {})})
        return {"folder": default.as_posix(), "reports": rows}

    @app.get("/api/review/page", tags=["review"])
    def review_page(folder: str, request: Request) -> FileResponse:
        """The report.html of a report folder (outside the project folder: clients on this machine only)."""
        from socrtl.services import review_service as RV

        root, _default = review_root()
        p = RV.page_of(Path(folder))
        if not inside(p, root):
            local_only(request)
        if not p.is_file():
            raise HTTPException(404, f"no report.html in {folder}")
        return FileResponse(p, media_type="text/html")

    # ------------------------------------------------------------------ remote servers (File > Connect to Server)
    def local_only(request: Request) -> None:
        """Starting ssh / probing URLs is for the person at this machine only (never for a remote browser)."""
        host = request.client.host if request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(403, "only from this machine")

    def _browse_project_root() -> Path | None:
        if explicit_project is not None:
            try:
                return explicit_project.parent.resolve()
            except OSError:
                return explicit_project.parent
        try:
            return Path(svc().model.project.root_dir).resolve()
        except Exception:  # noqa: BLE001 - no project open yet
            return None

    def _dir_hint(entry: Path, shallow_catalog_scan: bool) -> str | None:
        """Fast O(children) shallow hint for a directory in /api/fs/browse (never deep recursion)."""
        try:
            if (entry / "ip.yaml").is_file() or (entry / "ip.yml").is_file():
                return "ip.yaml"
            if (entry / "project.yaml").is_file() or (entry / "project.yml").is_file():
                return "project.yaml"
            if not shallow_catalog_scan:
                return None
            count = 0
            checked = 0
            for child in entry.iterdir():
                if child.name.startswith("."):
                    continue
                checked += 1
                if checked > 32:
                    break
                if not child.is_dir():
                    continue
                if (child / "ip.yaml").is_file() or (child / "ip.yml").is_file():
                    count += 1
                    continue
                vchecked = 0
                for ver in child.iterdir():
                    if ver.name.startswith("."):
                        continue
                    vchecked += 1
                    if vchecked > 8:
                        break
                    if ver.is_dir() and ((ver / "ip.yaml").is_file() or (ver / "ip.yml").is_file()):
                        count += 1
            if count > 0:
                return f"catalog ({count} IP{'s' if count != 1 else ''})"
        except OSError:
            return None
        return None

    @app.get("/api/fs/browse", tags=["meta"])
    def fs_browse(request: Request, path: str = "", mode: str = "dir", exts: str = "") -> dict[str, Any]:
        """Browse folders/files on the machine running SoC Builder (works locally and over SSH tunnel).

        ``mode``: ``dir`` (folders only) or ``file`` (folders + files matching comma-separated ``exts``).
        """
        import string
        import sys as _sys

        local_only(request)
        if mode not in ("dir", "file"):
            raise HTTPException(422, "mode must be 'dir' or 'file'")
        proj_root = _browse_project_root()
        raw = path.strip().strip('"').strip("'")
        if not raw:
            base = proj_root if (proj_root is not None and proj_root.is_dir()) else Path.home()
        else:
            cand = Path(raw).expanduser()
            if not cand.is_absolute() and proj_root is not None:
                cand = proj_root / cand
            base = cand
        try:
            if not base.exists():
                raise HTTPException(404, f"folder not found: {base}")
            if not base.is_dir():
                raise HTTPException(404, f"not a folder: {base}")
            target = base.resolve()
        except HTTPException:
            raise
        except PermissionError:
            raise HTTPException(403, f"permission denied: {base}") from None
        except OSError as exc:
            raise HTTPException(404, f"cannot access {base}: {exc.strerror or exc}") from None

        try:
            raw_entries = sorted(target.iterdir(), key=lambda e: e.name.lower())
        except PermissionError:
            raise HTTPException(403, f"permission denied: {target}") from None
        except OSError as exc:
            raise HTTPException(404, f"cannot list {target}: {exc.strerror or exc}") from None

        ext_set = {
            (e if e.startswith(".") else "." + e)
            for e in (s.strip().lower() for s in exts.split(","))
            if e
        }

        visible_dirs: list[Path] = []
        visible_files: list[Path] = []
        for e in raw_entries[:2000]:
            if e.name.startswith("."):
                continue
            try:
                if e.is_dir():
                    visible_dirs.append(e)
                elif mode == "file" and e.is_file():
                    if not ext_set or e.suffix.lower() in ext_set:
                        visible_files.append(e)
            except OSError:
                continue

        shallow_scan = len(visible_dirs) <= 40
        dirs = []
        for d in visible_dirs:
            row: dict[str, Any] = {"name": d.name, "path": d.as_posix()}
            hint = _dir_hint(d, shallow_scan)
            if hint:
                row["hint"] = hint
            dirs.append(row)
        files = [{"name": f.name, "path": f.as_posix()} for f in visible_files]

        roots: list[str] = []
        try:
            roots.append(Path.home().resolve().as_posix())
        except OSError:
            pass
        if _sys.platform == "win32":
            for letter in string.ascii_uppercase:
                drv = Path(f"{letter}:\\")
                try:
                    if drv.exists():
                        p_str = drv.as_posix()
                        if p_str not in roots:
                            roots.append(p_str)
                except OSError:
                    continue
        else:
            if "/" not in roots:
                roots.append("/")

        parent = target.parent.as_posix() if target.parent != target else None
        return {
            "path": target.as_posix(),
            "parent": parent,
            "project_root": proj_root.as_posix() if proj_root is not None else None,
            "roots": roots,
            "dirs": dirs,
            "files": files,
        }

    # ------------------------------------------------------------------ IO Studio (.io definitions per module)
    def io_ctx(snapshot: str | None = None):
        m = svc(snapshot).model
        return m, Path(project_for(m).manifest_path)

    def io_guard(fn):
        from socrtl.iostudio.iofile import IoFormatError
        from socrtl.iostudio.rules import RuleError
        from socrtl.iostudio.studio import StudioError
        from socrtl.services.io_service import IoServiceError

        try:
            return fn()
        except (StudioError, IoServiceError, RuleError, IoFormatError) as exc:
            raise HTTPException(422, str(exc)) from None

    def io_state(pf: Path, module: str) -> dict[str, Any]:
        from socrtl.iostudio import studio as S
        from socrtl.services import io_service as IO

        st = io_guard(lambda: IO.load_state(pf, module))
        if st is None:
            raise HTTPException(404, f"no IO Studio state for {module}: generate or load one")
        try:   # a port added after the state was made is never hidden: it gets a record (flagged new_in_rtl) on every read
            S.sync_new_ports(io_ctx()[0], st)
        except Exception:  # noqa: BLE001 - the state is still shown; Compare lists what differs
            pass
        return st

    def io_out(m: Any, pf: Path, st: dict[str, Any], save: bool = True, **extra: Any) -> dict[str, Any]:
        from socrtl.iostudio import studio as S
        from socrtl.services import io_service as IO

        if save:
            IO.save_state(pf, st)
        stale = st.get("snapshot") != m.snapshot_id
        new_ports = [r["port"] for r in st.get("rows", []) if r.get("new_in_rtl")]
        rtl_diffs: dict[str, int] = {}
        try:   # what else differs from the current RTL (removed / direction / range / rename?): counted, never applied silently
            for d in S.compare(m, st):
                if d["kind"] in ("removed", "direction", "range", "rename?"):
                    rtl_diffs[d["kind"]] = rtl_diffs.get(d["kind"], 0) + 1
        except Exception:  # noqa: BLE001 - Compare tab still reports it
            pass
        return {"state": st, "summary": S.summary(st), "stale_snapshot": stale, "new_ports": new_ports,
                "rtl_differences": rtl_diffs, **extra}

    def io_edit(module: str, fn) -> dict[str, Any]:
        m, pf = io_ctx()
        st = io_state(pf, module)
        res = io_guard(lambda: fn(m, st))
        return io_out(m, pf, st, result=res if isinstance(res, (str, int, dict, list)) else None)

    def io_file_ok(request: Request, pf: Path, path: str) -> None:
        """Files outside the project folder: only for a browser on this machine."""
        from socrtl.services import io_service as IO

        if path and not IO.is_inside(pf, IO.resolve_path(pf, path)):
            local_only(request)

    @app.get("/api/help", tags=["meta"])
    def help_list() -> list[dict[str, str]]:
        """Guides shipped with SoC Builder (shown by the GUI Help menu)."""
        from socrtl.guides import HELP

        return [{"name": k, "title": t} for k, (t, _) in HELP.items()]

    @app.get("/api/help/{name}", tags=["meta"])
    def help_doc(name: str) -> dict[str, str]:
        """One shipped guide as Markdown (``project-yaml``, ``io-studio``, ``io-rulesets``, ``io-rules``)."""
        from socrtl.guides import HELP, help_text

        if name not in HELP:
            raise HTTPException(404, f"no guide {name} (known: {', '.join(HELP)})")
        return {"name": name, "title": HELP[name][0], "markdown": help_text(name)}

    @app.get("/api/io/rulesets", tags=["io"])
    def io_rulesets() -> list[dict[str, Any]]:
        """Rulesets shipped with SoC Builder (baseline + examples)."""
        from socrtl.services import io_service as IO

        return IO.available_rulesets()

    @app.get("/api/io/module", tags=["io"])
    def io_module(instance: str) -> dict[str, Any]:
        """The module of ``instance``, all its instances, the enclosing instances (IO boundary candidates) and whether a
        working state exists."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        by = {i.path: i for i in m.instances}
        if instance not in by:
            raise HTTPException(404, f"no instance {instance}")
        mod = by[instance].definition_name
        insts = [i.path for i in m.instances if i.definition_name == mod]
        anc: list[str] = []
        cur = by[instance]
        while cur.parent_id and cur.parent_id[5:] in by:
            cur = by[cur.parent_id[5:]]
            anc.append(cur.path)
        return {"module": mod, "instances": insts, "ancestors": anc,
                "has_state": IO.state_path(pf, mod).is_file(), "snapshot": m.snapshot_id}

    @app.get("/api/io/states", tags=["io"])
    def io_states() -> dict[str, Any]:
        """IO Studio working states of this project (io/*.iostate.json)."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return {"dir": IO.io_dir(pf).as_posix(), "states": IO.list_states(pf)}

    @app.get("/api/io/state", tags=["io"])
    def io_get(module: str) -> dict[str, Any]:
        """The working state of ``module`` (rows, cells with source / status / rule, boundaries, TOP records)."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        return io_out(m, pf, io_state(pf, module), save=False, rulesets=IO.ruleset_info(io_state(pf, module)))

    @app.delete("/api/io/state", tags=["io"])
    def io_delete(module: str) -> dict[str, Any]:
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return {"deleted": io_guard(lambda: IO.delete_state(pf, module))}

    @app.post("/api/io/generate", tags=["io"])
    def io_generate(b: IoGenerateIn) -> dict[str, Any]:
        """A new definition for the selected instances of one module (replaces the module's working state)."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        st = io_guard(lambda: S.generate(m, b.instances, b.rulesets))
        if b.connectivity:
            io_guard(lambda: S.propose_connectivity(m, st))
        return io_out(m, pf, st)

    @app.post("/api/io/load", tags=["io"])
    def io_load(b: IoLoadIn, request: Request) -> dict[str, Any]:
        """Open an existing .io (a file path or its text) as the baseline and compare it with the RTL."""
        from socrtl.iostudio import studio as S
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        text, path = b.text, b.path
        if text is None:
            io_file_ok(request, pf, path)
            p = io_guard(lambda: IO.resolve_path(pf, path))
            if not p.is_file():
                raise HTTPException(404, f"no file {p}")
            text = p.read_text(encoding="utf-8", errors="replace")
        st = io_guard(lambda: S.load_io(m, b.instances, text, path))
        return io_out(m, pf, st, compare=S.compare(m, st))

    @app.get("/api/io/compare", tags=["io"])
    def io_compare(module: str) -> list[dict[str, Any]]:
        """RTL vs loaded .io vs edits: added, removed, rename?, direction, range, instance, attribute, unchanged."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        return io_guard(lambda: S.compare(m, io_state(pf, module)))

    @app.post("/api/io/resolve", tags=["io"])
    def io_resolve(b: IoResolveIn) -> dict[str, Any]:
        """Accept (or keep) one comparison item."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: S.resolve(m, st, b.diff, b.accept))

    @app.post("/api/io/cell", tags=["io"])
    def io_cell(b: IoCellIn) -> dict[str, Any]:
        """A user value for one cell (empty = unresolved); never replaced by rules or connectivity."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: S.set_cell(st, b.port, b.column, b.value, b.reason) and None)

    @app.post("/api/io/fill", tags=["io"])
    def io_fill(b: IoFillIn) -> dict[str, Any]:
        """Fill a column (e.g. '-'): explicit - export never writes '-' by itself."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: S.run_op(st, {"op": "fill", "column": b.column, "value": b.value,
                                                             "only_unresolved": not b.all}))

    @app.post("/api/io/bulk-fill", tags=["io"])
    def io_bulk_fill(b: IoBulkFillIn) -> dict[str, Any]:
        """Fill multiple columns (or all fillable non-PORT columns when omitted) in a single atomic request."""
        from socrtl.iostudio import studio as S

        def do(m, st):
            target_cols = [c for c in (b.columns if b.columns else st["columns"]) if c != "PORT"]
            filled_total = 0
            filled_cols: list[str] = []
            for col in target_cols:
                if col not in st["columns"]:
                    raise S.StudioError(f"not a fillable column: {col}")
                if not b.all and not b.columns:
                    has_empty = any(
                        (r["cells"].get(col) is None or r["cells"][col]["status"] in ("unresolved", "conflict"))
                        for r in st["rows"]
                    )
                    if not has_empty:
                        continue
                n = S.run_op(st, {"op": "fill", "column": col, "value": b.value, "only_unresolved": not b.all})
                if n:
                    filled_total += int(n)
                    filled_cols.append(col)
            return {"filled": filled_total, "columns": filled_cols}
        return io_edit(b.module, do)

    @app.post("/api/io/accept", tags=["io"])
    def io_accept(b: IoAcceptIn) -> dict[str, Any]:
        """Mark proposed values (of a column, or all) as reviewed."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: S.accept_proposed(st, b.column))

    @app.post("/api/io/boundary", tags=["io"])
    def io_boundary(b: IoBoundaryIn) -> dict[str, Any]:
        """Annotate an enclosing instance: ordinary / repeated / multi / layout / custom IO boundary (none = remove)."""
        from socrtl.iostudio import studio as S

        def do(m, st):
            if not b.path.startswith("v:") and b.path not in {i.path for i in m.instances}:
                raise S.StudioError(f"no instance {b.path}")
            S.set_boundary(st, b.path, b.kind)
            S.apply_rules(st)
        return io_edit(b.module, do)

    @app.get("/api/io/structure", tags=["io"])
    def io_structure(module: str) -> dict[str, Any]:
        """The IO structure around the module: levels (real / virtual, kind, copies, column mapping) and instances."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        st = io_state(pf, module)
        v = io_guard(lambda: S.structure_view(st))
        v["module_instances"] = [i.path for i in m.instances if i.definition_name == st["module"]]
        return v

    @app.post("/api/io/structure", tags=["io"])
    def io_set_structure(b: IoStructureIn) -> dict[str, Any]:
        """Set the structure (rtl: real parents + virtual levels; virtual: your own; ``instances``: the real instances
        of the module; ``module_names``: copies of it / virtual names). NET_<instance> for several module instances,
        times the instances of each multi level (NET_<grp>_<instance>), HINET_<copy> per copy of the repeated parent;
        values are kept by column."""
        from socrtl.iostudio import studio as S

        def do(m, st):
            insts = b.structure.get("instances")
            if insts and list(insts) != S._real_bases(st):
                S.set_real_instances(m, st, list(insts))
            S.set_structure(st, {k: v for k, v in b.structure.items() if k != "instances"})
            S.apply_rules(st)
        return io_edit(b.module, do)

    @app.get("/api/io/reach", tags=["io"])
    def io_reach(module: str) -> dict[str, Any]:
        """Signal reach: the levels (IO boundaries) a signal can reach, how far each port reaches in the real design, and
        the reach you set."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        st = io_state(pf, module)
        return io_guard(lambda: {"levels": S.reach_levels(st), "rtl": S.rtl_reach(m, st),
                                 "set": {r["port"]: r.get("reach") for r in st["rows"] if r.get("reach")}})

    @app.post("/api/io/reach", tags=["io"])
    def io_set_reach(b: IoReachIn) -> dict[str, Any]:
        """Set how far the signals ``ports`` reach (``level``): UPTO / HIUPTO follow, HI* of boundaries not reached become
        '-', boundaries beyond HIHINET become TOP records; ``result.fill`` = the columns left to fill."""
        from socrtl.iostudio import studio as S

        if b.ports is None:            # chosen by a selector: recorded, an IO recipe replays it
            return io_edit(b.module, lambda m, st: S.run_op(st, {"op": "reach", "level": b.level, "match": b.match,
                                                                 **({"direction": b.direction} if b.direction else {})}))
        return io_edit(b.module, lambda m, st: S.set_reach(st, b.ports, b.level))

    @app.get("/api/io/links", tags=["io"])
    def io_links(module: str, instance: str | None = None) -> list[dict[str, Any]]:
        """Per port, what it is connected to in the real design (peers, parent port, tied, open, floating, partial), and
        ``trace``: the same at every level outward through the parent ports, to where the signal ends."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        st = io_state(pf, module)
        return io_guard(lambda: S.port_links(m, instance or S.proto(st)))

    @app.post("/api/io/bulk", tags=["io"])
    def io_bulk(b: IoBulkIn) -> dict[str, Any]:
        """Set one or more columns of the selected records from a value or template ({name}, {msb}, {suffix}, {net},
        regex groups {1} ...)."""
        from socrtl.iostudio import studio as S

        def do(m, st):
            links = S.port_links(m, S.proto(st)) if any(f in b.template for f in ("{net}", "{parent_port}", "{top_pin}")) \
                else None
            if b.ports is None and b.match:    # chosen by a selector: recorded, an IO recipe replays it
                return S.run_op(st, {"op": "bulk", "columns": b.columns, "template": b.template, "match": b.match,
                                     **({"direction": b.direction} if b.direction else {}),
                                     **({"only_empty": True} if b.only_empty else {})}, links)
            return S.bulk_set(st, b.columns, b.template, b.ports, b.match, b.only_empty, links, direction=b.direction)
        return io_edit(b.module, do)

    @app.post("/api/io/suffix", tags=["io"])
    def io_suffix(b: IoSuffixIn) -> dict[str, Any]:
        """Alias of an instance's column suffix (NET_<suffix>, ...)."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: S.set_suffix(st, b.path, b.suffix))

    @app.post("/api/io/columns", tags=["io"])
    def io_columns(b: IoColumnsIn) -> dict[str, Any]:
        """Column set and order of the export (ATTR and PORT required)."""
        from socrtl.iostudio import studio as S

        def do(m, st):
            S.set_columns(st, b.columns)
            S.apply_rules(st)
        return io_edit(b.module, do)

    @app.post("/api/io/rulesets", tags=["io"])
    def io_set_rulesets(b: IoRulesetsIn, request: Request) -> dict[str, Any]:
        """Rulesets in priority order ({builtin}, {path} or {inline}); re-evaluates the cells (user edits stay)."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        for r in b.rulesets:
            if "path" in r:
                io_file_ok(request, pf, str(r["path"]))

        def do(m, st):
            st["rulesets"] = b.rulesets
            S.load_rulesets(st)
            return S.apply_rules(st, reapply=b.reapply)
        return io_edit(b.module, do)

    @app.post("/api/io/connectivity", tags=["io"])
    def io_connectivity(b: IoModuleIn) -> dict[str, Any]:
        """Propose NET / CONNECT / UPTO (+ HI* at repeated boundaries) and TOP records beyond HIHINET; for review."""
        from socrtl.iostudio import studio as S

        return io_edit(b.module, lambda m, st: {"paths": S.propose_connectivity(m, st)["paths"]})

    @app.get("/api/io/validate", tags=["io"])
    def io_validate(module: str) -> dict[str, Any]:
        """Validation layers 1-6 (unknown grammar = unverified, never passed)."""
        from socrtl.iostudio import studio as S

        m, pf = io_ctx()
        return io_guard(lambda: S.validate(m, io_state(pf, module)))

    @app.post("/api/io/export", tags=["io"])
    def io_export(b: IoExportIn, request: Request) -> dict[str, Any]:
        """Write the .io (dry_run: only the diff); an existing file needs overwrite."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        io_file_ok(request, pf, b.path)
        st = io_state(pf, b.module)
        path, run_used = b.path, None
        if b.run and not path:   # one session = one out_* folder: the .io goes to <run>/io/
            from socrtl.services import outputs as OUT

            run_used = OUT.run_dir(m.project.root_dir, b.run, b.module)
            path = (OUT.part(run_used, "io") / f"{b.module}.io").as_posix()
        res = io_guard(lambda: IO.write_io(pf, st, path, b.overwrite, b.dry_run))
        if run_used is not None and res.get("written"):
            OUT.record(run_used, "io", path, b.module)
        return res

    @app.get("/api/io/text", tags=["io"])
    def io_text(module: str) -> Response:
        """The .io text as it would be written (422 while a cell has no value)."""
        from socrtl.iostudio import studio as S

        _, pf = io_ctx()
        st = io_state(pf, module)
        return Response(io_guard(lambda: S.export_text(st)), media_type="text/plain")

    @app.post("/api/io/handoff", tags=["io"])
    def io_handoff(b: IoHandoffIn, request: Request) -> dict[str, Any]:
        """Write the TOP manual-support list (csv or md); returns its text too."""
        from socrtl.iostudio import studio as S
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        io_file_ok(request, pf, b.path)
        st = io_state(pf, b.module)
        path, run_used = b.path, None
        if b.run and not path:
            from socrtl.services import outputs as OUT

            run_used = OUT.run_dir(io_ctx()[0].project.root_dir, b.run, b.module)
            path = (OUT.part(run_used, "io") / f"{b.module}_top_handoff.{b.format}").as_posix()
        p = io_guard(lambda: IO.write_handoff(pf, st, b.format, path))
        if run_used is not None:
            OUT.record(run_used, "io", path, f"{b.module} handoff")
        return {"path": p.as_posix(), "text": S.handoff_csv(st) if b.format == "csv" else S.handoff_markdown(st)}

    # virtual systems: several instances in a virtual hierarchy of your own -> one .io state per module
    @app.get("/api/io/vsys", tags=["io"])
    def io_vsys_list() -> list[dict[str, Any]]:
        """Virtual systems of this project (io/*.vsys.yaml)."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return IO.list_vsys(pf)

    @app.get("/api/io/instances", tags=["io"])
    def io_instances(q: str = "", limit: int = 300) -> list[dict[str, Any]]:
        """Instances of the design (path, module) whose path or module matches the regular expression ``q``."""
        import re as _re

        m, _ = io_ctx()
        try:
            rx = _re.compile(q, _re.I) if q else None
        except _re.error as exc:
            raise HTTPException(422, f"regular expression: {exc}") from exc
        out = [{"path": i.path, "module": i.definition_name} for i in m.instances
               if rx is None or rx.search(i.path) or rx.search(i.definition_name)]
        return out[:max(1, min(limit, 2000))]

    @app.post("/api/io/vsys/check", tags=["io"])
    def io_vsys_check(b: VsysDeriveIn) -> dict[str, Any]:
        """Check a virtual system (not saved): each member's chain of levels, the modules (or why one is refused) and
        the connections kept between members (from the real design)."""
        from socrtl.iostudio import vsystem as V

        m, _ = io_ctx()
        try:
            return V.summary(m, b.spec or {})
        except V.VsysError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/io/vsys/{name}", tags=["io"])
    def io_vsys_get(name: str) -> dict[str, Any]:
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return io_guard(lambda: IO.load_vsys(pf, name))

    @app.post("/api/io/vsys", tags=["io"])
    def io_vsys_save(b: VsysIn) -> dict[str, Any]:
        """Check and save a virtual system (``rename_from``: the name it had)."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        return io_guard(lambda: IO.save_vsys(m, pf, b.spec, b.overwrite, b.rename_from))

    @app.delete("/api/io/vsys/{name}", tags=["io"])
    def io_vsys_delete(name: str) -> dict[str, Any]:
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return {"deleted": io_guard(lambda: IO.delete_vsys(pf, name))}

    @app.post("/api/io/vsys/{name}/derive", tags=["io"])
    def io_vsys_derive(name: str, b: VsysDeriveIn) -> dict[str, Any]:
        """Build one IO Studio state per module from the virtual system (the saved one, or ``spec``): structure = its
        chain of virtual levels; reach, UPTO / HIUPTO / HI*, NET (RTL net names) from the connections between members,
        proposed for review. ``dry_run``: nothing saved; a module with a working state needs ``overwrite``."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        spec = b.spec or io_guard(lambda: IO.load_vsys(pf, name))
        return io_guard(lambda: IO.derive_vsys(m, pf, spec, b.overwrite, b.dry_run, b.modules))

    @app.post("/api/io/vsys/{name}/wrappers", tags=["io"])
    def io_vsys_wrappers(name: str, b: VsysWrapIn) -> dict[str, Any]:
        """Real SystemVerilog wrapper modules from the virtual system (the saved one, or ``spec``): one module per level that
        instantiates its members and child levels, connections from the real design. Without ``plan`` only the generated text
        and the operations are returned; with ``plan`` the change set (create_file + add_sources) is planned and validated by a
        recompile like any edit and applied with POST /api/edit/apply."""
        from pydantic import TypeAdapter as _TA

        from socrtl.iostudio import vsystem as V
        from socrtl.iostudio import vwrap as W
        from socrtl.services import io_service as IO
        from socrtl.services.transformation_service import Operation as _Op

        m, pf = io_ctx()
        spec = b.spec or io_guard(lambda: IO.load_vsys(pf, name))
        try:
            res = W.generate(m, spec, b.prefix, b.directory, b.expose_outputs, catalog=ip_catalog())
        except (W.WrapError, V.VsysError) as exc:
            raise HTTPException(422, str(exc)) from exc
        ops = W.operations(res)
        run_info: dict[str, Any] = {}
        if b.plan:   # the wrappers are an OUTPUT: <project>/out/out_<system>_rtl_<time>/rtl/; the project changes only when applied
            from socrtl.services import outputs as OUT

            run = OUT.run_dir(m.project.root_dir, b.run, f"{name}_rtl", snapshot=m.snapshot_id)
            folder = W.write_run(res, OUT.part(run, "rtl"))
            OUT.record(run, "rtl", folder, name)
            run_info = {"run": run.name, "folder": folder}
        if not b.plan:
            return {**res, "operations": ops, "plan": None}
        ta = _TA(_Op)
        with lock, SnapshotStore(db(), read_only=True) as store:
            base = svc(store.latest_snapshot_id()).model
            project = project_for(base)
            plan = TransformationEngine(base, project.root_dir, project, ip_catalog()).plan([ta.validate_python(o) for o in ops])
            if plan.status == "PLANNED":
                plan.validation = validate_plan(plan, base, project)
                plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
            write_change_set(plan, plan_dir(plan.plan_id))
        from socrtl.services import outputs as OUT

        cdir = OUT.part(run, "changes", f"{name}_rtl")   # the validated change set also lives in the same out_* folder
        write_change_set(plan, cdir)
        OUT.record(run, "changes", cdir, f"{name} wrappers")
        run_info["changes"] = cdir.as_posix()
        return {**res, **run_info, "operations": ops, "plan": plan.model_dump(mode="json")}

    @app.post("/api/io/vsys/{name}/project", tags=["io"])
    def io_vsys_project(name: str, b: VsysProjectIn, request: Request) -> dict[str, Any]:
        """A NEW project folder from the virtual system (wrappers + the real modules they use + catalog IP files + filelist +
        project.yaml with the new top). Never overwrites a project.yaml; the folder is on this machine only."""
        from socrtl.iostudio import vproject as P
        from socrtl.iostudio import vsystem as V
        from socrtl.iostudio import vwrap as W
        from socrtl.services import io_service as IO

        local_only(request)
        m, pf = io_ctx()
        spec = b.spec or io_guard(lambda: IO.load_vsys(pf, name))
        model, graph = export_ctx(None)
        try:
            res = W.generate(model, spec, b.prefix, None, True, catalog=ip_catalog())
            return {**P.write_project(model, graph, spec, res, b.folder, b.validate, b.inherit)}
        except (W.WrapError, V.VsysError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/io/vsys/{name}/autoconnect", tags=["io"])
    def io_vsys_autoconnect(name: str, b: VsysAutoIn) -> dict[str, Any]:
        """Smart connectivity for the catalog IPs / clones of the draft: DECISIONS (a clock / reset / DFT / IRQ domain, an
        output-to-input pair, an input for the new top, an ambiguous case), each with a confidence and the reason. With ``accept``
        (ids) or ``min_confidence`` the draft comes back with those decisions written into it (``spec``). Nothing is saved."""
        from socrtl.iostudio import vconnect as C
        from socrtl.iostudio import vsystem as V
        from socrtl.iostudio import vwrap as W
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        spec = b.spec or io_guard(lambda: IO.load_vsys(pf, name))
        try:
            r = C.propose(m, spec, ip_catalog())
            if b.accept is not None or b.min_confidence is not None:
                r["spec"] = C.accept(m, spec, r["decisions"], b.accept, b.min_confidence)
            return r
        except (W.WrapError, V.VsysError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/io/recipes", tags=["io"])
    def io_recipes() -> dict[str, Any]:
        """IO recipes of this project (recipes/io/*.yaml)."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return {"dir": IO.recipes_dir(pf).as_posix(), "recipes": IO.list_recipes(pf)}

    @app.get("/api/io/recipes/{name}", tags=["io"])
    def io_recipe_get(name: str) -> dict[str, Any]:
        """One IO recipe: the file as it is (``text``) and its parts in words (operations replayed by regex, edits, ...)."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return io_guard(lambda: IO.recipe_detail(pf, name))

    @app.post("/api/io/recipes", tags=["io"])
    def io_recipe_save(b: IoRecipeIn) -> dict[str, Any]:
        """Save the module's decisions as an IO recipe."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        st = io_state(pf, b.module)
        p = io_guard(lambda: IO.save_recipe(pf, IO.capture(st, b.name, b.description), b.overwrite))
        return {"path": p.as_posix()}

    @app.put("/api/io/recipes/{name}", tags=["io"])
    def io_recipe_put(name: str, b: RecipeTextIn) -> dict[str, Any]:
        """Replace the IO recipe file by ``text`` (edited by hand); refused, nothing written, when it is not a valid IO recipe."""
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return io_guard(lambda: IO.save_recipe_text(pf, name, b.text))

    @app.delete("/api/io/recipes/{name}", tags=["io"])
    def io_recipe_delete(name: str) -> dict[str, Any]:
        from socrtl.services import io_service as IO

        _, pf = io_ctx()
        return {"deleted": io_guard(lambda: IO.delete_recipe(pf, name))}

    @app.post("/api/io/recipes/{name}/run", tags=["io"])
    def io_recipe_run(name: str, b: IoRecipeRunIn) -> dict[str, Any]:
        """Preview an IO recipe on the current design (applied / same / stale per decision); apply=true saves it as the
        module's working state."""
        from socrtl.services import io_service as IO

        m, pf = io_ctx()
        r = io_guard(lambda: IO.load_recipe(pf, name))
        pv = io_guard(lambda: IO.preview_recipe(m, r, b.instances))
        return io_out(m, pf, pv["state"], save=b.apply, items=pv["items"], counts=pv["counts"], applied=b.apply)

    @app.post("/api/remote/check", tags=["remote"])
    def remote_check(b: RemoteCheckIn, request: Request) -> dict[str, Any]:
        """Is there a SoC Builder server at this URL (e.g. an SSH tunnel's local end)? Its version, project, top."""
        from socrtl.services.remote_service import RemoteError, check

        local_only(request)
        try:
            return {**check(b.url), "local_version": socrtl.__version__}
        except RemoteError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/remote/connect", tags=["remote"])
    def remote_connect(b: ConnectIn, request: Request) -> dict[str, Any]:
        """One click: over SSH (key-based login) start SoC Builder on the server for ``project`` and forward a local port to
        it. ``state`` open / starting (first compile: poll ``GET /api/remote/tunnels``) / failed with the reason."""
        from socrtl.services.remote_service import TUNNELS, RemoteError

        local_only(request)
        try:
            return TUNNELS.connect(b.user.strip(), b.host.strip(), b.project, b.socbuilder, base=b.folder)
        except RemoteError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/remote/tunnels", tags=["remote"])
    def remote_tunnels(request: Request) -> list[dict[str, Any]]:
        from socrtl.services.remote_service import TUNNELS

        local_only(request)
        return TUNNELS.list()

    @app.post("/api/remote/tunnels", tags=["remote"])
    def remote_tunnel_open(b: TunnelIn, request: Request) -> dict[str, Any]:
        """Open ``ssh -N -L <local>:127.0.0.1:<remote_port> user@host`` (key-based login; optionally running ``command``
        there, e.g. ``cd /proj/soc && socbuilder serve --port 8765``) and wait until a SoC Builder server answers."""
        from socrtl.services.remote_service import TUNNELS, RemoteError

        local_only(request)
        try:
            return TUNNELS.open(b.user, b.host, b.remote_port, b.local_port, (b.command or "").strip() or None)
        except RemoteError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/remote/tunnels/{tid}", tags=["remote"])
    def remote_tunnel_close(tid: str, request: Request) -> dict[str, Any]:
        from socrtl.services.remote_service import TUNNELS, RemoteError

        local_only(request)
        try:
            return TUNNELS.close(tid)
        except RemoteError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ------------------------------------------------------------------ recipes (re-playable change sets)
    def recipe_project() -> Path:
        with SnapshotStore(db(), read_only=True) as store:
            sid = store.latest_snapshot_id()
            if sid is None:
                raise HTTPException(404, "no snapshots in the database")
            return Path(project_for(store.load_head(sid)).manifest_path)

    @app.get("/api/recipes", tags=["recipes"])
    def recipes_list() -> dict[str, Any]:
        """Design recipes in ``recipes/rtl/*.yaml`` next to project.yaml (older ones in ``recipes/*.yaml``: ``legacy``;
        a broken file is listed with its error); ``io``: the IO recipes of ``recipes/io/``."""
        from socrtl.services import io_service as IO
        from socrtl.services import recipe_service as RS

        pf = recipe_project()
        return {"dir": RS.recipes_dir(pf).as_posix(), "root": RS.recipes_root(pf).as_posix(),
                "recipes": RS.list_recipes(pf), "io_dir": IO.recipes_dir(pf).as_posix(), "io": IO.list_recipes(pf)}

    # recipe files anywhere (a team folder, another project): read / browse the server machine's files, so only for a
    # browser on that machine (a remote GUI reaches it through the SSH tunnel, i.e. as the server user)
    @app.get("/api/recipe-files/browse", tags=["recipes"])
    def recipe_files_browse(request: Request, path: str = "") -> dict[str, Any]:
        """Sub-folders and .yaml files of ``path`` (default: the project folder); each file says if it is a recipe."""
        from socrtl.services import recipe_service as RS

        local_only(request)
        try:
            return RS.browse(path or recipe_project().parent)
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/recipe-files", tags=["recipes"])
    def recipe_file_get(request: Request, path: str) -> dict[str, Any]:
        """The recipe in the file ``path`` (``external``: not in this project's recipes/)."""
        from socrtl.services import recipe_service as RS

        local_only(request)
        try:
            return RS.load_file(path, recipe_project())
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/recipe-files/import", tags=["recipes"])
    def recipe_file_import(b: RecipeFileIn, request: Request) -> dict[str, Any]:
        """Copy the recipe file into this project's recipes/ (as it is)."""
        from socrtl.services import recipe_service as RS

        local_only(request)
        try:
            return RS.import_file(recipe_project(), b.path, overwrite=b.overwrite)
        except RS.RecipeError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/recipe-files/run", tags=["recipes"])
    def recipe_file_run(b: RecipeFileRunIn, request: Request) -> dict[str, Any]:
        """Replay the recipe in the file ``path`` (same as ``/api/recipes/{name}/run``)."""
        from socrtl.services import recipe_service as RS

        local_only(request)
        try:
            recipe = RS.load_file(b.path, recipe_project())
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc
        return replay(recipe, b)

    @app.get("/api/project-recipes", tags=["recipes"])
    def project_recipes() -> dict[str, Any]:
        """The recipes listed under ``recipes:`` in project.yaml, in order, each with its apply mode (ask / auto / never)."""
        from socrtl.services import recipe_service as RS
        from socrtl.services.project_service import load_project

        pf = recipe_project()
        out = []
        for e in load_project(pf).recipe_files:
            row: dict[str, Any] = {"file": e["file"], "apply": e["apply"]}
            try:
                r = RS.load_file(e["file"], pf)
                row.update({"name": r["name"], "steps": len(r["steps"]), "description": r.get("description", "")})
            except RS.RecipeError as exc:
                row["error"] = str(exc)
            out.append(row)
        return {"recipes": out}

    @app.post("/api/project-recipes/run", tags=["recipes"])
    def project_recipes_run(b: ProjectRecipesRunIn) -> dict[str, Any]:
        """Replay the listed recipes in order: auto = planned, validated and applied; ask = planned and validated only;
        never = skipped. A recipe with a refused / failing step stops the run (the next ones are not tried)."""
        from socrtl.services import recipe_service as RS
        from socrtl.services.project_service import load_project

        pf = recipe_project()
        results: list[dict[str, Any]] = []
        stopped = False
        for e in load_project(pf).recipe_files:
            row: dict[str, Any] = {"file": e["file"], "apply": e["apply"]}
            results.append(row)
            if e["apply"] == "never":
                row["status"] = "SKIPPED"
                continue
            if stopped:
                row["status"] = "NOT RUN"
                continue
            try:
                recipe = RS.load_file(e["file"], pf)
            except RS.RecipeError as exc:
                row.update({"status": "ERROR", "error": str(exc)})
                stopped = True
                continue
            res = replay(recipe, RecipeRunIn(apply=(e["apply"] == "auto" and not b.dry_run)))
            row.update({"status": "OK" if res.get("ok") else "FAILED", "applied": res.get("applied", 0), "steps": res.get("steps", [])})
            stopped = not res.get("ok")
        return {"results": results, "ok": not stopped}

    @app.get("/api/project-inputs", tags=["app"])
    def project_inputs(snapshot: Snap = None) -> dict[str, Any]:
        """What project.yaml pulls in, loaded once when the project is opened: waiver files, IP catalogs and listed
        recipes. Nothing is applied or changed; a missing / malformed one is reported here with its name (``problems``)
        instead of at first use. Also warms the waiver cache."""
        from socrtl.services import recipe_service as RS
        from socrtl.services.project_service import load_project

        problems: list[dict[str, str]] = []
        out: dict[str, Any] = {"waivers": None, "catalog": None, "recipes": None, "problems": problems}
        try:
            wp = waivers_payload(svc(snapshot))
            stale = sum(1 for w in wp["waivers"] if not w["covers"] and not w["expired"])
            expired = sum(1 for w in wp["waivers"] if w["expired"])
            out["waivers"] = {"files": wp["files"], "count": len(wp["waivers"]), "stale": stale, "expired": expired}
            if wp["error"]:
                problems.append({"kind": "waivers", "where": wp["file"] or "", "message": str(wp["error"])})
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - reported, never fatal at open time
            problems.append({"kind": "waivers", "where": "", "message": str(exc)})
        try:
            cat = ip_catalog()
            out["catalog"] = {"ips": len(cat.list()), "roots": [str(r) for r in cat.roots]}
            problems.extend({"kind": "ip catalog", "where": str(p.path), "message": p.message} for p in cat.problems)
        except Exception as exc:  # noqa: BLE001
            problems.append({"kind": "ip catalog", "where": "", "message": str(exc)})
        try:
            pf = recipe_project()
            rows = []
            for e in load_project(pf).recipe_files:
                row: dict[str, Any] = {"file": e["file"], "apply": e["apply"]}
                try:
                    r = RS.load_file(e["file"], pf)
                    row.update({"name": r["name"], "steps": len(r["steps"])})
                except RS.RecipeError as exc:
                    row["error"] = str(exc)
                    problems.append({"kind": "recipe", "where": str(e["file"]), "message": str(exc)})
                rows.append(row)
            out["recipes"] = rows
        except Exception as exc:  # noqa: BLE001
            problems.append({"kind": "recipe", "where": "", "message": str(exc)})
        return out

    @app.post("/api/recipes/migrate", tags=["recipes"])
    def recipes_migrate() -> dict[str, Any]:
        """Move the design recipes of recipes/*.yaml (older versions) into recipes/rtl/."""
        from socrtl.services import recipe_service as RS

        return {"moved": RS.migrate(recipe_project())}

    @app.post("/api/recipes/{name}/settings", tags=["recipes"])
    def recipe_settings(name: str, b: RecipeSettingsIn) -> dict[str, Any]:
        """Store ``auto_apply`` in the recipe file (for the next CLI runs; the GUI always asks Dry run / Run)."""
        from socrtl.services import recipe_service as RS

        try:
            return RS.set_auto_apply(recipe_project(), name, b.auto_apply)
        except RS.RecipeError as exc:
            raise HTTPException(404 if "no recipe" in str(exc) else 422, str(exc)) from exc

    @app.get("/api/recipes/{name}", tags=["recipes"])
    def recipe_get(name: str) -> dict[str, Any]:
        from socrtl.services import recipe_service as RS

        try:
            return RS.load(recipe_project(), name)
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/recipes", tags=["recipes"])
    def recipe_save(b: RecipeSaveIn) -> dict[str, Any]:
        """Save a recipe: from change sets (``plan_ids``, e.g. picked in History, oldest first) or explicit ``steps``."""
        from socrtl.services import recipe_service as RS

        try:
            if b.plan_ids:
                plans = []
                for pid in b.plan_ids:
                    try:
                        plans.append(load_change_set(plan_dir(pid)))
                    except ChangeSetError as exc:
                        raise RS.RecipeError(str(exc)) from None
                data = RS.from_change_sets(b.name, plans, b.description, [plan_dir(pid) for pid in b.plan_ids])
                if b.variables:
                    data["variables"] = b.variables
            elif b.steps:
                data = {"name": b.name, "description": b.description, "steps": b.steps, "variables": b.variables or {}}
            else:
                raise RS.RecipeError("give plan_ids (change sets) or steps")
            return RS.save(recipe_project(), data, overwrite=b.overwrite)
        except RS.RecipeError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/recipes/{name}", tags=["recipes"])
    def recipe_put(name: str, b: RecipeTextIn) -> dict[str, Any]:
        """Replace the recipe file by ``text`` (edited by hand, kept as written); refused, nothing written, when it is not
        a valid recipe. A different ``name:`` renames it."""
        from socrtl.services import recipe_service as RS

        try:
            return RS.save_text(recipe_project(), name, b.text)
        except RS.RecipeError as exc:
            raise HTTPException(404 if str(exc).startswith("no recipe") else 422, str(exc)) from exc

    @app.delete("/api/recipes/{name}", tags=["recipes"])
    def recipe_delete(name: str) -> dict[str, Any]:
        from socrtl.services import recipe_service as RS

        try:
            RS.delete(recipe_project(), name)
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"deleted": name}

    @app.post("/api/recipes/{name}/run", tags=["recipes"])
    def recipe_run(name: str, b: RecipeRunIn) -> dict[str, Any]:
        """Replay a recipe on the CURRENT design: each step is planned on the latest snapshot, validated in a temporary
        copy and (``apply``) applied + rebuilt before the next one; a step that is refused or fails stops the run.
        Each applied step is an ordinary change set (History, revert). Ends with a Build & Check checkpoint."""
        from socrtl.services import recipe_service as RS

        if RS.is_path(name):
            raise HTTPException(404, "a recipe file is run with POST /api/recipe-files/run")
        try:
            recipe = RS.load(recipe_project(), name)
        except RS.RecipeError as exc:
            raise HTTPException(404, str(exc)) from exc
        return replay(recipe, b)

    def replay(recipe: dict[str, Any], b: RecipeRunIn) -> dict[str, Any]:
        from dataclasses import asdict as _asdict

        from socrtl.services import recipe_service as RS
        from socrtl.services.transformation_service import Operation as _Op
        from pydantic import TypeAdapter as _TA

        name = recipe["name"]
        ta = _TA(_Op)

        def plan_step(ops: list[dict[str, Any]]):
            with lock, SnapshotStore(db(), read_only=True) as store:
                base = svc(store.latest_snapshot_id()).model
                project = project_for(base)
                plan = TransformationEngine(base, project.root_dir, project, ip_catalog()).plan([ta.validate_python(o) for o in ops])
                if plan.status == "PLANNED":
                    plan.validation = validate_plan(plan, base, project)
                    plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
                write_change_set(plan, plan_dir(plan.plan_id))
                return plan

        def apply_step(plan, st: tuple[list[str], str]) -> tuple[list[str], str]:
            from socrtl.services import snapshot_service as SS

            with lock, SnapshotStore(db()) as store:
                project = project_for(store.load_head(plan.base_snapshot))
                written = apply_change_set(plan, project.root_dir, plan_dir(plan.plan_id),
                                           trace=TR.check(TR.settings(project), *st))
                prev = store.latest_snapshot_id()
                out = CompilationManager(store).compile_project(project)
                SS.after_compile(store, prev, out.model.snapshot_id, recipe=name)
                cache.clear()
                seed(out.model)
                return list(written), out.model.snapshot_id

        try:
            steps = RS.run(recipe, plan_step=plan_step, apply_step=apply_step if b.apply else None,
                           from_step=max(1, b.from_step), to_step=b.to_step, overrides=b.variables,
                           skip_done=b.skip_done, continue_on_error=b.continue_on_error, refs=b.refs, reason=b.reason,
                           check_trace=lambda r, w: TR.check(trace_settings(), r, w))
        except (RS.RecipeError, TR.TraceError) as exc:
            raise HTTPException(422, str(exc)) from exc
        applied = [s for s in steps if s.status == "APPLIED"]
        last_run = None
        try:   # origin.json per applied change set; the last-run block in the recipe file (comments only)
            last_run = RS.record_run(recipe, steps, changes_root(), applied=b.apply)
        except (OSError, RS.RecipeError):
            pass
        if applied:
            from socrtl.services import snapshot_service as SS

            with SnapshotStore(db()) as store:
                SS.mark_checkpoint(store, store.latest_snapshot_id(), recipe=name)
        ok = all(s.status in ("APPLIED", "VALIDATED", "ALREADY_DONE") for s in steps)
        return {"recipe": name, "ok": ok, "applied": len(applied), "steps": [_asdict(s) for s in steps],
                "recompile_required": False, "last_run": last_run}

    @app.post("/api/recompile", tags=["edit"])
    def recompile(b: RecompileIn | None = None) -> dict[str, Any]:
        """Compile the project's current files into the database. ``checkpoint=true`` (Build & Check): the snapshot is
        kept as a checkpoint. Otherwise (after an apply / revert) it is an ``auto`` snapshot when auto snapshot is on, else
        the ``working`` snapshot. With auto snapshot off a superseded working snapshot is discarded (``discarded``)."""
        from socrtl.services import snapshot_service as SS

        with lock, SnapshotStore(db()) as store:
            latest = store.latest_snapshot_id()
            if latest is None:
                raise HTTPException(404, "no snapshots in the database")
            project = project_for(store.load_head(latest))
            out = CompilationManager(store).compile_project(project)
            m = out.model
            pol = SS.after_compile(store, latest, m.snapshot_id, checkpoint=bool(b is not None and b.checkpoint))
            cache.clear()
            seed(m)
            log_activity(project.root_dir, f"{'build & check' if b is not None and b.checkpoint else 'recompile'}: "
                         f"snapshot {m.snapshot_id} ({m.compilation.status.value}, {m.error_count} error(s), "
                         f"{len(m.check_findings)} finding(s)" + (", no input changed: compile skipped" if not out.created else "") + ")")
            return {"snapshot_id": m.snapshot_id, "status": m.compilation.status.value, "kind": pol["kind"],
                    "discarded": pol["discarded"], "archived": pol["archived"], "errors": m.error_count, "findings": len(m.check_findings),
                    "reused": not out.created}

    # ------------------------------------------------------------------ export / filelist
    from socrtl.services.export_service import (
        SetError, load_set, save_plan, save_set, ClosureMode, ExportError, ExportMode, ExportRequest, FilelistRequest, explain_closure_source, find_source,
        filelist_text, load_baseline, load_context, plan_export, resolve_closure, run_export, selection_from)

    def export_ctx(snapshot: str | None):
        try:
            return load_context(db(), snapshot, explicit_project or (Path(os.environ["SOCBUILDER_PROJECT"]) if os.environ.get("SOCBUILDER_PROJECT") else None))
        except ExportError as exc:
            raise HTTPException(503, str(exc)) from exc

    def resolve_sel(model, entries: list[str], set_name: str | None, whole: bool = False):
        try:
            if set_name:
                with SnapshotStore(db(), read_only=True) as st:
                    return load_set(st, model, set_name)
            return selection_from(model, entries, whole)
        except (SetError, ValueError, Exception) as exc:  # SelectionError is a plain Exception
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(422, str(exc)) from exc

    def export_request(b: ExportBody, model) -> ExportRequest:
        try:
            return ExportRequest(snapshot_id=model.snapshot_id, mode=ExportMode(b.mode), output_directory=b.output_directory,
                                 materialization=b.materialization, wrapper_name=b.wrapper_name, boundary_actions=b.boundary_actions,
                                 boundary_reviewed=b.boundary_reviewed, baseline_snapshot_id=b.baseline_snapshot_id,
                                 baseline_directory=b.baseline_directory, overwrite_policy=b.overwrite_policy, include_verification=b.include_binds,
                                 include_patch=b.include_patch, include_provenance=b.include_provenance,
                                 wrapper_strategy=b.top_strategy, closure_mode=b.closure_mode)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    ARTIFACTS = ("export.yaml", "export.lock.json", "filelists/export.f", "changes.patch", "validation.json")

    def read_artifacts(*dirs: Path) -> dict[str, str]:
        out: dict[str, str] = {}
        for d in dirs:
            for n in ARTIFACTS:
                p = d / n
                if n not in out and p.is_file():
                    out[n] = p.read_text(encoding="utf-8", errors="replace")
        return out

    def export_go(b: ExportBody, write: bool, scratch: bool = False) -> dict[str, Any]:
        with lock:
            model, graph = export_ctx(b.snapshot)
            req = export_request(b, model)
            if req.mode in (ExportMode.SELECTION, ExportMode.STANDALONE) and not b.selection and not b.selection_set:
                raise HTTPException(422, f"mode {req.mode.value} needs a selection")
            sel = resolve_sel(model, b.selection, b.selection_set, whole=req.mode in (ExportMode.FULL, ExportMode.CHANGED))
            base = None
            if req.mode == ExportMode.CHANGED and not b.baseline_snapshot_id:
                raise HTTPException(422, "CHANGED needs baseline_snapshot_id")
            if b.baseline_snapshot_id:   # any mode: with a baseline every source file is tagged O (original) / M (modified) / A (new)
                with SnapshotStore(db(), read_only=True) as st:
                    try:
                        base = st.load(b.baseline_snapshot_id)
                    except StoreError as exc:   # an unknown / stale id is a bad request, not a server error
                        raise HTTPException(422, f"baseline snapshot: {exc}") from exc
            files: dict[str, str] = {}
            exp_kw = {
                "path_style": b.path_style,
                "new_variables": b.new_variables or None,
                "db_path": db(),
            }
            try:
                if scratch:  # validate: build + validate in a throw-away directory, publish nothing
                    import shutil
                    import tempfile
                    tmp = Path(tempfile.mkdtemp(prefix="socb-validate-"))
                    try:
                        plan, v = run_export(model, graph, req.model_copy(update={"output_directory": str(tmp / "out"), "overwrite_policy": "REPLACE"}),
                                             sel, base, apply_variables=False, **exp_kw)
                        files = read_artifacts(tmp / "out", tmp / "out.failed")
                    finally:
                        shutil.rmtree(tmp, ignore_errors=True)
                    plan = plan.model_copy(update={"request": plan.request.model_copy(update={"output_directory": b.output_directory})})
                elif write:
                    if not req.output_directory:
                        raise HTTPException(422, "output_directory is required")
                    plan, v = run_export(model, graph, req, sel, base, apply_variables=b.apply_variables, **exp_kw)
                    files = read_artifacts(Path(req.output_directory), Path(req.output_directory + ".failed"))
                    if b.run and (Path(b.run) / "run.yaml").is_file():
                        from socrtl.services import outputs as OUT
                        OUT.record(b.run, "export", req.output_directory, req.mode.value, passed=bool(v and v.passed))
                else:
                    planned = plan_export(model, graph, req, sel, base, apply_variables=b.apply_variables, **exp_kw)
                    plan, v, files = planned.plan, None, dict(planned.contents)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except ExportError as exc:
                raise HTTPException(409, str(exc)) from exc
            if not scratch:
                with SnapshotStore(db()) as st:
                    save_plan(st, plan)
            return {"plan": plan.model_dump(mode="json"), "validation": v.model_dump(mode="json") if v else None, "files": files}

    @app.post("/api/export/plan", tags=["export"])
    def export_plan(b: ExportBody) -> dict[str, Any]:
        """Plan an export (nothing is written)."""
        return export_go(b, False)

    @app.post("/api/export/run", tags=["export"])
    def export_run(b: ExportBody) -> dict[str, Any]:
        """Materialise into output_directory (atomic), validate by compiling the exported tree."""
        return export_go(b, True)

    @app.post("/api/export/validate", tags=["export"])
    def export_validate(b: ExportBody) -> dict[str, Any]:
        """Build and validate the export in a temporary directory (nothing is published)."""
        return export_go(b, True, scratch=True)

    @app.post("/api/filelist", tags=["export"])
    def filelist(b: FilelistBody) -> dict[str, Any]:
        with lock:
            model, graph = export_ctx(b.snapshot)
            sel = resolve_sel(model, b.selection, b.selection_set)
            try:
                req = FilelistRequest(snapshot_id=model.snapshot_id, selection_id=sel.selection_id, closure_mode=ClosureMode(b.closure_mode),
                                      output_format=b.output_format, path_style=b.path_style, wrapper_name=b.wrapper_name,
                                      boundary_actions=b.boundary_actions, boundary_reviewed=b.boundary_reviewed, include_verification_binds=b.include_binds,
                                      top_strategy=b.top_strategy or ("GENERATED_WRAPPER" if len(sel.object_paths) > 1 else "EXISTING_COMMON_PARENT"))
                from socrtl.services.export_service.pathvars import path_report, path_variables

                manifest = None
                if b.path_style == "VARIABLE":
                    manifest = Path(project_for(model).manifest_path)
                    req = req.model_copy(update={"variables": path_variables(manifest, "VARIABLE", b.new_variables)[0]})
                plan, text, closure = filelist_text(model, graph, sel, req, return_closure=True)
                path_info = (path_report(manifest, plan, graph, req.path_style, b.new_variables, b.apply_variables)
                             if manifest is not None else None)
            except (ValueError, ExportError) as exc:
                raise HTTPException(422, str(exc)) from exc
            written: dict[str, Any] = {}
            if b.run:   # one session = one out_* folder: <run>/filelist/export.f (or project.yaml)
                from socrtl.services import outputs as OUT

                run = OUT.run_dir(model.project.root_dir, b.run, "filelist", snapshot=model.snapshot_id)
                fl_file = OUT.part(run, "filelist") / ("project.yaml" if b.output_format == "YAML" else "export.f")
                fl_file.parent.mkdir(parents=True, exist_ok=True)
                fl_file.write_text(text, encoding="utf-8")
                OUT.record(run, "filelist", fl_file, ", ".join(b.selection) or "design")
                written = {"written": fl_file.as_posix(), "run": run.name}
            by = {s.source_id: s for s in graph.sources}
            unit_path = {u.source_id: u.path for u in plan.compilation_units}
            rows = [{"path": by[c.source_id].path.logical, "kind": "header" if by[c.source_id].role == "header" else "source",
                     "reason": c.reason.value, "chain": c.chain}
                    for c in [*closure.sources, *closure.headers] if c.source_id in by]
            return {"plan": plan.model_dump(mode="json"), "text": text, "rows": rows, "unresolved": [u.model_dump(mode="json") for u in closure.unresolved],
                    "notes": closure.notes, "unit_paths": unit_path, "paths": path_info, **written}

    @app.post("/api/outputs/run", tags=["export"])
    def outputs_run(b: RunIn) -> dict[str, Any]:
        """Start an output run: <project>/out/out_<what>_<date_time>/ (export/, filelist/, dossier/ inside)."""
        from socrtl.services import outputs as OUT

        m = svc(None).model
        run = OUT.new_run(m.project.root_dir, b.what or b.scope or m.project.top, snapshot=m.snapshot_id,
                          scope=b.scope)
        return {"run": run.name, "path": run.as_posix(), "index": (run.parent / "index.html").as_posix()}

    @app.get("/api/outputs", tags=["export"])
    def outputs_list() -> dict[str, Any]:
        """The output runs in <project>/out, newest first."""
        from socrtl.services import outputs as OUT

        r = OUT.root(svc(None).model.project.root_dir)
        return {"root": r.as_posix(),
                "runs": [{**OUT.load(p), "run": p.name, "path": p.as_posix()} for p in OUT.runs(r)[:200]]}

    @app.post("/api/export/dossier", tags=["export"])
    def export_dossier(b: DossierBody) -> dict[str, Any]:
        """One self-contained HTML with as much of the (scoped) design as is available: structure (the schematic the GUI
        supplies), hierarchy, parameters, interfaces, errors/findings, the filelist and the change/review record."""
        from socrtl.services.export_service.dossier import render_dossier

        with lock:
            model, graph = export_ctx(b.snapshot)
            filelist = None
            if b.include_filelist:
                try:
                    sel = selection_from(model, [b.scope or model.project.top])
                    req = FilelistRequest(snapshot_id=model.snapshot_id, selection_id=sel.selection_id,
                                          closure_mode=ClosureMode("COMPILATION"), output_format="F_FILELIST",
                                          top_strategy="EXISTING_COMMON_PARENT")
                    _p, filelist, _c = filelist_text(model, graph, sel, req, return_closure=True)
                except Exception as exc:  # noqa: BLE001
                    filelist = f"(filelist not available for this scope: {exc})"
            review = None
            report_html = None
            if b.include_changes:
                try:
                    from socrtl.services import review_service as RV

                    report_html, review = RV.page(Path(model.project.root_dir), db(), changes_root(), since=b.since,
                                                  structure=True, trace=trace_settings())
                except Exception as exc:  # noqa: BLE001 - the dossier still renders and says why
                    review, report_html = {"error": str(exc)}, None
            from socrtl.services.spec_export import design_dossier

            html = None if b.scope_kind != "real" else design_dossier(
                model, b.scope, filelist=filelist, review=review, report=report_html, schematic=b.schematic)
            html = html or render_dossier(model, scope=b.scope, scope_kind=b.scope_kind, schematic=b.schematic,
                                  filelist_text=filelist, review=review, change_report_html=report_html,
                                  tool_version=socrtl.__version__)
            written = None
            run_used = None
            if b.output_path or b.save:
                try:
                    from socrtl.services import outputs as OUT
                    if b.output_path:
                        outp = Path(b.output_path)
                    else:
                        run_used = OUT.run_dir(model.project.root_dir, b.run, b.scope or model.project.top,
                                               snapshot=model.snapshot_id, scope=b.scope)
                        outp = OUT.part(run_used, "dossier") / f"dossier_{OUT.slug(b.scope or model.project.top)}.html"
                    outp.parent.mkdir(parents=True, exist_ok=True)
                    outp.write_text(html, encoding="utf-8")
                    written = str(outp)
                    if run_used is not None:
                        OUT.record(run_used, "dossier", outp, b.scope or model.project.top)
                except OSError as exc:
                    raise HTTPException(422, f"cannot write {b.output_path}: {exc}") from exc
            return {"html": html, "written": written, "scope": b.scope or model.project.top, "bytes": len(html), "run": run_used.name if run_used is not None else None, "run_path": run_used.as_posix() if run_used is not None else None}

    @app.get("/api/selection_sets", tags=["export"])
    def selection_sets() -> list[dict[str, Any]]:
        with SnapshotStore(db(), read_only=True) as st:
            return st.list_artifacts("selection_set")

    @app.post("/api/selection_sets", tags=["export"])
    def selection_set_save(b: SetBody) -> dict[str, Any]:
        with lock:
            model, _ = export_ctx(b.snapshot)
            try:
                with SnapshotStore(db()) as st:
                    sel = save_set(st, model, b.name, b.entries)
            except Exception as exc:
                raise HTTPException(422, str(exc)) from exc
            return {"name": b.name, "instances": sel.object_paths}

    @app.delete("/api/selection_sets/{name}", tags=["export"])
    def selection_set_delete(name: str) -> dict[str, Any]:
        with SnapshotStore(db()) as st:
            if not st.delete_artifact("selection_set", name):
                raise HTTPException(404, f"no selection set {name!r}")
        return {"deleted": name}

    @app.get("/api/export/plans", tags=["export"])
    def export_plans() -> list[dict[str, Any]]:
        with SnapshotStore(db(), read_only=True) as st:
            return st.list_artifacts("export_plan")

    @app.get("/api/export/explain", tags=["export"])
    def export_explain(file: str, select: Annotated[list[str], Query()] = [], snapshot: Snap = None) -> dict[str, Any]:  # noqa: B006
        with lock:
            model, graph = export_ctx(snapshot)
            sel = resolve_sel(model, select, None)
            closure = resolve_closure(model, graph, sel, ClosureMode.COMPILATION)
            src = find_source(graph, file)
            if src is None:
                raise HTTPException(404, f"no source matching {file!r}")
            chain = explain_closure_source(closure, src.source_id)
            return {"file": src.path.logical, "included": bool(chain), "chain": chain}

    # ------------------------------------------------------------------ desktop app: open / create projects
    if app_mode:
        from socrtl.apps import desktop

        def current_project() -> Path | None:
            return explicit_project

        # what the running (or last) compile is doing: read by GET /api/app/progress WITHOUT the compile lock
        progress: dict[str, Any] = {"running": False, "project": None, "started": None, "finished": None,
                                    "stage": "", "lines": [], "log": None, "error": None, "cancelled": False,
                                    "needs_compat": None}
        cancel = threading.Event()   # POST /api/app/cancel: stop the running compile

        def compile_logged(project: Path, dbf: Path, home: Path) -> None:
            """Compile with progress lines into ``progress`` and a log file ``<project folder>/logs/compile_<time>.log``
            (or the app's project folder when the project folder is read-only)."""
            import time as _t
            from datetime import datetime

            def echo(line: str) -> None:   # the short progress lines: the dialog's progress box
                progress["stage"] = line.split("] ", 1)[-1]
                progress["lines"] = [*progress["lines"][-199:], line]

            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_path: Path | None = None
            for d in (project.parent / "logs", home / "logs"):
                try:
                    d.mkdir(parents=True, exist_ok=True)
                    (d / f"compile_{stamp}.log").touch()
                    log_path = d / f"compile_{stamp}.log"
                    break
                except OSError:
                    log_path = None
            cancel.clear()
            progress.update(running=True, project=str(project), started=_t.time(), finished=None, stage="starting",
                            lines=[], log=str(log_path) if log_path else None, error=None, cancelled=False,
                            needs_compat=None)

            def notice(kind: str, data: dict[str, Any]) -> None:   # the dialog asks now, while the compile goes on
                if kind == "compat":
                    progress["needs_compat"] = data
            try:
                # in its own process: File > Open Project > Cancel stops it at once (POST /api/app/cancel)
                sid = desktop.compile_cancellable(project, dbf, log_path, echo, cancel, notice=notice)
                desktop.activity(project.parent, f"compiled {project.name}: snapshot {sid}"
                                 + (f"; log {log_path}" if log_path else ""))
            except desktop.CompileCancelled as exc:
                progress.update(error=str(exc), cancelled=True)
                echo("cancelled")
                desktop.activity(project.parent, f"compile of {project.name} cancelled"
                                 + (f"; log {log_path}" if log_path else ""))
                raise
            except BaseException as exc:
                progress["error"] = str(exc)
                desktop.activity(project.parent, f"compile of {project.name} FAILED: {str(exc).splitlines()[0][:300]}"
                                 + (f"; log {log_path}" if log_path else ""))
                raise
            finally:
                progress.update(running=False, finished=_t.time())

        def switch_to(project: Path, rebuild: bool = False) -> dict[str, Any]:
            nonlocal explicit, explicit_project, explicit_changes
            from socrtl.services.compilation_service import CompilationError, UnsupportedProjectError
            from socrtl.services.project_service import MissingSourcesError, ProjectError

            project = project.resolve()
            if not project.is_file():
                raise HTTPException(404, f"project file not found: {project}")
            home = desktop.project_dir(project)
            dbf = home / "design.db"
            compiled = False
            with lock:
                stale: dict[str, Any] | None = None
                needs_bb: dict[str, Any] | None = None
                needs_cp: dict[str, Any] | None = None
                try:
                    must_build = rebuild or not dbf.is_file() or desktop.needs_rebuild(dbf)   # also after a tool update
                except StoreError as exc:
                    raise HTTPException(
                        409, f"cannot open database for {project.name}: {exc} (reopen with Rebuild to recreate it)") from exc
                if must_build:
                    try:
                        compile_logged(project, dbf, home)
                    except MissingSourcesError as exc:
                        # nothing compiled: the GUI asks whether to skip them (black boxes) and continue
                        return {"project": str(project), "database": str(dbf), "compiled": False, "stale": None,
                                "log": progress["log"],
                                "needs_blackbox": {"modules": [], "missing_files": exc.missing}}
                    except desktop.CompileCancelled as exc:
                        raise HTTPException(409, f"{project.name}: {exc}") from exc
                    except StoreError as exc:
                        raise HTTPException(
                            409, f"cannot open database for {project.name}: {exc}") from exc
                    except (ProjectError, CompilationError, UnsupportedProjectError) as exc:
                        where = f" (log: {progress['log']})" if progress["log"] else ""
                        raise HTTPException(422, f"cannot compile {project.name}: {exc}{where}") from exc
                    compiled = True
                    needs_bb = desktop.blackbox_candidates(dbf)   # undefined modules (and the errors black boxes do not fix): ask
                    needs_cp = desktop.compat_candidates(dbf)     # VHDL-93 case statements: option 1 / option 2
                else:
                    # a database is there: did the design change since its snapshot? (exact, no compile; the GUI then
                    # offers Rebuild now / Open as is)
                    import time as _t

                    progress.update(running=True, project=str(project), started=_t.time(), finished=None, error=None,
                                    stage="checking the design for changes since the last build ...", log=None,
                                    lines=["checking the design for changes since the last build ..."])
                    try:
                        chk = desktop.check_inputs(project, dbf)
                    except StoreError as exc:
                        raise HTTPException(
                            409, f"cannot open database for {project.name}: {exc} (reopen with Rebuild to recreate it)") from exc
                    finally:
                        progress.update(running=False, finished=_t.time())
                    if not chk.up_to_date:
                        stale = chk.as_dict()
                    else:
                        # up to date, but its build failed on undefined modules: offer the black boxes again
                        needs_bb = desktop.blackbox_candidates(dbf)
                        needs_cp = desktop.compat_candidates(dbf)
                explicit, explicit_project, explicit_changes = dbf, project, home / "changes"
                cache.clear()
                prune_search()
                wcache.clear()
            desktop.remember(project)
            desktop.activity(project.parent, f"opened {project}" + (" (compiled)" if compiled else "")
                             + (f"; changed since the last build: {stale['reason']}" if stale else ""))
            inputs = None
            if not (stale or needs_bb or needs_cp):   # the design opens as is: load its waivers / IP catalogs / listed recipes now
                try:
                    inputs = project_inputs()
                    for pr in inputs["problems"]:
                        desktop.activity(project.parent, f"project input problem ({pr['kind']} {pr['where']}): {pr['message']}")
                except Exception:  # noqa: BLE001 - reported by GET /api/project-inputs; never blocks opening
                    inputs = None
            return {"project": str(project), "database": str(dbf), "compiled": compiled, "stale": stale,
                    "log": progress["log"] if compiled else None, "needs_blackbox": needs_bb,
                    "needs_compat": needs_cp, "inputs": inputs}

        @app.get("/api/app/progress", tags=["app"])
        def app_progress() -> dict[str, Any]:
            """Desktop app only: the running (or last) compile of File > Open / New project: stage, recent log lines,
            log file (``<project folder>/logs/compile_<time>.log``)."""
            import time as _t

            end = progress["finished"] or _t.time()
            return {**progress, "lines": list(progress["lines"][-60:]),
                    "elapsed": round(end - progress["started"], 1) if progress["started"] else 0}

        @app.post("/api/app/cancel", tags=["app"])
        def app_cancel() -> dict[str, Any]:
            """Desktop app only: stop the running compile of File > Open Project (its process is stopped; the database
            stays as it was). The open request then answers 409 "cancelled"."""
            if not progress["running"]:
                return {"cancelled": False, "running": False}
            cancel.set()
            return {"cancelled": True, "running": True}

        @app.get("/api/app/state", tags=["app"])
        def app_state() -> dict[str, Any]:
            """Desktop app only: the open project and the recent ones."""
            cur = current_project()
            demo = desktop.bundled_demo()
            return {"app": True, "current": str(cur) if cur else None, "demo": str(demo) if demo else None,
                    "recent": [{"project": r, "name": Path(r).parent.name} for r in desktop.recent_projects()]}

        @app.get("/api/app/browse", tags=["app"])
        def app_browse(path: str | None = None) -> dict[str, Any]:
            """Desktop app only: one local folder (sub-folders, project.yaml files, filelists) for File > Open project."""
            cur = current_project()
            try:
                return desktop.browse(path, cur.parent if cur else None)
            except (FileNotFoundError, PermissionError) as exc:
                raise HTTPException(404, str(exc)) from None

        @app.post("/api/app/open", tags=["app"])
        def app_open(req: OpenProjectIn) -> dict[str, Any]:
            """Desktop app only: open a project.yaml (compiled on first open, or with rebuild); the GUI then reloads."""
            return switch_to(Path(req.project), req.rebuild)

        @app.post("/api/app/blackbox", tags=["app"])
        def app_blackbox(req: BlackboxIn) -> dict[str, Any]:
            """Desktop app only, after the user confirmed: add undefined modules / missing files to project.yaml
            ``blackbox:`` (a marked block at the end; the rest of the file is untouched). Then open it again (rebuild)."""
            p = Path(req.project).resolve()
            if not p.is_file():
                raise HTTPException(404, f"project file not found: {p}")
            if not req.modules and not req.missing_files:
                raise HTTPException(422, "nothing to black-box")
            try:
                return desktop.add_blackboxes(p, req.modules, req.missing_files)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc

        @app.post("/api/app/compat", tags=["app"])
        def app_compat(req: CompatIn) -> dict[str, Any]:
            """Desktop app only, after the DESIGNER agreed (option 2): project.yaml compat.vhdl_case_select_rewrite (who /
            when recorded). Then open it again (rebuild). Without it nothing is rewritten (option 1: fix the RTL)."""
            p = Path(req.project).resolve()
            if not p.is_file():
                raise HTTPException(404, f"project file not found: {p}")
            try:
                return desktop.add_compat(p)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc

        @app.post("/api/app/new", tags=["app"])
        def app_new(req: NewProjectIn) -> dict[str, Any]:
            """Desktop app only: wrap an existing simulator filelist (+ top module) into a project.yaml, then open it."""
            from socrtl.services.project_service import ProjectError
            from socrtl.services.project_service.scaffold import init_project

            fl = Path(req.filelist)
            if not fl.is_file():
                raise HTTPException(404, f"filelist not found: {fl}")
            folder = Path(req.folder) if req.folder else fl.parent
            if (folder / "project.yaml").exists():
                raise HTTPException(409, f"{folder / 'project.yaml'} already exists: open it instead, or choose another folder")
            try:
                target = init_project(folder, (req.name or folder.resolve().name).strip(), req.top.strip(), fl)
            except ProjectError as exc:
                raise HTTPException(422, str(exc)) from exc
            return {**switch_to(target), "created": str(target)}

        @app.post("/api/app/new-empty", tags=["app"])
        def app_new_empty(req: NewEmptyIn) -> dict[str, Any]:
            """Desktop app only: a NEW project from nothing - the standard layout (project.yaml, filelists/rtl.f, rtl/ with a
            starter top, catalog/, ip/) in an empty folder, compiled and opened. Never overwrites: a folder that holds anything is refused."""
            from socrtl.services.project_service import ProjectError
            from socrtl.services.project_service.scaffold import new_project

            folder = Path(req.folder).expanduser()
            if (folder / "project.yaml").exists():
                raise HTTPException(409, f"{folder / 'project.yaml'} already exists: open it instead, or choose another folder")
            try:
                target = new_project(folder, (req.name or folder.resolve().name).strip(), (req.top or "top").strip(), example=True)
            except ProjectError as exc:
                raise HTTPException(409 if "not empty" in str(exc) else 422, str(exc)) from exc
            return {**switch_to(target), "created": str(target)}

    if STATIC_DIR.is_dir() and (STATIC_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    from socrtl.apps.api import spec_routes
    def light_root() -> Any:
        """The project folder without loading the design; None when it is loaded already."""
        if light(None) is None:
            return None
        with SnapshotStore(db(), read_only=True) as store:
            return store.load_head(store.latest_snapshot_id()).project.root_dir

    def light_tables(attrs: tuple[str, ...]) -> Any:
        """Only some tables of the latest snapshot, while the design is not loaded; None when it is."""
        if light(None) is None:
            return None
        with SnapshotStore(db(), read_only=True) as store:
            return SimpleNamespace(**store.load_tables(store.latest_snapshot_id(), attrs))

    spec_routes.register(app, lambda: svc(None).model, lock, ip_catalog, light_root, changes_root, light_tables)
    return app
