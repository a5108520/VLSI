"""REST endpoints of Spec Studio (spec/<ip>/ next to project.yaml)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from socrtl.services import ecr_service as ECR
from socrtl.services import spec_regmap as REGMAP
from socrtl.services import spec_reuse as REUSE
from socrtl.services.spec_draft import dump, is_draft
from socrtl.services.trace_service import author
from socrtl.services.spec_interfaces import rtl_buses
from socrtl.services.spec_context import find_interfaces
from socrtl.services.spec_shells import write_shells
from socrtl.services.spec_external import copy_in, render_external, spec_folder
from socrtl.services.spec_import import import_spec
from socrtl.services.spec_ip import ip_block
from socrtl.services.spec_registers import suggest_registers
from socrtl.services.spec_export import export_spec, preview_section, render_spec
from socrtl.services.spec_service import SpecError, add_block_notes, add_section, check_spec, new_spec, refresh_spec, remove_section, rtl_params, rtl_pins, sections_of, spec_signals

NAME = r"^[A-Za-z0-9_-]+$"     # a folder name under spec/: never a path
OWNER = r"^(ecr/)?[A-Za-z0-9_-]+$"   # a spec, or the folder of an ECR (pictures and preview)
SpecName = re.compile(NAME)


class SpecIn(BaseModel):
    ip: str = Field(pattern=NAME)
    instance: str | None = None                  # spec new: the instance to describe (None = the top)
    schematic: dict[str, Any] | None = None      # spec export: the laid-out schematic the GUI is showing
    draft: bool = False                          # spec new: a new design with no RTL
    strict: bool = False                         # spec check: the sign-off checks too


class CopyIn(BaseModel):
    path: str
    ip: str = Field(pattern=NAME)


def local(request: Request) -> None:
    """Folders outside the project are for clients on this machine only."""
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "folders outside the project can be read on this machine only")


class ExternalSaveIn(BaseModel):
    path: str
    id: str = Field(pattern=NAME)
    text: str
    version: str


class FindIn(BaseModel):
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    interfaces: list[dict[str, Any]] = Field(default_factory=list)
    connections: list[dict[str, Any]] = Field(default_factory=list)


class EcrRef(BaseModel):
    id: str = Field(pattern=NAME)


class EcrNewIn(EcrRef):
    title: str = ""


class EcrSaveIn(EcrRef):
    data: dict[str, Any]
    rationale: str
    version: str


class EcrCloneIn(EcrRef):
    source: str


class CopyItemIn(BaseModel):
    kind: str
    name: str
    id: str
    to: str = Field(pattern=OWNER)


class RegImportIn(BaseModel):
    name: str
    text: str = Field(max_length=5_000_000)


class ShellsIn(BaseModel):
    ip: str = Field(pattern=NAME)
    vhdl: bool = False


class SectionIn(BaseModel):
    ip: str = Field(pattern=NAME)
    id: str = Field(pattern=NAME)
    text: str
    version: str                                 # of the text that was opened: a changed file is not overwritten


class SectionRef(BaseModel):
    ip: str = Field(pattern=NAME)
    id: str = Field(pattern=NAME)
    title: str = ""


class ListsIn(BaseModel):
    ip: str = Field(pattern=NAME)
    ports: list[dict[str, Any]]
    blocks: list[dict[str, Any]]
    connections: list[dict[str, Any]]
    interfaces: list[dict[str, Any]] = Field(default_factory=list)
    parameters: list[dict[str, Any]] = Field(default_factory=list)
    outer: list[dict[str, Any]] = Field(default_factory=list)
    outer_links: list[dict[str, Any]] = Field(default_factory=list)
    version: str                                 # of spec.yaml as it was opened


LISTS = ("ports", "blocks", "connections", "parameters", "interfaces", "outer", "outer_links")


def _draft_file(root: Path, ip: str) -> tuple[Path, dict[str, Any], str]:
    if not SpecName.fullmatch(ip) or not is_draft(root, ip):
        raise SpecError("tables edit a draft spec only: the ports and blocks of other specs come from the RTL")
    path = root / "spec" / ip / "spec.yaml"
    text, version = _read(path)
    return path, yaml.safe_load(text), version


class TextIn(BaseModel):
    ip: str = Field(pattern=OWNER)
    id: str = Field(pattern=NAME)
    text: str


class ImageIn(BaseModel):
    ip: str = Field(pattern=OWNER)
    name: str = Field(pattern=r"^[A-Za-z0-9_-]+\.(png|jpg|jpeg|gif|svg)$")
    data: str = Field(max_length=7_000_000)      # base64


def _read(path: Path) -> tuple[str, str]:
    """(text, version) of a section file; a missing file is empty."""
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class _Lazy:
    """The design, loaded only when a route reads it: listing, text and draft routes never load it."""

    def __init__(self, load: Callable[[], Any]) -> None:
        self._load, self._model = load, None

    def __getattr__(self, name: str) -> Any:
        if self._model is None:
            self._model = self._load()
        return getattr(self._model, name)


def register(app: FastAPI, model_of: Callable[[], Any], lock: Any, catalog_of: Callable[[], Any] | None = None,
             root_of: Callable[[], Any] | None = None, changes_of: Callable[[], Path] | None = None,
             tables_of: Callable[[tuple[str, ...]], Any] | None = None) -> None:
    """``model_of``: the current design model; ``lock``: the app's write lock."""

    def project_root() -> Path:
        found = root_of() if root_of else None   # None: the design is loaded already, or no light record
        return Path(found if found else model_of().project.root_dir)

    def run(action: Callable[[Any, Path], dict[str, Any]]) -> dict[str, Any]:
        with lock:
            model = _Lazy(model_of)
            try:
                return action(model, project_root())
            except SpecError as exc:
                raise HTTPException(422, str(exc)) from exc
            except OSError as exc:
                raise HTTPException(422, f"cannot write: {exc}") from exc

    def read_files(action: Callable[[Any, Any], dict[str, Any]], needs_root: bool = True) -> dict[str, Any]:
        """For routes that only read spec files: no write lock, so a long edit does not stall them."""
        found = root_of() if root_of else None
        if needs_root and not found:   # the root comes from the design: load it under the lock
            return run(action)
        try:
            return action(None, Path(found) if found else None)
        except SpecError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(422, f"cannot read: {exc}") from exc

    @app.get("/api/spec", tags=["spec"])
    def spec_list() -> dict[str, Any]:
        """The specs of the project (folders of spec/ that have a spec.yaml)."""
        def read(_m: Any, root: Path) -> dict[str, Any]:
            folder = root / "spec"
            names = sorted(p.parent.name for p in folder.glob("*/spec.yaml")) if folder.is_dir() else []
            details, drafts = [], []
            for n in names:
                path = folder / n / "spec.yaml"
                try:
                    data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
                    if data.get("draft"):
                        drafts.append(n)
                    kind = ("Copy of design (editable)" if data.get("imported_from") else "Blank draft (no RTL yet)") if data.get("draft") else "Follows the RTL"
                    about = str(data.get("imported_from") or data.get("instance") or data.get("module") or "")
                except (OSError, yaml.YAMLError, AttributeError):
                    kind, about = "cannot be read", ""
                details.append({"name": n, "kind": kind, "about": about, "modified": int(path.stat().st_mtime)})
            return {"details": details, "folder": folder.as_posix(), "specs": names,
                    "drafts": drafts}
        return read_files(read)

    @app.get("/api/spec/for", tags=["spec"])
    def spec_for(instance: str = "") -> dict[str, Any]:
        """The specs that describe one instance (empty = the top)."""
        def find(m: Any, root: Path) -> dict[str, Any]:
            wanted, out = instance, []
            for f in sorted((root / "spec").glob("*/spec.yaml")):
                try:
                    data = yaml.safe_load(f.read_text(encoding="utf-8-sig")) or {}
                except (OSError, yaml.YAMLError):
                    continue
                if not data.get("draft") and not data.get("instance") or not wanted:
                    wanted = wanted or m.project.top   # only these cases need the design
                if (data.get("instance") or (None if data.get("draft") else wanted)) == wanted:
                    out.append(f.parent.name)
            return {"specs": out}
        return run(find)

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
            for s in sections_of(root, ip):
                text, version = _read(section_path(root, ip, s["id"]))
                out.append({"id": s["id"], "title": s.get("title") or s["id"], "type": s["type"], "text": text,
                            "version": version})
            return {"sections": out}
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        return read_files(read)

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

    @app.get("/api/spec/lists", tags=["spec"])
    def spec_lists(ip: str) -> dict[str, Any]:
        """The typed ports, blocks and connections of a draft spec."""
        def read(_m: Any, root: Path) -> dict[str, Any]:
            _path, data, version = _draft_file(root, ip)
            return {**{k: data.get(k) or [] for k in LISTS}, "version": version}
        return read_files(read)

    @app.post("/api/spec/lists", tags=["spec"])
    def spec_lists_save(b: ListsIn) -> dict[str, Any]:
        def save(_m: Any, root: Path) -> dict[str, Any]:
            path, data, version = _draft_file(root, b.ip)
            if version != b.version:
                raise SpecError("spec.yaml changed on disk since you opened it: reopen the tables")
            required = {"ports": ("name",), "blocks": ("name",), "connections": ("from", "to"), "parameters": ("name",), "interfaces": ("name", "protocol", "role"), "outer": ("name",), "outer_links": ("outer",)}
            for key, rows in zip(LISTS, (b.ports, b.blocks, b.connections, b.parameters, b.interfaces, b.outer, b.outer_links)):
                for n, row in enumerate(rows, 1):
                    if any(not str(row.get(c) or "").strip() for c in required[key]):
                        raise SpecError(f"{key} row {n}: {' and '.join(required[key])} must be filled")
                data[key] = rows
            path.write_text(dump(data), encoding="utf-8")
            add_block_notes(root, b.ip, b.blocks)
            return {"version": _read(path)[1]}
        return run(save)

    @app.get("/api/spec/rtl-modules", tags=["spec"])
    def spec_rtl_modules() -> dict[str, Any]:
        """The modules of the compiled design that a draft block can use."""
        return run(lambda m, _root: {"modules": sorted({i.definition_name for i in m.instances})})

    @app.get("/api/spec/rtl-pins", tags=["spec"])
    def spec_rtl_pins(module: str) -> dict[str, Any]:
        """The pins of one module, as elaborated in its first instance."""
        return run(lambda m, _root: {"pins": rtl_pins(m, module), "bus": rtl_buses(m, module),
                                  "params": rtl_params(m, module)})

    @app.post("/api/spec/preview-section", tags=["spec"])
    def spec_preview_section(b: TextIn) -> dict[str, Any]:
        def show(_m: Any, root: Path) -> dict[str, Any]:
            if not b.ip.startswith("ecr/"):
                section_path(root, b.ip, b.id)
            return {"html": preview_section(root, b.ip, b.id, b.text)}
        return read_files(show)

    @app.post("/api/spec/image", tags=["spec"])
    def spec_image(b: ImageIn) -> dict[str, Any]:
        """A figure for the text, kept in spec/<ip>/images/. An existing file is not overwritten."""
        def save(_m: Any, root: Path) -> dict[str, Any]:
            folder = root / "spec" / b.ip
            if not (folder / ("ecr.yaml" if b.ip.startswith("ecr/") else "spec.yaml")).is_file():
                raise SpecError(f"no spec '{b.ip}'")
            try:
                raw = base64.b64decode(b.data, validate=True)
            except binascii.Error as exc:
                raise SpecError("the picture could not be read") from exc
            stem, ext = b.name.rsplit(".", 1)
            path, n = folder / "images" / b.name, 2
            while path.exists() and path.read_bytes() != raw:
                path, n = folder / "images" / f"{stem}_{n}.{ext}", n + 1
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(raw)
            return {"path": f"images/{path.name}"}
        return run(save)

    @app.get("/api/spec/preview", tags=["spec"])
    def spec_preview(ip: str) -> dict[str, Any]:
        """The page as it would be exported; nothing is written."""
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        found = root_of() if root_of else None
        if found and is_draft(Path(found), ip):   # a draft needs neither the design nor the write lock
            return read_files(lambda _m, root: {"html": render_spec(None, root, ip)})
        return run(lambda m, root: {"html": render_spec(None if is_draft(root, ip) else m, root, ip)})

    @app.post("/api/spec/new", tags=["spec"])
    def spec_new(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"folder": new_spec(None if b.draft else m, root, b.ip, b.instance).as_posix()})

    @app.post("/api/spec/import", tags=["spec"])
    def spec_import_design(b: SpecIn) -> dict[str, Any]:
        """A draft spec copied from an instance of the design: ports, sub-blocks and their wiring."""
        def action(m: Any, root: Path) -> dict[str, Any]:
            folder, notes = import_spec(m, root, b.ip, b.instance)
            return {"folder": folder.as_posix(), "notes": notes}
        return run(action)

    @app.get("/api/spec/signals", tags=["spec"])
    def spec_signal_list(ip: str) -> dict[str, Any]:
        """Ports and sub-block pins, to pick from in the timing editor."""
        if ip.startswith("ecr/"):   # those of the specs the ECR names
            def read(_m: Any, root: Path) -> dict[str, Any]:
                try:
                    names = {x.lower() for x in [ECR.open_ecr(root, ip[4:])["data"].get("ips") or []][0]}
                except (ECR.EcrError, TypeError, AttributeError) as exc:
                    raise HTTPException(422, str(exc)) from exc
                specs = [p.parent.name for p in sorted((root / "spec").glob("*/spec.yaml")) if p.parent.name.lower() in names]
                return {"signals": [x for n in specs for x in spec_signals(None, root, n)]}
            return read_files(read)
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        return run(lambda m, root: {"signals": spec_signals(None if is_draft(root, ip) else m, root, ip)})

    @app.get("/api/spec/registers", tags=["spec"])
    def spec_register_suggestions(ip: str) -> dict[str, Any]:
        """Registers found in the address decode of the RTL; nothing is written."""
        if not SpecName.fullmatch(ip):
            raise HTTPException(422, "not a spec name")
        def action(m: Any, root: Path) -> dict[str, Any]:
            part = tables_of(("instances", "files")) if tables_of else None   # None: the design is loaded already
            path = root / "spec" / ip / "spec.yaml"
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
            where = data.get("instance") or str(data.get("imported_from") or "").split(" ")[0]
            if not where:
                raise SpecError("this spec has no RTL to read registers from")
            return {"registers": suggest_registers(part or m, where)}
        return run(action)

    @app.get("/api/spec/ip-blocks", tags=["spec"])
    def spec_ip_blocks() -> dict[str, Any]:
        """The IPs of the catalog as ready-made draft blocks (newest version first)."""
        return {"blocks": [ip_block(x) for x in catalog_of().list()] if catalog_of else []}

    @app.get("/api/spec/external", tags=["spec"])
    def spec_external_view(path: str, request: Request) -> dict[str, Any]:
        """A spec from another folder, read only (clients on this machine)."""
        local(request)
        return read_files(lambda _m, _root: {"html": render_external(path), "folder": spec_folder(path).as_posix()}, needs_root=False)

    @app.get("/api/spec/external/sections", tags=["spec"])
    def spec_external_sections(path: str, request: Request) -> dict[str, Any]:
        """The section files of a spec in another folder, to edit the original."""
        local(request)
        def read(_m: Any, _root: Path) -> dict[str, Any]:
            files = sorted((spec_folder(path) / "sections").glob("*.md"))
            return {"sections": [{"id": f.stem, "text": _read(f)[0], "version": _read(f)[1]} for f in files]}
        return read_files(read, needs_root=False)

    @app.post("/api/spec/external/section", tags=["spec"])
    def spec_external_save(b: ExternalSaveIn, request: Request) -> dict[str, Any]:
        local(request)
        def write(_m: Any, _root: Path) -> dict[str, Any]:
            file = spec_folder(b.path) / "sections" / f"{b.id}.md"
            if not file.is_file() or _read(file)[1] != b.version:
                raise SpecError(f"{file.name} changed on disk since you opened it: copy your text, then reopen it")
            file.write_text(b.text, encoding="utf-8")
            return {"version": _read(file)[1]}
        return run(write)

    @app.post("/api/spec/copy-in", tags=["spec"])
    def spec_copy_in(b: CopyIn, request: Request) -> dict[str, Any]:
        local(request)
        return run(lambda _m, root: {"folder": copy_in(b.path, root, b.ip).as_posix()})

    @app.post("/api/spec/find-interfaces", tags=["spec"])
    def spec_find_interfaces(b: FindIn) -> dict[str, Any]:
        """Bus interfaces in the blocks' pins and wiring (as typed, unsaved rows included); nothing is written."""
        return find_interfaces(b.model_dump())

    @app.post("/api/spec/shells", tags=["spec"])
    def spec_shells(b: ShellsIn) -> dict[str, Any]:
        """Empty modules and wiring of a draft, written into a new folder under out/."""
        return run(lambda _m, root: {"written": str(write_shells(root, b.ip, b.vhdl))})

    def ecr_run(action: Callable[[Path], dict[str, Any]], write: bool = False) -> dict[str, Any]:
        def go(_m: Any, root: Path) -> dict[str, Any]:
            try:
                return action(root)
            except ECR.EcrError as exc:
                raise HTTPException(422, str(exc)) from exc
        return run(go) if write else read_files(go)

    @app.get("/api/spec/ecr", tags=["spec"])
    def ecr_list(ips: str = "") -> dict[str, Any]:
        """The ECRs of spec/ecr/; those naming one of ``ips`` (comma separated) or owned by the user come first."""
        def read(root: Path) -> dict[str, Any]:
            wanted, me = {x.lower() for x in ips.split(",") if x}, author()
            rows = [{**r, "matches": bool(wanted & {x.lower() for x in r.pop("names")}), "mine": r["owner"] == me}
                    for r in ECR.list_ecrs(root)]
            return {"ecrs": sorted(rows, key=lambda r: (not r["matches"], not r["mine"], r["id"]))}
        return ecr_run(read)

    @app.get("/api/spec/ecr/blocks", tags=["spec"])
    def ecr_blocks() -> dict[str, Any]:
        """The modules of the design, to pick as IPs of an ECR (loads the design)."""
        return run(lambda m, _root: {"blocks": sorted({i.definition_name for i in m.instances})})

    @app.get("/api/spec/ecr/open", tags=["spec"])
    def ecr_open(id: str) -> dict[str, Any]:
        return ecr_run(lambda root: ECR.open_ecr(root, id))

    @app.post("/api/spec/ecr/new", tags=["spec"])
    def ecr_new(b: EcrNewIn) -> dict[str, Any]:
        return ecr_run(lambda root: {"id": ECR.new_ecr(root, b.id, b.title).name}, write=True)

    @app.post("/api/spec/ecr/save", tags=["spec"])
    def ecr_save(b: EcrSaveIn) -> dict[str, Any]:
        return ecr_run(lambda root: {"version": ECR.save_ecr(root, b.id, b.data, b.rationale, b.version)}, write=True)

    @app.get("/api/spec/ecr/preview", tags=["spec"])
    def ecr_preview(id: str) -> dict[str, Any]:
        """The review page of the saved files; nothing is written."""
        return ecr_run(lambda root: {"html": ECR.render_ecr(root, id, changes_of() if changes_of else None)})

    @app.post("/api/spec/ecr/export", tags=["spec"])
    def ecr_export(b: EcrRef) -> dict[str, Any]:
        return ecr_run(lambda root: {"written": str(ECR.export_ecr(root, b.id, changes_of() if changes_of else None))}, write=True)

    @app.post("/api/spec/ecr/clone", tags=["spec"])
    def ecr_clone(b: EcrCloneIn, request: Request) -> dict[str, Any]:
        """``source``: an ECR number of this project, or the ecr.yaml / folder of one elsewhere."""
        outside = "/" in b.source or "\\" in b.source
        if outside:
            local(request)

        def copy(root: Path) -> dict[str, Any]:
            source = Path(b.source) if outside else ECR.folder_of(root, b.source)
            return {"id": ECR.clone_ecr(root, source.parent if source.name == "ecr.yaml" else source, b.id)}
        return ecr_run(copy, write=True)

    @app.get("/api/spec/ecr/external", tags=["spec"])
    def ecr_external(path: str, request: Request) -> dict[str, Any]:
        """An ECR kept in another folder, read only."""
        local(request)
        folder = Path(path).parent if Path(path).name.lower() == "ecr.yaml" else Path(path)

        def read(_m: Any, _root: Path) -> dict[str, Any]:
            if folder.parent.name.lower() != "ecr" or folder.parent.parent.name.lower() != "spec":
                raise SpecError("choose the ecr.yaml of a spec/ecr/<number>/ folder")
            try:
                return {"html": ECR.render_ecr(folder.parents[2], folder.name), "folder": folder.as_posix()}
            except ECR.EcrError as exc:
                raise SpecError(str(exc)) from exc
        return read_files(read, needs_root=False)

    def outside_ecr(path: str) -> Path:
        folder = Path(path).parent if Path(path).name.lower() == "ecr.yaml" else Path(path)
        if folder.parent.name.lower() != "ecr" or folder.parent.parent.name.lower() != "spec" or not (folder / "ecr.yaml").is_file():
            raise SpecError("choose the ecr.yaml of a spec/ecr/<number>/ folder")
        return folder

    @app.get("/api/spec/ecr/external/text", tags=["spec"])
    def ecr_external_text(path: str, request: Request) -> dict[str, Any]:
        local(request)

        def read(_m: Any, _root: Path) -> dict[str, Any]:
            text, version = _read(outside_ecr(path) / "rationale.md")
            return {"text": text, "version": version}
        return read_files(read, needs_root=False)

    @app.post("/api/spec/ecr/external/text", tags=["spec"])
    def ecr_external_save(b: ExternalSaveIn, request: Request) -> dict[str, Any]:
        local(request)

        def write(_m: Any, _root: Path) -> dict[str, Any]:
            file = outside_ecr(b.path) / "rationale.md"
            if _read(file)[1] != b.version:
                raise SpecError(f"{file.name} changed on disk since you opened it: copy your text, then reopen it")
            file.write_text(b.text, encoding="utf-8")
            return {"version": _read(file)[1]}
        return run(write)

    @app.get("/api/spec/ecr/overlaps", tags=["spec"])
    def ecr_overlaps(id: str) -> dict[str, Any]:
        return ecr_run(lambda root: {"overlaps": ECR.overlaps(root, id)})

    @app.get("/api/spec/ecr/applied", tags=["spec"])
    def ecr_applied(id: str) -> dict[str, Any]:
        return ecr_run(lambda root: {"applied": ECR.applied_count(root, id, changes_of() if changes_of else None)})

    @app.delete("/api/spec/ecr/{id}", tags=["spec"])
    def ecr_delete(id: str) -> dict[str, Any]:
        return ecr_run(lambda root: {"deleted": ECR.delete_ecr(root, id)}, write=True)

    @app.delete("/api/spec/folder/{ip}", tags=["spec"])
    def spec_delete(ip: str) -> dict[str, Any]:
        return ecr_run(lambda root: {"deleted": ECR.delete_spec(root, ip)}, write=True)

    def reuse_run(action: Callable[[Path], dict[str, Any]], write: bool = False) -> dict[str, Any]:
        def go(root: Path) -> dict[str, Any]:
            try:
                return action(root / "spec")
            except REUSE.ReuseError as exc:
                raise HTTPException(422, str(exc)) from exc
        return ecr_run(go, write)

    @app.get("/api/spec/reuse", tags=["spec"])
    def spec_reuse_items(kind: str, name: str) -> dict[str, Any]:
        """The anchored items of a spec or an ECR."""
        return reuse_run(lambda d: {"items": [{"id": k, "kind": v[0], "title": v[1]} for k, v in REUSE.items(d, kind, name).items()]})

    @app.post("/api/spec/reuse/copy", tags=["spec"])
    def spec_reuse_copy(b: CopyItemIn) -> dict[str, Any]:
        to_kind, to_name = ("ecr", b.to[4:]) if b.to.startswith("ecr/") else ("spec", b.to)
        return reuse_run(lambda d: {"text": REUSE.copy_item(d, b.kind, b.name, b.id, to_kind, to_name)}, write=True)

    @app.post("/api/spec/registers/import", tags=["spec"])
    def spec_register_import(b: RegImportIn) -> dict[str, Any]:
        """A register table (Markdown) from the text of a CSV, IP-XACT or SystemRDL file; nothing is written."""
        try:
            rows = REGMAP.import_rows(b.name, b.text)
        except REGMAP.RegError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"table": REGMAP.table(rows), "count": len(rows)}

    @app.post("/api/spec/check", tags=["spec"])
    def spec_check(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"problems": check_spec(None if is_draft(root, b.ip) else m, root, b.ip, b.strict)})

    @app.post("/api/spec/refresh", tags=["spec"])
    def spec_refresh(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"changes": refresh_spec(m, root, b.ip)})

    @app.post("/api/spec/export", tags=["spec"])
    def spec_export(b: SpecIn) -> dict[str, Any]:
        return run(lambda m, root: {"written": str(export_spec(None if is_draft(root, b.ip) else m, root, b.ip,
                                                           schematic=b.schematic))})