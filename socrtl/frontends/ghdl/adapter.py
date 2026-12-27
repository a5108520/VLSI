"""GHDL frontend (VHDL): analysis and elaboration through ``libghdl`` (the ``pyGHDL`` package), NOT text parsing.

Everything the model contains comes from GHDL's analysed tree (``Iir`` nodes): entities, generics, ports, architectures,
component / entity instantiations with their generic and port maps, concurrent and process signal assignments,
``for`` / ``if`` generate statements. Names, ranges and widths are *evaluated* from that tree with the generics of each
instance (a small evaluator over compiler nodes: literals, generics, + - * / mod rem ** and comparisons); anything that
cannot be evaluated is reported as a diagnostic, never guessed.

Scope of this frontend (what is READ-ONLY / NOT IMPLEMENTED is stated, not hidden):

* hierarchy, ports, signals, connectivity (simple names, slices, indexes, constants, ``open``, ``&``, type conversions,
  operators) and the usual checks work like for SystemVerilog;
* ``case`` generate, ``block`` statements with their own port maps, configurations, ``bind``-like constructs,
  unconstrained arrays, record / array-of-array ports and partial (individual) port associations are NOT modelled and
  produce a diagnostic;
* source anchors for the edit operations (port clause, port / signal declarations, port maps, every use of a port /
  signal) come from GHDL's extended locations and its scanner's tokens; edits that need more (generic maps, statements,
  partial associations) refuse VHDL;
* the process-global libghdl state is initialised once per process; a compile re-initialises it, so use the worker process
  isolation for long-lived servers.
"""

from __future__ import annotations

import ctypes
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from socrtl.frontends.ghdl import sv_decl as _svd
from socrtl.frontends.base import (
    CompileRequest,
    CompileResult,
    ElaborateResult,
    FileFacts,
    FrontendExport,
    FrontendUnavailableError,
    HdlFrontend,
)
from socrtl.frontends.base.export import (
    RawAssignment,
    RawCaseItem,
    RawConnection,
    RawDeclaration,
    RawDeclarator,
    RawDefinition,
    RawDefinitionSyntax,
    RawDiagnostic,
    RawEndpoint,
    RawEvent,
    RawExpr,
    RawFile,
    RawInstance,
    RawLocation,
    RawParameter,
    RawInstanceSyntax,
    RawPort,
    RawPortItem,
    RawProcess,
    RawProcessTree,
    RawRef,
    RawSignal,
    RawStmt,
    RawSyntaxItem,
)
from socrtl.model.schema.enums import ExprKind, Language

_STD_LOGIC_1 = {"std_logic", "std_ulogic", "bit", "boolean"}
_VECTORS = {"std_logic_vector", "std_ulogic_vector", "unsigned", "signed", "bit_vector"}
_INTS = {"integer", "natural", "positive"}


class _Skip(Exception):
    """An object the model cannot represent: a diagnostic is recorded and the construct is skipped."""


class _Return(Exception):
    """``return`` in an evaluated VHDL function."""

    def __init__(self, value: Any) -> None:
        self.value = value


class _Loop(Exception):
    """``exit`` (leave=True) / ``next`` in an evaluated VHDL function."""

    def __init__(self, leave: bool, label: str) -> None:
        self.leave, self.label = leave, label


class _AllNoted(set):
    """A ``noted`` set that contains everything: ``note`` records nothing while it is in place."""

    def __contains__(self, item: object) -> bool:
        return True


class _NoEval(Exception):
    """An evaluated VHDL function did something the evaluator does not model: its value is unknown."""


def _import() -> Any:
    from socrtl.frontends.ghdl.runtime import preload

    preload()  # GNAT runtime from SOCRTL_GHDL_LIBS / .tools/gnat/lib / ... (no LD_LIBRARY_PATH, no root needed)
    try:
        from pyGHDL import libghdl
        from pyGHDL.libghdl import errorout, errorout_memory, files_map, libraries, name_table, utils
        from pyGHDL.libghdl.vhdl import nodes, sem, sem_lib
    except Exception as exc:  # pragma: no cover - depends on the installation
        raise FrontendUnavailableError(
            f"the VHDL frontend needs the pyGHDL package (libghdl): pip install pyghdl ({exc}). "
            "Run `socbuilder doctor` for what is missing and how to fix it without root") from exc

    class NS:  # namespace so the adapter reads like the API
        pass

    ns = NS()
    for k, v in dict(libghdl=libghdl, errorout=errorout, errorout_memory=errorout_memory, files_map=files_map,
                     libraries=libraries, name_table=name_table, utils=utils, nodes=nodes, sem=sem,
                     sem_lib=sem_lib).items():
        setattr(ns, k, v)
    return ns


@dataclass
class _Unit:
    node: int
    kind: str
    name: str
    library: str
    file: str
    entity: str | None = None  # architectures: the entity they belong to


@dataclass
class _Handle:
    g: Any
    request: CompileRequest
    units: list[_Unit] = field(default_factory=list)
    files: dict[str, int] = field(default_factory=dict)  # path -> source file entry
    entities: dict[tuple[str, str], _Unit] = field(default_factory=dict)  # (library, name)
    archs: dict[tuple[str, str], list[_Unit]] = field(default_factory=dict)  # (library, entity)
    packages: list[_Unit] = field(default_factory=list)
    # compat rewrites (project.yaml compat.vhdl_case_select_rewrite): a file compiled from a rewritten copy. Its edits
    # (original byte position, original length, new length), sorted: compiler positions map back to the file on disk
    edits: dict[str, list[tuple[int, int, int]]] = field(default_factory=dict)
    overrides: dict[str, str] = field(default_factory=dict)  # path -> the rewritten copy that was analysed
    tmp: Any = None                                           # keeps the copies' folder alive


def _to_orig(h: "_Handle", path: str, pos: int) -> int:
    """A byte position in the text the compiler saw -> the same place in the file on disk (identity without rewrites)."""
    eds = h.edits.get(path)
    if not eds:
        return pos
    acc = 0
    for opos, olen, nlen in eds:
        spos = opos + acc
        if pos < spos:
            break
        if pos < spos + nlen:
            return opos            # inside the inserted / replaced text: its place in the original
        acc += nlen - olen
    return pos - acc


def _posix(p: str) -> str:
    return Path(p).as_posix()


class GhdlFrontend(HdlFrontend):
    name = "ghdl"
    languages = frozenset({Language.VHDL})

    # ------------------------------------------------------------------ basics
    def version(self) -> str:
        try:
            from pyGHDL import libghdl

            v = libghdl.ghdlVersion
            return str(v() if callable(v) else v)
        except Exception:
            return "unavailable"

    @staticmethod
    def available() -> bool:
        try:
            _import()
            return True
        except FrontendUnavailableError:
            return False

    # ----------------------------------------------------------------- compile
    PLAN_CODE = "ghdl-compat-plan"   # a compile's rewrite plan, for the runner to compile again with it (not shown)

    def compile(self, request: CompileRequest) -> CompileResult:
        import json

        given = request.options.get("compat_edits")
        if given:
            # the second compile of a compat rewrite (the designer agreed): analyse rewritten copies of those files,
            # registered under their own paths; positions are mapped back to the files on disk (which are unchanged)
            import tempfile

            tmp = tempfile.TemporaryDirectory(prefix="socb-vhdl-compat-")
            overrides: dict[str, str] = {}
            edits: dict[str, list[tuple[int, int, int]]] = {}
            notes: list[RawDiagnostic] = []
            for i, (path, plan) in enumerate(sorted(dict(given).items())):   # type: ignore[arg-type]
                data = _read(path)
                out, last, eds = bytearray(), 0, []
                for pos, olen, new in plan["edits"]:
                    nb = str(new).encode("latin-1")
                    out += data[last:pos] + nb
                    last = pos + olen
                    eds.append((pos, olen, len(nb)))
                out += data[last:]
                q = Path(tmp.name) / f"{i:03d}_{Path(path).name}"
                q.write_bytes(bytes(out))
                overrides[path] = q.as_posix()
                edits[path] = eds
                notes.extend(RawDiagnostic.model_validate(n) for n in plan["notes"])
            h, diags = self._analyze_all(request, overrides)
            h.tmp, h.overrides, h.edits = tmp, overrides, edits
            diags.extend(notes)
            return CompileResult(request=request, diagnostics=diags, handle=h)
        h, diags = self._analyze_all(request, {})
        if request.options.get("case_select_rewrite") and any(
                "not locally static" in d.message for d in diags if d.severity in ("error", "fatal")):
            # the designer agreed (project.yaml compat.vhdl_case_select_rewrite): the rewrite of each rejected case
            # statement, for a second compile (libghdl analyses once per process: the runner starts it)
            plan = self._compat_plan(h, diags)
            if plan:
                diags.append(RawDiagnostic(severity="note", stage="parse", code=self.PLAN_CODE, message=json.dumps({
                    path: {"edits": [[pos, olen, new.decode("latin-1")] for pos, olen, new in eds],
                           "notes": [n.model_dump(mode="json") for n in notes]}
                    for path, (_t, eds, notes) in plan.items()})))
        return CompileResult(request=request, diagnostics=diags, handle=h)

    def _analyze_all(self, request: CompileRequest, overrides: dict[str, str]) -> tuple["_Handle", list[RawDiagnostic]]:
        g = _import()
        L = g.libghdl
        # a fresh analysis state for every compile (libghdl is process-global)
        try:
            L.finalize()
        except Exception:
            pass
        try:  # extended locations (`port` / `begin` / `=>` ...): the anchors of the edit operations
            from pyGHDL.libghdl import flags as _flags

            _flags.Flag_Elocations.value = True
        except Exception:
            pass
        L.initialize()
        std = str(request.options.get("std", "08"))
        L.set_option(f"--std={std}")
        for opt in request.options.get("ghdl_options", []) or []:
            L.set_option(str(opt))
        if L.analyze_init_status() != 0:
            raise FrontendUnavailableError("libghdl could not initialise its libraries (std/ieee not found)")
        g.errorout_memory.Install_Handler()

        h = _Handle(g=g, request=request, overrides=dict(overrides))
        diags: list[RawDiagnostic] = []
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(32) as ex:   # existence in parallel (a network share is slow per file)
            present = dict(zip((_posix(s.path) for s in request.sources),
                               ex.map(lambda s: Path(_posix(s.path)).is_file(), request.sources)))
        if "-fsynopsys" in [str(o) for o in (request.options.get("ghdl_options") or [])]:
            stub = Path(__file__).with_name("stubs") / "synopsys_attributes.vhd"
            self._analyze_file(h, str(stub), "synopsys", diags, True)
            h.files.pop(_posix(str(stub)), None)
            h.units = [u for u in h.units if u.library != "synopsys"]   # not part of the design model
            diags.append(RawDiagnostic(severity="note", stage="parse", code="ghdl-synopsys-attributes",
                                       message="-fsynopsys: library synopsys has SoC Builder's stub of the Synopsys "
                                               "'attributes' package (synthesis attribute declarations only)"))
        for src in request.sources:
            try:
                self._analyze_file(h, src.path, src.library, diags, present.get(_posix(src.path)))
            except Exception as exc:  # noqa: BLE001 - libghdl raised internally: say where, stop (its state is unreliable)
                diags.extend(self._messages(h))
                diags.append(RawDiagnostic(
                    severity="error", stage="parse", code="ghdl-internal-error",
                    message=f"GHDL (libghdl {self.version()}) failed internally while analysing {_posix(src.path)}: "
                            f"{str(exc).splitlines()[0]}. This is a GHDL limitation, not necessarily an error in the "
                            f"file; GHDL printed the construct it could not handle just before (see the log). Another "
                            f"VHDL standard may avoid it (project.yaml compiler: ghdl: std: 93c / 08). The remaining "
                            f"{len(request.sources) - request.sources.index(src) - 1} VHDL file(s) were not analysed."))
                break
        diags.extend(self._hints(diags, str(request.options.get("std", "08")), bool(request.options.get("case_select_rewrite"))))
        return h, diags

    @staticmethod
    def _hints(diags: list[RawDiagnostic], std: str, rewrite_on: bool = False) -> list[RawDiagnostic]:
        """GHDL says an option would accept the code: one note each, with the project.yaml setting to use."""
        text = "\n".join(d.message for d in diags if d.severity in ("error", "fatal"))
        out = []
        for needle, what in (("needs the -fsynopsys option", "ghdl_options: [-fsynopsys] (Synopsys std_logic_arith / "
                                                               "std_logic_unsigned packages)"),
                             ("-fexplicit option", "ghdl_options: [-fexplicit] (explicit operators hide implicit ones, "
                                                   "as commercial tools do)"),
                             ("not locally static", "std: '08' (VHDL-2008 relaxes the locally-static rules), or "
                                                    "rewrite each such case statement as the ghdl-rewrite-hint notes show "
                                                    "(option 1: in the RTL); or, if the designer agrees, let SoC Builder "
                                                    "rewrite them for its own compile only, files unchanged (option 2: "
                                                    "project.yaml compat: {vhdl_case_select_rewrite: true}; the app asks)"
                                                    if std not in ("08", "19") and not rewrite_on else "")):
            if needle in text and what:
                out.append(RawDiagnostic(severity="note", stage="parse", code="ghdl-option-hint",
                                         message=f"GHDL suggests an option: in project.yaml set compiler: ghdl: {what}"))
        out.extend(GhdlFrontend._case_rewrites(diags))
        return out

    # ------------------------------------------------------- compat rewrite (option 2: the designer agreed)
    @staticmethod
    def _scan(h: "_Handle", path: str) -> list[tuple[str, int, int]]:
        """GHDL's scanner over a file analysed in ``h``: (token, start byte, end byte); comments skipped."""
        from pyGHDL.libghdl.vhdl import scanner as S
        from pyGHDL.libghdl.vhdl import tokens as T

        out: list[tuple[str, int, int]] = []
        sfe = h.files.get(path)
        if sfe:
            S.Set_File(sfe)
            try:
                while True:
                    S.Scan()
                    t = S.Current_Token.value
                    if t == T.Tok.Eof:
                        break
                    out.append((T.Tok(t).name, S.Get_Token_Position(), S.Get_Position()))
            finally:
                S.Close_File()
        return out

    def _case_types(self, h: "_Handle", path: str) -> dict[int, str]:
        """Case statements of a file (analysed tree): line -> the name of the selector's base type (e.g.
        std_logic_vector), when the selector is an array slice."""
        from pyGHDL.libghdl import utils as U
        from pyGHDL.libghdl.vhdl import nodes_meta as M

        g = h.g
        N = g.nodes
        out: dict[int, str] = {}
        seen: set[int] = set()
        stack = [u.node for u in h.units if u.file == path]
        while stack:
            x = stack.pop()
            if x == N.Null_Iir or x in seen:
                continue
            seen.add(x)
            if g.utils.kind_image(N.Get_Kind(x)) == "Case_Statement":
                try:
                    e = N.Get_Expression(x)
                    if g.utils.kind_image(N.Get_Kind(e)) == "Slice_Name":
                        base = N.Get_Type(e)
                        for _ in range(20):   # up to the base array type (a slice's type is an anonymous subtype)
                            if not g.utils.kind_image(N.Get_Kind(base)).endswith("Subtype_Definition"):
                                break
                            parent = N.Get_Parent_Type(base)
                            if parent == N.Null_Iir:
                                break
                            base = parent
                        decl = N.Get_Type_Declarator(base)
                        if decl != N.Null_Iir and N.Get_Identifier(decl):
                            loc = N.Get_Location(x)
                            sfe = g.files_map.Location_To_File(loc)
                            out[g.files_map.Location_File_To_Line(loc, sfe)] = g.name_table.Get_Name_Ptr(N.Get_Identifier(decl))
                except Exception:  # noqa: BLE001 - not this one
                    pass
            for f in U.fields_iter(x):
                typ = M.get_field_type(f)
                attr = M.get_field_attribute(f)
                if typ == M.types.Iir:
                    if attr == M.Attr.ANone:
                        stack.append(M.Get_Iir(x, f))
                    elif attr == M.Attr.Chain:
                        c = M.Get_Iir(x, f)
                        while c != N.Null_Iir:
                            stack.append(c)
                            c = N.Get_Chain(c)
                elif typ in (M.types.Iir_List, M.types.Iir_Flist) and attr == M.Attr.ANone:
                    lst = U.list_iter(M.Get_Iir_List(x, f)) if typ == M.types.Iir_List else U.flist_iter(M.Get_Iir_Flist(x, f))
                    stack.extend(lst)
        return out

    def _compat_plan(self, h: "_Handle", diags: list[RawDiagnostic]) -> dict[str, tuple[bytes, list, list]]:  # (unused, edits, notes)
        """For each case statement GHDL rejected as 'choice subtype is not locally static': the same rewrite as the
        ghdl-rewrite-hint suggests, made in a copy of the file - the selector copied into a constrained variable
        declared before the body's ``begin``. Positions come from GHDL's scanner, the selector's type from the analysed
        tree; nothing parses VHDL text. Lines are kept (each change stays on its line), so line numbers match the file
        on disk. Returns path -> (b"", edits (pos, orig len, new bytes), notes); a case statement that cannot be rewritten so is left
        as it is (its error stays)."""
        wanted: dict[str, set[int]] = {}
        for d in diags:
            if d.severity in ("error", "fatal") and "not locally static" in d.message and d.location is not None:
                wanted.setdefault(_posix(d.location.file), set()).add(d.location.start_byte)
        plan: dict[str, tuple[bytes, list, list]] = {}
        for path, errs in wanted.items():
            data = _read(path)
            toks = self._scan(h, path)
            types = self._case_types(h, path)
            changes: list[tuple[int, int, bytes]] = []   # (orig pos, orig len, new bytes)
            notes: list[RawDiagnostic] = []
            done: set[int] = set()
            for e in sorted(errs):
                ci = max((i for i, t in enumerate(toks) if t[0] == "Case" and t[1] <= e), default=None)
                if ci is None or ci in done:
                    continue
                depth, ii = 0, None
                for j in range(ci + 1, len(toks)):
                    k = toks[j][0]
                    depth += k == "Left_Paren"
                    depth -= k == "Right_Paren"
                    if k == "Is" and depth == 0:
                        ii = j
                        break
                bi = max((i for i in range(ci) if toks[i][0] == "Begin"), default=None)
                if ii is None or bi is None or toks[ii - 1][0] != "Right_Paren":
                    continue
                # the slice's range: the last parenthesised group of the selector
                depth, lp = 0, None
                for j in range(ii - 1, ci, -1):
                    k = toks[j][0]
                    depth += k == "Right_Paren"
                    depth -= k == "Left_Paren"
                    if depth == 0:
                        lp = j
                        break
                line = data.count(b"\n", 0, toks[ci][1]) + 1
                tname = types.get(line)
                if lp is None or not tname:
                    continue
                done.add(ci)
                sel = data[toks[ci + 1][1]:toks[ii - 1][2]]
                rng = data[toks[lp][2]:toks[ii - 1][1]].strip()
                var = f"socb_case_sel_{line}".encode()
                # a labelled case: the assignment goes before the label (`lbl: case ...` keeps its label)
                at = toks[ci - 2][1] if ci >= 2 and toks[ci - 1][0] == "Colon" and toks[ci - 2][0] == "Identifier" else toks[ci][1]
                changes.append((toks[bi][1], 0, b"variable " + var + b" : " + tname.encode() + b"(" + rng + b"); "))
                changes.append((at, 0, var + b" := " + sel + b"; "))
                changes.append((toks[ci + 1][1], toks[ii - 1][2] - toks[ci + 1][1], var))
                blines = data.count(b"\n", 0, toks[bi][1]) + 1
                notes.append(RawDiagnostic(
                    severity="warning", stage="parse", code="ghdl-compat-rewrite",
                    location=RawLocation(file=path, start_byte=toks[ci][1], end_byte=toks[ii][2], start_line=line,
                                         start_col=toks[ci][1] - (data.rfind(b"\n", 0, toks[ci][1]) + 1) + 1,
                                         end_line=line, end_col=toks[ii][2] - (data.rfind(b"\n", 0, toks[ii][2]) + 1) + 1,
                                         origin="direct"),
                    message=(f"compat rewrite (project.yaml compat.vhdl_case_select_rewrite, agreed by the designer): "
                             f"SoC Builder compiled the case statement at line {line} as "
                             f"'{var.decode()} := {sel.decode(errors='replace')}; case {var.decode()} is' with "
                             f"'variable {var.decode()} : {tname}({rng.decode(errors='replace')});' before the 'begin' at "
                             f"line {blines}, for its own compile only - the file on disk is unchanged (option 1: make "
                             f"this change in the RTL). Same behaviour for every input. SoC Builder does not edit this "
                             f"file while it is compiled from a rewritten copy.")))
            if not changes:
                continue
            changes.sort(key=lambda c: (c[0], c[1]))
            plan[path] = (b"", changes, notes)
        return plan

    _CASE = re.compile(r"\bcase\s+(.+?)\s+is\b", re.IGNORECASE)
    _SLICE = re.compile(r"\((.+)\)\s*$")

    @staticmethod
    def _case_rewrites(diags: list[RawDiagnostic]) -> list[RawDiagnostic]:
        """VHDL-93: `case x(6 downto 0) is` on an unconstrained `x` is 'choice subtype is not locally static' (VHDL-2008
        and commercial simulators accept it). For each such case statement: the rewrite that any standard accepts -
        copy the selector into a constrained variable first. A suggestion only: nothing is changed."""
        out: list[RawDiagnostic] = []
        seen: set[tuple[str, int]] = set()
        lines: dict[str, list[str]] = {}
        for d in diags:
            if "not locally static" not in d.message or d.location is None:
                continue
            f = d.location.file
            if f not in lines:
                try:
                    lines[f] = Path(f).read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    lines[f] = []
            src = lines[f]
            # the error points at a choice: the case statement is the nearest `case ... is` above it
            hit, at = None, d.location.start_line
            for n in range(min(at, len(src)), max(0, at - 400), -1):
                hit = GhdlFrontend._CASE.search(src[n - 1])
                if hit:
                    at = n
                    break
            if hit is None or (f, at) in seen:
                continue
            seen.add((f, at))
            sel = hit.group(1).strip()
            rng = GhdlFrontend._SLICE.search(sel)
            decl = f"std_logic_vector({rng.group(1)})" if rng else "<the selector's subtype>"
            out.append(RawDiagnostic(
                severity="note", stage="parse", code="ghdl-rewrite-hint",
                location=d.location,
                message=(f"suggested rewrite of the case statement at line {at} (VHDL-93 safe; nothing is changed): "
                         f"in the declarative part of the enclosing "
                         f"process / function add\n      variable case_sel_{at} : {decl};\n    then replace that line with\n"
                         f"      case_sel_{at} := {sel};\n      case case_sel_{at} is")))
        return out

    def _analyze_file(self, h: _Handle, path: str, library: str, diags: list[RawDiagnostic],
                      present: bool | None = None) -> None:
        g = h.g
        N = g.nodes
        p = _posix(path)
        if not (Path(p).is_file() if present is None else present):
            diags.append(RawDiagnostic(severity="error", stage="parse", code="ghdl-missing-file",
                                       message=f"source file not found: {p}"))
            return
        lib = (library or "work").lower()
        g.libraries.Work_Library_Name.value = g.name_table.Get_Identifier(lib)
        g.libraries.Load_Work_Library(False)
        fid = g.name_table.Get_Identifier(h.overrides.get(p, p))   # a compat-rewritten copy: read it, keep the path
        sfe = g.files_map.Read_Source_File(g.name_table.Null_Identifier, fid)
        if sfe == 0:
            diags.append(RawDiagnostic(severity="error", stage="parse", code="ghdl-read",
                                       message=f"cannot read {p}"))
            return
        h.files[p] = sfe
        g.errorout_memory.Clear_Errors()
        tree = g.sem_lib.Load_File(sfe)
        new_units: list[int] = []
        if tree != N.Null_Iir:
            unit = N.Get_First_Design_Unit(tree)
            N.Set_First_Design_Unit(tree, N.Null_Iir)
            while unit != N.Null_Iir:
                nxt = N.Get_Chain(unit)
                N.Set_Chain(unit, N.Null_Iir)
                lu = N.Get_Library_Unit(unit)
                if lu != N.Null_Iir and N.Get_Identifier(unit) != g.name_table.Null_Identifier:
                    g.libraries.Add_Design_Unit_Into_Library(unit, False)
                    new_units.append(unit)
                unit = nxt
        for u in new_units:
            g.sem.Semantic(u)
            N.Set_Date_State(u, N.DateStateType.Analyze)
        for u in new_units:
            self._register(h, u, lib, p)
        diags.extend(self._messages(h))

    def _register(self, h: _Handle, unit: int, lib: str, path: str) -> None:
        g = h.g
        N = g.nodes
        lu = N.Get_Library_Unit(unit)
        kind = g.utils.kind_image(N.Get_Kind(lu))
        name = g.name_table.Get_Name_Ptr(N.Get_Identifier(lu)) if N.Get_Identifier(lu) else "?"
        u = _Unit(node=lu, kind=kind, name=name, library=lib, file=path)
        h.units.append(u)
        if kind == "Entity_Declaration":
            h.entities[(lib, name)] = u
        elif kind == "Architecture_Body":
            ent = N.Get_Entity_Name(lu)
            ename = g.name_table.Get_Name_Ptr(N.Get_Identifier(ent)) if N.Get_Identifier(ent) else "?"
            u.entity = ename
            h.archs.setdefault((lib, ename), []).append(u)
        elif kind == "Package_Declaration":
            h.packages.append(u)

    def _messages(self, h: _Handle) -> list[RawDiagnostic]:
        g = h.g
        out: list[RawDiagnostic] = []
        ids = {m.value: m.name for m in g.errorout.Msgid}
        for i in range(1, g.errorout_memory.Get_Nbr_Messages() + 1):
            r = g.errorout_memory.Get_Error_Record(i)
            if r.group == g.errorout_memory.Msg_Related:
                continue
            name = ids.get(r.id, "Msgid_Error")
            sev = "error" if name in ("Msgid_Error", "Msgid_Fatal") else "note" if name == "Msgid_Note" else "warning"
            loc = self._loc_from_record(h, r)
            out.append(RawDiagnostic(severity=sev, stage="parse", code="ghdl-" + name.split("_", 1)[-1].lower(),
                                     message=g.errorout_memory.Get_Error_Message(i), location=loc))
        g.errorout_memory.Clear_Errors()
        return out

    def _loc_from_record(self, h: _Handle, r: Any) -> RawLocation | None:
        if not r.file or not r.line:
            return None
        g = h.g
        path = self._path_of(h, r.file)
        if path is None:
            return None
        data = _read(path)
        line_start = _line_start(data, r.line)
        start = line_start + r.offset
        end = start + max(r.length, 1)
        return RawLocation(file=path, start_byte=start, end_byte=end, start_line=r.line, start_col=r.offset + 1,
                           end_line=r.line, end_col=r.offset + 1 + max(r.length, 1), origin="direct")

    @staticmethod
    def _path_of(h: _Handle, sfe: int) -> str | None:
        for p, e in h.files.items():
            if e == sfe:
                return p
        return None

    # --------------------------------------------------------------- elaborate
    def elaborate(self, compiled: CompileResult) -> ElaborateResult:
        out = ElaborateResult(request=compiled.request, diagnostics=list(compiled.diagnostics), handle=compiled.handle)
        if compiled.has_errors:
            return out
        h: _Handle = compiled.handle  # type: ignore[assignment]
        top = compiled.request.top.lower()
        if not any(n == top for (_, n) in h.entities) and compiled.request.options.get("mixed"):
            out.elaborated = True  # SystemVerilog-led design: the VHDL entities are exported as interfaces only
            return out
        if not any(n == top for (_, n) in h.entities):
            out.diagnostics.append(RawDiagnostic(
                severity="error", stage="elaborate", code="ghdl-top-not-found",
                message=f"top entity '{compiled.request.top}' is not defined by the VHDL sources"))
            return out
        out.elaborated = True
        return out

    # ------------------------------------------------------------------ export
    def export_model(self, result: ElaborateResult) -> FrontendExport:
        h: _Handle = result.handle  # type: ignore[assignment]
        exp = FrontendExport(frontend=self.name, frontend_version=self.version(),
                             succeeded=bool(result.elaborated) and not result.has_errors,
                             diagnostics=list(result.diagnostics))
        if h is not None:
            exp.files = self._export_files(h)
        if not exp.succeeded:
            return exp
        w = _Walker(self, h, exp)
        w.run(result.request)
        return exp

    def _export_files(self, h: _Handle) -> list[RawFile]:
        g = h.g
        out = []
        for p, sfe in sorted(h.files.items()):
            data = _read(p)
            try:
                n = g.files_map.Get_File_Length(sfe)
                seen = ctypes.string_at(g.files_map.Get_File_Buffer_voidp(sfe), n)
            except Exception:
                seen = b""
            out.append(RawFile(path=p, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data),
                               bytes_match_compiler_text=(seen == data), included=False))
        return out

    # --------------------------------------------------------------- file facts
    def file_facts(self, request: CompileRequest) -> list[FileFacts]:
        """Per file: the design units it defines, and the packages / entities it needs (``use`` clauses, entity and
        component instantiations). Taken from the analysed tree, so the dependency order is the compiler's.
        libghdl is process-global: call this from a fresh process (the build service uses the compile worker)."""
        comp = self.compile(request)
        h: _Handle = comp.handle  # type: ignore[assignment]
        g = h.g
        N = g.nodes
        facts: dict[str, FileFacts] = {_posix(s.path): FileFacts(path=_posix(s.path)) for s in request.sources}
        for u in h.units:
            f = facts.setdefault(u.file, FileFacts(path=u.file))
            if u.kind == "Entity_Declaration" and u.name not in f.modules:
                f.modules.append(u.name)
            elif u.kind == "Package_Declaration":
                f.defines_packages.append(u.name)
            elif u.kind == "Architecture_Body" and u.entity not in f.entities_of:
                f.entities_of.append(u.entity or "?")
            for dep in _dependencies(h, u):
                lib, _, name = dep.partition(".")
                if lib in ("ieee", "std"):  # the standard libraries are not project sources
                    continue
                if name not in f.packages and name not in f.modules:
                    f.packages.append(name)
        return list(facts.values())


# ------------------------------------------------------------------- helpers
_FILE_CACHE: dict[str, bytes] = {}


def _read(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        return b""


def _line_start(data: bytes, line: int) -> int:
    pos = 0
    for _ in range(line - 1):
        nl = data.find(b"\n", pos)
        if nl < 0:
            return len(data)
        pos = nl + 1
    return pos


def _dependencies(h: _Handle, u: _Unit) -> list[str]:
    """Units a design unit needs, as 'library.name': packages named by ``use`` clauses, the entity of an architecture,
    and every entity it instantiates."""
    g = h.g
    N = g.nodes
    out: list[str] = []
    unit = N.Get_Design_Unit(u.node)
    item = N.Get_Context_Items(unit)
    while item != N.Null_Iir:
        if g.utils.kind_image(N.Get_Kind(item)) == "Use_Clause":
            sel = N.Get_Selected_Name(item)
            # `use lib.pkg.all` / `use lib.pkg.item`: the package is the prefix that names a package declaration
            probe = sel
            while probe != N.Null_Iir:
                ent = N.Get_Named_Entity(probe) if g.utils.kind_image(N.Get_Kind(probe)) in ("Simple_Name", "Selected_Name") else N.Null_Iir
                if ent != N.Null_Iir and g.utils.kind_image(N.Get_Kind(ent)) == "Package_Declaration":
                    out.append(f"{_library_of(h, ent)}.{g.name_table.Get_Name_Ptr(N.Get_Identifier(ent))}")
                    break
                probe = N.Get_Prefix(probe) if g.utils.kind_image(N.Get_Kind(probe)) in ("Selected_Name", "Selected_By_All_Name") else N.Null_Iir
        item = N.Get_Chain(item)
    if u.kind == "Architecture_Body":
        out.append(f"{u.library}.{u.entity}")
        for inst in _all_instantiations(h, u.node):
            t = _instantiated_entity(h, inst)
            if t is not None:
                out.append(f"{t.library}.{t.name}")
    return list(dict.fromkeys(out))


def _library_of(h: _Handle, node: int) -> str:
    for u in h.units:
        if u.node == node:
            return u.library
    return "ieee"


def _all_instantiations(h: _Handle, arch: int) -> list[int]:
    g = h.g
    N = g.nodes
    out: list[int] = []

    def walk(chain: int) -> None:
        s = chain
        while s != N.Null_Iir:
            k = g.utils.kind_image(N.Get_Kind(s))
            if k == "Component_Instantiation_Statement":
                out.append(s)
            elif k in ("For_Generate_Statement", "If_Generate_Statement", "Case_Generate_Statement"):
                if k == "If_Generate_Statement":
                    c = s
                    while c != N.Null_Iir:
                        walk(N.Get_Concurrent_Statement_Chain(N.Get_Generate_Statement_Body(c)))
                        c = N.Get_Generate_Else_Clause(c)
                else:
                    body = N.Get_Generate_Statement_Body(s)
                    if body != N.Null_Iir:
                        walk(N.Get_Concurrent_Statement_Chain(body))
            elif k == "Block_Statement":
                walk(N.Get_Concurrent_Statement_Chain(s))
            s = N.Get_Chain(s)

    walk(N.Get_Concurrent_Statement_Chain(arch))
    return out


def _instantiated_entity(h: _Handle, inst: int) -> _Unit | None:
    g = h.g
    N = g.nodes
    iu = N.Get_Instantiated_Unit(inst)
    k = g.utils.kind_image(N.Get_Kind(iu))
    ent = N.Null_Iir
    if k == "Entity_Aspect_Entity":
        ent = N.Get_Named_Entity(N.Get_Entity_Name(iu))
    elif k in ("Simple_Name", "Selected_Name"):
        comp = N.Get_Named_Entity(iu)
        if comp != N.Null_Iir:
            cname = g.name_table.Get_Name_Ptr(N.Get_Identifier(comp))
            for (lib, name), u in h.entities.items():
                if name == cname:
                    return u
        return None
    for u in h.entities.values():
        if ent != N.Null_Iir and u.node == ent:
            return u
    return None


# ---------------------------------------------------------------- the walker
class _Walker:
    """Elaborates the design starting at the top entity and fills the FrontendExport."""

    def __init__(self, fe: GhdlFrontend, h: _Handle, exp: FrontendExport) -> None:
        self.fe, self.h, self.exp = fe, h, exp
        self.g = h.g
        self.N = h.g.nodes
        self.defs: dict[str, RawDefinition] = {}
        self._data: dict[str, bytes] = {}
        self._toks: dict[str, list[tuple[str, int, int]]] = {}
        self.noted: set[str] = set()

    # ------------------------------------------------------------ small tools
    def kind(self, n: int) -> str:
        # Get_Kind ASSERTS that the node is not null, and on Linux a failed libghdl assertion ends the worker process
        # ("raised ADA.ASSERTIONS.ASSERTION_ERROR : vhdl-nodes.adb:875"). A null node has kind "Null_Iir", matches
        # no real kind, and leaves a note saying which code asked, so the place can be fixed
        if not n or n == self.N.Null_Iir:
            import traceback

            fr = traceback.extract_stack(limit=4)[:-1]
            at = " < ".join(f"{f.name}:{f.lineno}" for f in reversed(fr))
            self.note("ghdl-null-node", f"internal: a null VHDL node was examined ({at}); the construct is not modelled")
            return "Null_Iir"
        return self.g.utils.kind_image(self.N.Get_Kind(n))

    def ident(self, n: int) -> str:
        i = self.N.Get_Identifier(n)
        return self.g.name_table.Get_Name_Ptr(i) if i else "?"

    def chain(self, n: int):
        while n != self.N.Null_Iir:
            yield n
            n = self.N.Get_Chain(n)

    def generics(self, n: int):
        """The CONSTANT generics of an entity / component. VHDL-2008 type, function, procedure and package generics
        have no value, default or subtype: libghdl asserts (and the process ends) when those fields are read."""
        for g in self.chain(self.N.Get_Generic_Chain(n)):
            if self.kind(g) == "Interface_Constant_Declaration":
                yield g

    def note(self, code: str, msg: str, node: int | None = None, sev: str = "warning") -> None:
        key = f"{code}:{msg}"
        if key in self.noted:
            return
        self.noted.add(key)
        self.exp.diagnostics.append(RawDiagnostic(severity=sev, stage="elaborate", code=code, message=msg,
                                                  location=self.loc(node) if node else None))  # type: ignore[arg-type]

    def loc(self, n: int, length: int | None = None) -> RawLocation | None:
        g = self.g
        try:
            location = self.N.Get_Location(n)
            sfe = g.files_map.Location_To_File(location)
            path = GhdlFrontend._path_of(self.h, sfe)
            if path is None:
                return None
            pos = g.files_map.Location_File_To_Pos(location, sfe)
            line = g.files_map.Location_File_To_Line(location, sfe)
            col = g.files_map.Location_File_Line_To_Col(location, sfe, line)
        except Exception:
            return None
        if path in self.h.edits:   # compiled from a rewritten copy: the place in the file on disk
            pos = _to_orig(self.h, path, pos)
            data = self._data.get(path)
            if data is None:
                data = self._data[path] = _read(path)
            col = pos - (data.rfind(b"\n", 0, pos) + 1) + 1
        if length is None:
            try:
                length = len(self.ident(n))
            except Exception:
                length = 1
        length = max(length, 1)
        return RawLocation(file=path, start_byte=pos, end_byte=pos + length, start_line=line, start_col=col,
                           end_line=line, end_col=col + length, origin="direct")

    # ------------------------------------------------------------ source anchors (for the edit operations)
    # Positions come from the compiler: node locations (with GHDL's extended locations) and GHDL's own scanner for the
    # punctuation between them (`;` / `,` / parentheses). Nothing here parses VHDL text.
    def toks(self, path: str) -> list[tuple[str, int, int]]:
        """The token stream of a file, from GHDL's scanner: (token name, start byte, end byte); comments are skipped."""
        if path in self._toks:
            return self._toks[path]
        from pyGHDL.libghdl.vhdl import scanner as S
        from pyGHDL.libghdl.vhdl import tokens as T

        out: list[tuple[str, int, int]] = []
        sfe = self.h.files.get(path)
        if sfe:
            S.Set_File(sfe)
            try:
                while True:
                    S.Scan()
                    t = S.Current_Token.value
                    if t == T.Tok.Eof:
                        break
                    out.append((T.Tok(t).name, _to_orig(self.h, path, S.Get_Token_Position()),
                                _to_orig(self.h, path, S.Get_Position())))
            finally:
                S.Close_File()
        self._toks[path] = out
        return out

    def pos_of(self, location: int) -> tuple[str, int] | None:
        """(file, byte offset) of a compiler location."""
        g = self.g
        if not location:
            return None
        try:
            sfe = g.files_map.Location_To_File(location)
            path = GhdlFrontend._path_of(self.h, sfe)
            return (path, _to_orig(self.h, path, g.files_map.Location_File_To_Pos(location, sfe))) if path else None
        except Exception:
            return None

    def span(self, path: str, start: int, end: int) -> RawLocation:
        data = self._data.get(path)
        if data is None:
            data = self._data[path] = _read(path)
        ls = data.rfind(b"\n", 0, start) + 1
        le = data.rfind(b"\n", 0, end) + 1
        return RawLocation(file=path, start_byte=start, end_byte=end, start_line=data.count(b"\n", 0, start) + 1,
                           start_col=start - ls + 1, end_line=data.count(b"\n", 0, end) + 1, end_col=end - le + 1,
                           origin="direct")

    def tspan(self, path: str, t: tuple[str, int, int]) -> RawLocation:
        return self.span(path, t[1], t[2])

    @staticmethod
    def tok_at(toks: list[tuple[str, int, int]], pos: int) -> int:
        """Index of the first token starting at or after ``pos``."""
        import bisect

        return bisect.bisect_left([t[1] for t in toks], pos) if toks else 0

    @staticmethod
    def tok_match(toks: list[tuple[str, int, int]], i: int) -> int | None:
        """Index of the `)` closing the `(` at ``i``."""
        depth = 0
        for j in range(i, len(toks)):
            if toks[j][0] == "Left_Paren":
                depth += 1
            elif toks[j][0] == "Right_Paren":
                depth -= 1
                if depth == 0:
                    return j
        return None

    @staticmethod
    def tok_item_end(toks: list[tuple[str, int, int]], i: int, sep: str) -> int | None:
        """Index of the separator (``sep`` at nesting 0) or of the list's closing `)` that ends the item starting at ``i``."""
        depth = 0
        for j in range(i, len(toks)):
            k = toks[j][0]
            if k == "Left_Paren":
                depth += 1
            elif k == "Right_Paren":
                if depth == 0:
                    return j
                depth -= 1
            elif k == sep and depth == 0:
                return j
        return None

    def _definition_syntax(self, ent: _Unit, arch: _Unit | None) -> RawDefinitionSyntax | None:
        """Where a port / signal declaration of this entity can be inserted or removed. ``header`` = the port clause
        (`port ( ... );`), ``semi`` = the token after which a port clause goes when there is none (or the clause's `;`),
        ``begin`` = the architecture's `begin`."""
        from pyGHDL.libghdl.vhdl import elocations as E

        N = self.N
        e = ent.node
        try:
            start = self.pos_of(E.Get_Start_Location(e))
        except Exception:
            return None  # no extended locations: no anchors (the edit operations then refuse)
        if start is None:
            return None
        path = start[0]
        toks = self.toks(path)
        syn = RawDefinitionSyntax(name=self.loc(e), ports_style="none")
        st0 = toks[self.tok_at(toks, start[1])] if toks else None
        syn.context_at = self.tspan(path, st0) if st0 and st0[0] == "Entity" else None
        syn.context = sorted(set(self._context(e)) | (set(self._context(arch.node)) if arch is not None else set()))
        pl = self.pos_of(E.Get_Port_Location(e))
        if pl is not None:
            i = self.tok_at(toks, pl[1])
            k = self.tok_match(toks, i + 1) if i + 1 < len(toks) and toks[i][0] == "Port" else None
            if k is None:
                return None
            syn.ports_style = "ansi"
            syn.open_paren, syn.close_paren = self.tspan(path, toks[i + 1]), self.tspan(path, toks[k])
            end = toks[k + 1] if k + 1 < len(toks) and toks[k + 1][0] == "Semi_Colon" else toks[k]
            syn.semi = self.tspan(path, end)
            syn.header = self.span(path, toks[i][1], end[2])
            groups: dict[int, list[int]] = {}
            for p in self.chain(N.Get_Port_Chain(e)):
                ps = self.pos_of(E.Get_Start_Location(p))
                if ps is None:
                    return None
                stop = self.tok_item_end(toks, self.tok_at(toks, ps[1]), "Semi_Colon")
                if stop is None:
                    return None
                groups.setdefault(stop, []).append(p)
                g0 = groups[stop][0]
                s0 = self.pos_of(E.Get_Start_Location(g0))[1]  # type: ignore[index]
                syn.port_items.append(RawPortItem(
                    name=self.ident(p), ordinal=len(syn.port_items), item=self.span(path, s0, toks[stop - 1][2]),
                    declarator=self.loc(p),
                    comma_after=self.tspan(path, toks[stop]) if toks[stop][0] == "Semi_Colon" else None))
        else:
            gl = self.pos_of(E.Get_Generic_Location(e))
            anchor = None
            if gl is not None:
                i = self.tok_at(toks, gl[1])
                k = self.tok_match(toks, i + 1)
                if k is not None and k + 1 < len(toks) and toks[k + 1][0] == "Semi_Colon":
                    anchor = toks[k + 1]
            else:
                i = self.tok_at(toks, start[1])
                anchor = next((t for t in toks[i:i + 4] if t[0] == "Is"), None)
            if anchor is None:
                return None
            syn.semi = self.tspan(path, anchor)
        if arch is not None:
            a = arch.node
            bl = self.pos_of(E.Get_Begin_Location(a))
            if bl is not None:
                at = self.toks(bl[0])
                syn.begin = self.tspan(bl[0], at[self.tok_at(at, bl[1])])
            stmts: dict[tuple[str, int], RawDeclaration] = {}
            for d in self.chain(N.Get_Declaration_Chain(a)):
                if self.kind(d) != "Signal_Declaration":
                    continue
                ds = self.pos_of(E.Get_Start_Location(d))
                if ds is None:
                    continue
                dt = self.toks(ds[0])
                stop = self.tok_item_end(dt, self.tok_at(dt, ds[1]), "Semi_Colon")
                if stop is None or dt[stop][0] != "Semi_Colon":
                    continue
                key = (ds[0], stop)
                if key not in stmts:
                    stmts[key] = RawDeclaration(kind="net", statement=self.span(ds[0], ds[1], dt[stop][2]))
                    syn.declarations.append(stmts[key])
                stmts[key].declarators.append(RawDeclarator(
                    name=self.ident(d), location=self.loc(d), has_initializer=N.Get_Default_Value(d) != N.Null_Iir))
        return syn

    def _context(self, unit: int) -> list[str]:
        """The context clause of a library unit: "ieee" for `library ieee;`, "ieee.numeric_std" for
        `use ieee.numeric_std.all;` (a context reference such as ieee.ieee_std_context counts as its name)."""
        N = self.N
        out: list[str] = []

        def dotted(n: int) -> str:
            k = self.kind(n)
            if k in ("Selected_By_All_Name",):
                return dotted(N.Get_Prefix(n))
            if k == "Selected_Name":
                return f"{dotted(N.Get_Prefix(n))}.{self.ident(n)}"
            return self.ident(n)

        try:
            item = N.Get_Context_Items(N.Get_Design_Unit(unit))
        except Exception:
            return out
        for c in self.chain(item):
            k = self.kind(c)
            if k == "Library_Clause":
                out.append(self.ident(c).lower())
            elif k == "Use_Clause":
                u = c
                while u != N.Null_Iir:
                    out.append(dotted(N.Get_Selected_Name(u)).lower())
                    u = N.Get_Use_Clause_Chain(u)
            elif k == "Context_Reference":
                out.append(dotted(N.Get_Selected_Name(c)).lower())
        return out

    def _instance_syntax(self, s: int) -> RawInstanceSyntax | None:
        """Anchors of one instantiation statement: its port map and each association (named `p => x`, or positional).
        None (= edits refuse) when an association is partial (`p(0) => x`) or a position is unknown."""
        from pyGHDL.libghdl.vhdl import elocations as E

        N = self.N
        st = self.pos_of(N.Get_Location(s))
        if st is None:
            return None
        path = st[0]
        toks = self.toks(path)
        i0 = self.tok_at(toks, st[1])
        # the statement's `;` and its `port map (`: scan at nesting 0 from the label
        depth, pm, semi = 0, None, None
        for j in range(i0, len(toks)):
            k = toks[j][0]
            if k == "Left_Paren":
                depth += 1
            elif k == "Right_Paren":
                depth -= 1
            elif depth == 0 and k == "Port" and j + 2 < len(toks) and toks[j + 1][0] == "Map" and toks[j + 2][0] == "Left_Paren":
                pm = j + 2
            elif depth == 0 and k == "Semi_Colon":
                semi = j
                break
        if semi is None:
            return None
        sx = RawInstanceSyntax(statement=self.span(path, toks[i0][1], toks[semi][2]), name=self.loc(s))
        iu = N.Get_Instantiated_Unit(s)
        if self.kind(iu) == "Simple_Name":
            sx.module_name = self.loc(iu)
        if pm is None:
            return sx
        close = self.tok_match(toks, pm)
        if close is None:
            return None
        sx.open_paren, sx.close_paren = self.tspan(path, toks[pm]), self.tspan(path, toks[close])
        for a in self.chain(N.Get_Port_Map_Aspect_Chain(s)):
            f = N.Get_Formal(a)
            if f != N.Null_Iir and self.kind(f) != "Simple_Name":
                return None  # partial (individual) association: not modelled, not edited
            first = self.pos_of(N.Get_Location(f if f != N.Null_Iir else a))
            if first is None or first[0] != path:
                return None
            ti = self.tok_at(toks, first[1])
            stop = self.tok_item_end(toks, ti, "Comma")
            if stop is None:
                return None
            end = toks[stop - 1][2]
            if f == N.Null_Iir:
                sx.items.append(RawSyntaxItem(kind="ordered", ordinal=len(sx.items), item=self.span(path, first[1], end)))
                continue
            arrow = self.pos_of(E.Get_Arrow_Location(a))
            if arrow is None:
                return None
            at = toks[self.tok_at(toks, arrow[1])]
            sx.items.append(RawSyntaxItem(
                kind="named", name=self.ident(N.Get_Named_Entity(f)) if N.Get_Named_Entity(f) != N.Null_Iir else self.ident(f),
                ordinal=len(sx.items), item=self.span(path, first[1], end), open_paren=self.tspan(path, at),
                close_paren=self.span(path, end, end)))
        return sx

    def _references(self, ent: _Unit, arch: _Unit | None, rep: str) -> list[RawRef]:
        """Every textual use of the entity's ports and of the architecture's signals (rename / remove need them all).
        From the analysed tree, walked through its owned fields (pyGHDL's node metadata); a use is a name node whose
        meaning (Named_Entity) is one of those declarations."""
        from pyGHDL.libghdl import utils as U
        from pyGHDL.libghdl.vhdl import nodes_meta as M

        N = self.N
        targets: dict[int, str] = {p: self.ident(p) for p in self.chain(N.Get_Port_Chain(ent.node))}
        if arch is not None:
            targets.update({d: self.ident(d) for d in self.chain(N.Get_Declaration_Chain(arch.node))
                            if self.kind(d) == "Signal_Declaration"})
        out: list[RawRef] = []
        seen: set[int] = set()
        name_kinds = {"Simple_Name"}

        def walk(n: int) -> None:
            stack = [n]
            while stack:
                x = stack.pop()
                if x == N.Null_Iir or x in seen:
                    continue
                seen.add(x)
                k = self.kind(x)
                if k in name_kinds:
                    t = N.Get_Named_Entity(x)
                    if t in targets:
                        out.append(RawRef(endpoint_path=f"{rep}.{targets[t]}", location=self.loc(x, len(targets[t]))))
                for f in U.fields_iter(x):
                    typ = M.get_field_type(f)
                    if typ == M.types.Iir:
                        attr = M.get_field_attribute(f)
                        if attr == M.Attr.ANone or (attr == M.Attr.Maybe_Ref and not N.Get_Is_Ref(x)):
                            stack.append(M.Get_Iir(x, f))
                        elif attr == M.Attr.Chain:
                            c = M.Get_Iir(x, f)
                            while c != N.Null_Iir:
                                stack.append(c)
                                c = N.Get_Chain(c)
                    elif typ in (M.types.Iir_List, M.types.Iir_Flist):
                        attr = M.get_field_attribute(f)
                        lst = U.list_iter(M.Get_Iir_List(x, f)) if typ == M.types.Iir_List else U.flist_iter(M.Get_Iir_Flist(x, f))
                        for c in lst:
                            # owned elements; in a reference list (sensitivity list ...) only the NAMES written there
                            if attr == M.Attr.ANone or (c != N.Null_Iir and self.kind(c) in name_kinds):
                                stack.append(c)

        if arch is not None:
            walk(arch.node)
        for p in targets:  # default values of ports / signals may use other ports (rare, but they are uses too)
            walk(N.Get_Default_Value(p)) if N.Get_Default_Value(p) != N.Null_Iir else None
        return out

    # ------------------------------------------------------------ evaluation
    def ev(self, e: int, env: dict[str, Any]) -> Any:
        """Evaluate a compiler expression node with the generics ``env``; None if it is not an integer / bool."""
        N = self.N
        if e == N.Null_Iir:
            return None
        k = self.kind(e)
        if k == "Integer_Literal":
            return N.Get_Value(e)
        if k == "Parenthesis_Expression":
            return self.ev(N.Get_Expression(e), env)
        if k in ("Simple_Name", "Selected_Name", "Character_Literal"):
            ent = N.Get_Named_Entity(e)
            if ent == N.Null_Iir:
                return None
            ek = self.kind(ent)
            if ek in ("Interface_Constant_Declaration", "Variable_Declaration", "Interface_Variable_Declaration"):
                return env.get(self.ident(ent))
            if ek == "Iterator_Declaration":
                return env.get(f"#iter:{self.ident(ent)}")
            if ek == "Constant_Declaration":
                return self.ev(N.Get_Default_Value(ent), env)
            if ek == "Enumeration_Literal":
                n = self.ident(ent)
                # booleans; '0' / '1' (std_logic, bit) as 0 / 1, the values a SystemVerilog 1'b0 / 1'b1 is handed over as
                return {"true": True, "false": False, "'0'": 0, "'1'": 1, "0": 0, "1": 1}.get(n)
            return None
        if k == "Function_Call":
            return self.call(e, env)
        if k in ("Identity_Operator",):
            return self.ev(N.Get_Operand(e), env)
        if k == "Negation_Operator":
            v = self.ev(N.Get_Operand(e), env)
            return -v if isinstance(v, int) else None
        if k == "Not_Operator":
            v = self.ev(N.Get_Operand(e), env)
            return (not v) if isinstance(v, bool) else None
        bin_ops = {
            "Addition_Operator": lambda a, b: a + b, "Substraction_Operator": lambda a, b: a - b,
            "Multiplication_Operator": lambda a, b: a * b,
            "Division_Operator": lambda a, b: a // b if b else None,
            "Modulus_Operator": lambda a, b: a % b if b else None,
            "Remainder_Operator": lambda a, b: int(a - b * int(a / b)) if b else None,
            "Exponentiation_Operator": lambda a, b: a ** b if b >= 0 else None,
            "Equality_Operator": lambda a, b: a == b, "Inequality_Operator": lambda a, b: a != b,
            "Less_Than_Operator": lambda a, b: a < b, "Less_Than_Or_Equal_Operator": lambda a, b: a <= b,
            "Greater_Than_Operator": lambda a, b: a > b, "Greater_Than_Or_Equal_Operator": lambda a, b: a >= b,
            "And_Operator": lambda a, b: a and b, "Or_Operator": lambda a, b: a or b,
        }
        if k in bin_ops:
            a, b = self.ev(N.Get_Left(e), env), self.ev(N.Get_Right(e), env)
            if a is None or b is None:
                return None
            try:
                return bin_ops[k](a, b)
            except Exception:
                return None
        return None

    _CALL_DEPTH = 32         # nested / recursive calls
    _CALL_STEPS = 200_000    # statements per top-level evaluation (a loop that never ends must not hang the compile)

    def call(self, e: int, env: dict[str, Any]) -> Any:
        """The value of a call of a VHDL function on integers / booleans (``dpg_log2c(width)``), or None.

        The function body GHDL analysed is executed: variables, constants, ``:=``, if / elsif / else, while / for / plain
        loops with exit / next, return. Anything else (reals, arrays, attributes, signals) gives None: the caller then
        reports what it could not evaluate."""
        from socrtl.frontends.ghdl.sv_decl import field

        N = self.N
        impl = field(self, e, "Implementation")
        if impl == N.Null_Iir:
            return None
        formals = list(self.chain(field(self, impl, "Interface_Declaration_Chain")))
        args: dict[str, Any] = {}
        pos = 0
        for a in self.chain(field(self, e, "Parameter_Association_Chain")):
            if self.kind(a) != "Association_Element_By_Expression":
                return None
            f = field(self, a, "Formal")
            if f != N.Null_Iir:
                fe = field(self, f, "Named_Entity") if self.kind(f) in ("Simple_Name", "Selected_Name") else N.Null_Iir
                if fe == N.Null_Iir:
                    return None
                name = self.ident(fe)
            else:
                if pos >= len(formals):
                    return None
                name = self.ident(formals[pos])
                pos += 1
            args[name] = self.ev(field(self, a, "Actual"), env)
        for f in formals:  # defaults of the parameters not given
            if self.ident(f) not in args:
                d = field(self, f, "Default_Value")
                args[self.ident(f)] = self.ev(d, {}) if d != N.Null_Iir else None
        if any(v is None for v in args.values()):
            return None
        name = self.ident(impl)
        body = field(self, impl, "Subprogram_Body")
        if body == N.Null_Iir:  # predefined (VHDL-2008 minimum / maximum on integers)
            vals = list(args.values())
            if name in ("minimum", "maximum") and len(vals) == 2 and all(isinstance(v, int) for v in vals):
                return min(vals) if name == "minimum" else max(vals)
            return None
        depth = env.get("#depth", 0)
        if depth >= self._CALL_DEPTH:
            return None
        local: dict[str, Any] = {**args, "#depth": depth + 1, "#steps": env.get("#steps") or [0]}
        for decl in self.chain(field(self, body, "Declaration_Chain")):
            dk = self.kind(decl)
            if dk in ("Variable_Declaration", "Constant_Declaration"):
                d = field(self, decl, "Default_Value")
                local[self.ident(decl)] = self.ev(d, local) if d != N.Null_Iir else 0
            elif dk not in ("Use_Clause", "Attribute_Specification"):
                return None  # local types / functions ...: not evaluated
        try:
            self._exec(field(self, body, "Sequential_Statement_Chain"), local)
        except _Return as r:
            return r.value
        except _NoEval:
            return None
        return None  # fell off the end

    def _exec(self, chain: int, env: dict[str, Any]) -> None:
        from socrtl.frontends.ghdl.sv_decl import field

        N = self.N
        for s in self.chain(chain):
            steps = env["#steps"]
            steps[0] += 1
            if steps[0] > self._CALL_STEPS:
                raise _NoEval()
            k = self.kind(s)
            if k == "Return_Statement":
                v = self.ev(field(self, s, "Expression"), env)
                raise _Return(v) if v is not None else _NoEval()
            if k == "Variable_Assignment_Statement":
                t = field(self, s, "Target")
                te = field(self, t, "Named_Entity") if self.kind(t) == "Simple_Name" else N.Null_Iir
                v = self.ev(field(self, s, "Expression"), env)
                if te == N.Null_Iir or v is None:
                    raise _NoEval()
                env[self.ident(te)] = v
            elif k == "If_Statement":
                c = s
                while c != N.Null_Iir:
                    cond = field(self, c, "Condition")
                    taken = True if cond == N.Null_Iir else self.ev(cond, env)
                    if taken is None:
                        raise _NoEval()
                    if taken:
                        self._exec(field(self, c, "Sequential_Statement_Chain"), env)
                        break
                    c = field(self, c, "Else_Clause")
            elif k in ("While_Loop_Statement", "For_Loop_Statement"):
                label = self._label(s)
                if k == "For_Loop_Statement":
                    spec = field(self, s, "Parameter_Specification")
                    r = self.range_of(field(self, spec, "Subtype_Indication") or field(self, spec, "Discrete_Range"), env)
                    if r is None:
                        raise _NoEval()
                    left, right, desc = r
                    key = f"#iter:{self.ident(spec)}"
                    values: Any = range(left, right - 1, -1) if desc else range(left, right + 1)
                else:
                    key, values = None, None
                it = iter(values) if values is not None else None
                while True:
                    if it is not None:
                        try:
                            env[key] = next(it)
                        except StopIteration:
                            break
                    else:
                        cond = field(self, s, "Condition")
                        go = True if cond == N.Null_Iir else self.ev(cond, env)
                        if go is None:
                            raise _NoEval()
                        if not go:
                            break
                    try:
                        self._exec(field(self, s, "Sequential_Statement_Chain"), env)
                    except _Loop as lc:
                        if lc.label and lc.label != label:
                            raise
                        if lc.leave:
                            break
                    steps[0] += 1
                    if steps[0] > self._CALL_STEPS:
                        raise _NoEval()
            elif k in ("Exit_Statement", "Next_Statement"):
                cond = field(self, s, "Condition")
                taken = True if cond == N.Null_Iir else self.ev(cond, env)
                if taken is None:
                    raise _NoEval()
                if taken:
                    lab = field(self, s, "Loop_Label")
                    raise _Loop(k == "Exit_Statement", self._label(field(self, lab, "Named_Entity")) if lab != N.Null_Iir else "")
            elif k in ("Null_Statement", "Assertion_Statement", "Report_Statement"):
                pass
            else:
                raise _NoEval()

    def _label(self, stmt: int) -> str:
        from socrtl.frontends.ghdl.sv_decl import field

        if stmt == self.N.Null_Iir:
            return ""
        i = field(self, stmt, "Label")
        return self.g.name_table.Get_Name_Ptr(i) if i else ""

    def range_of(self, constraint: int, env: dict[str, Any]) -> tuple[int, int, bool] | None:
        """(left, right, descending) of one index constraint node."""
        N = self.N
        if constraint == N.Null_Iir:
            return None
        k = self.kind(constraint)
        if k.endswith("_Subtype_Definition") and k != "Array_Subtype_Definition":
            constraint = N.Get_Range_Constraint(constraint)
            if constraint == N.Null_Iir:
                return None
            k = self.kind(constraint)
        if k == "Range_Expression":
            left = self.ev(N.Get_Left_Limit_Expr(constraint), env)
            right = self.ev(N.Get_Right_Limit_Expr(constraint), env)
            if left is None or right is None:
                return None
            return int(left), int(right), N.Get_Direction(constraint) == 1  # Dir_Downto
        return None

    def subtype_info(self, ind: int, env: dict[str, Any], node: int, quiet: bool = False) -> dict[str, Any]:
        """type_text / width / msb / lsb / descending / unpacked of a subtype indication (``quiet``: no notes)."""
        N = self.N
        if quiet:
            noted, self.noted = self.noted, _AllNoted()
            try:
                return self.subtype_info(ind, env, node)
            finally:
                self.noted = noted
        k = self.kind(ind)
        tname = ""
        if k in ("Simple_Name", "Selected_Name"):
            tname = self.ident(N.Get_Named_Entity(ind)) if N.Get_Named_Entity(ind) != N.Null_Iir else self.ident(ind)
            if tname in _STD_LOGIC_1:
                return dict(type_text=tname, width=1, msb=0, lsb=0, descending=True, unpacked=False)
            if tname in _INTS:
                return dict(type_text=tname, width=32, msb=31, lsb=0, descending=True, unpacked=False)
            if tname in _VECTORS:
                self.note("ghdl-unconstrained", f"unconstrained vector type '{tname}' of '{self.ident(node)}': width unknown", node)
                return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=False)
            if _svd.shape(self, ind) is not None:   # a named constrained array type: lod_U4p8_x4 = array (0 to 3) of slv(11 downto 0)
                return self._array_info(ind, env, node, tname)
            return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=False)
        if k == "Array_Subtype_Definition":
            mark = _svd.field(self, ind, "Subtype_Type_Mark")
            ent = _svd.field(self, mark, "Named_Entity")
            tname = self.ident(ent) if ent else (self.ident(mark) if mark else "array")
            return self._array_info(ind, env, node, tname)
        self.note("ghdl-type", f"type of '{self.ident(node)}' ({k}) is not modelled", node)
        return dict(type_text=k, width=None, msb=None, lsb=None, descending=True, unpacked=True)

    def _array_info(self, ind: int, env: dict[str, Any], node: int, tname: str) -> dict[str, Any]:
        """subtype_info of an array (written or named): one dimension of bits is a vector (msb / lsb); anything else
        (lanes, arrays of arrays, several dimensions) is unpacked and its width is all its bits, as for an SV unpacked
        array."""
        sh = _svd.shape(self, ind)
        if sh is None:
            self.note("ghdl-type", f"type of '{self.ident(node)}' ({tname}) is not modelled", node)
            return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=True)
        ranges, leaf = sh
        vals = []
        for r in ranges:
            lo, hi = self.ev(_svd.limit(self, r, "Left"), env), self.ev(_svd.limit(self, r, "Right"), env)
            if not isinstance(lo, int) or not isinstance(hi, int):
                self.note("ghdl-range", f"the range of '{self.ident(node)}' ({tname}) cannot be evaluated with the generics", node)
                return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=len(ranges) > 1)
            vals.append((int(lo), int(hi), self.N.Get_Direction(r) == 1))
        text = tname + "".join(f"({a} {'downto' if d else 'to'} {b})" for a, b, d in vals)
        if leaf == "bit" and len(vals) == 1:
            left, right, desc = vals[0]
            return dict(type_text=text, width=abs(left - right) + 1, msb=left, lsb=right, descending=desc, unpacked=False)
        width = 32 if leaf == "int" else 1
        for a, b, _ in vals:
            width *= abs(a - b) + 1
        return dict(type_text=text, width=width, msb=None, lsb=None, descending=vals[0][2] if vals else True, unpacked=True)

    # ----------------------------------------------------------------- driver
    def run(self, request: CompileRequest) -> None:
        h = self.h
        top = request.top.lower()
        cands = [u for (lib, n), u in h.entities.items() if n == top]
        if cands:
            ent = cands[0]
            arch = self._pick_arch(ent, request)
            env = {k.lower(): _to_int(v) for k, v in request.parameters.items()}
            self.exp.top_paths.append(ent.name)
            self._visit(ent, arch, ent.name, None, env, None, None, {})
        # mixed design, SystemVerilog top: elaborate each VHDL entity AT the path of the SV instance that uses it, with
        # that instance's generics (options["graft"] = [{entity, path, generics}]); the paths are final, so the
        # compilation manager merges these instances into the SV hierarchy as they are
        for g in request.options.get("graft", []) or []:
            gc = [u for (lib, n), u in h.entities.items() if n == str(g["entity"]).lower()]
            if not gc:
                continue
            genv = {str(k).lower(): _to_int(v) for k, v in (g.get("generics") or {}).items()}
            self._visit(gc[0], self._pick_arch(gc[0], request), g["path"], None, genv, None, None, {})
        # entities never reached from the top (all of them when a SystemVerilog top leads the design): interface only
        for (lib, n), u in sorted(h.entities.items()):
            if n not in self.defs:
                d = RawDefinition(name=n, kind="module", language=Language.VHDL, library=lib,
                                  location=self.loc(u.node), elaborated=False)
                genv = {self.ident(g): self.ev(self.N.Get_Default_Value(g), {}) for g in self.generics(u.node)
                        if self.N.Get_Default_Value(g) != self.N.Null_Iir}
                for g_ in self.generics(u.node):
                    d.parameters.append(RawParameter(name=self.ident(g_), type_text="", is_local=False, is_port=True,
                                                     value=str(genv.get(self.ident(g_))) if genv.get(self.ident(g_)) is not None else None))
                for p_ in self.chain(self.N.Get_Port_Chain(u.node)):
                    # with the DEFAULT generics: a range that needs an instance's generics is unknown here, and that is
                    # not a problem (no instance needs it, or the SV declaration below carries the range): no note
                    info = self.subtype_info(self.N.Get_Subtype_Indication(p_), genv, p_, quiet=True)
                    d.ports.append(RawPort(name=self.ident(p_), direction=_DIRECTION[self.N.Get_Mode(p_)],
                                           type_text=info["type_text"], width=info["width"], signal_name=self.ident(p_),
                                           location=self.loc(p_)))
                if self.h.request.options.get("mixed"):
                    self._declare_for_sv(u, d)
                self.defs[n] = d
        self.exp.definitions = sorted(self.defs.values(), key=lambda d: (d.kind, d.name))

    def _declare_for_sv(self, u: _Unit, d: RawDefinition) -> None:
        """``d.sv_declaration``: the entity as a SystemVerilog declaration (see ``sv_decl``)."""
        from socrtl.frontends.ghdl.sv_decl import SvDeclaration

        try:
            b = SvDeclaration(self, u.node, d.name)
            d.sv_declaration = b.build({p.name: p.width for p in d.ports}, _DIRECTION)
            d.sv_declaration_notes = b.problems
        except Exception as exc:  # noqa: BLE001 - the SV side then reports the entity as unknown, with this reason
            d.sv_declaration, d.sv_declaration_notes = None, [f"no SystemVerilog declaration could be made: {exc}"]

    def _pick_arch(self, ent: _Unit, request: CompileRequest) -> _Unit | None:
        archs = self.h.archs.get((ent.library, ent.name), [])
        want = str(request.options.get("architecture", "")).lower()
        if want:
            for a in archs:
                if a.name == want:
                    return a
        return archs[-1] if archs else None  # VHDL default: the last analysed architecture

    # ----------------------------------------------------------------- visit
    def _visit(self, ent: _Unit, arch: _Unit | None, path: str, parent_path: str | None, env: dict[str, Any],
               inst_loc: RawLocation | None, conn_src: Any, objmap: dict[int, str]) -> RawInstance:
        N = self.N
        e = ent.node
        dname = ent.name
        collect = dname not in self.defs
        # generics: actual values (defaults for the unmapped ones)
        genv: dict[str, Any] = {}
        for gnode in self.generics(e):
            gname = self.ident(gnode)
            if gname in env and env[gname] is not None:
                genv[gname] = env[gname]
            else:
                genv[gname] = self.ev(N.Get_Default_Value(gnode), {}) if N.Get_Default_Value(gnode) != N.Null_Iir else None
        raw = RawInstance(path=path, name=path.rsplit(".", 1)[-1], definition_name=dname, parent_path=parent_path,
                          parameter_values={k: str(v) for k, v in genv.items() if v is not None}, location=inst_loc)
        self.exp.instances.append(raw)
        if collect:
            self.defs[dname] = RawDefinition(name=dname, kind="module", language=Language.VHDL, library=ent.library,
                                             location=self.loc(e), elaborated=True, representative_instance=path)
        d = self.defs[dname]
        omap = dict(objmap)  # object -> endpoint path, per instance scope

        for gnode in self.generics(e):
            gname = self.ident(gnode)
            if collect:
                d.parameters.append(RawParameter(
                    name=gname, type_text=self.subtype_info(N.Get_Subtype_Indication(gnode), {}, gnode)["type_text"],
                    value=str(genv[gname]) if genv.get(gname) is not None else None, is_local=False, is_port=True,
                    location=self.loc(gnode)))
        for pnode in self.chain(N.Get_Port_Chain(e)):
            pname = self.ident(pnode)
            ppath = f"{path}.{pname}"
            omap[pnode] = ppath
            info = self.subtype_info(N.Get_Subtype_Indication(pnode), genv, pnode)
            direction = _DIRECTION[N.Get_Mode(pnode)]
            raw.endpoints.append(RawEndpoint(path=ppath, name=pname, kind="port", direction=direction,
                                             signed=False, location=self.loc(pnode), **info))
            if collect:
                d.ports.append(RawPort(name=pname, direction=direction, type_text=info["type_text"], width=info["width"],
                                       signal_name=pname, location=self.loc(pnode)))
        if collect and self.h.request.options.get("mixed"):
            self._declare_for_sv(ent, d)
        if arch is None:
            self.note("ghdl-no-architecture", f"entity '{dname}' has no architecture: it is a black box", e)
            return raw
        a = arch.node
        if collect and not self.h.request.for_validation:
            try:
                d.syntax = self._definition_syntax(ent, arch)
                d.references = self._references(ent, arch, path)
            except Exception as exc:  # anchors are optional: without them the edit operations refuse
                self.note("ghdl-anchors", f"source anchors of '{dname}' are unavailable ({exc}): it cannot be edited semantically", e)
                d.syntax, d.references = None, []
        self._objects(N.Get_Declaration_Chain(a), path, "", raw, d, genv, omap, collect)
        self._statements(N.Get_Concurrent_Statement_Chain(a), path, "", raw, d, genv, omap, collect, ent.library)
        return raw

    def _objects(self, chain: int, path: str, prefix: str, raw: RawInstance, d: RawDefinition, env: dict[str, Any],
                 omap: dict[int, str], collect: bool) -> None:
        for decl in self.chain(chain):
            k = self.kind(decl)
            if k != "Signal_Declaration":
                continue
            name = self.ident(decl)
            full = f"{prefix}{name}"
            spath = f"{path}.{full}"
            omap[decl] = spath
            info = self.subtype_info(self.N.Get_Subtype_Indication(decl), env, decl)
            raw.endpoints.append(RawEndpoint(path=spath, name=full, kind="net", signed=False,
                                             location=self.loc(decl), **info))
            if collect:
                d.signals.append(RawSignal(name=full, kind="net", type_text=info["type_text"], width=info["width"],
                                           location=self.loc(decl)))

    # ------------------------------------------------------------- statements
    def _statements(self, chain: int, path: str, prefix: str, raw: RawInstance, d: RawDefinition, env: dict[str, Any],
                    omap: dict[int, str], collect: bool, lib: str) -> None:
        N = self.N
        for s in self.chain(chain):
            k = self.kind(s)
            try:
                if k == "Component_Instantiation_Statement":
                    self._instantiate(s, path, prefix, raw, env, omap, lib)
                elif k in ("Concurrent_Simple_Signal_Assignment", "Concurrent_Conditional_Signal_Assignment",
                           "Concurrent_Selected_Signal_Assignment"):
                    self._concurrent_assign(s, k, raw, d, env, omap, collect)
                elif k in ("Process_Statement", "Sensitized_Process_Statement"):
                    self._process(s, raw, d, env, omap, collect)
                elif k == "For_Generate_Statement":
                    self._for_generate(s, path, prefix, raw, d, env, omap, collect, lib)
                elif k == "If_Generate_Statement":
                    self._if_generate(s, path, prefix, raw, d, env, omap, collect, lib)
                elif k in ("Case_Generate_Statement", "Block_Statement"):
                    self.note("ghdl-unsupported", f"{k.replace('_', ' ').lower()} '{self.ident(s)}' is NOT IMPLEMENTED: its contents are not modelled", s)
                elif k in ("Concurrent_Assertion_Statement", "Concurrent_Procedure_Call_Statement"):
                    pass
                else:
                    self.note("ghdl-unsupported", f"concurrent statement {k} is not modelled", s)
            except _Skip as exc:
                self.note("ghdl-skipped", str(exc), s)

    def _for_generate(self, s: int, path: str, prefix: str, raw: RawInstance, d: RawDefinition, env: dict[str, Any],
                      omap: dict[int, str], collect: bool, lib: str) -> None:
        N = self.N
        spec = N.Get_Parameter_Specification(s)
        rng = N.Get_Subtype_Indication(spec)
        r = self.range_of(rng, env)
        label = self.ident(s)
        if r is None:
            raise _Skip(f"for-generate '{label}': the range cannot be evaluated with the generics (NOT IMPLEMENTED)")
        left, right, desc = r
        values = range(left, right - 1, -1) if desc else range(left, right + 1)
        body = N.Get_Generate_Statement_Body(s)
        for i in values:
            ienv = dict(env)
            ienv[f"#iter:{self.ident(spec)}"] = i
            sub = dict(omap)
            blk = f"{prefix}{label}[{i}]."
            self._objects(N.Get_Declaration_Chain(body), path, blk, raw, d, ienv, sub, collect)
            self._statements(N.Get_Concurrent_Statement_Chain(body), path, blk, raw, d, ienv, sub, collect, lib)

    def _if_generate(self, s: int, path: str, prefix: str, raw: RawInstance, d: RawDefinition, env: dict[str, Any],
                     omap: dict[int, str], collect: bool, lib: str) -> None:
        N = self.N
        label = self.ident(s)
        c = s
        while c != N.Null_Iir:
            cond = N.Get_Condition(c)
            taken = True if cond == N.Null_Iir else self.ev(cond, env)
            if taken is None:
                raise _Skip(f"if-generate '{label}': the condition cannot be evaluated with the generics (NOT IMPLEMENTED)")
            if taken:
                body = N.Get_Generate_Statement_Body(c)
                blk = f"{prefix}{label}."
                sub = dict(omap)
                self._objects(N.Get_Declaration_Chain(body), path, blk, raw, d, env, sub, collect)
                self._statements(N.Get_Concurrent_Statement_Chain(body), path, blk, raw, d, env, sub, collect, lib)
                return
            c = N.Get_Generate_Else_Clause(c)

    # ------------------------------------------------------------ instantiation
    def _instantiate(self, s: int, path: str, prefix: str, parent: RawInstance, env: dict[str, Any],
                     omap: dict[int, str], lib: str) -> None:
        N = self.N
        label = self.ident(s)
        target = _instantiated_entity(self.h, s)
        ipath = f"{path}.{prefix}{label}"
        if target is None:
            self._black_box(s, ipath, prefix, label, path, env, omap, lib)
            return
        arch = self._pick_arch(target, self.h.request)
        # generics
        child_env: dict[str, Any] = {}
        for a in self.chain(N.Get_Generic_Map_Aspect_Chain(s)):
            f = N.Get_Formal(a)
            if f == N.Null_Iir:
                continue
            child_env[self.ident(N.Get_Named_Entity(f)) if self.kind(f) in ("Simple_Name",) else self.ident(f)] = \
                self.ev(N.Get_Actual(a), env) if self.kind(a) != "Association_Element_Open" else None
        raw = self._visit(target, arch, ipath, path, child_env, self.loc(s), None, {})
        raw.name = f"{prefix}{label}"
        raw.syntax = self._safe_isyntax(s)
        # port connections live in the PARENT scope: build them now, with the parent's object map
        self._connections(s, list(self.chain(N.Get_Port_Chain(target.node))), raw, env, omap, label)

    def _connections(self, s: int, ports: list[int], raw: RawInstance, env: dict[str, Any], omap: dict[int, str],
                     label: str) -> None:
        N = self.N
        by_name: dict[str, int] = {}
        ordinal = 0
        for a in self.chain(N.Get_Port_Map_Aspect_Chain(s)):
            f = N.Get_Formal(a)
            if f == N.Null_Iir:
                if ordinal < len(ports):
                    by_name[self.ident(ports[ordinal])] = a
                ordinal += 1
                continue
            if self.kind(f) != "Simple_Name":
                self.note("ghdl-partial-association", f"partial association of a port of '{label}' is not modelled", s)
                continue
            by_name[self.ident(N.Get_Named_Entity(f))] = a
        for p in ports:
            pname = self.ident(p)
            direction = _DIRECTION[N.Get_Mode(p)]
            a = by_name.get(pname)
            if a is None or self.kind(a) == "Association_Element_Open":
                raw.connections.append(RawConnection(port_name=pname, expression_text=None, direction=direction,
                                                     location=self.loc(a) if a else self.loc(s)))
                continue
            actual = N.Get_Actual(a)
            expr = self.conv(actual, env, omap, None)
            raw.connections.append(RawConnection(
                port_name=pname, expression_text=self.text(actual, env, omap), expression_kind=expr.kind.value,
                direction=direction, expr=expr, location=self.loc(a, len(pname))))

    def _black_box(self, s: int, ipath: str, prefix: str, label: str, path: str, env: dict[str, Any],
                   omap: dict[int, str], lib: str) -> None:
        """An instance whose component has no VHDL entity: in a mixed design it is a SystemVerilog module (NOT elaborated
        under a VHDL top), otherwise an unknown unit. Its ports come from the COMPONENT declaration, so the connections to it
        are real."""
        N = self.N
        comp = self._instantiated_name(s)
        mixed = bool(self.h.request.options.get("mixed"))
        iu = N.Get_Instantiated_Unit(s)
        decl = N.Get_Named_Entity(iu) if self.kind(iu) in ("Simple_Name", "Selected_Name") else N.Null_Iir
        what = "a SystemVerilog module" if mixed else "an unknown unit"
        self.note("ghdl-unbound", f"'{label}' instantiates '{comp}', which has no entity in the VHDL sources ({what}): it is a black box", s)
        raw = RawInstance(path=ipath, name=f"{prefix}{label}", definition_name=comp, parent_path=path, location=self.loc(s),
                          syntax=self._safe_isyntax(s))
        self.exp.instances.append(raw)
        ports: list[int] = []
        genv: dict[str, Any] = {}
        if decl != N.Null_Iir and self.kind(decl) == "Component_Declaration":
            for g_ in self.generics(decl):
                dv = N.Get_Default_Value(g_)
                genv[self.ident(g_)] = self.ev(dv, {}) if dv != N.Null_Iir else None
            for a in self.chain(N.Get_Generic_Map_Aspect_Chain(s)):
                f = N.Get_Formal(a)
                if f != N.Null_Iir and self.kind(a) != "Association_Element_Open":
                    genv[self.ident(N.Get_Named_Entity(f)) if self.kind(f) == "Simple_Name" else self.ident(f)] = self.ev(N.Get_Actual(a), env)
            ports = list(self.chain(N.Get_Port_Chain(decl)))
        d = self.defs.get(comp)
        if d is None:
            d = self.defs[comp] = RawDefinition(name=comp, kind="blackbox", language=Language.SYSTEMVERILOG if mixed else Language.VHDL,
                                                library=lib, location=None, elaborated=True, representative_instance=ipath)
            first = True
        else:
            first = False
        for p in ports:
            pname = self.ident(p)
            info = self.subtype_info(N.Get_Subtype_Indication(p), genv, p)
            direction = _DIRECTION[N.Get_Mode(p)]
            raw.endpoints.append(RawEndpoint(path=f"{ipath}.{pname}", name=pname, kind="port", direction=direction,
                                             signed=False, location=self.loc(p), **info))
            if first:
                d.ports.append(RawPort(name=pname, direction=direction, type_text=info["type_text"], width=info["width"],
                                       signal_name=pname, location=self.loc(p)))
        self._connections(s, ports, raw, env, omap, label)

    def _safe_isyntax(self, s: int) -> RawInstanceSyntax | None:
        if self.h.request.for_validation and not self.h.request.need_instance_syntax:
            return None
        try:
            return self._instance_syntax(s)
        except Exception:
            return None

    def _instantiated_name(self, s: int) -> str:
        N = self.N
        iu = N.Get_Instantiated_Unit(s)
        try:
            return self.ident(N.Get_Named_Entity(iu)) if N.Get_Named_Entity(iu) != N.Null_Iir else self.ident(iu)
        except Exception:
            return "?"

    # ------------------------------------------------------------ expressions
    def text(self, e: int, env: dict[str, Any], omap: dict[int, str]) -> str:
        """Source-like text of an expression, built from the tree."""
        N = self.N
        k = self.kind(e)
        if k in ("Simple_Name", "Selected_Name"):
            return self.ident(N.Get_Named_Entity(e)) if N.Get_Named_Entity(e) != N.Null_Iir else self.ident(e)
        if k == "Integer_Literal":
            return str(N.Get_Value(e))
        if k == "Character_Literal":
            return f"'{self.ident(N.Get_Named_Entity(e)).strip(chr(39))}'" if N.Get_Named_Entity(e) != N.Null_Iir else "'?'"
        if k == "Slice_Name":
            r = N.Get_Suffix(e)
            rr = self.range_of(r, env)
            sfx = f"{rr[0]} {'downto' if rr[2] else 'to'} {rr[1]}" if rr else "…"
            return f"{self.text(N.Get_Prefix(e), env, omap)}({sfx})"
        if k == "Indexed_Name":
            from pyGHDL.libghdl.vhdl import flists

            idx = self.ev(flists.Get_Nth_Element(N.Get_Index_List(e), 0), env)
            return f"{self.text(N.Get_Prefix(e), env, omap)}({idx if idx is not None else '…'})"
        if k == "String_Literal8":
            bits = self._string_bits(e)
            if bits is not None:
                return '"' + bits.upper() + '"'
        if k == "Aggregate":
            return "(others => …)"
        if k == "Concatenation_Operator":
            return f"{self.text(N.Get_Left(e), env, omap)} & {self.text(N.Get_Right(e), env, omap)}"
        if k == "Parenthesis_Expression":
            return f"({self.text(N.Get_Expression(e), env, omap)})"
        if k == "Type_Conversion":
            return f"{self.ident(N.Get_Type_Mark(e))}({self.text(N.Get_Expression(e), env, omap)})"
        un_txt = {"Not_Operator": "not ", "Negation_Operator": "-", "Identity_Operator": "+"}
        if k in un_txt:
            return f"{un_txt[k]}{self.text(N.Get_Operand(e), env, omap)}"
        bn_txt = {"And_Operator": "and", "Or_Operator": "or", "Xor_Operator": "xor", "Nand_Operator": "nand",
                  "Nor_Operator": "nor", "Xnor_Operator": "xnor", "Addition_Operator": "+", "Substraction_Operator": "-",
                  "Multiplication_Operator": "*", "Equality_Operator": "=", "Inequality_Operator": "/=",
                  "Less_Than_Operator": "<", "Less_Than_Or_Equal_Operator": "<=",
                  "Greater_Than_Operator": ">", "Greater_Than_Or_Equal_Operator": ">="}
        if k in bn_txt:
            return f"{self.text(N.Get_Left(e), env, omap)} {bn_txt[k]} {self.text(N.Get_Right(e), env, omap)}"
        return k.replace("_", " ").lower()

    def conv(self, e: int, env: dict[str, Any], omap: dict[int, str], width: int | None) -> RawExpr:
        out = self._conv_node(e, env, omap, width)
        if out.location is None:
            out.location = self.loc(e, 1)
        if out.text is None:
            out.text = self.text(e, env, omap)
        return out

    def _conv_node(self, e: int, env: dict[str, Any], omap: dict[int, str], width: int | None) -> RawExpr:
        N = self.N
        K = ExprKind
        k = self.kind(e)
        if k in ("Simple_Name", "Selected_Name"):
            ent = N.Get_Named_Entity(e)
            if ent == N.Null_Iir:
                return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap))
            ek = self.kind(ent)
            if ent in omap:
                return RawExpr(kind=K.ENDPOINT_REFERENCE, endpoint=omap[ent], width=self._obj_width(ent, env))
            if ek == "Interface_Constant_Declaration":
                v = env.get(self.ident(ent))
                return RawExpr(kind=K.CONSTANT, const=str(v) if v is not None else "?", width=32)
            if ek == "Constant_Declaration":
                v = self.ev(N.Get_Default_Value(ent), env)
                return RawExpr(kind=K.CONSTANT, const=str(v) if v is not None else "?", width=32 if v is not None else None)
            if ek == "Enumeration_Literal":
                return RawExpr(kind=K.CONSTANT, const=_enum_const(self.ident(ent)), width=1)
            return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap))
        if k == "Character_Literal":
            ent = N.Get_Named_Entity(e)
            return RawExpr(kind=K.CONSTANT, const=_enum_const(self.ident(ent)) if ent != N.Null_Iir else "1'bx", width=1)
        if k == "Integer_Literal":
            return RawExpr(kind=K.CONSTANT, const=str(N.Get_Value(e)), width=32)
        if k == "Parenthesis_Expression":
            return self.conv(N.Get_Expression(e), env, omap, width)
        if k == "String_Literal8":
            bits = self._string_bits(e)
            if bits is not None:
                return RawExpr(kind=K.CONSTANT, width=len(bits), const=f"{len(bits)}'b{bits}")
        if k == "Slice_Name":
            base = self.conv(N.Get_Prefix(e), env, omap, None)
            r = self.range_of(N.Get_Suffix(e), env)
            if r is None or base.kind != K.ENDPOINT_REFERENCE:
                return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap), operands=[base] if base.kind == K.ENDPOINT_REFERENCE else [])
            lo, hi = min(r[0], r[1]), max(r[0], r[1])
            return RawExpr(kind=K.PART_SELECT, width=hi - lo + 1, operands=[base], index_lo=lo, sel_width=hi - lo + 1)
        if k == "Indexed_Name":
            from pyGHDL.libghdl.vhdl import flists

            base = self.conv(N.Get_Prefix(e), env, omap, None)
            idx = self.ev(flists.Get_Nth_Element(N.Get_Index_List(e), 0), env)
            if idx is None or base.kind != K.ENDPOINT_REFERENCE:
                return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap), operands=[base] if base.kind == K.ENDPOINT_REFERENCE else [])
            return RawExpr(kind=K.BIT_SELECT, width=1, operands=[base], index_lo=int(idx), sel_width=1)
        if k == "Concatenation_Operator":
            parts = self._flatten_concat(e, env, omap)
            ws = [p.width for p in parts]
            return RawExpr(kind=K.CONCATENATION, width=sum(ws) if all(w is not None for w in ws) else None, operands=parts)
        if k == "Type_Conversion":
            inner = self.conv(N.Get_Expression(e), env, omap, width)
            return RawExpr(kind=K.CAST, width=inner.width, operands=[inner], implicit=False)
        if k == "Aggregate":
            c = self._others_constant(e, env, width)
            if c is not None:
                return c
            return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap))
        un = {"Not_Operator": "~", "Negation_Operator": "-", "Identity_Operator": "+"}
        if k in un:
            inner = self.conv(N.Get_Operand(e), env, omap, width)
            return RawExpr(kind=K.UNARY_OPERATOR, width=inner.width, op=un[k], operands=[inner])
        bn = {"And_Operator": "&", "Or_Operator": "|", "Xor_Operator": "^", "Nand_Operator": "~&", "Nor_Operator": "~|",
              "Xnor_Operator": "~^", "Addition_Operator": "+", "Substraction_Operator": "-",
              "Multiplication_Operator": "*", "Equality_Operator": "==", "Inequality_Operator": "!=",
              "Less_Than_Operator": "<", "Less_Than_Or_Equal_Operator": "<=",
              "Greater_Than_Operator": ">", "Greater_Than_Or_Equal_Operator": ">="}
        if k in bn:
            a = self.conv(N.Get_Left(e), env, omap, width)
            b = self.conv(N.Get_Right(e), env, omap, width)
            cmp_ = k in ("Equality_Operator", "Inequality_Operator", "Less_Than_Operator", "Less_Than_Or_Equal_Operator",
                         "Greater_Than_Operator", "Greater_Than_Or_Equal_Operator")
            w = 1 if cmp_ else (a.width if a.width is not None else b.width)
            return RawExpr(kind=K.BINARY_OPERATOR, width=w, op=bn[k], operands=[a, b])
        self.note("ghdl-expr", f"expression kind {k} is not modelled: connectivity through it is unknown", e)
        return RawExpr(kind=K.UNKNOWN, text=self.text(e, env, omap))

    def _string_bits(self, e: int) -> str | None:
        """`"0101"` as a bit string; None for anything that is not a plain std_logic string."""
        from pyGHDL.libghdl import str_table

        N = self.N
        try:
            if N.Get_Bit_String_Base(e) != N.NumberBaseType.Base_None:
                return None
            txt = str_table.Get_String8_Ptr(N.Get_String8_Id(e), N.Get_String_Length(e))
        except Exception:
            return None
        alphabet = "UX01ZWLH-"  # std_logic / std_ulogic: the string holds the enumeration POSITIONS
        try:
            el = N.Get_Element_Subtype(N.Get_Type(e))
            decl = N.Get_Type_Declarator(el)
            if decl != N.Null_Iir and self.ident(decl) == "bit":
                alphabet = "01"
        except Exception:
            pass
        out = []
        for ch in txt:
            pos = ord(ch)
            if pos >= len(alphabet):
                return None
            c = _enum_const(alphabet[pos])
            if not c.startswith("1'b"):
                return None
            out.append(c[3:])
        return "".join(out)

    def _flatten_concat(self, e: int, env: dict[str, Any], omap: dict[int, str]) -> list[RawExpr]:
        N = self.N
        out: list[RawExpr] = []
        for side in (N.Get_Left(e), N.Get_Right(e)):
            if self.kind(side) == "Concatenation_Operator":
                out.extend(self._flatten_concat(side, env, omap))
            else:
                out.append(self.conv(side, env, omap, None))
        return out

    def _others_constant(self, e: int, env: dict[str, Any], width: int | None) -> RawExpr | None:
        """`(others => '0')` as a constant when its width is known from the target."""
        N = self.N
        if width is None:
            return None
        assoc = N.Get_Association_Choices_Chain(e)
        if assoc == N.Null_Iir or self.kind(assoc) != "Choice_By_Others" or N.Get_Chain(assoc) != N.Null_Iir:
            return None
        val = N.Get_Associated_Expr(assoc)
        v = self.conv(val, env, {}, 1)
        if v.kind != ExprKind.CONSTANT or not v.const or "'b" not in v.const:
            return None
        bit = v.const.split("'b")[1]
        return RawExpr(kind=ExprKind.CONSTANT, width=width, const=f"{width}'b{bit * width}")

    def _obj_width(self, obj: int, env: dict[str, Any]) -> int | None:
        N = self.N
        try:
            return self.subtype_info(N.Get_Subtype_Indication(obj), env, obj)["width"]
        except Exception:
            return None

    # ------------------------------------------------------------- assignments
    def _target(self, t: int, env: dict[str, Any], omap: dict[int, str]) -> RawExpr:
        return self.conv(t, env, omap, None)

    def _concurrent_assign(self, s: int, k: str, raw: RawInstance, d: RawDefinition, env: dict[str, Any],
                           omap: dict[int, str], collect: bool) -> None:
        N = self.N
        target = self._target(N.Get_Target(s), env, omap)
        if collect:
            d.processes.append(RawProcess(kind="continuous_assign", location=self.loc(s, 1)))
        if k == "Concurrent_Simple_Signal_Assignment":
            wf = N.Get_Waveform_Chain(s)
            if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                raw.assignments.append(RawAssignment(
                    kind="continuous", target=target, source=self.conv(N.Get_We_Value(wf), env, omap, target.width),
                    location=self.loc(s, 1)))
        elif k == "Concurrent_Conditional_Signal_Assignment":
            # `a <= x when c1 else y when c2 else z;` is ONE driver: a ternary chain, not several assignments
            alts: list[tuple[int, int | None]] = []
            cw = N.Get_Conditional_Waveform_Chain(s)
            while cw != N.Null_Iir:
                wf = N.Get_Waveform_Chain(cw)
                if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                    cond = N.Get_Condition(cw)
                    alts.append((N.Get_We_Value(wf), cond if cond != N.Null_Iir else None))
                cw = N.Get_Chain(cw)
            raw.assignments.append(RawAssignment(kind="continuous", target=target,
                                                 source=self._ternary(alts, env, omap, target.width), location=self.loc(s, 1)))
        else:
            self.note("ghdl-unsupported", "selected signal assignment: its sources are not modelled", s)

    def _ternary(self, alts: list[tuple[int, int | None]], env: dict[str, Any], omap: dict[int, str],
                 width: int | None) -> RawExpr:
        value, cond = alts[0]
        v = self.conv(value, env, omap, width)
        if cond is None or len(alts) == 1:
            return v
        return RawExpr(kind=ExprKind.TERNARY_OPERATOR, width=v.width, op="?:",
                       operands=[self.conv(cond, env, omap, 1), v, self._ternary(alts[1:], env, omap, width)])

    def _process(self, s: int, raw: RawInstance, d: RawDefinition, env: dict[str, Any], omap: dict[int, str],
                 collect: bool) -> None:
        N = self.N
        idx = raw.n_procedures
        raw.n_procedures += 1
        ploc = self.loc(s, max(len(self.ident(s)), 1))
        if collect:
            d.processes.append(RawProcess(kind="always", location=ploc))
        if self.h.request.for_validation:
            self._seq(N.Get_Sequential_Statement_Chain(s), raw, env, omap, idx)
            return
        start_assigns = len(raw.assignments)
        try:
            tree = self._process_tree(s, raw, env, omap, idx, ploc)
        except Exception as exc:  # noqa: BLE001 - keep flat assignments and fall back to an opaque process node
            del raw.assignments[start_assigns:]
            self._seq(N.Get_Sequential_Statement_Chain(s), raw, env, omap, idx)
            tree = RawProcessTree(
                process=idx, kind="always",
                body=RawStmt(kind="opaque", reason=f"VHDL process tree not extracted ({type(exc).__name__}: {exc})",
                             refs=self._stmt_refs(s, omap), location=ploc),
                location=ploc)
        raw.process_trees.append(tree)

    # ------------------------------------------------------- VHDL process_trees
    def _unwrap_paren(self, e: int) -> int:
        N = self.N
        while e != N.Null_Iir and self.kind(e) == "Parenthesis_Expression":
            e = N.Get_Expression(e)
        return e

    def _const_bit_node(self, e: int) -> int | None:
        e = self._unwrap_paren(e)
        if e == self.N.Null_Iir:
            return None
        k = self.kind(e)
        if k == "Character_Literal":
            ent = self.N.Get_Named_Entity(e)
            nm = self.ident(ent).strip("'") if ent != self.N.Null_Iir else ""
            return 1 if nm == "1" else 0 if nm == "0" else None
        if k in ("Simple_Name", "Selected_Name"):
            ent = self.N.Get_Named_Entity(e)
            if ent != self.N.Null_Iir and self.kind(ent) == "Enumeration_Literal":
                nm = self.ident(ent).strip("'").lower()
                return 1 if nm in ("1", "true") else 0 if nm in ("0", "false") else None
        return None

    def _clock_edge(self, e: int, env: dict[str, Any], omap: dict[int, str]) -> tuple[str, RawExpr] | None:
        """Match `rising_edge(clk)`, `falling_edge(clk)`, or `clk'event and clk = '1'/'0'`."""
        from socrtl.frontends.ghdl.sv_decl import field

        N = self.N
        e = self._unwrap_paren(e)
        if e == N.Null_Iir:
            return None
        k = self.kind(e)
        if k == "Function_Call":
            impl = field(self, e, "Implementation")
            pref = field(self, e, "Prefix")
            fname = (self.ident(impl) if impl != N.Null_Iir else self.ident(pref) if pref != N.Null_Iir else "").lower()
            if fname in ("rising_edge", "falling_edge"):
                assocs = list(self.chain(field(self, e, "Parameter_Association_Chain")))
                if len(assocs) == 1 and self.kind(assocs[0]) == "Association_Element_By_Expression":
                    actual = field(self, assocs[0], "Actual")
                    clk_expr = self.conv(actual, env, omap, 1)
                    if clk_expr.kind == ExprKind.ENDPOINT_REFERENCE and clk_expr.endpoint:
                        return ("posedge" if fname == "rising_edge" else "negedge", clk_expr)
            return None
        if k == "And_Operator":
            left, right = self._unwrap_paren(N.Get_Left(e)), self._unwrap_paren(N.Get_Right(e))
            for ev_side, eq_side in ((left, right), (right, left)):
                if self.kind(ev_side) != "Event_Attribute" or self.kind(eq_side) != "Equality_Operator":
                    continue
                clk_ev = self.conv(N.Get_Prefix(ev_side), env, omap, 1)
                if clk_ev.kind != ExprKind.ENDPOINT_REFERENCE or not clk_ev.endpoint:
                    continue
                el, er = self._unwrap_paren(N.Get_Left(eq_side)), self._unwrap_paren(N.Get_Right(eq_side))
                for sig_n, lit_n in ((el, er), (er, el)):
                    bit = self._const_bit_node(lit_n)
                    if bit is None:
                        continue
                    clk_eq = self.conv(sig_n, env, omap, 1)
                    if clk_eq.kind == ExprKind.ENDPOINT_REFERENCE and clk_eq.endpoint == clk_ev.endpoint:
                        return ("posedge" if bit == 1 else "negedge", clk_ev)
        return None

    def _reset_signal(self, e: int, env: dict[str, Any], omap: dict[int, str]) -> tuple[str, RawExpr] | None:
        """Match `rst = '1'`, `rst_n = '0'`, `rst /= '0'`, `rst`, or `not rst_n` -> (posedge|negedge, rst_expr)."""
        N = self.N
        e = self._unwrap_paren(e)
        if e == N.Null_Iir:
            return None
        k = self.kind(e)
        if k in ("Equality_Operator", "Inequality_Operator"):
            is_eq = k == "Equality_Operator"
            el, er = self._unwrap_paren(N.Get_Left(e)), self._unwrap_paren(N.Get_Right(e))
            for sig_n, lit_n in ((el, er), (er, el)):
                bit = self._const_bit_node(lit_n)
                if bit is None:
                    continue
                rst = self.conv(sig_n, env, omap, 1)
                if rst.kind == ExprKind.ENDPOINT_REFERENCE and rst.endpoint:
                    active_high = (bit == 1) if is_eq else (bit == 0)
                    return ("posedge" if active_high else "negedge", rst)
            return None
        if k == "Not_Operator":
            rst = self.conv(N.Get_Operand(e), env, omap, 1)
            if rst.kind == ExprKind.ENDPOINT_REFERENCE and rst.endpoint:
                return ("negedge", rst)
            return None
        if k in ("Simple_Name", "Selected_Name"):
            rst = self.conv(e, env, omap, 1)
            if rst.kind == ExprKind.ENDPOINT_REFERENCE and rst.endpoint:
                return ("posedge", rst)
        return None

    def _has_clock_edge(self, chain: int, env: dict[str, Any], omap: dict[int, str]) -> bool:
        N = self.N
        for st in self.chain(chain):
            k = self.kind(st)
            if k == "If_Statement":
                c = st
                while c != N.Null_Iir:
                    cond = N.Get_Condition(c)
                    if cond != N.Null_Iir and self._clock_edge(cond, env, omap) is not None:
                        return True
                    if self._has_clock_edge(N.Get_Sequential_Statement_Chain(c), env, omap):
                        return True
                    c = N.Get_Else_Clause(c)
            elif k == "Case_Statement":
                alt = N.Get_Case_Statement_Alternative_Chain(st)
                while alt != N.Null_Iir:
                    if self._has_clock_edge(N.Get_Associated_Chain(alt), env, omap):
                        return True
                    alt = N.Get_Chain(alt)
            elif k in ("For_Loop_Statement", "While_Loop_Statement"):
                if self._has_clock_edge(N.Get_Sequential_Statement_Chain(st), env, omap):
                    return True
        return False

    def _stmt_refs(self, node: int, omap: dict[int, str]) -> list[str]:
        """Every signal/port endpoint referenced under a VHDL statement node."""
        from pyGHDL.libghdl import utils as U
        from pyGHDL.libghdl.vhdl import nodes_meta as M

        N = self.N
        out: dict[str, None] = {}
        seen: set[int] = set()
        stack = [node]
        while stack:
            x = stack.pop()
            if x == N.Null_Iir or x in seen:
                continue
            seen.add(x)
            k = self.kind(x)
            if k in ("Simple_Name", "Selected_Name"):
                ent = N.Get_Named_Entity(x)
                if ent in omap:
                    out[omap[ent]] = None
            for f in U.fields_iter(x):
                typ = M.get_field_type(f)
                attr = M.get_field_attribute(f)
                if typ == M.types.Iir:
                    if attr == M.Attr.ANone or (attr == M.Attr.Maybe_Ref and not N.Get_Is_Ref(x)):
                        stack.append(M.Get_Iir(x, f))
                    elif attr == M.Attr.Chain:
                        c = M.Get_Iir(x, f)
                        while c != N.Null_Iir:
                            stack.append(c)
                            c = N.Get_Chain(c)
                elif typ in (M.types.Iir_List, M.types.Iir_Flist):
                    lst = U.list_iter(M.Get_Iir_List(x, f)) if typ == M.types.Iir_List else U.flist_iter(M.Get_Iir_Flist(x, f))
                    for c in lst:
                        if attr == M.Attr.ANone or (c != N.Null_Iir and self.kind(c) in ("Simple_Name", "Selected_Name")):
                            stack.append(c)
        return list(out)

    def _process_tree(self, s: int, raw: RawInstance, env: dict[str, Any], omap: dict[int, str],
                      idx: int, ploc: RawLocation | None) -> RawProcessTree:
        N = self.N
        proc_kind = self.kind(s)
        chain = N.Get_Sequential_Statement_Chain(s)
        stmts = [st for st in self.chain(chain)
                 if self.kind(st) not in ("Null_Statement", "Assertion_Statement", "Report_Statement")]
        if proc_kind == "Sensitized_Process_Statement" and len(stmts) == 1 and self.kind(stmts[0]) == "If_Statement":
            top_if = stmts[0]
            els = N.Get_Else_Clause(top_if)
            # Pattern 1: clocked without async reset (`if rising_edge(clk) then ... end if;`)
            if els == N.Null_Iir:
                clk_hit = self._clock_edge(N.Get_Condition(top_if), env, omap)
                if clk_hit is not None:
                    clk_edge, clk_expr = clk_hit
                    body = self._build_stmt_chain(N.Get_Sequential_Statement_Chain(top_if), raw, env, omap, idx)
                    return RawProcessTree(
                        process=idx, kind="always_ff",
                        events=[RawEvent(edge=clk_edge, expr=clk_expr)],  # type: ignore[arg-type]
                        implicit_events=False, body=body, location=ploc)
            # Pattern 2: clocked with async reset (`if rst = '1' then ... elsif rising_edge(clk) then ... end if;`)
            elif N.Get_Condition(els) != N.Null_Iir and N.Get_Else_Clause(els) == N.Null_Iir:
                clk_hit = self._clock_edge(N.Get_Condition(els), env, omap)
                if clk_hit is not None:
                    clk_edge, clk_expr = clk_hit
                    rst_hit = self._reset_signal(N.Get_Condition(top_if), env, omap)
                    if rst_hit is not None:
                        rst_edge, rst_expr = rst_hit
                        rst_cond = self.conv(N.Get_Condition(top_if), env, omap, 1)
                        then_body = self._build_stmt_chain(N.Get_Sequential_Statement_Chain(top_if), raw, env, omap, idx)
                        else_body = self._build_stmt_chain(N.Get_Sequential_Statement_Chain(els), raw, env, omap, idx)
                        body = RawStmt(kind="if", cond=rst_cond, then_=then_body, else_=else_body,
                                       location=self.loc(top_if, 2))
                        return RawProcessTree(
                            process=idx, kind="always_ff",
                            events=[RawEvent(edge=clk_edge, expr=clk_expr),  # type: ignore[arg-type]
                                    RawEvent(edge=rst_edge, expr=rst_expr)],  # type: ignore[arg-type]
                            implicit_events=False, body=body, location=ploc)
                    self._seq(chain, raw, env, omap, idx)
                    return RawProcessTree(
                        process=idx, kind="always",
                        events=[RawEvent(edge=clk_edge, expr=clk_expr)],  # type: ignore[arg-type]
                        implicit_events=False,
                        body=RawStmt(kind="opaque",
                                     reason="asynchronous reset condition is not a plain single-signal check",
                                     refs=self._stmt_refs(s, omap), location=ploc),
                        location=ploc)
        if proc_kind == "Process_Statement":
            body = self._build_stmt_chain(chain, raw, env, omap, idx)
            return RawProcessTree(process=idx, kind="always", events=[], implicit_events=False, body=body, location=ploc)
        if self._has_clock_edge(chain, env, omap):
            self._seq(chain, raw, env, omap, idx)
            return RawProcessTree(
                process=idx, kind="always", events=[], implicit_events=False,
                body=RawStmt(kind="opaque", reason="clocked VHDL process structure is not modelled",
                             refs=self._stmt_refs(s, omap), location=ploc),
                location=ploc)
        body = self._build_stmt_chain(chain, raw, env, omap, idx)
        return RawProcessTree(process=idx, kind="always_comb", events=[], implicit_events=True, body=body, location=ploc)

    def _build_if_stmt(self, st: int, raw: RawInstance, env: dict[str, Any], omap: dict[int, str], idx: int) -> RawStmt:
        N = self.N
        cond = self.conv(N.Get_Condition(st), env, omap, 1)
        then_ = self._build_stmt_chain(N.Get_Sequential_Statement_Chain(st), raw, env, omap, idx)
        els = N.Get_Else_Clause(st)
        if els == N.Null_Iir:
            else_ = None
        elif N.Get_Condition(els) != N.Null_Iir:
            else_ = self._build_if_stmt(els, raw, env, omap, idx)
        else:
            else_ = self._build_stmt_chain(N.Get_Sequential_Statement_Chain(els), raw, env, omap, idx)
        return RawStmt(kind="if", cond=cond, then_=then_, else_=else_, location=self.loc(st, 2))

    def _build_case_stmt(self, st: int, k: str, raw: RawInstance, env: dict[str, Any], omap: dict[int, str], idx: int) -> RawStmt:
        N = self.N
        sel_expr = self.conv(N.Get_Expression(st), env, omap, None)
        groups: list[tuple[list[int], int]] = []
        alt = N.Get_Case_Statement_Alternative_Chain(st)
        while alt != N.Null_Iir:
            if N.Get_Same_Alternative_Flag(alt) and groups:
                groups[-1][0].append(alt)
            else:
                groups.append(([alt], N.Get_Associated_Chain(alt)))
            alt = N.Get_Chain(alt)
        items: list[RawCaseItem] = []
        default_: RawStmt | None = None
        unsupported_reason: str | None = None
        for choices, assoc_chain in groups:
            ckinds = [self.kind(ch) for ch in choices]
            if any(ck == "Choice_By_Others" for ck in ckinds):
                default_ = self._build_stmt_chain(assoc_chain, raw, env, omap, idx)
            elif all(ck == "Choice_By_Expression" for ck in ckinds):
                labels = [self.conv(N.Get_Choice_Expression(ch), env, omap, sel_expr.width) for ch in choices]
                body = self._build_stmt_chain(assoc_chain, raw, env, omap, idx)
                items.append(RawCaseItem(labels=labels, body=body))
            else:
                self._seq(assoc_chain, raw, env, omap, idx)
                unsupported_reason = "VHDL case choice range is not modelled"
        if unsupported_reason is not None:
            return RawStmt(kind="opaque", reason=unsupported_reason, refs=self._stmt_refs(st, omap), location=self.loc(st, 4))
        return RawStmt(kind="case", cond=sel_expr, case_kind="casez" if k == "Matching_Case_Statement" else "case",
                       items=items, default_=default_, location=self.loc(st, 4))

    def _build_stmt_chain(self, chain: int, raw: RawInstance, env: dict[str, Any], omap: dict[int, str], idx: int) -> RawStmt:
        N = self.N
        children: list[RawStmt] = []
        for st in self.chain(chain):
            k = self.kind(st)
            if k in ("Null_Statement", "Assertion_Statement", "Report_Statement"):
                continue
            if k == "Simple_Signal_Assignment_Statement":
                target = self._target(N.Get_Target(st), env, omap)
                wf = N.Get_Waveform_Chain(st)
                if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                    aidx = len(raw.assignments)
                    raw.assignments.append(RawAssignment(
                        kind="nonblocking", target=target, source=self.conv(N.Get_We_Value(wf), env, omap, target.width),
                        process=idx, location=self.loc(st, 1)))
                    children.append(RawStmt(kind="assign", assignment=aidx, location=self.loc(st, 1)))
            elif k == "Conditional_Signal_Assignment_Statement":
                target = self._target(N.Get_Target(st), env, omap)
                alts: list[tuple[int | None, int]] = []
                cw = N.Get_Conditional_Waveform_Chain(st)
                while cw != N.Null_Iir:
                    wf = N.Get_Waveform_Chain(cw)
                    if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                        aidx = len(raw.assignments)
                        raw.assignments.append(RawAssignment(
                            kind="nonblocking", target=target,
                            source=self.conv(N.Get_We_Value(wf), env, omap, target.width), process=idx,
                            location=self.loc(st, 1)))
                        cond = N.Get_Condition(cw)
                        alts.append((cond if cond != N.Null_Iir else None, aidx))
                    cw = N.Get_Chain(cw)
                node: RawStmt | None = None
                for cond_iir, aidx in reversed(alts):
                    assign_stmt = RawStmt(kind="assign", assignment=aidx, location=self.loc(st, 1))
                    if cond_iir is None:
                        node = assign_stmt
                    else:
                        node = RawStmt(kind="if", cond=self.conv(cond_iir, env, omap, 1),
                                       then_=assign_stmt, else_=node, location=self.loc(st, 1))
                if node is not None:
                    children.append(node)
            elif k == "If_Statement":
                children.append(self._build_if_stmt(st, raw, env, omap, idx))
            elif k in ("Case_Statement", "Matching_Case_Statement"):
                children.append(self._build_case_stmt(st, k, raw, env, omap, idx))
            elif k in ("For_Loop_Statement", "While_Loop_Statement"):
                self._seq(N.Get_Sequential_Statement_Chain(st), raw, env, omap, idx)
                children.append(RawStmt(kind="opaque", reason=f"VHDL {k.replace('_', ' ').lower()} is not modelled",
                                        refs=self._stmt_refs(st, omap), location=self.loc(st, 1)))
            elif k == "Variable_Assignment_Statement":
                children.append(RawStmt(kind="opaque", reason="VHDL variable assignment is not modelled",
                                        refs=self._stmt_refs(st, omap), location=self.loc(st, 1)))
            elif k == "Selected_Waveform_Assignment_Statement":
                self.note("ghdl-unsupported", "selected signal assignment in a process: its sources are not modelled", st)
                children.append(RawStmt(kind="opaque", reason="VHDL selected signal assignment in a process is not modelled",
                                        refs=self._stmt_refs(st, omap), location=self.loc(st, 1)))
            else:
                children.append(RawStmt(kind="opaque", reason=f"VHDL {k.replace('_', ' ').lower()} is not modelled",
                                        refs=self._stmt_refs(st, omap), location=self.loc(st, 1)))
        if len(children) == 1:
            return children[0]
        return RawStmt(kind="seq", children=children)

    def _seq(self, chain: int, raw: RawInstance, env: dict[str, Any], omap: dict[int, str], idx: int) -> None:
        N = self.N
        for st in self.chain(chain):
            k = self.kind(st)
            if k == "Simple_Signal_Assignment_Statement":
                target = self._target(N.Get_Target(st), env, omap)
                wf = N.Get_Waveform_Chain(st)
                if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                    raw.assignments.append(RawAssignment(
                        kind="nonblocking", target=target, source=self.conv(N.Get_We_Value(wf), env, omap, target.width),
                        process=idx, location=self.loc(st, 1)))
            elif k == "Conditional_Signal_Assignment_Statement":
                target = self._target(N.Get_Target(st), env, omap)
                cw = N.Get_Conditional_Waveform_Chain(st)
                while cw != N.Null_Iir:
                    wf = N.Get_Waveform_Chain(cw)
                    if wf != N.Null_Iir and self.kind(wf) == "Waveform_Element":
                        raw.assignments.append(RawAssignment(
                            kind="nonblocking", target=target,
                            source=self.conv(N.Get_We_Value(wf), env, omap, target.width), process=idx,
                            location=self.loc(st, 1)))
                    cw = N.Get_Chain(cw)
            elif k == "If_Statement":
                c = st
                while c != N.Null_Iir:
                    self._seq(N.Get_Sequential_Statement_Chain(c), raw, env, omap, idx)
                    c = N.Get_Else_Clause(c)
            elif k == "Case_Statement":
                alt = N.Get_Case_Statement_Alternative_Chain(st)
                while alt != N.Null_Iir:
                    self._seq(N.Get_Associated_Chain(alt), raw, env, omap, idx)
                    alt = N.Get_Chain(alt)
            elif k in ("For_Loop_Statement", "While_Loop_Statement"):
                self._seq(N.Get_Sequential_Statement_Chain(st), raw, env, omap, idx)
            elif k in ("Selected_Waveform_Assignment_Statement",):
                self.note("ghdl-unsupported", "selected signal assignment in a process: its sources are not modelled", st)


def _to_int(v: Any) -> Any:
    t = str(v).strip().lower().replace("_", "")
    if t in ("true", "false"):
        return t == "true"
    try:
        return int(t, 0)
    except Exception:
        pass
    # a SystemVerilog literal handed over from an SV instance: 32'sd8, 8'hff, 'b101 (no x / z: not a generic value)
    m = re.fullmatch(r"(?:\d+)?'s?([bodh])([0-9a-f]+)", t)
    if m:
        return int(m.group(2), {"b": 2, "o": 8, "d": 10, "h": 16}[m.group(1)])
    return None


def _enum_const(name: str) -> str:
    n = name.strip("'")
    return {"0": "1'b0", "1": "1'b1", "z": "1'bz", "x": "1'bx", "u": "1'bx", "-": "1'bx", "h": "1'b1", "l": "1'b0",
            "w": "1'bx"}.get(n.lower(), f"{n}")


_DIRECTION = {0: "inout", 1: "inout", 2: "output", 3: "output", 4: "inout", 5: "input"}


def blackbox_stubs(export: FrontendExport) -> list[dict[str, Any]]:
    """VHDL entities (interface only) as SystemVerilog black-box declarations for the SV compiler.

    Each stub is ``{name, library, text, location, notes}``: ``text`` is a ports-only ``module``. In a mixed compile it is
    the walker's ``sv_declaration``: generics are untyped parameters and port ranges are SV expressions over them, so the
    SV compiler sizes each instance's ports with that instance's overrides; ``notes`` are the ports it could not express.
    Otherwise (an export from an older run) generics are parameters with their DEFAULT values, and an entity with a port
    of unknown width is not declared (the SV compile then reports it as an unknown module). ``location`` is the entity's
    place in the VHDL file, so the black box points back at the VHDL source.
    """
    out: list[dict[str, Any]] = []
    for d in export.definitions:
        if d.kind != "module" or d.language != Language.VHDL:
            continue
        if d.sv_declaration:   # port ranges follow each instance's generics
            out.append({"name": d.name, "library": d.library, "text": d.sv_declaration,
                        "location": d.location.model_dump() if d.location else None,
                        "notes": list(d.sv_declaration_notes),
                        # VHDL names (lower case): the SV compiler respells them as the SV instances write them
                        "names": [p.name for p in d.parameters] + [p.name for p in d.ports]})
            continue
        if any(p.width is None for p in d.ports):
            continue
        params = [f"parameter int {p.name} = {p.value}" for p in d.parameters if p.value is not None and re.fullmatch(r"-?\d+", p.value)]
        dirs = {"input": "input", "output": "output", "inout": "inout"}
        ports = []
        for p in d.ports:
            rng = f" [{p.width - 1}:0]" if (p.width or 1) > 1 else ""
            ports.append(f"{dirs.get(p.direction, 'inout')} logic{rng} {p.name}")
        head = f"module {d.name}" + (f" #({', '.join(params)})" if params else "")
        text = f"{head} ({', '.join(ports)});\nendmodule\n"
        out.append({"name": d.name, "library": d.library, "text": text,
                    "location": d.location.model_dump() if d.location else None})
    return out
