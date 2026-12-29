"""REST endpoints of Spec Studio (spec/<ip>/ next to project.yaml)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from socrtl.services.spec_draft import is_draft
from socrtl.services.spec_export import export_spec, render_spec
from socrtl.services.spec_service import SpecError, add_section, check_spec, new_spec, refresh_spec, remove_section, sections_of

NAME = r"^[A-Za-z0-9_-]+$"     # a folder name under spec/: never a path
SpecName = re.compile(NAME)


class SpecIn(BaseModel):
    ip: str = Field(pattern=NAME)
    instance: str | None = None                  # spec new: the instance to describe (None = the top)
    schematic: dict[str, Any] | None = None      # spec export: the laid-out schematic the GUI is showing
    draft: bool = False                          # spec new: a new design with no RTL


class SectionIn(BaseModel):
    ip: str = Field(pattern=NAME)
    id: str = Field(pattern=NAME)
    text: str
    version: str                                 # of the text that was opened: a changed file is not overwritten


class SectionRef(BaseModel):
    ip: str = Field(pattern=NAME)
    id: str = Field(pattern=NAME)
    title: str = ""


def _read(path: Path) -> tuple[str, str]:
    """(text, version) of a section file; a missing file is empty."""
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def register(app: FastAPI, model_of: Callable[[], Any], lock: Any) -> None:
    """``model_of``: the current design model; ``lock``: the app's write lock."""

    def run(action: Callable[[Any, Path], dict[str, Any]]) -> dict[str, Any]:
        with lock:
            model = model_of()
            try:
                return action(model, Path(model.project.root_dir))
            except SpecError as exc:
                raise HTTPException(422, str(exc)) from exc
            except OSError as exc:
                raise HTTPException(422, f"cannot write: {exc}") from exc

    @app.get("/api/spec", tags=["spec"])
    def spec_list() -> dict[str, Any]:
        """The specs of the project (folders of spec/ that have a spec.yaml)."""
        folder = Path(model_of().project.root_dir) / "spec"
        names = sorted(p.parent.name for p in folder.glob("*/spec.yaml")) if folder.is_dir() else []
        return {"folder": folder.as_posix(), "specs": names}

    def section_path(root: Path, ip: str, sid: str) -> Path:
        if not (root / "spec" / ip / "spec.yaml").is_file():
            raise SpecError(f"no spec '{ip}'")
        if sid not in {s["id"] for s in sections_of(root, ip)}:
            raise SpecError(f"no section '{sid}' in the template")
        return root / "spec" / ip / "sections" / f"{sid}.md"

    @app.get("/api/spec/sections", tags=["spec"])
    def spec_sections(ip: str) -> dict[str, Any]:
        """The sections of the template with the text and version of each file of spec/<ip>/."""
        def read(_m: Any, root: Path) -> dict[str, Any]:
            out = []
            for s in sections_of(root, SpecIn(ip=ip).ip):
                text, version = _read(section_path(root, SpecIn(ip=ip).ip, s["id"]))
                out.append({"id": s["id"], "title": s.get("title") or s["id"], "type": s["type"], "text": text,
                            "version": version})
            return {"sections": out}
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        return run(read)

    @app.post("/api/spec/section", tags=["spec"])
    def spec_save(b: SectionIn) -> dict[str, Any]:
        def save(_m: Any, root: Path) -> dict[str, Any]:
            path = section_path(root, b.ip, b.id)
            if _read(path)[1] != b.version:
                raise SpecError(f"{path.name} changed on disk since you opened it: copy your text, then reopen the section")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(b.text, encoding="utf-8")
            return {"version": _read(path)[1]}
        return run(save)

    @app.post("/api/spec/section/add", tags=["spec"])
    def spec_add(b: SectionRef) -> dict[str, Any]:
        return run(lambda _m, root: add_section(root, b.ip, b.id, b.title) or {"ok": True})

    @app.post("/api/spec/section/remove", tags=["spec"])
    def spec_remove(b: SectionRef) -> dict[str, Any]:
        return run(lambda _m, root: remove_section(root, b.ip, b.id) or {"ok": True})

    @app.get("/api/spec/preview", tags=["spec"])
    def spec_preview(ip: str) -> dict[str, Any]:
        """The page as it would be exported; nothing is written."""
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        return run(lambda m, root: {"html": render_spec(None if is_draft(root, ip) else m, root, ip)})

    @app.post("/api/spec/new", tags=["spec"])
    def spec_new(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"folder": new_spec(None if b.draft else m, root, b.ip, b.instance).as_posix()})

    @app.post("/api/spec/check", tags=["spec"])
    def spec_check(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"problems": check_spec(None if is_draft(root, b.ip) else m, root, b.ip)})

    @app.post("/api/spec/refresh", tags=["spec"])
    def spec_refresh(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"changes": refresh_spec(m, root, b.ip)})

    @app.post("/api/spec/export", tags=["spec"])
    def spec_export(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"written": str(export_spec(None if is_draft(root, b.ip) else m, root, b.ip,
                                                           schematic=b.schematic))})