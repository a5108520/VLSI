"""REST endpoints of Spec Studio (spec/<ip>/ next to project.yaml)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from socrtl.services.spec_export import export_spec
from socrtl.services.spec_service import SpecError, check_spec, new_spec, refresh_spec

NAME = r"^[A-Za-z0-9_-]+$"     # a folder name under spec/: never a path


class SpecIn(BaseModel):
    ip: str = Field(pattern=NAME)
    instance: str | None = None                  # spec new: the instance to describe (None = the top)
    schematic: dict[str, Any] | None = None      # spec export: the laid-out schematic the GUI is showing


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

    @app.post("/api/spec/new", tags=["spec"])
    def spec_new(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"folder": new_spec(m, root, b.ip, b.instance).as_posix()})

    @app.post("/api/spec/check", tags=["spec"])
    def spec_check(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"problems": check_spec(m, root, b.ip)})

    @app.post("/api/spec/refresh", tags=["spec"])
    def spec_refresh(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"changes": refresh_spec(m, root, b.ip)})

    @app.post("/api/spec/export", tags=["spec"])
    def spec_export(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"written": str(export_spec(m, root, b.ip, schematic=b.schematic))})