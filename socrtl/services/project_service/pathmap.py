"""How a file path is written when it is NOT written at its original place: relative, absolute, or ``${VARIABLE}/...``.

Pure functions (nothing here asks the user anything; the GUI / CLI shows ``propose`` and passes the choice to ``render``):

  declared_variables   the variables project.yaml ``env:`` defines, resolved (the environment still wins), as absolute paths
  propose              for one path: the relative form, the absolute form and every ``${VAR}/rest`` form that fits
  render               the text for one choice
  suggest_variable     a name + folder for a new variable when none fits
  add_env_variables    write new variables into project.yaml ``env:`` (a minimal text edit: comments stay)

Only variables declared in project.yaml are offered. The whole shell environment is not: ``HOME`` or ``PATH`` would
"contain" almost every file. The longest (deepest) variable wins, so ``${GPUBASE}/rtl/a.sv`` beats ``${IP_ROOT}/gpu/rtl/a.sv``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .loader import project_env, validate_manifest
from .models import ProjectError, norm_path

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")
_ENV_LINE = re.compile(r"^env:\s*(#.*)?$")
STYLES = ("relative", "absolute", "variable")


def _under(path: Path, root: Path) -> Path | None:
    """``path`` relative to ``root`` when it is inside it (case-insensitive where the file system is), else None."""
    pp, rp = path.parts, root.parts
    if len(pp) < len(rp):
        return None
    if [os.path.normcase(x) for x in pp[:len(rp)]] != [os.path.normcase(x) for x in rp]:
        return None
    return Path(*pp[len(rp):])  # Path() is "." when path == root


def declared_variables(manifest: Path, env: dict[str, str] | None = None) -> dict[str, Path]:
    """The variables of project.yaml ``env:`` as absolute paths (relative values are from the project folder).
    A variable the environment sets keeps the environment's value, as everywhere else."""
    manifest = norm_path(manifest)
    data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    declared = data.get("env") if isinstance(data, dict) else None
    if not isinstance(declared, dict) or not declared:
        return {}
    full = project_env({str(k): str(v) for k, v in declared.items()}, env, str(manifest))
    out: dict[str, Path] = {}
    for name in declared:
        q = Path(full[str(name)])
        out[str(name)] = norm_path(q if q.is_absolute() else manifest.parent / q)
    return out


@dataclass(frozen=True)
class VariableForm:
    variable: str
    text: str  # ${NAME}/rest


@dataclass
class PathProposal:
    path: Path
    relative: str | None  # None: no relative path exists (another drive)
    absolute: str
    variables: list[VariableForm] = field(default_factory=list)  # best (deepest) first

    @property
    def recommended(self) -> str:
        return "variable" if self.variables else "relative" if self.relative is not None else "absolute"


def variable_forms(path: Path, variables: dict[str, Path]) -> list[VariableForm]:
    hits: list[tuple[int, str, str]] = []
    for name, root in variables.items():
        rel = _under(path, root)
        if rel is not None:
            rest = rel.as_posix()
            hits.append((-len(root.parts), name, "${%s}" % name + ("" if rest == "." else "/" + rest)))
    return [VariableForm(n, t) for _, n, t in sorted(hits)]


def propose(path: Path, out_dir: Path, variables: dict[str, Path]) -> PathProposal:
    """The ways to write ``path`` in a file that lives in ``out_dir``."""
    path, out_dir = norm_path(path), norm_path(out_dir)
    try:
        rel: str | None = Path(os.path.relpath(path, out_dir)).as_posix()
    except ValueError:  # another drive: no relative path exists
        rel = None
    return PathProposal(path=path, relative=rel, absolute=path.as_posix(), variables=variable_forms(path, variables))


def render(p: PathProposal, style: str, variable: str | None = None) -> str:
    """The text for one choice. ``style`` is relative | absolute | variable (``variable`` names which one; default the best)."""
    if style == "absolute":
        return p.absolute
    if style == "relative":
        if p.relative is None:
            raise ProjectError(f"{p.path}: no relative path exists from the output folder (another drive); use absolute or a variable")
        return p.relative
    if style == "variable":
        if not p.variables:
            raise ProjectError(f"{p.path}: no variable of project.yaml env: contains this path; add one (suggest_variable) or use relative / absolute")
        if variable is None:
            return p.variables[0].text
        for f in p.variables:
            if f.variable == variable:
                return f.text
        raise ProjectError(f"{p.path}: variable {variable} does not contain this path")
    raise ProjectError(f"unknown path style {style!r}: use one of {', '.join(STYLES)}")


def suggest_variable(paths: list[Path], taken: set[str]) -> tuple[str, Path]:
    """A name and a folder for a new variable that would contain every path: their deepest common folder."""
    if not paths:
        raise ProjectError("no paths to name a variable for")
    ps = [norm_path(p) for p in paths]
    try:
        common = Path(os.path.commonpath([str(p) for p in ps]))
    except ValueError as exc:  # different drives
        raise ProjectError("the files are on different drives: one variable cannot contain them all") from exc
    if any(os.path.normcase(str(common)) == os.path.normcase(str(p)) for p in ps):
        common = common.parent  # the common part is a file itself
    base = re.sub(r"\W", "_", common.name).upper() or "SRC"
    if base[0].isdigit():
        base = "_" + base
    name = base if base.endswith("_ROOT") else base + "_ROOT"
    n, cand = 2, name
    while cand in taken:
        cand, n = f"{name}_{n}", n + 1
    return cand, common


def _value(p: Path, root: Path) -> str:
    """How a variable's folder is written in env: relative to the project folder when inside it, else absolute."""
    p = norm_path(p)
    rel = _under(p, root)
    return (rel.as_posix() if rel is not None else p.as_posix()) or "."


def add_env_variables(manifest: Path, new: dict[str, Path]) -> dict[str, str]:
    """Add ``new`` (name -> folder) to project.yaml ``env:``. A minimal text edit: the rest of the file, comments included,
    is untouched. A variable that already has the same value is skipped; one that has another value is an error (it is
    never overwritten). The result must still be a valid project.yaml and define every variable as asked, or nothing is
    written. An ``env:`` written as a flow mapping (``env: {A: b}``) is not rewritten: ProjectError says what to add.
    Returns the variables that were written (name -> value text)."""
    manifest = norm_path(manifest)
    raw = manifest.read_bytes().decode("utf-8")
    nl = "\r\n" if "\r\n" in raw else "\n"
    data = yaml.safe_load(raw) or {}
    cur = data.get("env") or {}
    root = manifest.parent
    want: dict[str, str] = {}
    for name, folder in new.items():
        if not _NAME.match(name):
            raise ProjectError(f"'{name}' is not a valid variable name (letters, digits, _; not starting with a digit)")
        value = _value(folder, root)
        if name in cur:
            have = Path(str(cur[name]))
            same = norm_path(have if have.is_absolute() else root / have) == norm_path(folder)
            if not same:
                raise ProjectError(f"project.yaml env: already defines {name}: {cur[name]} (not changed); pick another name")
            continue
        want[name] = value
    if not want:
        return {}
    entries = [f"{n}: {json.dumps(v)}" for n, v in want.items()]
    lines = raw.splitlines()
    if "env" in data:
        at = next((i for i, ln in enumerate(lines) if _ENV_LINE.match(ln)), None)
        if at is None:
            raise ProjectError("project.yaml writes env: as a flow mapping: add these there yourself:\n"
                               + "".join(f"  {e}\n" for e in entries))
        last, indent = at, "  "
        for j in range(at + 1, len(lines)):
            ln = lines[j]
            if not ln.strip():
                continue
            if ln[0] not in " \t":
                break
            if last == at:
                indent = ln[:len(ln) - len(ln.lstrip())]
            last = j
        lines[last + 1:last + 1] = [indent + e for e in entries]
    else:
        lines += ["", "env:  # variables for ${NAME} in filelists and paths; added by SoC Builder", *("  " + e for e in entries)]
    text = nl.join(lines) + nl
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProjectError(f"the new env: entries would make project.yaml invalid YAML: {exc}") from exc
    problems = validate_manifest(loaded)
    got = (loaded or {}).get("env") or {}
    if problems or any(str(got.get(n)) != v for n, v in want.items()):
        raise ProjectError("the new env: entries would not give the variables asked for in project.yaml: "
                           + "; ".join(problems or [f"{n} would not read back as {v}" for n, v in want.items()]))
    manifest.write_bytes(text.encode("utf-8"))
    return want