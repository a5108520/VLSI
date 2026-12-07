"""Recipes: saved, re-playable change sets.

A recipe is an ordered list of steps; each step is the semantic operations of one change set (connect, move_instances,
add_port, ...), never a text patch. Replaying it on a NEW version of the original design re-plans every step on the
current snapshot, validates it in a temporary copy like any edit, and applies it only when it validates - so a recipe
made once (a restructuring, a DFT hook-up, ...) can be re-applied each time the original design is delivered again.

Stored as YAML in ``recipes/<name>.yaml`` next to project.yaml (reviewable, versionable)::

    name: hook_dft
    description: scan_mode to every gpc
    variables: {SRC: soc_top.scan_mode}          # ${SRC} in any string of the operations; overridable per run
    steps:
      - title: connect scan_mode
        operations:
          - {operation: connect, source: "${SRC}", destination: soc_top.u_gpu.scan_mode}

Replay results per step: APPLIED, VALIDATED (dry run), ALREADY_DONE (rejected because the result is already there - only
when the engine's reason says so, e.g. "already exists" / "already unconnected"; skipped when ``skip_done``), FAILED
(validation failed), REJECTED (the plan is refused: the reason says what changed in the design), SKIPPED (not run after a
stop). Nothing is guessed: a step that cannot be planned stops the run (or is skipped with ``continue_on_error``).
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


def recipes_dir(project_file: Path) -> Path:
    return Path(project_file).parent / "recipes"


def _path(project_file: Path, name: str) -> Path:
    if not NAME.match(name or ""):
        raise RecipeError("a recipe name uses letters, digits, _ . - (at most 64)")
    return recipes_dir(project_file) / f"{name}.yaml"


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
                          **({"note": str(st["note"])} if st.get("note") else {})})
    used = set().union(*(_vars_in(s["operations"]) for s in out_steps))
    return {"name": name, "description": str(data.get("description") or ""), "variables": {str(k): v for k, v in variables.items()},
            "created": str(data.get("created") or ""), "steps": out_steps, "uses": sorted(used)}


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
    body = {k: r[k] for k in ("name", "description", "created", "variables", "steps") if r[k] or k in ("name", "steps")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# SoC Builder recipe: re-playable semantic change sets (socbuilder recipe run / GUI Recipes)\n"
                 + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    return {**r, "file": p.as_posix()}


def load(project_file: Path, name: str) -> dict[str, Any]:
    p = _path(project_file, name)
    if not p.is_file():
        raise RecipeError(f"no recipe '{name}' ({p})")
    try:
        data = yaml.safe_load(p.read_text("utf-8"))
    except yaml.YAMLError as exc:
        raise RecipeError(f"{p.name}: invalid YAML: {exc}") from None
    return {**validate(data, p.name), "file": p.as_posix()}


def list_recipes(project_file: Path) -> list[dict[str, Any]]:
    d = recipes_dir(project_file)
    out = []
    for p in sorted(d.glob("*.yaml")) if d.is_dir() else []:
        try:
            r = load(project_file, p.stem)
            out.append({"name": r["name"], "description": r["description"], "steps": len(r["steps"]),
                        "created": r["created"], "uses": r["uses"], "file": r["file"]})
        except RecipeError as exc:
            out.append({"name": p.stem, "error": str(exc), "file": p.as_posix()})
    return out


def delete(project_file: Path, name: str) -> None:
    p = _path(project_file, name)
    if not p.is_file():
        raise RecipeError(f"no recipe '{name}'")
    p.unlink()


def from_change_sets(name: str, plans: list[Any], description: str = "") -> dict[str, Any]:
    """A recipe from change sets (oldest first): one step per change set, its operations as they were planned."""
    steps = []
    for pl in plans:
        ops = [o.model_dump(mode="json", exclude_none=True) for o in pl.operations]
        steps.append({"title": describe_ops(ops), "operations": ops, "note": f"from change set {pl.plan_id}"})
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


def run(recipe: dict[str, Any], *, plan_step: Callable[[list[dict[str, Any]]], Any],
        apply_step: Callable[[Any], tuple[list[str], str]] | None, from_step: int = 1, to_step: int | None = None,
        overrides: dict[str, str] | None = None, skip_done: bool = True, continue_on_error: bool = False) -> list[StepResult]:
    """Replay steps ``from_step``..``to_step`` (1-based). ``plan_step(ops)`` plans + validates on the CURRENT design and
    returns the TransformationPlan; ``apply_step(plan)`` applies it and rebuilds (returns files, new snapshot id). Without
    ``apply_step`` (dry run) only the first runnable step is meaningful: later steps would plan on a design that does not
    contain the earlier ones yet, so they are not run (SKIPPED with that reason)."""
    values = {**recipe.get("variables", {}), **(overrides or {})}
    n = len(recipe["steps"])
    last = n if to_step is None else min(to_step, n)
    for i in range(max(1, from_step), last + 1):        # every step that will run has its variables (checked up front)
        _subst(recipe["steps"][i - 1]["operations"], values)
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
            files, snap = apply_step(plan)
        except Exception as exc:  # noqa: BLE001
            out.append(StepResult(i, title, "ERROR", plan.plan_id, f"apply: {exc}"))
            stopped = f"stopped after step {i}"
            continue
        out.append(StepResult(i, title, "APPLIED", plan.plan_id, files=files, snapshot=snap))
    return out
