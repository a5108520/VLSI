"""IP manifest: the machine-readable description of one reusable IP (name, version, files,
parameters, ports, logical interfaces, required connections, migration notes).

    ip.yaml
      schema_version: "1.0"
      ip: {name: uart16550, version: 1.2.0, vendor: acme}
      module: uart_top
      files: [rtl/uart_top.sv]
      parameters: [{name: DATA_WIDTH, default: 8, min: 5, max: 9}]
      ports: [{name: clk, direction: input, role: clock}, ...]
      interfaces: [{name: apb, protocol: APB, role: slave, prefix: p}]
      required_connections: [{port: clk, kind: clock}, {port: scan_mode, optional: true, tie: "1'b0"}]
      migrations: [{from_version: "1.x", port_renames: {rx: rxd}}]

The manifest is *declarative metadata*: ``verify`` checks it against the real RTL (compiled with
Slang), so a wrong manifest is reported, not trusted. A JSON Schema is generated from these
models (``socrtl/schemas/ip-manifest.schema.json``).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

IDENT = r"^[A-Za-z_][A-Za-z0-9_$]*$"
VERSION = r"^\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?$"
MANIFEST_NAMES = ("ip.yaml", "ip.yml")


class IPError(Exception):
    """Invalid or unusable IP manifest / catalog request (user error)."""


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IPIdentity(_M):
    name: str = Field(pattern=IDENT)
    version: str = Field(pattern=VERSION)
    vendor: str | None = None
    library: str = "work"
    description: str = ""
    license: str | None = None


class IPParameter(_M):
    name: str = Field(pattern=IDENT)
    type: Literal["int", "string"] = "int"
    default: int | str | None = None
    min: int | None = None
    max: int | None = None
    allowed: list[int | str] | None = None
    description: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> IPParameter:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"parameter {self.name}: min {self.min} > max {self.max}")
        if self.type == "string" and (self.min is not None or self.max is not None):
            raise ValueError(f"parameter {self.name}: min/max only apply to int parameters")
        if self.default is not None and self.type == "int":
            if not isinstance(self.default, int):
                raise ValueError(f"parameter {self.name}: default {self.default!r} is not an int")
            if self.min is not None and self.default < self.min or self.max is not None and self.default > self.max:
                raise ValueError(f"parameter {self.name}: default {self.default} outside [{self.min}, {self.max}]")
        return self


class IPPort(_M):
    name: str = Field(pattern=IDENT)
    direction: Literal["input", "output", "inout"]
    width: int | str = 1  # an int, or a parameter expression such as "DATA_WIDTH"
    role: str | None = None  # clock | reset | interrupt | dft | data | ...
    description: str = ""


class IPInterface(_M):
    """Same vocabulary as a project.yaml ``interfaces`` entry; ``definition`` is implied."""

    name: str = Field(pattern=IDENT)
    kind: Literal["bus", "clock", "reset", "interrupt", "dft"] = "bus"
    protocol: str | None = None
    role: Literal["master", "slave", "source", "sink"] | None = None
    prefix: str | None = None
    ports: dict[str, str] | None = None  # protocol member -> port name
    polarity: Literal["active_low", "active_high"] | None = None

    @model_validator(mode="after")
    def _located(self) -> IPInterface:
        if not self.ports and self.prefix is None:
            raise ValueError(f"interface {self.name}: give `ports` (member -> port) or `prefix` + `protocol`")
        return self


class IPRequirement(_M):
    """How a port must be treated when the IP is instantiated."""

    port: str = Field(pattern=IDENT)
    kind: Literal["clock", "reset", "interrupt", "dft", "data", "signal"] = "signal"
    optional: bool = False
    tie: str | None = Field(default=None, description="Constant to tie an unused optional input to.")
    polarity: Literal["active_low", "active_high"] | None = None
    description: str = ""


class IPMigration(_M):
    """What changes when moving *to this version* from versions matching ``from_version``
    (``1.x``, ``1.2.x``, ``>=1.0.0`` or an exact version). Used by replace_ip / change_ip_version."""

    from_version: str
    port_renames: dict[str, str] = Field(default_factory=dict)
    removed_ports: list[str] = Field(default_factory=list)
    added_ports: list[dict[str, Any]] = Field(default_factory=list)  # {name, required?, tie?}
    parameter_renames: dict[str, str] = Field(default_factory=dict)
    removed_parameters: list[str] = Field(default_factory=list)
    notes: str = ""


class IPManifest(_M):
    schema_version: Literal["1.0"]
    ip: IPIdentity
    module: str = Field(pattern=IDENT, description="Top module of the IP.")
    files: list[str] = Field(min_length=1)
    include_dirs: list[str] = Field(default_factory=list)
    defines: dict[str, str] = Field(default_factory=dict)
    parameters: list[IPParameter] = Field(default_factory=list)
    ports: list[IPPort] = Field(default_factory=list)
    interfaces: list[IPInterface] = Field(default_factory=list)
    required_connections: list[IPRequirement] = Field(default_factory=list)
    migrations: list[IPMigration] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> IPManifest:
        for what, names in (("parameter", [p.name for p in self.parameters]),
                            ("port", [p.name for p in self.ports]),
                            ("interface", [i.name for i in self.interfaces]),
                            ("requirement", [r.port for r in self.required_connections])):
            dup = sorted({n for n in names if names.count(n) > 1})
            if dup:
                raise ValueError(f"duplicate {what} name(s): {', '.join(dup)}")
        if self.ports:
            known = {p.name for p in self.ports}
            for r in self.required_connections:
                if r.port not in known:
                    raise ValueError(f"required_connections: unknown port '{r.port}'")
        return self

    @property
    def key(self) -> str:
        return f"{self.ip.name}@{self.ip.version}"


class LoadedManifest(_M):
    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest: IPManifest
    path: Path
    root: Path
    sha256: str

    def source_files(self) -> list[Path]:
        return [self.root / f for f in self.manifest.files]

    def interface_declarations(self) -> list[dict[str, Any]]:
        """In the shape ``build_interface_groups`` takes as ``manifest_decls``."""
        out = []
        for i in self.manifest.interfaces:
            d: dict[str, Any] = {"definition": self.manifest.module, "name": i.name, "kind": i.kind}
            for k in ("protocol", "role", "prefix", "ports", "polarity"):
                v = getattr(i, k)
                if v is not None:
                    d[k] = v
            out.append(d)
        return out


def ip_manifest_schema() -> dict[str, Any]:
    schema = IPManifest.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://socrtl.dev/schemas/ip-manifest.schema.json"
    schema["title"] = "socrtl IP manifest"
    return json.loads(json.dumps(schema, sort_keys=True))


def _escapes(f: str) -> bool:
    """Absolute (POSIX, Windows or drive-letter) or climbing out of the IP directory: judged the same on every OS."""
    return (f.startswith(("/", "\\")) or PurePosixPath(f).is_absolute() or PureWindowsPath(f).is_absolute()
            or ".." in PurePosixPath(f.replace("\\", "/")).parts)


def load_manifest(path: Path | str, check_files: bool = True) -> LoadedManifest:
    p = Path(path)
    if p.is_dir():
        found = [p / n for n in MANIFEST_NAMES if (p / n).is_file()]
        if not found:
            raise IPError(f"{p}: no ip.yaml in this directory")
        p = found[0]
    if not p.is_file():
        raise IPError(f"IP manifest not found: {p}")
    raw = p.read_bytes()
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise IPError(f"{p}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise IPError(f"{p}: the manifest must be a mapping")
    try:
        m = IPManifest.model_validate(data)
    except ValidationError as exc:
        lines = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise IPError(f"{p}: invalid IP manifest:\n  - " + "\n  - ".join(lines)) from exc
    root = p.parent.resolve()
    for f in [*m.files, *m.include_dirs]:
        if _escapes(f):
            raise IPError(f"{p}: '{f}' must be a relative path inside the IP directory")
    bad = [f for f in m.files if not (root / f).is_file()] if check_files else []
    if bad:
        raise IPError(f"{p}: file(s) listed in the manifest do not exist: {', '.join(bad)}")
    return LoadedManifest(manifest=m, path=p.resolve(), root=root, sha256=hashlib.sha256(raw).hexdigest())


_VER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-(.+))?$")


def version_key(v: str) -> tuple[int, int, int, int, str]:
    """Sortable key; a pre-release sorts below its release (1.0.0-rc1 < 1.0.0)."""
    m = _VER.match(v)
    if not m:
        raise IPError(f"'{v}' is not a version (MAJOR.MINOR.PATCH[-pre])")
    return int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, m[4] or ""


def version_matches(spec: str, version: str) -> bool:
    """``1.2.3`` exact | ``1.x`` / ``1.2.x`` wildcard | ``>=1.0.0`` / ``<2.0.0`` bounds."""
    spec = spec.strip()
    if spec in ("*", "latest"):
        return True
    if spec.startswith((">=", "<=", ">", "<")):
        op = re.match(r"^(>=|<=|>|<)\s*(.+)$", spec)
        assert op
        a, b = version_key(version), version_key(op[2])
        return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op[1]]
    if "x" in spec.lower() or "*" in spec:
        parts = re.split(r"\.", spec)
        vp = version.split("-")[0].split(".")
        return all(p.lower() in ("x", "*") or p == vp[i] for i, p in enumerate(parts) if i < len(vp))
    return spec == version
