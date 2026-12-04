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
* VHDL text is never edited: the edit operations refuse VHDL definitions (no syntax anchors are exported);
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
    RawConnection,
    RawDefinition,
    RawDiagnostic,
    RawEndpoint,
    RawExpr,
    RawFile,
    RawInstance,
    RawLocation,
    RawParameter,
    RawPort,
    RawProcess,
    RawSignal,
)
from socrtl.model.schema.enums import ExprKind, Language

_STD_LOGIC_1 = {"std_logic", "std_ulogic", "bit", "boolean"}
_VECTORS = {"std_logic_vector", "std_ulogic_vector", "unsigned", "signed", "bit_vector"}
_INTS = {"integer", "natural", "positive"}


class _Skip(Exception):
    """An object the model cannot represent: a diagnostic is recorded and the construct is skipped."""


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
    def compile(self, request: CompileRequest) -> CompileResult:
        g = _import()
        L = g.libghdl
        # a fresh analysis state for every compile (libghdl is process-global)
        try:
            L.finalize()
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

        h = _Handle(g=g, request=request)
        diags: list[RawDiagnostic] = []
        for src in request.sources:
            self._analyze_file(h, src.path, src.library, diags)
        return CompileResult(request=request, diagnostics=diags, handle=h)

    def _analyze_file(self, h: _Handle, path: str, library: str, diags: list[RawDiagnostic]) -> None:
        g = h.g
        N = g.nodes
        p = _posix(path)
        if not Path(p).is_file():
            diags.append(RawDiagnostic(severity="error", stage="parse", code="ghdl-missing-file",
                                       message=f"source file not found: {p}"))
            return
        lib = (library or "work").lower()
        g.libraries.Work_Library_Name.value = g.name_table.Get_Identifier(lib)
        g.libraries.Load_Work_Library(False)
        fid = g.name_table.Get_Identifier(p)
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
        self.noted: set[str] = set()

    # ------------------------------------------------------------ small tools
    def kind(self, n: int) -> str:
        return self.g.utils.kind_image(self.N.Get_Kind(n))

    def ident(self, n: int) -> str:
        i = self.N.Get_Identifier(n)
        return self.g.name_table.Get_Name_Ptr(i) if i else "?"

    def chain(self, n: int):
        while n != self.N.Null_Iir:
            yield n
            n = self.N.Get_Chain(n)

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
        if length is None:
            try:
                length = len(self.ident(n))
            except Exception:
                length = 1
        length = max(length, 1)
        return RawLocation(file=path, start_byte=pos, end_byte=pos + length, start_line=line, start_col=col,
                           end_line=line, end_col=col + length, origin="direct")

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
        if k in ("Simple_Name", "Selected_Name"):
            ent = N.Get_Named_Entity(e)
            if ent == N.Null_Iir:
                return None
            ek = self.kind(ent)
            if ek == "Interface_Constant_Declaration":
                return env.get(self.ident(ent))
            if ek == "Iterator_Declaration":
                return env.get(f"#iter:{self.ident(ent)}")
            if ek == "Constant_Declaration":
                return self.ev(N.Get_Default_Value(ent), env)
            if ek == "Enumeration_Literal":
                n = self.ident(ent)
                return True if n == "true" else False if n == "false" else None
            return None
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

    def subtype_info(self, ind: int, env: dict[str, Any], node: int) -> dict[str, Any]:
        """type_text / width / msb / lsb / descending / unpacked of a subtype indication."""
        N = self.N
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
        if k == "Array_Subtype_Definition":
            mark = N.Get_Subtype_Type_Mark(ind)
            tname = self.ident(N.Get_Named_Entity(mark)) if N.Get_Named_Entity(mark) != N.Null_Iir else self.ident(mark)
            cons = N.Get_Index_Constraint_List(ind)
            from pyGHDL.libghdl.vhdl import flists

            if flists.Length(cons) != 1:
                self.note("ghdl-multidim", f"multi-dimensional type of '{self.ident(node)}' is not modelled", node)
                return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=True)
            r = self.range_of(flists.Get_Nth_Element(cons, 0), env)
            if r is None:
                self.note("ghdl-range", f"the range of '{self.ident(node)}' ({tname}) cannot be evaluated with the generics", node)
                return dict(type_text=tname, width=None, msb=None, lsb=None, descending=True, unpacked=False)
            left, right, desc = r
            return dict(type_text=f"{tname}({left} {'downto' if desc else 'to'} {right})", width=abs(left - right) + 1,
                        msb=left, lsb=right, descending=desc, unpacked=False)
        self.note("ghdl-type", f"type of '{self.ident(node)}' ({k}) is not modelled", node)
        return dict(type_text=k, width=None, msb=None, lsb=None, descending=True, unpacked=True)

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
                genv = {self.ident(g): self.ev(self.N.Get_Default_Value(g), {}) for g in self.chain(self.N.Get_Generic_Chain(u.node))
                        if self.N.Get_Default_Value(g) != self.N.Null_Iir}
                for g_ in self.chain(self.N.Get_Generic_Chain(u.node)):
                    d.parameters.append(RawParameter(name=self.ident(g_), type_text="", is_local=False, is_port=True,
                                                     value=str(genv.get(self.ident(g_))) if genv.get(self.ident(g_)) is not None else None))
                for p_ in self.chain(self.N.Get_Port_Chain(u.node)):
                    info = self.subtype_info(self.N.Get_Subtype_Indication(p_), genv, p_)
                    d.ports.append(RawPort(name=self.ident(p_), direction=_DIRECTION[self.N.Get_Mode(p_)],
                                           type_text=info["type_text"], width=info["width"], signal_name=self.ident(p_),
                                           location=self.loc(p_)))
                self.defs[n] = d
        self.exp.definitions = sorted(self.defs.values(), key=lambda d: (d.kind, d.name))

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
        for gnode in self.chain(N.Get_Generic_Chain(e)):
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

        for gnode in self.chain(N.Get_Generic_Chain(e)):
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
        if arch is None:
            self.note("ghdl-no-architecture", f"entity '{dname}' has no architecture: it is a black box", e)
            return raw
        a = arch.node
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
        raw = RawInstance(path=ipath, name=f"{prefix}{label}", definition_name=comp, parent_path=path, location=self.loc(s))
        self.exp.instances.append(raw)
        ports: list[int] = []
        genv: dict[str, Any] = {}
        if decl != N.Null_Iir and self.kind(decl) == "Component_Declaration":
            for g_ in self.chain(N.Get_Generic_Chain(decl)):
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
        if k == "Aggregate":
            return "(others => …)"
        if k == "Concatenation_Operator":
            return f"{self.text(N.Get_Left(e), env, omap)} & {self.text(N.Get_Right(e), env, omap)}"
        if k == "Parenthesis_Expression":
            return f"({self.text(N.Get_Expression(e), env, omap)})"
        if k == "Type_Conversion":
            return f"{self.ident(N.Get_Type_Mark(e))}({self.text(N.Get_Expression(e), env, omap)})"
        return k.replace("_", " ").lower()

    def conv(self, e: int, env: dict[str, Any], omap: dict[int, str], width: int | None) -> RawExpr:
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
              "Less_Than_Operator": "<", "Greater_Than_Operator": ">"}
        if k in bn:
            a = self.conv(N.Get_Left(e), env, omap, width)
            b = self.conv(N.Get_Right(e), env, omap, width)
            cmp_ = k in ("Equality_Operator", "Inequality_Operator", "Less_Than_Operator", "Greater_Than_Operator")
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
        if collect:
            d.processes.append(RawProcess(kind="always", location=self.loc(s, max(len(self.ident(s)), 1))))
        self._seq(N.Get_Sequential_Statement_Chain(s), raw, env, omap, idx)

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

    Each stub is ``{name, library, text, location}``: ``text`` is a ports-only ``module``; generics become parameters with
    their DEFAULT values (port widths that depend on an overridden generic are therefore those of the defaults);
    ``location`` is the entity's place in the VHDL file, so the black box points back at the VHDL source. An entity
    with a port of unknown width cannot be declared: it is listed in ``skipped`` of the second return value elsewhere
    (the SV compile then reports it as an unknown module).
    """
    out: list[dict[str, Any]] = []
    for d in export.definitions:
        if d.kind != "module" or d.language != Language.VHDL:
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
