"""A spec kept outside this project: read it, or copy it in. The other folder is never written."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import yaml

from socrtl.services.spec_export import render_spec
from socrtl.services.spec_service import SpecError


def spec_folder(path: str) -> Path:
    """The spec folder named by ``path``: the folder itself or its spec.yaml."""
    p = Path(path).expanduser()
    p = p.parent if p.name.lower() == "spec.yaml" else p
    if not (p / "spec.yaml").is_file():
        raise SpecError(f"no spec.yaml in {p}")
    return p.resolve()


def render_external(path: str) -> str:
    """The page from the spec's own files; diagrams that need its design are not drawn."""
    folder = spec_folder(path)
    if folder.parent.name != "spec":   # the renderer reads <root>/spec/<name>/
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(folder, Path(tmp) / "spec" / "shown")
            return render_spec(None, Path(tmp), "shown")
    return render_spec(None, folder.parent.parent, folder.name)


def copy_in(path: str, root: Path, name: str) -> Path:
    """Copy the spec into ``<root>/spec/<name>/``. An existing spec is refused."""
    folder = spec_folder(path)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise SpecError(f"'{name}': a spec name has letters, digits, _ and - only")
    if name.lower() == "ecr":
        raise SpecError("'ecr' is the folder of the ECRs: choose another name")
    target = root / "spec" / name
    if target.exists() or any(p.name.lower() == name.lower() for p in (root / "spec").glob("*")):
        raise SpecError(f"{target} already exists: nothing written")
    data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise SpecError(f"{folder / 'spec.yaml'} is not a spec")
    shutil.copytree(folder, target)
    return target
