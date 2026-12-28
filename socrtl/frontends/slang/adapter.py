"""Slang frontend adapter.

This is the ONLY module in the code base that imports ``pyslang``. Slang
objects (symbols, syntax nodes, source managers) never leave this file:
``export_model`` flattens everything into the plain ``FrontendExport`` DTOs.

Behavioural notes (documented, not hidden):

* Each source file is its own compilation unit (Slang's default): a macro
  defined in file A is not visible in file B unless B `include`s it.
* ``verilog`` sources are compiled by Slang's SystemVerilog parser (a superset
  of Verilog-2005). Verilog files that use SV keywords as identifiers will fail
  to parse; set ``compiler.slang.language_version: "1364-2005"`` to switch the
  keyword set.
* Definition-level members come from the first elaborated instance of each
  definition (see ``Definition.representative_instance``).
* Definitions never reached from the top (explicit ``top:`` prunes them) are
  exported with ``elaborated=False`` and no ports/parameters/signals.
* A failed compile/elaborate exports diagnostics only; no partial model.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyslang as ps
from pyslang import ast, parsing, syntax

from socrtl.frontends.base import (
    CompileRequest,
    CompileResult,
    ElaborateResult,
    FileFacts,
    FrontendExport,
    HdlFrontend,
    RawAssignment,
    RawConnection,
    RawDeclaration,
    RawDeclarator,
    RawDefinition,
    RawDefinitionSyntax,
    RawDiagnostic,
    RawEndpoint,
    RawExpr,
    RawFile,
    RawInstance,
    RawInstanceSyntax,
    RawLocation,
    RawParamSyntaxItem,
    RawPortItem,
    RawRef,
    RawParameter,
    RawPort,
    RawProcess,
    RawSignal,
    RawSyntaxItem,
)
from socrtl.model.schema.enums import ExprKind, Language
from socrtl.frontends.base.export import RawCaseItem, RawEvent, RawProcessTree, RawStmt

_LANG_VERSIONS = {
    "1364-2005": ps.LanguageVersion.v1364_2005,
    "1800-2017": ps.LanguageVersion.v1800_2017,
    "1800-2023": ps.LanguageVersion.v1800_2023,
}
_SEV = {
    ps.DiagnosticSeverity.Note: "note",
    ps.DiagnosticSeverity.Warning: "warning",
    ps.DiagnosticSeverity.Error: "error",
    ps.DiagnosticSeverity.Fatal: "fatal",
}
_DIR = {
    ast.ArgumentDirection.In: "input",
    ast.ArgumentDirection.Out: "output",
    ast.ArgumentDirection.InOut: "inout",
    ast.ArgumentDirection.Ref: "ref",
}
_PROC = {
    ast.ProceduralBlockKind.Always: "always",
    ast.ProceduralBlockKind.AlwaysComb: "always_comb",
    ast.ProceduralBlockKind.AlwaysFF: "always_ff",
    ast.ProceduralBlockKind.AlwaysLatch: "always_latch",
    ast.ProceduralBlockKind.Initial: "initial",
    ast.ProceduralBlockKind.Final: "final",
}
_DIAG_NAME = re.compile(r"DiagCode\((\w+)\)")


def _posix(p: Any) -> str:
    return Path(str(p)).resolve().as_posix()


@dataclass
class _Handle:
    sm: Any
    compilation: Any
    engine: Any
    declared: set[str]
    file_bytes: dict[str, bytes] = field(default_factory=dict)
    unknown_kept: list[Any] = field(default_factory=list)   # UnknownModule diagnostics not covered by blackbox_modules
    single_pass_bb: frozenset[str] = field(default_factory=frozenset)  # allowed blackbox_modules checked in elaborate()


class _Locator:
    """Converts Slang locations/ranges to RawLocation (bytes, line, col, origin)."""

    def __init__(self, handle: _Handle) -> None:
        self.h = handle
        self._path_cache: dict[int, str | None] = {}

    def path_of(self, buffer: Any) -> str | None:
        key = buffer.id
        if key not in self._path_cache:
            try:
                p = Path(str(self.h.sm.getFullPath(buffer)))
                self._path_cache[key] = p.resolve().as_posix() if p.is_file() else None
            except Exception:
                self._path_cache[key] = None
        return self._path_cache[key]

    def read(self, path: str) -> bytes:
        if path not in self.h.file_bytes:
            self.h.file_bytes[path] = Path(path).read_bytes()
        return self.h.file_bytes[path]

    def from_range(self, rng: Any) -> RawLocation | None:
        if rng is None:
            return None
        sm = self.h.sm
        try:
            start, end = rng.start, rng.end
            macro = bool(sm.isMacroLoc(start))
            macro_name = None
            if macro:
                try:
                    macro_name = str(sm.getMacroName(start)) or None
                except Exception:
                    macro_name = None
                orig = sm.getFullyOriginalRange(rng)
                start, end = orig.start, orig.end
            path = self.path_of(start.buffer)
            if path is None:
                return None
            included = bool(sm.isIncludedFileLoc(start)) or path not in self.h.declared
            origin = "macro" if macro else ("included" if included else "direct")
            return RawLocation(
                file=path,
                start_byte=start.offset,
                end_byte=max(end.offset, start.offset),
                start_line=sm.getLineNumber(start),
                start_col=sm.getColumnNumber(start),
                end_line=sm.getLineNumber(end),
                end_col=sm.getColumnNumber(end),
                origin=origin,
                macro_name=macro_name,
            )
        except Exception:
            return None

    def from_loc(self, loc: Any, length: int = 0) -> RawLocation | None:
        class _R:  # minimal range-like carrying start/end locations
            pass

        try:
            r = _R()
            r.start = loc
            r.end = ps.SourceLocation(loc.buffer, loc.offset + length)
            return self.from_range(r)
        except Exception:
            return None

    def text(self, loc: RawLocation | None) -> str | None:
        if loc is None or loc.origin == "macro":
            return None
        data = self.read(loc.file)[loc.start_byte : loc.end_byte]
        return data.decode("utf-8", "replace").strip()


def _sym_range(sym: Any) -> Any:
    syn = getattr(sym, "syntax", None)
    return syn.sourceRange if syn is not None else None


def _width(t: Any) -> int | None:
    try:
        return int(t.bitWidth) if t.isIntegral else None
    except Exception:
        return None


class SlangFrontend(HdlFrontend):
    name = "slang"
    languages = frozenset({Language.SYSTEMVERILOG, Language.VERILOG})
    _ctx: Any = None  # EvalContext of the scope whose expressions are being exported
    _gen_unelaborated: set[str] | None = None  # definitions with a generate branch not elaborated
    _stubs: dict[str, Any] = {}  # VHDL black boxes of a mixed design, by entity name
    _bbox: set[str] = set()      # undefined modules kept as black boxes (project.yaml blackbox.modules)
    _for_validation: bool = False
    _need_inst_syntax: bool = False
    _seen_refs: dict[str, set[tuple[str, int]]] | None = None

    def version(self) -> str:
        return importlib.metadata.version("pyslang")

    # ------------------------------------------------------------------ compile
    def compile(self, request: CompileRequest) -> CompileResult:
        sm = ps.SourceManager()
        pp = parsing.PreprocessorOptions()
        pp.additionalIncludePaths = list(request.include_dirs)
        pp.predefines = [k if v is None else f"{k}={v}" for k, v in request.defines.items()]
        co = ast.CompilationOptions()
        co.topModules = [request.top]
        co.paramOverrides = [f"{k}={v}" for k, v in request.parameters.items()]
        # the time scale of a design element without `timescale (what -timescale= gives VCS): without one, a design that
        # sets `timescale in only some files fails with MissingTimeScale. Time units do not change the structure, so
        # 1ns/1ps unless compiler.slang.timescale says otherwise ("none": keep slang's check)
        ts = str(request.options.get("timescale") or "1ns/1ps").strip()
        if ts.lower() != "none":
            try:
                co.defaultTimeScale = ps.TimeScale.fromString(ts)
            except Exception as exc:
                raise ValueError(f"compiler.slang.timescale {ts!r} is not a time scale like 1ns/1ps") from exc

        lv = request.options.get("language_version")
        if lv is not None:
            if lv not in _LANG_VERSIONS:
                raise ValueError(f"unsupported slang language_version {lv!r}")
            ver = _LANG_VERSIONS[lv]
            pp.languageVersion = ver
            co.languageVersion = ver
            lo, po = parsing.LexerOptions(), parsing.ParserOptions()
            lo.languageVersion = ver
            po.languageVersion = ver
            opts = [pp, co, lo, po]
        else:
            opts = [pp, co]
        bag = ps.Bag(opts)

        declared = {_posix(s.path) for s in request.sources}
        trees: list[Any] = []
        read_errors: list[RawDiagnostic] = []
        for spec in request.sources:
            try:
                trees.append(syntax.SyntaxTree.fromFile(spec.path, sm, bag))
            except Exception as exc:  # unreadable file etc.
                read_errors.append(
                    RawDiagnostic(severity="error", stage="parse", code="socrtl-read-error",
                                  message=f"cannot read {spec.path}: {exc}")
                )

        # VHDL entities of a mixed design: ports-only SystemVerilog declarations (black boxes) made by the manager
        self._stubs = {str(b["name"]): b for b in (request.options.get("vhdl_blackboxes") or [])}
        respelled = _respell_stubs(self._stubs, trees)
        for b in self._stubs.values():
            try:
                trees.append(syntax.SyntaxTree.fromText(respelled.get(str(b["name"]), str(b["text"])), sm,
                                                        f"vhdl-blackbox:{b['name']}"))
            except Exception as exc:  # pragma: no cover
                read_errors.append(RawDiagnostic(severity="error", stage="parse", code="socrtl-blackbox",
                                                 message=f"cannot declare VHDL entity {b['name']} as a black box: {exc}"))

        def build() -> Any:
            c = ast.Compilation(bag)
            for t in trees:
                c.addSyntaxTree(t)
            return c

        # project.yaml blackbox.modules: instantiated but undefined modules are kept as black boxes. Slang then keeps their
        # instances as uninstantiated definitions (port names + the connected expressions, typed); any OTHER undefined
        # module is still an error. When no library search (-y/-v) needs UnknownModule diagnostics first, enable
        # IgnoreUnknownModules up front and verify UninstantiatedDef symbols once in elaborate() (avoids 2x elaboration).
        allowed = {str(n) for n in (request.options.get("blackbox_modules") or ())}
        has_libs = bool(request.library_dirs or request.library_files)
        single_pass = frozenset(allowed) if (allowed and not read_errors and not has_libs) else frozenset()
        if single_pass:
            co.flags = co.flags | ast.CompilationFlags.IgnoreUnknownModules
            bag = ps.Bag(opts)

        comp = build()
        notes: list[RawDiagnostic] = []
        if has_libs and not read_errors:
            comp = self._resolve_libraries(request, sm, bag, trees, build, comp, notes)
        self._bbox = set()
        kept: list[Any] = []
        if allowed and not single_pass and not read_errors:
            comp.getRoot()
            unknown = [d for d in comp.getSemanticDiagnostics() if "UnknownModule" in str(d.code) and d.args]
            names = {str(d.args[0]) for d in unknown}
            if names & allowed:
                self._bbox = names & allowed
                kept = [d for d in unknown if str(d.args[0]) not in allowed]
                co.flags = co.flags | ast.CompilationFlags.IgnoreUnknownModules
                bag = ps.Bag(opts)
                comp = build()
            for n in sorted(allowed - names):
                notes.append(RawDiagnostic(
                    severity="warning", stage="elaborate", code="blackbox-not-needed",
                    message=f"project.yaml blackbox.modules lists '{n}', but the design defines it or does not "
                            f"instantiate it: remove it from the list"))
        handle = _Handle(sm=sm, compilation=comp, engine=ps.DiagnosticEngine(sm), declared=declared,
                         unknown_kept=kept, single_pass_bb=single_pass)
        result = CompileResult(request=request, handle=handle)
        result.diagnostics.extend(read_errors)
        result.diagnostics.extend(notes)

        loc = _Locator(handle)
        result.diagnostics.extend(
            self._convert_diags(handle, loc, handle.compilation.getParseDiagnostics(), "parse")
        )
        return result

    # ------------------------------------------------------------------------- file facts
    def file_facts(self, request: CompileRequest) -> list[FileFacts]:
        sm = ps.SourceManager()
        pp = parsing.PreprocessorOptions()
        pp.additionalIncludePaths = list(request.include_dirs)
        pp.predefines = [k if v is None else f"{k}={v}" for k, v in request.defines.items()]
        bag = ps.Bag([pp])
        out: list[FileFacts] = []
        for spec in request.sources:
            facts = FileFacts(path=_posix(spec.path))
            try:
                tree = syntax.SyntaxTree.fromFile(spec.path, sm, bag)
            except Exception:  # noqa: BLE001 - unreadable: no facts (the compile reports it)
                out.append(facts)
                continue
            for inc in tree.getIncludeDirectives():
                p = str(inc.path)
                resolved = None
                try:
                    resolved = _posix(sm.getFullPath(inc.buffer.id)) if inc.buffer is not None else None
                except Exception:  # noqa: BLE001
                    resolved = None
                if resolved and Path(resolved).is_file():
                    facts.includes.append(resolved)
                else:
                    facts.unresolved_includes.append(p)
            pkgs: list[str] = []
            mods: list[str] = []
            binds: list[str] = []

            def visit(n: Any) -> None:
                k = str(n.kind)
                if k.endswith("PackageImportItem"):
                    pkgs.append(str(n.package.valueText))
                elif k.endswith("ScopedName") and str(n.left.kind).endswith("IdentifierName"):
                    pkgs.append(str(n.left.identifier.valueText))
                elif k.endswith("BindDirective"):
                    try:
                        binds.append(f"{str(n.target).strip()}|{str(n.instantiation.type).strip()}")
                    except Exception:  # noqa: BLE001
                        pass
                elif k.endswith(("ModuleDeclaration", "InterfaceDeclaration", "PackageDeclaration", "ProgramDeclaration")):
                    try:
                        mods.append(str(n.header.name.valueText))
                    except Exception:  # noqa: BLE001
                        pass

            tree.root.visit(visit)
            facts.packages = sorted(set(pkgs) - set(mods))
            facts.modules = sorted(set(mods))
            facts.binds = sorted(set(binds))
            out.append(facts)
        return out

    # ----------------------------------------------------------------- libraries (-y / -v / +libext+)
    _MODULE = re.compile(r"^\s*(?:macromodule|module|interface|primitive)\s+(?:automatic\s+|static\s+)?([A-Za-z_]\w*)", re.M)

    def _resolve_libraries(self, request: CompileRequest, sm: Any, bag: Any, trees: list[Any],
                           build: Any, comp: Any, notes: list[RawDiagnostic]) -> Any:
        """Like a simulator's library search: a module that is instantiated but not defined is taken from
        a `-v` file or from `<dir>/<module><ext>` of a `-y` directory, until nothing new is found.
        Only files that are actually needed are compiled."""
        exts = request.library_exts or (".v", ".sv")
        by_name: dict[str, str] = {}
        for f in request.library_files:  # -v: which modules does each library file define?
            try:
                text = Path(f).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in self._MODULE.finditer(text):
                by_name.setdefault(m.group(1), f)

        def find(name: str) -> str | None:
            if name in by_name:
                return by_name[name]
            for d in request.library_dirs:
                for e in exts:
                    cand = Path(d) / f"{name}{e}"
                    if cand.is_file():
                        return cand.as_posix()
            return None

        added: set[str] = set()
        for _ in range(50):  # each round adds the files for everything missing so far
            comp.getRoot()
            missing = sorted({str(d.args[0]) for d in comp.getSemanticDiagnostics()
                              if "UnknownModule" in str(d.code) and d.args})
            fresh: list[tuple[str, str]] = []
            for name in missing:
                f = find(name)
                if f is not None and f not in added:
                    fresh.append((name, f))
            if not fresh:
                break
            for name, f in fresh:
                added.add(f)
                try:
                    trees.append(syntax.SyntaxTree.fromFile(f, sm, bag))
                except Exception as exc:  # noqa: BLE001
                    notes.append(RawDiagnostic(severity="error", stage="parse", code="socrtl-read-error",
                                               message=f"cannot read library file {f}: {exc}"))
                    continue
                notes.append(RawDiagnostic(severity="note", stage="parse", code="socrtl-library-file",
                                           message=f"module '{name}' resolved from library file {f}"))
            comp = build()
        return comp

    # --------------------------------------------------------------- elaborate
    def elaborate(self, compiled: CompileResult) -> ElaborateResult:
        out = ElaborateResult(request=compiled.request, diagnostics=list(compiled.diagnostics),
                              handle=compiled.handle)
        if compiled.has_errors:
            return out  # do not elaborate a design that failed to parse
        h: _Handle = compiled.handle  # type: ignore[assignment]
        loc = _Locator(h)
        root = h.compilation.getRoot()
        if h.single_pass_bb:
            found: set[str] = set()
            K = ast.SymbolKind

            def _scan_unknown(scope: Any) -> None:
                for m in scope:
                    k = m.kind
                    if k == K.Instance:
                        _scan_unknown(m.body)
                    elif k == K.UninstantiatedDef:
                        nm = str(m.definitionName)
                        found.add(nm)
                        if nm not in h.single_pass_bb:
                            out.diagnostics.append(RawDiagnostic(
                                severity="error", stage="elaborate", code="UnknownModule",
                                message=f"unknown module '{nm}'",
                                location=loc.from_range(_sym_range(m)) or loc.from_loc(m.location, len(nm))))
                    elif k in (K.InstanceArray, K.GenerateBlockArray):
                        _scan_unknown(m)
                    elif k == K.GenerateBlock and not getattr(m, "isUninstantiated", False):
                        _scan_unknown(m)

            for top in root.topInstances:
                _scan_unknown(top.body)
            self._bbox = found & set(h.single_pass_bb)
            for n in sorted(set(h.single_pass_bb) - found):
                out.diagnostics.append(RawDiagnostic(
                    severity="warning", stage="elaborate", code="blackbox-not-needed",
                    message=f"project.yaml blackbox.modules lists '{n}', but the design defines it or does not "
                            f"instantiate it: remove it from the list"))
        out.diagnostics.extend(self._convert_diags(h, loc, h.unknown_kept, "elaborate"))
        out.diagnostics.extend(
            self._convert_diags(h, loc, h.compilation.getSemanticDiagnostics(), "elaborate")
        )
        for n in sorted(self._bbox):
            out.diagnostics.append(RawDiagnostic(
                severity="warning", stage="elaborate", code="blackbox",
                message=f"module '{n}' has no definition: kept as a black box (project.yaml blackbox.modules); "
                        f"its ports come from its instantiations (direction unknown: modelled as inout)"))
        out.elaborated = True
        return out

    # ------------------------------------------------------------------ export
    def export_model(self, result: ElaborateResult) -> FrontendExport:
        h: _Handle = result.handle  # type: ignore[assignment]
        loc = _Locator(h)
        exp = FrontendExport(
            frontend=self.name,
            frontend_version=self.version(),
            succeeded=bool(result.elaborated) and not result.has_errors,
            diagnostics=list(result.diagnostics),
        )
        exp.files = self._export_files(h, loc)
        if not exp.succeeded:
            return exp

        defs: dict[str, RawDefinition] = {}
        self._gen_unelaborated = set()
        self._for_validation = bool(result.request.for_validation)
        self._need_inst_syntax = bool(result.request.need_instance_syntax)
        self._seen_refs = {}
        try:
            root = h.compilation.getRoot()
            for top in root.topInstances:
                exp.top_paths.append(top.hierarchicalPath)
                self._visit_instance(top, None, h, loc, defs, exp)

            # Definitions never reached from the top.
            for d in h.compilation.getDefinitions():
                if d.name in defs or d.name in self._stubs:
                    continue
                if d.definitionKind == ast.DefinitionKind.Program:
                    exp.diagnostics.append(RawDiagnostic(
                        severity="warning", stage="elaborate", code="socrtl-unsupported-program",
                        message=f"program '{d.name}' is not modeled in V1",
                        location=loc.from_range(_sym_range(d))))
                    continue
                kind = "interface" if d.definitionKind == ast.DefinitionKind.Interface else "module"
                defs[d.name] = RawDefinition(
                    name=d.name, kind=kind, language=Language.SYSTEMVERILOG,
                    location=loc.from_range(_sym_range(d)), elaborated=False)

            for pkg in h.compilation.getPackages():
                if pkg.name == "std":
                    continue
                defs[pkg.name] = RawDefinition(
                    name=pkg.name, kind="package", language=Language.SYSTEMVERILOG,
                    location=loc.from_range(_sym_range(pkg)), elaborated=True)

            for name in self._gen_unelaborated or ():
                if name in defs and defs[name].syntax is not None:
                    defs[name].syntax.has_uninstantiated_generate = True  # type: ignore[union-attr]
            exp.definitions = sorted(defs.values(), key=lambda d: (d.kind, d.name))
            return exp
        finally:
            self._seen_refs = None

    # ----------------------------------------------------------------- helpers
    def _export_files(self, h: _Handle, loc: _Locator) -> list[RawFile]:
        files: dict[str, RawFile] = {}
        for buf in h.sm.getAllBuffers():
            path = loc.path_of(buf)
            if path is None or path in files:
                continue
            data = loc.read(path)
            try:
                seen = str(h.sm.getSourceText(buf)).rstrip("\0").encode("utf-8")
            except Exception:
                seen = b""
            files[path] = RawFile(
                path=path,
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
                bytes_match_compiler_text=(seen == data),
                included=path not in h.declared,
            )
        # Declared sources that produced no buffer (e.g. unreadable) are omitted.
        return [files[k] for k in sorted(files)]

    def _convert_diags(self, h: _Handle, loc: _Locator, diags: Any, stage: str) -> list[RawDiagnostic]:
        out: list[RawDiagnostic] = []
        for d in diags:
            sev = h.engine.getSeverity(d.code, d.location)
            if sev == ps.DiagnosticSeverity.Ignored:
                continue
            opt = ""
            try:
                opt = h.engine.getOptionName(d.code) or ""
            except Exception:
                pass
            m = _DIAG_NAME.search(str(d.code))
            out.append(RawDiagnostic(
                severity=_SEV[sev], stage=stage,  # type: ignore[arg-type]
                code=opt or (m.group(1) if m else str(d.code)),
                message=h.engine.formatMessage(d),
                location=loc.from_loc(d.location)))
        return out

    def _visit_instance(self, inst: Any, parent_path: str | None, h: _Handle, loc: _Locator,
                        defs: dict[str, RawDefinition], exp: FrontendExport,
                        parent_raw: RawInstance | None = None,
                        parent_ctx: Any = None,
                        parent_defn: RawDefinition | None = None) -> None:
        path = inst.hierarchicalPath
        body = inst.body
        ctx = ast.EvalContext(body)
        dname = inst.definition.name
        collect = dname not in defs
        is_iface = bool(inst.isInterface)

        if collect:
            stub = self._stubs.get(dname)
            if stub is not None:  # a VHDL entity seen from SystemVerilog: ports only, its body is not elaborated here
                defs[dname] = RawDefinition(
                    name=dname, kind="blackbox", language=Language.VHDL, library=str(stub.get("library") or "work"),
                    location=RawLocation(**stub["location"]) if stub.get("location") else None,
                    elaborated=True, representative_instance=path)
            else:
                defs[dname] = RawDefinition(
                    name=dname, kind="interface" if is_iface else "module",
                    language=Language.SYSTEMVERILOG,
                    location=loc.from_range(_sym_range(inst.definition)),
                    elaborated=True, representative_instance=path)
            self._collect_ports_params(body, defs[dname], path, exp, loc)
            if not is_iface and stub is None and not self._for_validation:
                defs[dname].syntax = self._definition_syntax(inst.definition, loc)

        params = {}
        for p in body.parameters:
            if getattr(p, "isLocalParam", False):
                continue
            params[p.name] = self._param_value(p)

        raw_inst = RawInstance(
            path=path, name=path.rsplit(".", 1)[-1], definition_name=dname,
            parent_path=parent_path, parameter_values=params, is_interface=is_iface,
            location=loc.from_range(_sym_range(inst)))
        self._ctx = parent_ctx if parent_ctx is not None else ctx  # connections live in the parent scope
        for pc in inst.portConnections:
            raw_inst.connections.append(self._connection(pc, loc, h))
        if parent_defn is not None and not self._for_validation:  # these expressions live in the parent's text
            for rc in raw_inst.connections:
                if rc.expr is not None:
                    self._refs_from_expr(rc.expr, parent_defn)
        self._ctx = ctx
        if not self._for_validation or self._need_inst_syntax:
            raw_inst.syntax = self._instance_syntax(inst, loc)
        exp.instances.append(raw_inst)

        if parent_raw is not None and is_iface:
            parent_raw.endpoints.append(RawEndpoint(
                path=path, name=path[len(parent_raw.path) + 1:], kind="interface_instance",
                location=raw_inst.location))

        merged = self._port_endpoints(body, path, raw_inst, loc)
        self._walk_scope(body, path, path, defs[dname] if collect else None, raw_inst, merged,
                         h, loc, defs, exp, ctx)

    def _visit_blackbox(self, m: Any, parent_path: str, loc: _Locator, defs: dict[str, RawDefinition],
                        exp: FrontendExport, parent_defn: RawDefinition | None) -> None:
        """An instance of an undefined module listed in blackbox.modules (slang: UninstantiatedDef). Ports: the names of
        its named connections (positional ones: p0, p1, ...), direction unknown (inout), width = the connected
        expression's. Parameter values: as written."""
        name, path = str(m.definitionName), m.hierarchicalPath
        names = [str(n) or f"p{i}" for i, n in enumerate(m.portNames)]
        raw = RawInstance(path=path, name=path.rsplit(".", 1)[-1], definition_name=name, parent_path=parent_path,
                          location=loc.from_range(_sym_range(m)))
        if not self._for_validation or self._need_inst_syntax:
            try:
                raw.syntax = self._instance_syntax(m, loc)
            except Exception:  # noqa: BLE001 - anchors are optional
                raw.syntax = None
        s = getattr(m, "syntax", None)
        pa = getattr(getattr(s, "parent", None), "parameters", None)
        for i, p in enumerate([x for x in (pa.parameters if pa is not None else ()) if hasattr(x, "sourceRange")]):
            if type(p).__name__ == "NamedParamAssignmentSyntax":
                raw.parameter_values[str(p.name.valueText)] = str(p.expr).strip() if p.expr is not None else ""
            else:
                raw.parameter_values[f"#{i}"] = str(p).strip()
        d = defs.get(name)
        if d is None:
            d = defs[name] = RawDefinition(name=name, kind="blackbox", language=Language.SYSTEMVERILOG,
                                           elaborated=True, representative_instance=path)
        have = {p.name for p in d.ports}
        for pname, a in zip(names, m.portConnections):
            e = getattr(a, "expr", None) if a is not None else None
            if e is None or type(e).__name__ == "EmptyArgumentExpression":
                raw.connections.append(RawConnection(port_name=pname, expression_text=None, direction="inout"))
                width, type_text = None, "unknown (black box)"
            else:
                location = loc.from_range(e.sourceRange)
                text = loc.text(location) or (str(e.syntax) if e.syntax is not None else pname)
                expr = self._expr(loc, e)
                expr.text = text
                raw.connections.append(RawConnection(
                    port_name=pname, expression_text=text, expression_kind=type(e).__name__.removesuffix("Expression"),
                    location=location, direction="inout", expr=expr))
                if parent_defn is not None and not self._for_validation:
                    self._refs_from_expr(expr, parent_defn)
                width, type_text = _width(e.type), str(e.type)
            raw.endpoints.append(RawEndpoint(path=f"{path}.{pname}", name=pname, kind="port", direction="inout",
                                             type_text=type_text, width=width, location=raw.location))
            if pname not in have:
                have.add(pname)
                d.ports.append(RawPort(name=pname, direction="inout", type_text=type_text, width=width))
        exp.instances.append(raw)

    def _instance_syntax(self, inst: Any, loc: _Locator) -> RawInstanceSyntax | None:
        """Exact source anchors of the instantiation (statement, module name, #(...),
        parentheses, every connection item). None if the syntax is unavailable."""
        s = getattr(inst, "syntax", None)
        if s is None or type(s).__name__ != "HierarchicalInstanceSyntax":
            return None
        par = s.parent

        def node(n: Any) -> Any:
            return loc.from_range(n.sourceRange) if n is not None else None

        def tok(t: Any) -> Any:
            return loc.from_range(t.range) if t is not None and t.range is not None else None

        def items(seq: Any) -> list[Any]:
            return [x for x in seq if hasattr(x, "sourceRange")]  # skip comma tokens

        syn = RawInstanceSyntax(
            statement=node(par), instances_in_statement=len(items(par.instances)),
            module_name=tok(par.type), name=node(s.decl), open_paren=tok(s.openParen),
            close_paren=tok(s.closeParen))
        if par.parameters is not None:
            syn.param_block = node(par.parameters)
            for i, p in enumerate(items(par.parameters.parameters)):
                kind = "named" if type(p).__name__ == "NamedParamAssignmentSyntax" else "ordered"
                syn.param_items.append(RawParamSyntaxItem(
                    kind=kind, name=p.name.valueText if kind == "named" else None, ordinal=i,
                    item=node(p), open_paren=tok(getattr(p, "openParen", None)),
                    close_paren=tok(getattr(p, "closeParen", None))))
        for i, it in enumerate(items(s.connections)):
            t = type(it).__name__
            if t == "NamedPortConnectionSyntax":
                has_paren = it.openParen is not None and str(it.openParen) != ""
                syn.items.append(RawSyntaxItem(
                    kind="named" if has_paren else "implicit_named", name=it.name.valueText,
                    ordinal=i, item=node(it), open_paren=tok(it.openParen) if has_paren else None,
                    close_paren=tok(it.closeParen) if has_paren else None))
            elif t == "WildcardPortConnectionSyntax":
                syn.items.append(RawSyntaxItem(kind="wildcard", ordinal=i, item=node(it)))
            else:
                syn.items.append(RawSyntaxItem(kind="ordered", ordinal=i, item=node(it)))
        return syn

    def _port_endpoints(self, body: Any, inst_path: str, raw_inst: RawInstance,
                        loc: _Locator) -> set[str]:
        """PORT endpoints. A port and the net carrying it are one endpoint when
        the internal symbol has the port's name (always true for ANSI ports);
        otherwise the internal object becomes its own endpoint (see _walk_scope)
        and the builder links the two with an ALIAS edge."""
        merged: set[str] = set()
        for p in body.portList:
            ppath = f"{inst_path}.{p.name}"
            location = loc.from_range(_sym_range(p)) or loc.from_loc(p.location, len(p.name))
            if p.kind == ast.SymbolKind.Port:
                ti = _typeinfo(p.type)
                raw_inst.endpoints.append(RawEndpoint(
                    path=ppath, name=p.name, kind="port", direction=_DIR[p.direction],
                    type_text=str(p.type), location=location, **ti))
                internal = p.internalSymbol
                if internal is not None and internal.hierarchicalPath == ppath:
                    merged.add(ppath)
                elif internal is not None:
                    raw_inst.endpoints[-1].alias_of = internal.hierarchicalPath
            elif p.kind == ast.SymbolKind.InterfacePort:
                mp = getattr(p, "modport", None)
                raw_inst.endpoints.append(RawEndpoint(
                    path=ppath, name=p.name, kind="port", direction="interface",
                    modport=str(mp) if mp else None, location=location))
        return merged

    def _walk_scope(self, scope: Any, inst_path: str, parent_path: str, defn: RawDefinition | None,
                    raw_inst: RawInstance, merged: set[str], h: _Handle, loc: _Locator,
                    defs: dict[str, RawDefinition], exp: FrontendExport, ctx: Any) -> None:
        K = ast.SymbolKind
        port_internals = {p.signal_name for p in defn.ports} if defn is not None else set()
        for m in scope:
            k = m.kind
            self._ctx = ctx  # a child visit below changes it; restore per member
            if k == K.Instance:
                self._visit_instance(m, inst_path, h, loc, defs, exp, raw_inst, ctx, defn)
            elif k == K.UninstantiatedDef and str(m.definitionName) in self._bbox:
                self._visit_blackbox(m, inst_path, loc, defs, exp, defn)
            elif k in (K.InstanceArray, K.GenerateBlockArray):
                self._walk_scope(m, inst_path, parent_path, defn, raw_inst, merged, h, loc, defs, exp, ctx)
            elif k == K.GenerateBlock:
                if getattr(m, "isUninstantiated", False):
                    if self._gen_unelaborated is not None:
                        self._gen_unelaborated.add(raw_inst.definition_name)
                    continue
                self._walk_scope(m, inst_path, parent_path, defn, raw_inst, merged, h, loc, defs, exp, ctx)
            elif k in (K.Net, K.Variable):
                if defn is not None and not self._for_validation:
                    self._refs_from_node(m, defn, loc)
                rel = m.hierarchicalPath[len(inst_path) + 1 :]
                region = loc.from_range(_sym_range(m)) or loc.from_loc(m.location, len(m.name))
                if m.hierarchicalPath not in merged:
                    ti = _typeinfo(m.type)
                    if raw_inst.is_interface:
                        ekind = "interface_member"
                    else:
                        ekind = "net" if k == K.Net else "variable"
                    raw_inst.endpoints.append(RawEndpoint(
                        path=m.hierarchicalPath, name=rel, kind=ekind,  # type: ignore[arg-type]
                        type_text=str(m.type), location=region, **ti))
                init = getattr(m, "initializer", None)
                if k == K.Net and init is not None:
                    # `wire w = expr;` is a continuous assignment, but Slang models it as the
                    # net's initializer rather than as a ContinuousAssign symbol.
                    raw_inst.assignments.append(RawAssignment(
                        kind="continuous",
                        target=RawExpr(kind=ExprKind.ENDPOINT_REFERENCE, endpoint=m.hierarchicalPath,
                                       width=_width(m.type)),
                        source=self._expr(loc, init), location=region))
                if defn is not None:
                    defn.signals.append(RawSignal(
                        name=rel, kind="net" if k == K.Net else "variable",
                        type_text=str(m.type), width=_width(m.type),
                        port_name=rel if rel in port_internals and "." not in rel else None,
                        location=region))
            elif k == K.ProceduralBlock:
                if defn is not None:
                    if not self._for_validation:
                        self._refs_from_node(m, defn, loc)
                    defn.processes.append(RawProcess(
                        kind=_PROC[m.procedureKind], location=loc.from_range(_sym_range(m))))  # type: ignore[arg-type]
                self._procedural_assignments(m, raw_inst, loc)
                raw_inst.n_procedures += 1
            elif k == K.ContinuousAssign:
                if defn is not None:
                    if not self._for_validation:
                        self._refs_from_node(m, defn, loc)
                    defn.processes.append(RawProcess(
                        kind="continuous_assign", location=loc.from_range(_sym_range(m))))
                a = m.assignment
                raw_inst.assignments.append(RawAssignment(
                    kind="continuous", target=self._expr(loc, a.left), source=self._expr(loc, a.right),
                    location=loc.from_range(_sym_range(m))))

    def _seen_for(self, defn: RawDefinition) -> set[tuple[str, int]]:
        if self._seen_refs is None:
            return {(r.endpoint_path, r.location.start_byte if r.location else -1) for r in defn.references}
        seen = self._seen_refs.get(defn.name)
        if seen is None:
            seen = {(r.endpoint_path, r.location.start_byte if r.location else -1) for r in defn.references}
            self._seen_refs[defn.name] = seen
        return seen

    def _refs_from_node(self, node: Any, defn: RawDefinition, loc: _Locator) -> None:
        """Every NamedValue reference under ``node`` (conditions and all, not only assignments)."""
        seen = self._seen_for(defn)

        def cb(n: Any) -> None:
            # `u.inner` (hierarchical) is a distinct node class from a plain name: both are references
            if type(n).__name__ not in ("NamedValueExpression", "HierarchicalValueExpression"):
                return
            sym = n.symbol
            if sym.kind not in (ast.SymbolKind.Net, ast.SymbolKind.Variable, ast.SymbolKind.Port):
                return
            where = loc.from_range(n.sourceRange)
            key = (sym.hierarchicalPath, where.start_byte if where else -1)
            if key not in seen:
                seen.add(key)
                defn.references.append(RawRef(endpoint_path=sym.hierarchicalPath, location=where))

        try:
            node.visit(cb)
        except Exception:  # noqa: BLE001 - a gap must make rename refuse, never be silent
            defn.references.append(RawRef(endpoint_path="<unvisitable>", location=None))

    def _refs_from_expr(self, e: RawExpr, defn: RawDefinition,
                        seen: set[tuple[str, int]] | None = None) -> None:
        if seen is None:
            seen = self._seen_for(defn)
        if e.kind == ExprKind.ENDPOINT_REFERENCE and e.endpoint and e.location is not None:
            key = (e.endpoint, e.location.start_byte)
            if key not in seen:
                seen.add(key)
                defn.references.append(RawRef(endpoint_path=e.endpoint, location=e.location))
        for o in e.operands:
            self._refs_from_expr(o, defn, seen)

    def _definition_syntax(self, definition: Any, loc: _Locator) -> RawDefinitionSyntax | None:
        s = getattr(definition, "syntax", None)
        if s is None or type(s).__name__ != "ModuleDeclarationSyntax":
            return None

        def node(n: Any) -> Any:
            return loc.from_range(n.sourceRange) if n is not None else None

        def tok(t: Any) -> Any:
            return loc.from_range(t.range) if t is not None and t.range is not None else None

        h = s.header
        syn = RawDefinitionSyntax(header=node(h), name=tok(h.name), semi=tok(h.semi),
                                  endmodule=tok(s.endmodule))
        pl = h.ports
        if pl is not None:
            syn.ports_style = "ansi" if type(pl).__name__ == "AnsiPortListSyntax" else "nonansi"
            syn.open_paren, syn.close_paren = tok(pl.openParen), tok(pl.closeParen)
            if syn.ports_style == "ansi":
                items = list(pl.ports)
                ordinal = 0
                for i, it in enumerate(items):
                    if not hasattr(it, "sourceRange"):
                        continue  # comma token
                    nxt = items[i + 1] if i + 1 < len(items) else None
                    comma = nxt if nxt is not None and not hasattr(nxt, "sourceRange") else None
                    decl = getattr(it, "declarator", None)
                    syn.port_items.append(RawPortItem(
                        name=decl.name.valueText if decl is not None else "", ordinal=ordinal,
                        item=node(it), declarator=node(decl) if decl is not None else None,
                        comma_after=tok(comma) if comma is not None else None))
                    ordinal += 1
            else:  # non-ANSI header: the names only (`module m(a, b);`); directions are body declarations
                items = list(pl.ports)
                ordinal = 0
                for i, it in enumerate(items):
                    if not hasattr(it, "sourceRange"):
                        continue
                    nxt = items[i + 1] if i + 1 < len(items) else None
                    comma = nxt if nxt is not None and not hasattr(nxt, "sourceRange") else None
                    name = str(it).strip()
                    if type(it).__name__ != "ImplicitNonAnsiPortSyntax" or not name.isidentifier():
                        name = ""  # `.ext(int)` / concatenation ports: the name is not a plain identifier
                    syn.port_items.append(RawPortItem(name=name, ordinal=ordinal, item=node(it), declarator=node(it),
                                                      comma_after=tok(comma) if comma is not None else None))
                    ordinal += 1
        for mem in s.members:
            t = type(mem).__name__
            if t in ("DataDeclarationSyntax", "NetDeclarationSyntax", "PortDeclarationSyntax"):
                d = RawDeclaration(kind="net" if t == "NetDeclarationSyntax" else "port" if t == "PortDeclarationSyntax" else "data",
                                   statement=node(mem))
                for dd in mem.declarators:
                    if hasattr(dd, "name"):
                        d.declarators.append(RawDeclarator(
                            name=dd.name.valueText, location=node(dd),
                            has_initializer=getattr(dd, "initializer", None) is not None))
                syn.declarations.append(d)
        return syn

    def _procedural_assignments(self, block: Any, raw_inst: RawInstance, loc: _Locator) -> None:
        found: list[Any] = []

        def cb(node: Any) -> None:
            if type(node).__name__ == "AssignmentExpression":
                found.append(node)

        block.visit(cb)
        first = len(raw_inst.assignments)
        keymap: dict[tuple[int, int, int], int] = {}
        for k, a in enumerate(found):
            raw_inst.assignments.append(RawAssignment(
                kind="nonblocking" if a.isNonBlocking else "blocking",
                target=self._expr(loc, a.left), source=self._expr(loc, a.right),
                compound=bool(a.isCompound), process=raw_inst.n_procedures,
                location=loc.from_range(a.sourceRange)))
            if not self._for_validation:
                try:
                    keymap[self._rkey(a.sourceRange)] = first + k
                except Exception:  # noqa: BLE001 - such an assignment is then an opaque node in the tree, never a guess
                    pass
        if not self._for_validation:
            raw_inst.process_trees.append(self._process_tree(block, raw_inst, loc, keymap))

    # ------------------------------------------------------- control structure of a procedural block
    _EDGE = {"PosEdge": "posedge", "NegEdge": "negedge", "BothEdges": "anyedge", "None_": "level"}
    _CASE = {"Normal": "case", "WildcardXOrZ": "casex", "WildcardJustZ": "casez", "Inside": "inside"}
    _CHECK = {"Unique": "unique", "Unique0": "unique0", "Priority": "priority"}

    @staticmethod
    def _rkey(rng: Any) -> tuple[int, int, int]:
        return (rng.start.buffer.id, rng.start.offset, rng.end.offset)

    @staticmethod
    def _enum_name(v: Any) -> str:
        return str(getattr(v, "name", None) or str(v).rsplit(".", 1)[-1])

    def _refs(self, node: Any) -> list[str]:
        """Every net / variable / port the node reads or writes (so an opaque node never hides a dependency)."""
        out: dict[str, None] = {}

        def cb(n: Any) -> None:
            if type(n).__name__ in ("NamedValueExpression", "HierarchicalValueExpression"):
                if n.symbol.kind in (ast.SymbolKind.Net, ast.SymbolKind.Variable, ast.SymbolKind.Port):
                    out[n.symbol.hierarchicalPath] = None

        try:
            node.visit(cb)
        except Exception:  # noqa: BLE001
            pass
        return list(out)

    def _opaque(self, s: Any, reason: str, loc: _Locator) -> RawStmt:
        return RawStmt(kind="opaque", reason=reason, refs=self._refs(s),
                       location=loc.from_range(getattr(s, "sourceRange", None)))

    def _process_tree(self, block: Any, raw_inst: RawInstance, loc: _Locator, keymap: dict[tuple[int, int, int], int]
                      ) -> RawProcessTree:
        kind = _PROC[block.procedureKind]
        tree = RawProcessTree(process=raw_inst.n_procedures, kind=kind,  # type: ignore[arg-type]
                              location=loc.from_range(_sym_range(block)))
        try:
            body = block.body
            if type(body).__name__ == "TimedStatement":
                ev = self._events(body.timing, loc)
                if ev is None:
                    tree.body = self._opaque(body, f"event control {type(body.timing).__name__} is not modelled", loc)
                    return tree
                tree.events, tree.implicit_events = ev
                body = body.stmt
            elif kind in ("always_comb", "always_latch"):
                tree.implicit_events = True
            tree.body = self._stmt(body, loc, keymap)
        except Exception as exc:  # noqa: BLE001 - a block that cannot be walked stays visible as one opaque node
            tree.events, tree.implicit_events = [], False
            tree.body = RawStmt(kind="opaque", reason=f"not extracted ({type(exc).__name__}: {exc})", refs=self._refs(block))
        return tree

    def _events(self, t: Any, loc: _Locator) -> tuple[list[RawEvent], bool] | None:
        if type(t).__name__ == "ImplicitEventControl":
            return [], True
        out: list[RawEvent] = []

        def add(c: Any) -> bool:
            n = type(c).__name__
            if n == "SignalEventControl":
                iff = c.iffCondition
                out.append(RawEvent(edge=self._EDGE[self._enum_name(c.edge)],  # type: ignore[arg-type]
                                    expr=self._expr(loc, c.expr),
                                    iff=self._expr(loc, iff) if iff is not None else None))
                return True
            if n == "EventListControl":
                return all(add(x) for x in c.events)
            return False

        return (out, False) if add(t) else None

    def _stmt(self, s: Any, loc: _Locator, keymap: dict[tuple[int, int, int], int]) -> RawStmt:
        n = type(s).__name__
        where = loc.from_range(getattr(s, "sourceRange", None))
        if n == "BlockStatement":
            return self._stmt(s.body, loc, keymap)
        if n == "StatementList":
            return RawStmt(kind="seq", children=[self._stmt(x, loc, keymap) for x in s.list], location=where)
        if n == "EmptyStatement":
            return RawStmt(kind="seq", location=where)
        if n == "VariableDeclStatement":
            if getattr(s.symbol, "initializer", None) is None:
                return RawStmt(kind="seq", location=where)       # a block-local declaration: no logic
            return self._opaque(s, "block-local variable with an initializer is not modelled", loc)
        if n == "ConditionalStatement":
            conds = list(s.conditions)
            if len(conds) != 1 or conds[0].pattern is not None:
                return self._opaque(s, "an if with a pattern or several conditions (&&&) is not modelled", loc)
            return RawStmt(kind="if", cond=self._expr(loc, conds[0].expr),
                           then_=self._stmt(s.ifTrue, loc, keymap),
                           else_=self._stmt(s.ifFalse, loc, keymap) if s.ifFalse is not None else None,
                           check=self._CHECK.get(self._enum_name(s.check)), location=where)  # type: ignore[arg-type]
        if n == "CaseStatement":
            items = [RawCaseItem(labels=[self._expr(loc, e) for e in it.expressions],
                                 body=self._stmt(it.stmt, loc, keymap)) for it in s.items]
            return RawStmt(kind="case", cond=self._expr(loc, s.expr),
                           case_kind=self._CASE.get(self._enum_name(s.condition)),  # type: ignore[arg-type]
                           check=self._CHECK.get(self._enum_name(s.check)),  # type: ignore[arg-type]
                           items=items,
                           default_=self._stmt(s.defaultCase, loc, keymap) if s.defaultCase is not None else None,
                           location=where)
        if n == "ExpressionStatement":
            e = s.expr
            if type(e).__name__ == "AssignmentExpression":
                if e.timingControl is not None:
                    return self._opaque(s, "an assignment with an intra-assignment delay / event is not modelled", loc)
                if e.isCompound:
                    return self._opaque(s, "a compound assignment (+=, |=, ...) also reads its target: not modelled", loc)
                try:
                    idx = keymap.get(self._rkey(e.sourceRange))
                except Exception:  # noqa: BLE001
                    idx = None
                if idx is not None:
                    return RawStmt(kind="assign", assignment=idx, location=where)
                return self._opaque(s, "assignment not found in the assignment list", loc)
            return self._opaque(s, f"{type(e).__name__.removesuffix('Expression')} statement is not modelled", loc)
        return self._opaque(s, f"{n} is not modelled", loc)

    def _collect_ports_params(self, body: Any, defn: RawDefinition, path: str,
                              exp: FrontendExport, loc: _Locator) -> None:
        for p in body.portList:
            kind = p.kind
            rng = _sym_range(p)
            location = loc.from_range(rng) or loc.from_loc(p.location, len(p.name))
            if kind == ast.SymbolKind.Port:
                internal = p.internalSymbol
                defn.ports.append(RawPort(
                    name=p.name, direction=_DIR[p.direction], type_text=str(p.type),
                    width=_width(p.type),
                    signal_name=internal.name if internal is not None else None,
                    location=location))
            elif kind == ast.SymbolKind.InterfacePort:
                idef = getattr(p, "interfaceDef", None)
                mp = getattr(p, "modport", None)
                text = (idef.name if idef is not None else "interface") + (f".{mp}" if mp else "")
                defn.ports.append(RawPort(name=p.name, direction="interface", type_text=text,
                                          width=None, location=location))
            else:
                exp.diagnostics.append(RawDiagnostic(
                    severity="warning", stage="elaborate", code="socrtl-unsupported-port",
                    message=f"port '{p.name}' of kind {kind} in '{defn.name}' is not modeled in V1",
                    location=location))
        for p in body.parameters:
            defn.parameters.append(RawParameter(
                name=p.name,
                type_text=self._param_type(p),
                value=self._param_value(p),
                is_local=bool(getattr(p, "isLocalParam", False)),
                is_port=bool(getattr(p, "isPortParam", False)),
                location=loc.from_range(_sym_range(p)) or loc.from_loc(p.location, len(p.name))))

    @staticmethod
    def _param_type(p: Any) -> str:
        if p.kind == ast.SymbolKind.TypeParameter:
            return "type"
        try:
            return str(p.type)
        except Exception:
            return "?"

    @staticmethod
    def _param_value(p: Any) -> str | None:
        try:
            if p.kind == ast.SymbolKind.TypeParameter:
                return str(p.targetType.type)
            return str(p.value)
        except Exception:
            return None

    def _connection(self, pc: Any, loc: _Locator, h: _Handle) -> RawConnection:
        port = pc.port
        direction = ("interface" if port.kind == ast.SymbolKind.InterfacePort
                     else _DIR[port.direction])
        iface_inst, modport = None, None
        if direction == "interface":
            conn = getattr(pc, "ifaceConn", None)
            if conn and conn[0] is not None:
                iface_inst = conn[0].hierarchicalPath
                modport = conn[1].name if len(conn) > 1 and conn[1] is not None else None
        e = pc.expression
        if e is None:
            return RawConnection(port_name=port.name, expression_text=None, direction=direction,
                                 iface_instance=iface_inst, modport=modport)
        location = loc.from_range(e.sourceRange)
        raw_text = loc.text(location)
        # `.*` / `.name` connections: the recorded range starts at the '.'.
        implicit = bool(raw_text and raw_text.startswith("."))
        if implicit:
            text = port.name
        elif raw_text:
            text = raw_text
        else:
            text = str(e.syntax) if e.syntax is not None else None
            if text is None:
                conn = getattr(pc, "ifaceConn", None)
                text = conn[0].name if conn and conn[0] is not None else port.name
        # Output/inout connections arrive as `lvalue = <empty>`: keep the lvalue.
        target = e.left if type(e).__name__ == "AssignmentExpression" else e
        expr = None
        if direction != "interface":
            expr = self._expr(loc, target)
            expr.text = text
        return RawConnection(port_name=port.name, expression_text=text,
                             expression_kind=type(e).__name__.removesuffix("Expression"),
                             implicit=implicit, location=location, direction=direction,
                             expr=expr, iface_instance=iface_inst, modport=modport)

    # ------------------------------------------------------- expression export
    def _expr(self, loc: _Locator, e: Any) -> RawExpr:
        """Slang expression -> language-neutral RawExpr. Constant-foldable
        subtrees collapse to CONSTANT; anything not structurally modeled is
        UNKNOWN but keeps its endpoint references as operands (dependencies are
        never dropped)."""
        node = self._expr_node(loc, e)
        node.location = loc.from_range(e.sourceRange)
        if node.text is None:
            node.text = loc.text(node.location)
        return node

    def _expr_node(self, loc: _Locator, e: Any) -> RawExpr:
        k = type(e).__name__
        t = e.type
        width, signed = _width(t), bool(getattr(t, "isSigned", False))
        c = getattr(e, "constant", None)
        if (c is None and k not in ("AssignmentExpression", "NamedValueExpression", "HierarchicalValueExpression")
                and self._ctx is not None):
            # `.constant` is only a lazily filled cache; evaluate to fold literals, parameters, ...
            try:
                v = e.eval(self._ctx)
                c = v if v and str(v) != "<unset>" else None
            except Exception:
                c = None
        if c is not None and k != "AssignmentExpression":
            return RawExpr(kind=ExprKind.CONSTANT, width=width, signed=signed, const=str(c))
        K = ExprKind
        if k in ("NamedValueExpression", "HierarchicalValueExpression"):
            # a reference to a PARAMETER / localparam / genvar / enum value / specparam is a
            # compile-time constant, not a signal: fold it to CONSTANT so `assign net = PARAM`
            # drives the net (otherwise it looked undriven -> false CONN003). Nets, variables and
            # ports stay ENDPOINT_REFERENCE. (Same signal classification as _named_values, l.773.)
            sym = getattr(e, "symbol", None)
            if (sym is not None and self._ctx is not None
                    and getattr(sym, "kind", None) not in (ast.SymbolKind.Net, ast.SymbolKind.Variable,
                                                           ast.SymbolKind.Port, ast.SymbolKind.InterfacePort)):
                try:
                    v = e.eval(self._ctx)
                    if v and str(v) != "<unset>":
                        return RawExpr(kind=K.CONSTANT, width=width, signed=signed, const=str(v))
                except Exception:  # noqa: BLE001 - not foldable: keep it as a reference
                    pass
            return RawExpr(kind=K.ENDPOINT_REFERENCE, width=width, signed=signed,
                           endpoint=e.symbol.hierarchicalPath)
        if k == "ConversionExpression":
            return RawExpr(kind=K.CAST, width=width, signed=signed, implicit=bool(e.isImplicit),
                           operands=[self._expr(loc, e.operand)])
        if k == "RangeSelectExpression":
            lo, sw = _range_select(e)
            kind = K.PART_SELECT if str(e.selectionKind).endswith("Simple") else K.INDEXED_PART_SELECT
            ops = [self._expr(loc, e.value)]
            if lo is None:   # a non-constant base index (`v[i +: 4]`): the index signal is an input of the select (operand 1)
                ops.append(self._expr(loc, e.left))
            return RawExpr(kind=kind, width=width, signed=signed, index_lo=lo, sel_width=sw, operands=ops)
        if k == "ElementSelectExpression":
            vt = e.value.type
            idx = _const_int(e.selector)
            bitsel = bool(vt.isIntegral and (vt.isScalar or vt.isSimpleBitVector))
            ops = [self._expr(loc, e.value)]
            if idx is None:   # `v[n]`: the index signal is an input of the select (operand 1); constant selects are unchanged
                ops.append(self._expr(loc, e.selector))
            return RawExpr(kind=K.BIT_SELECT if bitsel else K.ARRAY_INDEX, width=width,
                           signed=signed, index_lo=idx, sel_width=1 if bitsel else None, operands=ops)
        if k == "ConcatenationExpression":
            return RawExpr(kind=K.CONCATENATION, width=width, signed=signed,
                           operands=[self._expr(loc, o) for o in e.operands])
        if k == "ReplicationExpression":
            return RawExpr(kind=K.REPLICATION, width=width, signed=signed,
                           count=_const_int(e.count), operands=[self._expr(loc, e.concat)])
        if k == "UnaryExpression":
            return RawExpr(kind=K.UNARY_OPERATOR, width=width, signed=signed, op=str(e.op),
                           operands=[self._expr(loc, e.operand)])
        if k == "BinaryExpression":
            return RawExpr(kind=K.BINARY_OPERATOR, width=width, signed=signed, op=str(e.op),
                           operands=[self._expr(loc, e.left), self._expr(loc, e.right)])
        if k == "ConditionalExpression":
            ops = [self._expr(loc, cnd.expr) for cnd in e.conditions]
            return RawExpr(kind=K.TERNARY_OPERATOR, width=width, signed=signed,
                           operands=[*ops, self._expr(loc, e.left), self._expr(loc, e.right)])
        if k == "MemberAccessExpression":
            return RawExpr(kind=K.MEMBER_SELECT, width=width, signed=signed,
                           op=str(e.member.name), operands=[self._expr(loc, e.value)])
        # Not structurally modeled: keep dependencies, flag UNKNOWN.
        refs: dict[str, RawExpr] = {}

        def cb(n: Any) -> None:
            if type(n).__name__ in ("NamedValueExpression", "HierarchicalValueExpression"):
                path = n.symbol.hierarchicalPath
                refs.setdefault(path, RawExpr(kind=K.ENDPOINT_REFERENCE, endpoint=path,
                                              width=_width(n.type)))

        try:
            e.visit(cb)
        except Exception:
            pass
        return RawExpr(kind=K.UNKNOWN, width=width, signed=signed, op=k.removesuffix("Expression"),
                       operands=list(refs.values()))


def _const_int(e: Any) -> int | None:
    c = getattr(e, "constant", None)
    if c is None:
        return None
    try:
        return int(str(c))
    except ValueError:  # x/z or non-integer constant
        return None


def _range_select(e: Any) -> tuple[int | None, int | None]:
    """(lowest selected index, selected width) in the selected object's index space."""
    left, right = _const_int(e.left), _const_int(e.right)
    if left is None or right is None:
        return None, None
    kind = str(e.selectionKind)
    if kind.endswith("Simple"):
        return min(left, right), abs(left - right) + 1
    if kind.endswith("IndexedUp"):
        return left, right
    return left - right + 1, right  # IndexedDown


def _respell_stubs(stubs: dict[str, Any], trees: list[Any]) -> dict[str, str]:
    """VHDL names are case-insensitive and GHDL gives them in lower case; SystemVerilog names are case-sensitive. A
    VHDL entity's declaration is respelled as its SV instances write its parameters and ports
    (``#(.ADDRESS_W(10))``, ``.CLK(clk)``), as a mixed-language simulator matches them. Returns {stub name: new text}
    for the stubs that need it. The names come from the instances' syntax (slang), not from reading text."""
    import re

    wanted = {n.lower(): n for n, b in stubs.items() if b.get("names")}
    if not wanted:
        return {}
    seen: dict[str, dict[str, dict[str, int]]] = {}   # stub -> lower name -> spelling -> uses

    def visit(n: Any) -> None:
        if not str(n.kind).endswith("HierarchyInstantiation"):
            return
        try:
            stub = wanted.get(str(n.type.valueText).lower())
        except Exception:  # noqa: BLE001 - an instantiation of something else
            return
        if stub is None:
            return
        names: list[str] = []
        if n.parameters is not None:
            names += [str(p.name.valueText) for p in n.parameters.parameters
                      if type(p).__name__ == "NamedParamAssignmentSyntax"]
        for inst in n.instances:
            if hasattr(inst, "connections"):
                names += [str(c.name.valueText) for c in inst.connections if type(c).__name__ == "NamedPortConnectionSyntax"]
        for nm in names:
            seen.setdefault(stub, {}).setdefault(nm.lower(), {}).setdefault(nm, 0)
            seen[stub][nm.lower()][nm] += 1

    for t in trees:
        t.root.visit(visit)
    out: dict[str, str] = {}
    for stub, uses in seen.items():
        text = str(stubs[stub]["text"])
        own = {str(x).lower() for x in stubs[stub]["names"]}
        changed = False
        for low, spellings in uses.items():
            best = max(sorted(spellings), key=lambda k: spellings[k])   # the most used spelling (ties: sorted order)
            if low in own and best != low:
                text = re.sub(rf"(?<![\w$]){re.escape(low)}(?![\w$])", best, text)
                changed = True
        if changed:
            out[stub] = text
    return out


def _typeinfo(t: Any) -> dict[str, Any]:
    """Endpoint type facts. Only flat bit vectors/scalars get a range; anything
    else is flagged ``unpacked`` so selects on it are never resolved by guesswork."""
    out: dict[str, Any] = {"width": _width(t), "signed": bool(getattr(t, "isSigned", False)),
                           "msb": None, "lsb": None, "descending": True, "unpacked": False}
    try:
        flat = bool(t.isIntegral and (t.isScalar or t.isSimpleBitVector
                                      or t.isPredefinedInteger or t.isEnum))
        if not flat:
            out["unpacked"] = True
        elif t.isSimpleBitVector and t.hasFixedRange:
            r = t.fixedRange
            out["msb"], out["lsb"], out["descending"] = r.left, r.right, r.left >= r.right
        else:
            out["msb"], out["lsb"] = (out["width"] or 1) - 1, 0
    except Exception:
        out["unpacked"] = True
    return out
