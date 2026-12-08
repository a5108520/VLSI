"""IO Studio in a project: where its working state, .io files and IO recipes live (the engine itself,
``socrtl.iostudio``, knows nothing about projects).

* working state: ``io/<module>.iostate.json`` next to project.yaml (a draft - never "validated" by being saved);
* .io files: wherever the user writes them (default ``io/<module>.io``); writing an existing file needs ``overwrite``
  and the diff is shown first;
* IO recipes: ``recipes/io/<name>.yaml`` - the reusable decisions of a session (rulesets, columns, boundaries, instance
  suffixes, user cell values, column fills) re-applied to the current design as a preview; a decision whose port or
  column no longer exists is reported stale, never applied silently.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from socrtl.iostudio import iofile as F
from socrtl.iostudio import rules as R
from socrtl.iostudio import studio as S

NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
# one writer / reader at a time: on Windows replacing a file that another request has open fails (Access denied)
_STATE_LOCK = threading.RLock()


def _replace(tmp: Path, dst: Path) -> None:
    """os.replace, retried briefly: another program (a virus scanner, an indexer) may hold the file for a moment."""
    for i in range(40):
        try:
            tmp.replace(dst)
            return
        except PermissionError:
            if i == 39:
                raise
            time.sleep(0.05)


class IoServiceError(ValueError):
    pass


def io_dir(project_file: Path) -> Path:
    return Path(project_file).parent / "io"


def recipes_dir(project_file: Path) -> Path:
    return Path(project_file).parent / "recipes" / "io"


def _module_name(module: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][\w$]*", module or ""):
        raise IoServiceError(f"bad module name {module!r}")
    return module


def state_path(project_file: Path, module: str) -> Path:
    return io_dir(project_file) / f"{_module_name(module)}.iostate.json"


def save_state(project_file: Path, state: dict[str, Any]) -> Path:
    p = state_path(project_file, state["module"])
    p.parent.mkdir(parents=True, exist_ok=True)
    state = {**state, "saved": _dt.datetime.now().isoformat(timespec="seconds")}
    with _STATE_LOCK:
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        _replace(tmp, p)
    return p


def load_state(project_file: Path, module: str) -> dict[str, Any] | None:
    p = state_path(project_file, module)
    with _STATE_LOCK:
        if not p.is_file():
            return None
        st = json.loads(p.read_text(encoding="utf-8"))
    if st.get("version") != S.STATE_VERSION:
        raise IoServiceError(f"{p.name}: state version {st.get('version')} is not supported (delete it to start over)")
    return st


def delete_state(project_file: Path, module: str) -> bool:
    p = state_path(project_file, module)
    with _STATE_LOCK:
        if p.is_file():
            p.unlink()
            return True
    return False


def list_states(project_file: Path) -> list[dict[str, Any]]:
    out = []
    for p in sorted(io_dir(project_file).glob("*.iostate.json")):
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
            out.append({**S.summary(st), "file": p.name, "saved": st.get("saved"), "snapshot": st.get("snapshot")})
        except Exception as exc:  # noqa: BLE001 - listed with its error
            out.append({"module": p.name.split(".")[0], "file": p.name, "error": str(exc)})
    return out


def resolve_path(project_file: Path, path: str) -> Path:
    """A path relative to the project folder (or absolute)."""
    if not path:
        raise IoServiceError("give a file path")
    p = Path(path)
    return p if p.is_absolute() else Path(project_file).parent / p


def is_inside(project_file: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(Path(project_file).parent.resolve())
        return True
    except ValueError:
        return False


def write_io(project_file: Path, state: dict[str, Any], path: str = "", overwrite: bool = False,
             dry_run: bool = False) -> dict[str, Any]:
    """Export the .io. Returns the diff against what is on disk; refuses to replace a file without ``overwrite``."""
    p = resolve_path(project_file, path or f"io/{state['module']}.io")
    text = S.export_text(state)                                # raises when a cell has no value
    cur = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
    diff = S.export_diff(state, cur)
    res = {"path": p.as_posix(), "exists": cur is not None, "changed": cur != text, "diff": diff, "written": False}
    if dry_run or cur == text:
        return res
    if cur is not None and not overwrite:
        raise IoServiceError(f"{p} exists: review the diff and confirm the overwrite")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")
    res["written"] = True
    return res


def write_handoff(project_file: Path, state: dict[str, Any], fmt: str = "csv", path: str = "") -> Path:
    if fmt not in ("csv", "md"):
        raise IoServiceError("handoff format: csv or md")
    p = resolve_path(project_file, path or f"io/{state['module']}_top_handoff.{fmt}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(S.handoff_csv(state) if fmt == "csv" else S.handoff_markdown(state), encoding="utf-8")
    return p


# ------------------------------------------------------------------------------------------------ IO recipes
def _recipe_path(project_file: Path, name: str) -> Path:
    if not NAME.match(name or ""):
        raise IoServiceError("a recipe name uses letters, digits, _ . - (at most 64)")
    return recipes_dir(project_file) / f"{name}.yaml"


def capture(state: dict[str, Any], name: str, description: str = "") -> dict[str, Any]:
    """The reusable decisions of a session: never RTL facts (ports, widths), which come from the design each time."""
    edits = []
    for r in state["rows"]:
        for col, c in r["cells"].items():
            if c["source"] == "user" and col != "PORT":
                edits.append({"port": r["port"], "column": col, "value": c["value"], **({"reason": c["note"]} if c["note"] else {})})
    return {"name": name, "description": description, "module": state["module"], "kind": "io",
            "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "rulesets": state.get("rulesets", []), "columns": state["columns"],
            "suffixes": {i["path"]: i["suffix"] for i in state["instances"]},
            "real_instances": S._real_bases(state), "structure": S.structure(state),
            "aliases": state.get("aliases") or {},
            "boundaries": state.get("boundaries", {}), "edits": edits,
            "handoff": [{k: h[k] for k in ("INSTANCE_PATH", "PORT", "IO_BOUNDARY", "TOP_ACTION_STATUS",
                                            "DESTINATION_NET", "DESTINATION_HIERARCHY") if k in h}
                        for h in state.get("handoff", []) if h.get("TOP_ACTION_STATUS") != "Pending"]}


def save_recipe(project_file: Path, recipe: dict[str, Any], overwrite: bool = False) -> Path:
    validate_recipe(recipe)
    p = _recipe_path(project_file, recipe["name"])
    if p.exists() and not overwrite:
        raise IoServiceError(f"IO recipe {recipe['name']} exists (overwrite to replace it)")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return p


def validate_recipe(r: Any) -> dict[str, Any]:
    if not isinstance(r, dict) or r.get("kind") != "io":
        raise IoServiceError("not an IO recipe (kind: io)")
    for k, t in (("name", str), ("module", str), ("columns", list), ("edits", list)):
        if not isinstance(r.get(k), t):
            raise IoServiceError(f"IO recipe: '{k}' missing or not a {t.__name__}")
    for e in r["edits"]:
        if not isinstance(e, dict) or not {"port", "column"} <= set(e):
            raise IoServiceError(f"IO recipe edit {e}: needs port, column, value")
    known = {"name", "description", "module", "kind", "created", "rulesets", "columns", "suffixes", "boundaries", "edits",
             "handoff", "structure", "aliases", "real_instances"}
    if r.get("structure") is not None and not isinstance(r["structure"], dict):
        raise IoServiceError("IO recipe: 'structure' is a mapping (mode, levels, module_names)")
    extra = set(r) - known
    if extra:
        raise IoServiceError(f"IO recipe: unknown key(s) {sorted(extra)}")
    return r


def load_recipe(project_file: Path, name_or_path: str) -> dict[str, Any]:
    p = Path(name_or_path)
    if not (p.suffix in (".yaml", ".yml") and (p.is_absolute() or "/" in name_or_path or "\\" in name_or_path)):
        p = _recipe_path(project_file, name_or_path)
    if not p.is_file():
        raise IoServiceError(f"no IO recipe {name_or_path}")
    try:
        return validate_recipe(yaml.safe_load(p.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        raise IoServiceError(f"{p.name}: {exc}") from None


def list_recipes(project_file: Path) -> list[dict[str, Any]]:
    out = []
    for p in sorted(recipes_dir(project_file).glob("*.yaml")):
        try:
            r = validate_recipe(yaml.safe_load(p.read_text(encoding="utf-8")))
            out.append({"name": r["name"], "module": r["module"], "description": r.get("description", ""),
                        "edits": len(r["edits"]), "file": p.name})
        except Exception as exc:  # noqa: BLE001
            out.append({"name": p.stem, "file": p.name, "error": str(exc)})
    return out


def delete_recipe(project_file: Path, name: str) -> bool:
    p = _recipe_path(project_file, name)
    if p.is_file():
        p.unlink()
        return True
    return False


def preview_recipe(model: Any, recipe: dict[str, Any], instances: list[str] | None = None,
                   base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Re-apply a recipe on the current design: returns the would-be state and per decision applied / stale / same."""
    if instances is None:
        instances = list(recipe.get("real_instances") or
                         dict.fromkeys(p.split("@")[0] for p in (recipe.get("suffixes") or {})))
        if not instances:
            instances = [i.path for i in model.instances if i.definition_name == recipe["module"]]
    paths = {i.path for i in model.instances}
    gone = [p for p in instances if p not in paths]
    items: list[dict[str, Any]] = [{"kind": "instance", "status": "stale", "target": p,
                                    "message": f"{p} is not in this design"} for p in gone]
    instances = [p for p in instances if p in paths]
    if not instances:
        instances = [i.path for i in model.instances if i.definition_name == recipe["module"]]
    if not instances:
        raise IoServiceError(f"no instance of {recipe['module']} in this design")
    st = S.clone(base) if base else S.generate(model, instances, recipe.get("rulesets") or None)
    st.setdefault("aliases", {}).update(recipe.get("aliases") or {})
    if recipe.get("structure"):
        try:
            S.set_structure(st, recipe["structure"])
        except S.StudioError as exc:
            items.append({"kind": "structure", "status": "stale", "target": "structure",
                          "message": f"the recipe's structure does not fit this design: {exc}"})
    for p, sfx in (recipe.get("suffixes") or {}).items():
        inst = next((i for i in st["instances"] if i["path"] == p), None)
        if inst and inst["suffix"] != sfx:
            try:
                S.set_suffix(st, p, sfx)
            except S.StudioError as exc:
                items.append({"kind": "suffix", "status": "stale", "target": p, "message": str(exc)})
    # columns: keep the recipe's order; columns of instances that are gone are reported
    sfx_now = {i["suffix"] for i in st["instances"]}
    his_now = set(S.hi_columns(st))
    cols = []
    for c in recipe["columns"]:
        m = re.match(r"^(NET|CONNECT)_(.+)$", c)
        if m and m.group(2) not in sfx_now:
            items.append({"kind": "column", "status": "stale", "target": c, "message": f"column {c}: instance not selected"})
            continue
        if c.startswith(S.HI_COLS) and c not in his_now:
            items.append({"kind": "column", "status": "stale", "target": c,
                          "message": f"column {c}: no repeated level (copy) of the structure gives it"})
            continue
        cols.append(c)
    for c in st["columns"]:
        if c not in cols:
            cols.append(c)
    st["columns"] = cols
    if not recipe.get("structure"):                      # older recipes: boundaries only
        for b, v in (recipe.get("boundaries") or {}).items():
            if b in paths:
                st["boundaries"][b] = v
            else:
                items.append({"kind": "boundary", "status": "stale", "target": b,
                              "message": f"boundary {b} is not in this design"})
        st["structure"] = None
        try:
            S.set_structure(st, S.structure(st))
        except S.StudioError as exc:
            items.append({"kind": "structure", "status": "stale", "target": "structure", "message": str(exc)})
    S.apply_rules(st)
    ports = {r["port"] for r in st["rows"]}
    names = {}
    for r in st["rows"]:
        try:
            names[F.PortSpec.parse(r["port"]).name] = r["port"]
        except F.IoFormatError:
            pass
    for e in recipe["edits"]:
        port, col = e["port"], e["column"]
        tgt = port if port in ports else None
        why = ""
        if tgt is None:
            try:
                nm = F.PortSpec.parse(port).name
            except F.IoFormatError:
                nm = port
            if nm in names:
                why = f"{port} is now {names[nm]} (range changed): check the value"
            items.append({"kind": "edit", "status": "stale", "target": f"{port}.{col}", "value": e.get("value"),
                          "message": why or f"{port} is no longer a port of {recipe['module']}"})
            continue
        if col not in st["columns"]:
            items.append({"kind": "edit", "status": "stale", "target": f"{port}.{col}", "value": e.get("value"),
                          "message": f"no column {col}"})
            continue
        cur = (next(r for r in st["rows"] if r["port"] == port)["cells"].get(col) or {}).get("value")
        if cur == e.get("value"):
            items.append({"kind": "edit", "status": "same", "target": f"{port}.{col}", "value": cur, "message": "already so"})
        S.set_cell(st, port, col, e.get("value"), e.get("reason", "") or f"recipe {recipe['name']}")
        if cur != e.get("value"):
            items.append({"kind": "edit", "status": "applied", "target": f"{port}.{col}", "value": e.get("value"),
                          "was": cur, "message": f"{cur or '(empty)'} -> {e.get('value')}"})
    if any(b.get("kind") in ("repeated", "custom") for b in st["boundaries"].values()) or recipe.get("handoff"):
        pass   # connectivity is an explicit action: the preview does not run it
    st["handoff"] = S._merge_handoff([dict(h) for h in recipe.get("handoff", [])], st.get("handoff", []))
    return {"state": st, "items": items,
            "counts": {k: sum(1 for i in items if i["status"] == k) for k in ("applied", "same", "stale")}}


def ruleset_info(state: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for spec in state.get("rulesets", []):
        try:
            rs = S.load_rulesets({"rulesets": [spec]})[0]
            out.append({"spec": spec, **rs.public(), "rule_list": [
                {"id": r.id, "column": r.column, "when": r.when, "action": r.action, "arg": r.arg, "level": r.level,
                 "reason": r.reason, "requires_review": r.requires_review} for r in rs.rules]})
        except (R.RuleError, OSError) as exc:
            out.append({"spec": spec, "error": str(exc)})
    return out


def available_rulesets() -> list[dict[str, Any]]:
    base = R.builtin_dir()
    out = []
    for p in sorted(list(base.glob("*.yaml")) + list((base / "examples").glob("*.yaml"))):
        rel = p.relative_to(base).as_posix()
        try:
            rs = R.read_ruleset(p)
            out.append({"builtin": rel, **rs.public()})
        except R.RuleError as exc:
            out.append({"builtin": rel, "error": str(exc)})
    return out
