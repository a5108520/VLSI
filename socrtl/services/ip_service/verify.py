"""Check an IP manifest against the IP's real RTL.

The IP's files are compiled with the same Slang frontend as any design (top = the manifest's
module, in a throwaway in-memory store); the declared ports, parameters, interfaces and required
connections are then compared with what the compiler found. Nothing in the manifest is trusted.

    IPV001 the IP does not compile
    IPV002 declared port missing in the RTL / RTL port not declared
    IPV003 declared direction or width differs from the RTL
    IPV004 declared parameter missing in the RTL / default differs
    IPV005 interface declaration cannot be applied to the RTL ports
    IPV006 required connection names a port that does not exist (or an output port)
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel
from socrtl.model.schema.enums import Language, SourceOrigin
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.interface_service import build_interface_groups
from socrtl.services.project_service import ResolvedProject, ResolvedSource

from .manifest import LoadedManifest


@dataclass(frozen=True)
class IPIssue:
    code: str
    severity: str  # error | warning
    message: str


def compile_ip(lm: LoadedManifest) -> DesignModel:
    m = lm.manifest
    project = ResolvedProject(
        name=f"ip:{m.ip.name}", top=m.module, root_dir=lm.root, manifest_path=lm.path,
        manifest_sha256=hashlib.sha256(lm.path.read_bytes()).hexdigest(),
        sources=tuple(ResolvedSource(path=(lm.root / f).resolve(), language=Language.SYSTEMVERILOG,
                                     library=m.ip.library, origin=SourceOrigin.DIRECT_SOURCE) for f in m.files),
        include_dirs=tuple((lm.root / d).resolve() for d in m.include_dirs),
        defines={k: (v or None) for k, v in m.defines.items()})
    with SnapshotStore(":memory:") as store:
        return CompilationManager(store).compile_project(project).model


def verify_manifest(lm: LoadedManifest, model: DesignModel | None = None) -> list[IPIssue]:
    m = lm.manifest
    model = model or compile_ip(lm)
    if model.compilation.status.value != "ok":
        errs = [d.message for d in model.diagnostics if d.severity.value == "error"][:3]
        return [IPIssue("IPV001", "error", f"{m.key} does not compile: {'; '.join(errs) or model.compilation.status.value}")]
    d = next((x for x in model.definitions if x.name == m.module), None)
    if d is None:  # pragma: no cover - top=module makes this a compile error already
        return [IPIssue("IPV001", "error", f"module '{m.module}' not found in the IP files")]
    issues: list[IPIssue] = []
    ports = {p.name: p for p in model.ports if p.definition_id == d.id}
    if m.ports:
        declared = {p.name: p for p in m.ports}
        for n in sorted(declared.keys() - ports.keys()):
            issues.append(IPIssue("IPV002", "error", f"declared port '{n}' does not exist in module {m.module}"))
        for n in sorted(ports.keys() - declared.keys()):
            issues.append(IPIssue("IPV002", "warning", f"RTL port '{n}' of {m.module} is not declared in the manifest"))
        for n in sorted(declared.keys() & ports.keys()):
            a, b = declared[n], ports[n]
            if a.direction != b.direction.value:
                issues.append(IPIssue("IPV003", "error", f"port '{n}' is declared {a.direction} but is {b.direction.value} in the RTL"))
            if isinstance(a.width, int) and b.width is not None and a.width != b.width:
                issues.append(IPIssue("IPV003", "error", f"port '{n}' is declared {a.width} bit(s) but is {b.width} in the RTL"))
    params = {p.name: p for p in model.parameters if p.definition_id == d.id and not p.is_local}
    for p in m.parameters:
        rtl = params.get(p.name)
        if rtl is None:
            issues.append(IPIssue("IPV004", "error", f"declared parameter '{p.name}' does not exist in module {m.module}"))
        elif p.default is not None and rtl.value is not None and str(p.default) != rtl.value.strip('"'):
            issues.append(IPIssue("IPV004", "warning",
                                  f"parameter '{p.name}' defaults to {rtl.value} in the RTL, manifest says {p.default}"))
    for n in sorted(params.keys() - {p.name for p in m.parameters}):
        if m.parameters:
            issues.append(IPIssue("IPV004", "warning", f"RTL parameter '{n}' of {m.module} is not declared in the manifest"))
    groups, notes = build_interface_groups(model, (), lm.interface_declarations())
    issues += [IPIssue("IPV005", "error", n) for n in notes]
    made = {g.name: g for g in groups if g.source == "IP_MANIFEST"}
    for i in m.interfaces:
        g = made.get(i.name)
        if g is None and not any(n.startswith(f"IP_MANIFEST interface '{i.name}'") for n in notes):
            issues.append(IPIssue("IPV005", "error", f"interface '{i.name}' could not be built from the RTL ports"))
        elif g is not None and not g.members:
            issues.append(IPIssue("IPV005", "error", f"interface '{i.name}' matches no port of {m.module}"))
    for r in m.required_connections:
        p = ports.get(r.port)
        if p is None:
            issues.append(IPIssue("IPV006", "error", f"required connection names unknown port '{r.port}'"))
        elif p.direction.value == "output" and not r.optional:
            issues.append(IPIssue("IPV006", "warning", f"'{r.port}' is an output: 'required' has no effect on outputs"))
    return issues
