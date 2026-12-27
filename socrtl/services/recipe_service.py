"""Recipes: saved, re-playable change sets.

A recipe is an ordered list of steps; each step is the semantic operations of one change set (connect, move_instances,
add_port, ...), never a text patch. Replaying it on a NEW version of the original design re-plans every step on the
current snapshot, validates it in a temporary copy like any edit, and applies it only when it validates - so a recipe
made once (a restructuring, a DFT hook-up, ...) can be re-applied each time the original design is delivered again.

Stored as YAML in ``recipes/rtl/<name>.yaml`` next to project.yaml (reviewable, versionable; IO recipes are in
``recipes/io/``). Recipes of older versions in ``recipes/<name>.yaml`` are still found (``legacy``) and ``migrate``
moves them into ``recipes/rtl/``::

    name: hook_dft
    description: scan_mode to every gpc
    auto_apply: true                             # 'socbuilder recipe run hook_dft' applies without --yes (optional)
    variables: {SRC: soc_top.scan_mode}          # ${SRC} in any string of the operations; overridable per run
    steps:
      - title: connect scan_mode
        operations:
          - {operation: connect, source: "${SRC}", destination: soc_top.u_gpu.scan_mode}

Replay results per step: APPLIED, VALIDATED (dry run), ALREADY_DONE (rejected because the result is already there - only
when the engine's reason says so, e.g. "already exists" / "already unconnected"; skipped when ``skip_done``), FAILED
(validation failed), REJECTED (the plan is refused: the reason says what changed in the design), SKIPPED (not run after a
stop). Nothing is guessed: a step that cannot be planned stops the run (or is skipped with ``continue_on_error``).

A recipe can also be used from any other file (a team folder, another project): wherever a recipe NAME is accepted, a
path to a .yaml file is too (``is_path``); ``import_file`` copies one into this project's recipes/.

After a run that applied steps, ``record_run`` writes ``origin.json`` (recipe, step, title) into each applied change set
(review reports name the recipe step) and, for a recipe of this project, a marked comment block at the end of the recipe
file: when it ran, each step's status, its change set and the files it edited (+/- lines). Comments only: a replay
ignores it; each run replaces it.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml
from pydantic import TypeAdapter

NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_VAR = re.compile(r"\$\{(\w+)\}")
# engine reasons that mean "the result of this step is already in the design" (not a conflict)
_DONE = re.compile(r"already (exists|unconnected|has '|is \w+: nothing to change|this IP|in the design)|is already listed|"
                   r"nothing to change", re.I)


class RecipeError(ValueError):
    pass


def recipes_root(project_file: Path) -> Path:
    return Path(project_file).parent / "recipes"


def recipes_dir(project_file: Path) -> Path:
    """Design (RTL) recipes: recipes/rtl/ (IO recipes: recipes/io/)."""
    return recipes_root(project_file) / "rtl"


def legacy_dir(project_file: Path) -> Path:
    """Where recipes were stored before recipes/rtl/: still read."""
    return recipes_root(project_file)


def _path(project_file: Path, name: str) -> Path:
    """Where recipe NAME is saved (recipes/rtl/)."""
    if not NAME.match(name or ""):
        raise RecipeError("a recipe name uses letters, digits, _ . - (at most 64)")
    return recipes_dir(project_file) / f"{name}.yaml"


def _existing(project_file: Path, name: str) -> Path:
    """The file of recipe NAME: recipes/rtl/, else the older recipes/ (legacy)."""
    p = _path(project_file, name)
    if not p.is_file():
        old = legacy_dir(project_file) / f"{name}.yaml"
        if old.is_file():
            return old
    return p


def _check_ops(ops: list[dict[str, Any]], where: str) -> None:
    from socrtl.services.transformation_service import Operation

    ta = TypeAdapter(Operation)
    for i, op in enumerate(ops):
        if not isinstance(op, dict) or "operation" not in op:
            raise RecipeError(f"{where}: operation {i + 1} is not a mapping with 'operation:'")
        try:
            ta.validate_python(_subst(op, {k: "x" for k in _vars_in(op)}))
        except Exception as exc:  # noqa: BLE001 - pydantic's message names the field
            raise RecipeError(f"{where}: operation {i + 1} ({op.get('operation')}): {str(exc).splitlines()[0]} "
                              f"{' '.join(str(exc).splitlines()[1:3])}") from None


def _vars_in(obj: Any) -> set[str]:
    if isinstance(obj, str):
        return set(_VAR.findall(obj))
    if isinstance(obj, dict):
        return set().union(*(_vars_in(v) for v in obj.values())) if obj else set()
    if isinstance(obj, list):
        return set().union(*(_vars_in(v) for v in obj)) if obj else set()
    return set()


def _subst(obj: Any, values: dict[str, str]) -> Any:
    if isinstance(obj, str):
        def rep(m: re.Match[str]) -> str:
            if m.group(1) not in values:
                raise RecipeError(f"variable ${{{m.group(1)}}} has no value (give it in variables: or with --var)")
            return str(values[m.group(1)])
        whole = _VAR.fullmatch(obj)
        if whole and whole.group(1) in values and not isinstance(values[whole.group(1)], str):
            return values[whole.group(1)]          # a number / list stays one
        return _VAR.sub(rep, obj)
    if isinstance(obj, dict):
        return {k: _subst(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_subst(v, values) for v in obj]
    return obj


def validate(data: Any, where: str = "recipe") -> dict[str, Any]:
    """The recipe as a clean dict, or RecipeError naming what is wrong."""
    if not isinstance(data, dict):
        raise RecipeError(f"{where}: a recipe is a mapping (name, steps)")
    name = data.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise RecipeError(f"{where}: 'name' is required (letters, digits, _ . -)")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError(f"{where}: 'steps' must be a non-empty list")
    variables = data.get("variables") or {}
    if not isinstance(variables, dict):
        raise RecipeError(f"{where}: 'variables' must be a mapping")
    out_steps = []
    for i, st in enumerate(steps):
        if not isinstance(st, dict) or not isinstance(st.get("operations"), list) or not st["operations"]:
            raise RecipeError(f"{where}: step {i + 1} needs a non-empty 'operations' list")
        _check_ops(st["operations"], f"{where}: step {i + 1}")
        out_steps.append({"title": str(st.get("title") or describe_ops(st["operations"])), "operations": st["operations"],
                          **({"note": str(st["note"])} if st.get("note") else {}),
                          **_trace_keys(st, f"{where}: step {i + 1}")})
    used = set().union(*(_vars_in(s["operations"]) for s in out_steps))
    auto = data.get("auto_apply", False)
    if not isinstance(auto, bool):
        raise RecipeError(f"{where}: 'auto_apply' must be true or false")
    return {"name": name, "description": str(data.get("description") or ""), "auto_apply": auto,
            "variables": {str(k): v for k, v in variables.items()}, **_trace_keys(data, where),
            "created": str(data.get("created") or ""), "steps": out_steps, "uses": sorted(used)}


def _trace_keys(d: dict[str, Any], where: str) -> dict[str, Any]:
    """``refs`` (ECR numbers, each optionally with its ticket link: ``ECR0001=http://...``; a string, a list or a
    mapping number: link) and ``reason`` of a recipe or of one step (trace_service)."""
    from socrtl.services.trace_service import format_refs, parse_refs_urls

    out: dict[str, Any] = {}
    if d.get("refs") is not None:
        if not isinstance(d["refs"], (str, list, dict)):
            raise RecipeError(f"{where}: 'refs' is an ECR number or a list of them (e.g. [ECR0001], or "
                              "[ECR0001=http://.../issues/304108])")
        out["refs"] = format_refs(*parse_refs_urls(d["refs"]))
    if d.get("reason"):
        out["reason"] = str(d["reason"])
    return out


def step_trace(recipe: dict[str, Any], i: int, refs: Any = None, reason: str | None = None) -> tuple[list[str], str]:
    """The ECR numbers / reason of step ``i`` (1-based): given for the run, else the step's, else the recipe's."""
    from socrtl.services.trace_service import format_refs, parse_refs_urls

    st = recipe["steps"][i - 1]
    rs = format_refs(*parse_refs_urls(refs)) or st.get("refs") or recipe.get("refs") or []
    why = (reason or "").strip() or st.get("reason") or recipe.get("reason") or ""
    return list(rs), str(why)


def describe_ops(ops: list[dict[str, Any]]) -> str:
    def one(o: dict[str, Any]) -> str:
        k = o.get("operation", "?")
        for key in ("destination", "port", "instance", "name", "module", "file", "source"):
            if isinstance(o.get(key), str):
                return f"{k} {o[key]}"
        return str(k)
    return one(ops[0]) + (f" (+{len(ops) - 1} more)" if len(ops) > 1 else "")


def save(project_file: Path, data: dict[str, Any], overwrite: bool = False) -> dict[str, Any]:
    r = validate(data)
    p = _path(project_file, r["name"])
    if p.exists() and not overwrite:
        raise RecipeError(f"recipe '{r['name']}' exists (overwrite it explicitly)")
    if not r["created"]:
        r["created"] = _dt.datetime.now().isoformat(timespec="seconds")
    body = {k: r[k] for k in ("name", "description", "created", "auto_apply", "refs", "reason", "variables", "steps")
            if r.get(k) or k in ("name", "steps")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# SoC Builder recipe: re-playable semantic change sets (socbuilder recipe run / GUI Recipes)\n"
                 + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    return {**r, "file": p.as_posix()}


def is_path(name: str) -> bool:
    """A recipe given as a file (``../team/recipes/hook.yaml``) rather than a name in this project's recipes/."""
    return "/" in name or "\\" in name or name.lower().endswith((".yaml", ".yml"))


def _read(p: Path) -> dict[str, Any]:
    try:
        text = p.read_text("utf-8")
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RecipeError(f"{p.name}: invalid YAML: {exc}") from None
    except OSError as exc:
        raise RecipeError(f"{p}: {exc.strerror or exc}") from None
    if isinstance(data, dict) and data.get("kind") == "io":
        raise RecipeError(f"{p.name}: an IO recipe (kind: io): use it in IO Studio (socbuilder io recipe-run)")
    return {**validate(data, p.name), "file": p.as_posix(), "text": text}


def load(project_file: Path, name: str) -> dict[str, Any]:
    """Recipe NAME of this project, or the recipe file NAME when it is a path (``is_path``)."""
    if is_path(name):
        return load_file(name, project_file)
    p = _existing(project_file, name)
    if not p.is_file():
        raise RecipeError(f"no recipe '{name}' ({p})")
    return {**_read(p), "legacy": p.parent.resolve() == legacy_dir(project_file).resolve()}


def load_file(path: str | Path, project_file: Path | None = None) -> dict[str, Any]:
    """A recipe from any .yaml file (relative paths: from the current folder). ``external`` = not in this project's
    recipes/ folder."""
    p = Path(path).expanduser()
    if p.suffix.lower() not in (".yaml", ".yml"):
        raise RecipeError(f"{p}: a recipe file ends in .yaml")
    if not p.is_file():
        raise RecipeError(f"no recipe file {p}")
    r = _read(p.resolve())
    inside = project_file is not None and p.resolve().parent in (recipes_dir(Path(project_file)).resolve(),
                                                                 legacy_dir(Path(project_file)).resolve())
    return {**r, "external": not inside}


RUN_BEGIN = "# >>> last run: written by SoC Builder (comments only; ignored when the recipe is replayed)"
RUN_END = "# <<< last run"
_RUN_BLOCK = re.compile(r"\n*^# >>> last run:.*?^# <<< last run[^\n]*\n?", re.S | re.M)


def patch_counts(patch: str) -> dict[str, list[int]]:
    """Per file of a unified diff: [added, removed] lines."""
    out: dict[str, list[int]] = {}
    cur: list[int] | None = None
    old = ""
    for line in patch.splitlines():
        if line.startswith("--- "):
            old = line[4:].strip()
            continue
        if line.startswith("+++ "):
            new = line[4:].strip()
            rel = old if new == "/dev/null" else new
            rel = rel[2:] if rel[:2] in ("a/", "b/") else rel
            cur = out.setdefault(rel, [0, 0])
            continue
        if cur is None or line.startswith("@@"):
            continue
        if line.startswith("+"):
            cur[0] += 1
        elif line.startswith("-"):
            cur[1] += 1
    return out


def record_run(recipe: dict[str, Any], steps: list[Any], changes_root: Path, applied: bool) -> str | None:
    """After a run: ``origin.json`` in each applied change set; with ``applied`` and a recipe of this project (not an
    ``external`` file), the last-run block at the end of the recipe file (replaced by each run). Returns the block."""
    import json as _json

    name = recipe["name"]
    done = [s for s in steps if s.status == "APPLIED" and s.plan_id]
    for s in done:
        d = Path(changes_root) / s.plan_id
        if d.is_dir():
            (d / "origin.json").write_text(_json.dumps({"recipe": name, "step": s.index, "title": s.title,
                                                         "recipe_file": recipe.get("file")}, indent=1), encoding="utf-8")
    if not applied or recipe.get("external") or not recipe.get("file"):
        return None
    p = Path(recipe["file"])
    lines = [RUN_BEGIN, f"# {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
             + (f"  design now: snapshot {done[-1].snapshot}" if done and done[-1].snapshot else "")]
    for s in steps:
        why = f"  - {s.reason[:140]}" if s.reason and s.status != "APPLIED" else ""
        ecr = ""
        if s in done:
            from socrtl.services.trace_service import effective

            t = effective(Path(changes_root) / s.plan_id, (_json.loads((Path(changes_root) / s.plan_id / "applied.json")
                                                                      .read_text("utf-8"))
                                                           if (Path(changes_root) / s.plan_id / "applied.json").is_file()
                                                           else {}))
            ecr = f"  [{' '.join(t['refs'])}]" if t["refs"] else (f"  [no ECR: {t['reason'][:60]}]" if t["reason"] else "")
        lines.append(f"#   step {s.index} {s.title}: {s.status}" + (f"  changes/{s.plan_id}" if s in done else "") + ecr + why)
        if s in done:
            f = Path(changes_root) / s.plan_id / "rtl-change.patch"
            counts = patch_counts(f.read_text("utf-8")) if f.is_file() else {}
            lines += [f"#     {rel}  +{a} -{r}" for rel, (a, r) in sorted(counts.items())]
    lines.append(RUN_END)
    block = "\n".join(line.replace("\n", " ") for line in lines) + "\n"
    try:
        text = p.read_text("utf-8")
    except OSError:
        return None
    new = _RUN_BLOCK.sub("", text).rstrip("\n") + "\n\n" + block
    validate(yaml.safe_load(new), p.name)            # comments only: still the same recipe
    p.write_text(new, encoding="utf-8")
    return block


def set_auto_apply(project_file: Path, name: str, value: bool) -> dict[str, Any]:
    """Set ``auto_apply`` in the recipe file (the line is edited in place: comments and layout are kept)."""
    r = load(project_file, name)
    p = Path(r["file"])
    text = p.read_text("utf-8")
    line = f"auto_apply: {'true' if value else 'false'}"
    if re.search(r"(?m)^auto_apply:.*$", text):
        text = re.sub(r"(?m)^auto_apply:.*$", line, text, count=1)
    else:
        m = re.search(r"(?m)^description:.*$", text) or re.search(r"(?m)^name:.*$", text)
        if m is None:
            raise RecipeError(f"{p.name}: no top-level 'name:' line to put auto_apply after")
        text = text[:m.end()] + "\n" + line + text[m.end():]
    validate(yaml.safe_load(text), p.name)          # still a valid recipe
    p.write_text(text, encoding="utf-8")
    return {**r, "auto_apply": value}


def import_file(project_file: Path, path: str | Path, overwrite: bool = False) -> dict[str, Any]:
    """Copy a recipe file into this project's recipes/<name>.yaml (the file as it is, comments included)."""
    r = load_file(path, project_file)
    dst = _path(project_file, r["name"])
    if Path(r["file"]).resolve() == dst.resolve():
        raise RecipeError(f"{dst.name} is already in this project's recipes/rtl/")
    if dst.exists() and not overwrite:
        raise RecipeError(f"recipe '{r['name']}' exists in this project (overwrite it explicitly)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(Path(r["file"]).read_text("utf-8"), encoding="utf-8")
    return {**r, "file": dst.as_posix(), "external": False, "copied_from": r["file"]}


def browse(path: str | Path) -> dict[str, Any]:
    """A folder's sub-folders and .yaml files (each marked as a recipe or not), to pick a recipe file."""
    d = Path(path).expanduser()
    if not d.is_dir():
        raise RecipeError(f"not a folder: {d}")
    d = d.resolve()
    dirs, files = [], []
    try:
        entries = sorted(d.iterdir(), key=lambda x: x.name.lower())
    except OSError as exc:
        raise RecipeError(f"{d}: {exc.strerror or exc}") from None
    for e in entries[:2000]:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir():
                dirs.append({"name": e.name, "path": e.as_posix()})
            elif e.suffix.lower() in (".yaml", ".yml"):
                row: dict[str, Any] = {"name": e.name, "path": e.as_posix()}
                try:
                    r = _read(e)
                    row.update(recipe=r["name"], steps=len(r["steps"]), description=r["description"])
                except RecipeError as exc:
                    row["error"] = str(exc)
                files.append(row)
        except OSError:
            continue
    return {"path": d.as_posix(), "parent": d.parent.as_posix() if d.parent != d else None, "dirs": dirs, "files": files}


def list_recipes(project_file: Path) -> list[dict[str, Any]]:
    """Design recipes: recipes/rtl/*.yaml, then the older recipes/*.yaml not shadowed by one of recipes/rtl/
    (``legacy``: see migrate)."""
    out, seen = [], set()
    for d, legacy in ((recipes_dir(project_file), False), (legacy_dir(project_file), True)):
        for p in sorted(d.glob("*.yaml")) if d.is_dir() else []:
            if p.stem in seen:
                continue
            seen.add(p.stem)
            try:
                r = {**_read(p)}
                out.append({"name": r["name"], "description": r["description"], "steps": len(r["steps"]),
                            "created": r["created"], "uses": r["uses"], "file": r["file"], "auto_apply": r["auto_apply"],
                            "legacy": legacy})
            except RecipeError as exc:
                out.append({"name": p.stem, "error": str(exc), "file": p.as_posix(), "legacy": legacy})
    return out


def migrate(project_file: Path) -> list[dict[str, str]]:
    """Move the design recipes of recipes/*.yaml (older versions) into recipes/rtl/; a name already in recipes/rtl/
    is left where it is (reported)."""
    out = []
    old = legacy_dir(project_file)
    for p in sorted(old.glob("*.yaml")) if old.is_dir() else []:
        try:
            _read(p)
        except RecipeError as exc:
            out.append({"name": p.stem, "status": "skipped", "reason": str(exc)})
            continue
        dst = recipes_dir(project_file) / p.name
        if dst.exists():
            out.append({"name": p.stem, "status": "skipped", "reason": f"{dst.name} is already in recipes/rtl/"})
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        p.replace(dst)
        out.append({"name": p.stem, "status": "moved", "file": dst.as_posix()})
    return out


def save_text(project_file: Path, name: str, text: str) -> dict[str, Any]:
    """Replace recipe NAME's file by ``text`` (edited by hand: comments and layout kept as written). It must be a valid
    recipe; a different ``name:`` renames it (refused when that recipe exists). Nothing is written when it is invalid."""
    p = _existing(project_file, name)
    if not p.is_file():
        raise RecipeError(f"no recipe '{name}'")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RecipeError(f"invalid YAML: {exc}") from None
    if isinstance(data, dict) and data.get("kind") == "io":
        raise RecipeError("an IO recipe (kind: io) does not belong in recipes/rtl/")
    r = validate(data, p.name)
    dst = p if r["name"] == name else _path(project_file, r["name"])
    if dst != p and _existing(project_file, r["name"]).is_file():
        raise RecipeError(f"recipe '{r['name']}' exists: choose another name")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    if dst != p:
        p.unlink()
    return load(project_file, r["name"])


def delete(project_file: Path, name: str) -> None:
    p = _existing(project_file, name)
    if not p.is_file():
        raise RecipeError(f"no recipe '{name}'")
    p.unlink()


def from_change_sets(name: str, plans: list[Any], description: str = "", dirs: list[Path] | None = None) -> dict[str, Any]:
    """A recipe from change sets (oldest first): one step per change set, its operations as they were planned.
    ``dirs`` (the change-set folders, in the same order): each step keeps the ECR numbers its change was applied with
    (the same request, replayed on another delivery)."""
    import json as _json

    from socrtl.services.trace_service import effective, format_refs

    steps = []
    for k, pl in enumerate(plans):
        ops = [o.model_dump(mode="json", exclude_none=True) for o in pl.operations]
        st: dict[str, Any] = {"title": describe_ops(ops), "operations": ops, "note": f"from change set {pl.plan_id}"}
        d = Path(dirs[k]) if dirs and k < len(dirs) else None
        info_f = next((d / f for f in ("applied.json", "reverted.json") if d and (d / f).is_file()), None)
        if info_f is not None:
            try:
                t = effective(d, _json.loads(info_f.read_text("utf-8")))
            except ValueError:
                t = {}
            if t.get("refs"):
                st["refs"] = format_refs(t["refs"], t.get("urls"))
            elif t.get("reason"):
                st["reason"] = t["reason"]
        steps.append(st)
    return validate({"name": name, "description": description, "steps": steps})


# ------------------------------------------------------------------------------------------------ replay
@dataclass
class StepResult:
    index: int
    title: str
    status: str                     # APPLIED | VALIDATED | ALREADY_DONE | FAILED | REJECTED | SKIPPED | ERROR
    plan_id: str | None = None
    reason: str = ""
    files: list[str] = field(default_factory=list)
    snapshot: str | None = None


def resolve(recipe: dict[str, Any], overrides: dict[str, str] | None = None) -> list[list[dict[str, Any]]]:
    values = {**recipe.get("variables", {}), **(overrides or {})}
    return [_subst(s["operations"], values) for s in recipe["steps"]]


def dry_run_sandbox(recipe: dict[str, Any], *, base: Any, project: Any, catalog: Any = None,
                    from_step: int = 1, to_step: int | None = None, overrides: dict[str, str] | None = None,
                    skip_done: bool = True, continue_on_error: bool = False,
                    on_plan: Callable[[Any], None] | None = None) -> list[StepResult]:
    """End-to-end dry run of all steps ``from_step``..``to_step`` inside a single temporary sandbox copy.
    Each validated step is applied ONLY to the temporary sandbox and compiled in memory so Steps 2..N are
    planned and validated against the cumulative result without ever touching the real project tree."""
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project
    from socrtl.services.transformation_service import Operation, TransformationEngine
    from socrtl.services.validation_service import apply_change_set, validate_plan
    from socrtl.services.validation_service.workspace import create_workspace

    values = {**recipe.get("variables", {}), **(overrides or {})}
    n = len(recipe["steps"])
    last = n if to_step is None else min(to_step, n)
    for i in range(max(1, from_step), last + 1):
        _subst(recipe["steps"][i - 1]["operations"], values)

    ta = TypeAdapter(Operation)
    ws = create_workspace(project, base, {})
    out: list[StepResult] = []
    stopped = ""
    cur_model = base
    cur_proj = ws.project
    try:
        with SnapshotStore(":memory:") as store:
            for i in range(1, n + 1):
                title = recipe["steps"][i - 1]["title"]
                if i < from_step or i > last:
                    continue
                if stopped:
                    out.append(StepResult(i, title, "SKIPPED", reason=stopped))
                    continue
                try:
                    ops = [ta.validate_python(o) for o in _subst(recipe["steps"][i - 1]["operations"], values)]
                    plan = TransformationEngine(cur_model, cur_proj.root_dir, cur_proj, catalog).plan(ops)
                    if plan.status == "PLANNED":
                        plan.validation = validate_plan(plan, cur_model, cur_proj)
                        plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
                    if on_plan is not None:
                        on_plan(plan)
                except Exception as exc:  # noqa: BLE001
                    out.append(StepResult(i, title, "ERROR", reason=str(exc)))
                    if not continue_on_error:
                        stopped = f"stopped after step {i}"
                    continue
                reasons = "; ".join(f"{p.description}: {p.detail}".strip(": ") for p in plan.failures())
                if plan.status == "REJECTED":
                    if _DONE.search(reasons):
                        out.append(StepResult(i, title, "ALREADY_DONE", plan.plan_id, reasons))
                        if not skip_done:
                            stopped = f"stopped after step {i} (already done)"
                        continue
                    out.append(StepResult(i, title, "REJECTED", plan.plan_id, reasons))
                    if not continue_on_error:
                        stopped = f"stopped after step {i}"
                    continue
                if plan.status != "VALIDATED":
                    v = plan.validation
                    why = "; ".join(f"{s.name}: {s.detail}" for s in (v.stages if v else []) if s.status == "FAIL") or plan.status
                    out.append(StepResult(i, title, "FAILED", plan.plan_id, why))
                    if not continue_on_error:
                        stopped = f"stopped after step {i}"
                    continue
                out.append(StepResult(i, title, "VALIDATED", plan.plan_id, files=list(plan.files_affected)))
                if i < last:
                    # Apply only inside the temp sandbox and recompile in memory so subsequent steps see the edits
                    try:
                        apply_change_set(plan, cur_proj.root_dir)
                        if cur_proj.manifest_path.is_file():
                            cur_proj = load_project(cur_proj.manifest_path)
                        cur_model = CompilationManager(store).compile_project(cur_proj).model
                    except Exception as exc:  # noqa: BLE001
                        stopped = f"sandbox advance failed after step {i}: {exc}"
    finally:
        ws.cleanup()
    return out


def run(recipe: dict[str, Any], *, plan_step: Callable[[list[dict[str, Any]]], Any],
        apply_step: Callable[[Any, tuple[list[str], str]], tuple[list[str], str]] | None, from_step: int = 1,
        to_step: int | None = None, overrides: dict[str, str] | None = None, skip_done: bool = True,
        continue_on_error: bool = False, refs: Any = None, reason: str | None = None,
        check_trace: Callable[[list[str], str], Any] | None = None,
        sandbox: tuple[Any, Any, Any] | None = None,
        on_plan: Callable[[Any], None] | None = None) -> list[StepResult]:
    """Replay steps ``from_step``..``to_step`` (1-based). ``plan_step(ops)`` plans + validates on the CURRENT design and
    returns the TransformationPlan; ``apply_step(plan)`` applies it and rebuilds (returns files, new snapshot id). When
    ``apply_step`` is None (dry run) and ``sandbox=(base, project, catalog)`` is provided, all steps are chain-validated
    in a single temporary copy; otherwise only the first runnable step is validated. ``apply_step`` also gets the step's
    ECR numbers / reason (``refs`` / ``reason`` of the run, else of the step, else of the recipe); ``check_trace``
    checks them for every step up front (a missing ECR stops the run before anything is applied)."""
    if apply_step is None and sandbox is not None:
        base, project, catalog = sandbox
        return dry_run_sandbox(recipe, base=base, project=project, catalog=catalog, from_step=from_step,
                               to_step=to_step, overrides=overrides, skip_done=skip_done,
                               continue_on_error=continue_on_error, on_plan=on_plan)
    values = {**recipe.get("variables", {}), **(overrides or {})}
    n = len(recipe["steps"])
    last = n if to_step is None else min(to_step, n)
    for i in range(max(1, from_step), last + 1):        # every step that will run has its variables (checked up front)
        _subst(recipe["steps"][i - 1]["operations"], values)
        if apply_step is not None and check_trace is not None:
            check_trace(*step_trace(recipe, i, refs, reason))
    out: list[StepResult] = []
    stopped = ""
    planned_one = False
    for i in range(1, n + 1):
        title = recipe["steps"][i - 1]["title"]
        if i < from_step or i > last:
            continue
        if stopped:
            out.append(StepResult(i, title, "SKIPPED", reason=stopped))
            continue
        if apply_step is None and planned_one:
            out.append(StepResult(i, title, "SKIPPED", reason="dry run: needs the steps before it applied"))
            continue
        try:
            plan = plan_step(_subst(recipe["steps"][i - 1]["operations"], values))
        except Exception as exc:  # noqa: BLE001 - reported per step, never hidden
            out.append(StepResult(i, title, "ERROR", reason=str(exc)))
            if not continue_on_error:
                stopped = f"stopped after step {i}"
            continue
        planned_one = True
        reasons = "; ".join(f"{p.description}: {p.detail}".strip(": ") for p in plan.failures())
        if plan.status == "REJECTED":
            if _DONE.search(reasons):
                out.append(StepResult(i, title, "ALREADY_DONE", plan.plan_id, reasons))
                if not skip_done:
                    stopped = f"stopped after step {i} (already done)"
                continue
            out.append(StepResult(i, title, "REJECTED", plan.plan_id, reasons))
            if not continue_on_error:
                stopped = f"stopped after step {i}"
            continue
        if plan.status != "VALIDATED":
            v = plan.validation
            why = "; ".join(f"{s.name}: {s.detail}" for s in (v.stages if v else []) if s.status == "FAIL") or plan.status
            out.append(StepResult(i, title, "FAILED", plan.plan_id, why))
            if not continue_on_error:
                stopped = f"stopped after step {i}"
            continue
        if apply_step is None:
            out.append(StepResult(i, title, "VALIDATED", plan.plan_id, files=list(plan.files_affected)))
            continue
        try:
            files, snap = apply_step(plan, step_trace(recipe, i, refs, reason))
        except Exception as exc:  # noqa: BLE001
            out.append(StepResult(i, title, "ERROR", plan.plan_id, f"apply: {exc}"))
            stopped = f"stopped after step {i}"
            continue
        out.append(StepResult(i, title, "APPLIED", plan.plan_id, files=files, snapshot=snap))
    return out
