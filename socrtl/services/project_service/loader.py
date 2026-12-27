"""Load, validate (JSON Schema) and resolve a project manifest."""

from __future__ import annotations

import hashlib
import os
import json
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from socrtl.model.schema.enums import Language, SourceOrigin

from .filelist import _expand, parse_filelist
from .models import MissingSourcesError, ProjectError, ResolvedProject, ResolvedSource, exist_many, norm_path

_ORIGIN = {
    "direct": SourceOrigin.DIRECT_SOURCE,
    "generated": SourceOrigin.GENERATED_SOURCE,
    "vendor": SourceOrigin.VENDOR_SOURCE,
}


def _ip_manifest(p: Path) -> tuple[Path, str]:
    f = p if p.is_file() else next((p / n for n in ("ip.yaml", "ip.yml") if (p / n).is_file()), None)
    if f is None:
        raise ProjectError(f"IP manifest not found: {p}")
    return f, hashlib.sha256(f.read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def project_schema() -> dict[str, Any]:
    text = resources.files("socrtl.schemas").joinpath("project.schema.json").read_text("utf-8")
    return json.loads(text)


def validate_manifest(data: Any) -> list[str]:
    """Return human-readable schema violations (empty list == valid)."""
    v = Draft202012Validator(project_schema())
    errs = sorted(v.iter_errors(data), key=lambda e: list(map(str, e.absolute_path)))
    return [
        f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errs
    ]


def project_env(declared: dict[str, str], env: dict[str, str] | None, where: str) -> dict[str, str]:
    """The variables for ``$VAR`` / ``${VAR}`` / ``$(VAR)``: the environment, plus the project's ``env:`` defaults for
    the ones it does not set (a value may use variables defined before it or in the environment)."""
    out = dict(os.environ) if env is None else dict(env)
    for name, value in declared.items():
        if name not in out:
            out[name] = _expand(str(value), f"{where}: env.{name}", out)
    return out


def load_project(manifest_path: str | Path, env: dict[str, str] | None = None) -> ResolvedProject:
    mpath = norm_path(manifest_path)
    if not mpath.is_file():
        raise ProjectError(f"project manifest not found: {mpath}")
    raw = mpath.read_bytes()
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ProjectError(f"{mpath}: invalid YAML: {exc}") from exc

    problems = validate_manifest(data)
    if problems:
        raise ProjectError(f"{mpath}: manifest failed schema validation:\n  - " + "\n  - ".join(problems))

    root = mpath.parent
    env = project_env(data.get("env") or {}, env, str(mpath))
    sources: list[ResolvedSource] = []
    include_dirs: list[Path] = []
    defines: dict[str, str | None] = {}
    missing: list[str] = []
    seen: dict[Path, Language] = {}
    lib_dirs: list[Path] = []
    lib_files: list[Path] = []
    lib_exts: list[str] = []
    notes: list[str] = []

    def rpath(p: str) -> Path:
        q = Path(_expand(p, str(mpath), env))
        return norm_path(q if q.is_absolute() else root / q)

    bb = data.get("blackbox") or {}
    skip_missing = {rpath(f) for f in bb.get("missing_files", [])}
    skipped: list[Path] = []

    for group in data["sources"]:
        lang = Language(group["language"])
        library = group.get("library", "work")
        origin = _ORIGIN[group.get("origin", "direct")]
        paths: list[Path] = [rpath(f) for f in group.get("files", [])]
        if "filelist" in group:
            fl = parse_filelist(rpath(group["filelist"]), root, env)
            paths.extend(fl.files)
            include_dirs.extend(fl.include_dirs)
            defines.update(fl.defines)
            lib_dirs.extend(fl.library_dirs)
            lib_files.extend(fl.library_files)
            lib_exts.extend(fl.library_exts)
            notes.extend(fl.notes)
            file_libs = fl.file_libs
        else:
            file_libs = {}
        exists = exist_many([p for p in paths if p not in seen])   # in parallel (a share is slow per file)
        for p in paths:
            if p in seen:
                if seen[p] != lang:
                    raise ProjectError(f"{p} is listed with two languages ({seen[p]} and {lang})")
                continue  # duplicate listing: keep the first occurrence (order matters)
            if not exists.get(p, False):
                if p in skip_missing:
                    if p not in skipped:
                        skipped.append(p)
                        notes.append(f"skipped missing file (blackbox.missing_files): {p}")
                else:
                    missing.append(str(p))
                continue
            seen[p] = lang
            sources.append(ResolvedSource(path=p, language=lang, library=file_libs.get(p, library), origin=origin))

    if not sources and not missing:
        raise ProjectError(f"{mpath}: the project has no source files (is the filelist empty?)")
    if missing:
        raise MissingSourcesError(missing)

    lib_dirs.extend(rpath(d) for d in data.get("library_dirs", []))
    lib_files.extend(rpath(f) for f in data.get("library_files", []))
    lib_exts.extend(e if e.startswith(".") else f".{e}" for e in data.get("library_exts", []))
    bad_lib = [str(d) for d in lib_dirs if not d.is_dir()] + [str(f) for f in lib_files if not f.is_file()]
    if bad_lib:
        raise ProjectError("library directories/files not found (-y / -v):\n  - " + "\n  - ".join(bad_lib))
    include_dirs.extend(rpath(d) for d in data.get("include_dirs", []))
    bad_inc = [str(d) for d in include_dirs if not d.is_dir()]
    if bad_inc:
        raise ProjectError("include directories not found:\n  - " + "\n  - ".join(bad_inc))

    # Manifest defines override filelist defines (explicit config wins).
    for k, v in data.get("defines", {}).items():
        defines[k] = v if v != "" else None

    vhdl_libs = {
        lib: tuple(rpath(f) for f in files)
        for lib, files in data.get("vhdl", {}).get("libraries", {}).items()
    }

    deduped_inc = tuple(dict.fromkeys(include_dirs))
    return ResolvedProject(
        name=data["project"]["name"],
        top=data["project"]["top"],
        root_dir=root,
        manifest_path=mpath,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
        sources=tuple(sources),
        include_dirs=deduped_inc,
        defines=defines,
        parameters=dict(data.get("parameters", {})),
        compiler=dict(data.get("compiler", {})),
        vhdl_libraries=vhdl_libs,
        interfaces=tuple(data.get("interfaces", [])),
        ip_manifests=tuple(_ip_manifest(rpath(m)) for m in data.get("ip", {}).get("manifests", [])),
        ip_catalogs=tuple(rpath(c) for c in data.get("ip", {}).get("catalogs", [])),
        library_dirs=tuple(dict.fromkeys(lib_dirs)),
        library_files=tuple(dict.fromkeys(lib_files)),
        library_exts=tuple(dict.fromkeys(lib_exts)),
        notes=tuple(notes),
        blackbox_modules=tuple(dict.fromkeys(bb.get("modules", []))),
        skipped_files=tuple(skipped),
        keep_sources=bool((data.get("review") or {}).get("keep_sources", False)),
        reports_dir=rpath(data["review"]["reports_dir"]) if (data.get("review") or {}).get("reports_dir") else None,
        trace=dict(data.get("trace") or {}),
        compat=dict(data.get("compat") or {}),
        waiver_files=tuple(rpath(w) for w in data.get("waivers", [])),
        recipe_files=tuple({"file": rpath(r if isinstance(r, str) else r["file"]).as_posix(),
                            "apply": "ask" if isinstance(r, str) else r.get("apply", "ask")} for r in data.get("recipes", [])),
        checks=dict(data.get("checks") or {}),
    )

def manifest_env(project) -> dict[str, str]:
    """The variables ``load_project`` used for ``project``: the environment plus the ``env:`` defaults of its project.yaml
    (the environment wins). For code that re-reads the filelists (the build graph): with only ``os.environ`` a ``$VAR``
    defined under ``env:`` was reported as not set."""
    import yaml as _yaml
    from pathlib import Path as _Path

    mp = getattr(project, "manifest_path", None)
    declared: dict = {}
    if mp is not None:
        try:
            data = _yaml.safe_load(_Path(mp).read_bytes()) or {}
            declared = data.get("env") or {} if isinstance(data, dict) else {}
        except (OSError, _yaml.YAMLError):
            declared = {}
    return project_env(declared if isinstance(declared, dict) else {}, None, str(mp))

