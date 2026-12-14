"""A VHDL entity as a ports-only SystemVerilog declaration whose port ranges follow the instance's generics.

In a SystemVerilog-led mixed design, the SV compiler must know each VHDL entity's ports when it binds an instance.
Port ranges often depend on generics, for example ``std_logic_vector(width-1 downto 0)`` or
``std_logic_vector(dpg_max(1, dpg_log2c(width))-1 downto 0)``. GHDL cannot compute such a range without the instance's
generic values, and those values are only known when the SV compiler elaborates the instance. So the range is not
computed here. It is translated into a SystemVerilog constant expression over the declaration's parameters, and the SV
compiler evaluates it for each instance with that instance's overrides. A VHDL function used in a range becomes a
SystemVerilog constant function in the declaration, translated from the function body GHDL analysed (integers and
booleans only). Nothing is parsed from text: everything comes from GHDL's analysed tree.

A range that cannot be translated falls back to its width with the generics' default values. If that is unknown too,
the port is declared 1 bit wide and the problem is reported. The instance is still bound to the entity, and GHDL's
per-instance elaboration later replaces the port widths with the real ones.
"""

from __future__ import annotations

from typing import Any

# SystemVerilog keywords that are ordinary VHDL identifiers: a VHDL name equal to one of them gets a trailing "_"
_SV_KEYWORDS = {
    "always", "assign", "begin", "bit", "break", "byte", "case", "class", "const", "continue", "default", "do", "edge",
    "else", "end", "endfunction", "enum", "final", "for", "force", "forever", "function", "if", "initial", "input",
    "int", "integer", "local", "logic", "longint", "module", "output", "packed", "parameter", "real", "reg", "repeat",
    "return", "shortint", "signed", "static", "string", "struct", "time", "type", "union", "unsigned", "var", "void",
    "while", "wire",
}
_INT_TYPES = {"integer", "natural", "positive", "boolean"}
_BIN = {
    "Addition_Operator": "+", "Substraction_Operator": "-", "Multiplication_Operator": "*", "Division_Operator": "/",
    "Remainder_Operator": "%", "Exponentiation_Operator": "**", "Equality_Operator": "==", "Inequality_Operator": "!=",
    "Less_Than_Operator": "<", "Less_Than_Or_Equal_Operator": "<=", "Greater_Than_Operator": ">",
    "Greater_Than_Or_Equal_Operator": ">=", "And_Operator": "&&", "Or_Operator": "||",
}


class _Untranslatable(Exception):
    """A construct with no SystemVerilog translation here: the caller falls back."""


def field(w: Any, node: int, name: str) -> int:
    """``Get_<name>(node)``, or Null_Iir when ``node`` is null or its kind has no such field. libghdl ASSERTS that the
    field exists, and a failed Ada assertion ends the process (Python cannot catch it), so the bridge never calls an
    accessor on a node kind it has not checked: a VHDL-2008 generic / instantiated function has no body, for example."""
    from pyGHDL.libghdl.vhdl import nodes_meta

    N = w.N
    if not node or node == N.Null_Iir:
        return N.Null_Iir
    if not getattr(nodes_meta, f"Has_{name}")(N.Get_Kind(node)):
        return N.Null_Iir
    return getattr(N, f"Get_{name}")(node)


def limit(w: Any, rng: int, side: str) -> int:
    """The left / right limit of a Range_Expression: as written, else the value GHDL computed (a range GHDL built
    itself keeps only the latter)."""
    e = field(w, rng, f"{side}_Limit_Expr")
    return e if e and e != w.N.Null_Iir else field(w, rng, f"{side}_Limit")


_BIT_NAMES = ("std_logic", "std_ulogic", "bit", "boolean")
_INT_NAMES = ("integer", "natural", "positive")


def shape(w: Any, ind: int, depth: int = 0) -> tuple[list[int], str] | None:
    """The shape of a VHDL subtype as (ranges, leaf): the Range_Expression of every array dimension, outermost first
    (a multi-dimensional array gives one per index, an array of arrays continues with the element's), and the leaf
    "bit" (std_logic, bit, boolean, an enumeration) or "int". A named type or subtype is followed to its declaration
    (``lod_U4p8_x4`` = ``array (0 to 3) of std_logic_vector(11 downto 0)``). None: not modelled (records, reals, an
    unconstrained array, a range that is neither written nor computed)."""
    N = w.N
    if depth > 16 or not ind or ind == N.Null_Iir:
        return None
    k = w.kind(ind)
    if k in ("Simple_Name", "Selected_Name"):
        decl = field(w, ind, "Named_Entity")
        if not decl:
            return None
        if w.ident(decl) in _BIT_NAMES:
            return [], "bit"
        if w.ident(decl) in _INT_NAMES:
            return [], "int"
        dk = w.kind(decl)
        if dk == "Subtype_Declaration":
            return shape(w, field(w, decl, "Subtype_Indication"), depth + 1)
        if dk in ("Type_Declaration", "Anonymous_Type_Declaration"):
            return shape(w, field(w, decl, "Type_Definition"), depth + 1)
        return None
    if k in ("Enumeration_Type_Definition", "Enumeration_Subtype_Definition"):
        return [], "bit"
    if k in ("Integer_Type_Definition", "Integer_Subtype_Definition"):
        return [], "int"
    if k == "Array_Subtype_Definition":
        from pyGHDL.libghdl.vhdl import flists

        written, sem = field(w, ind, "Index_Constraint_List"), field(w, ind, "Index_Subtype_List")
        n = max((flists.Length(x) for x in (written, sem) if x not in (0, 1, 2)), default=0)
        if n == 0:
            return None
        ranges = []
        for i in range(n):
            r = None
            for lst in (written, sem):   # the range as written, else the index subtype GHDL computed
                if lst in (0, 1, 2) or flists.Length(lst) <= i:
                    continue
                c = flists.Get_Nth_Element(lst, i)
                if c and c != N.Null_Iir and w.kind(c).endswith("_Subtype_Definition"):
                    c = field(w, c, "Range_Constraint")
                if c and c != N.Null_Iir and w.kind(c) == "Range_Expression":
                    r = c
                    break
            if r is None:
                return None
            ranges.append(r)
        sub = shape(w, field(w, ind, "Element_Subtype"), depth + 1)
        if sub is None:
            return None
        return ranges + sub[0], sub[1]
    return None


def _flat(w: Any, ind: int) -> bool:
    """A port type whose default-generics width can stand for it as one packed vector (not an array of arrays)."""
    sh = shape(w, ind)
    return sh is None or (len(sh[0]) <= 1 and sh[1] == "bit") or (not sh[0] and sh[1] == "int")


def _sv_name(n: str) -> str:
    return n + "_" if n in _SV_KEYWORDS else n


class SvDeclaration:
    """Builds the SV declaration of one entity. ``w`` is the GHDL walker (it knows the node kinds, names and ``ev``)."""

    def __init__(self, w: Any, node: int, name: str) -> None:
        self.w, self.N, self.node, self.name = w, w.N, node, name
        self.generics: dict[int, str] = {}
        self.funcs: dict[int, str] = {}     # VHDL function -> SV function name
        self.func_text: list[str] = []
        self.problems: list[str] = []

    # --------------------------------------------------------------------------------------------- the declaration
    def build(self, default_widths: dict[str, int | None], directions: dict[int, str]) -> str:
        N, w = self.N, self.w
        params = []
        for g in w.generics(self.node):   # constant generics only: a type / function generic has no SV parameter
            gname = w.ident(g)
            d = field(w, g, "Default_Value")
            lit = None
            if d != N.Null_Iir:
                saved = (dict(self.funcs), len(self.func_text))
                try:
                    lit = self.expr(d, None)
                except _Untranslatable:
                    self.funcs, self.func_text = saved[0], self.func_text[:saved[1]]
                    lit = "0"   # a default SV cannot hold (a string, a vector ...): an SV instance overrides it or ignores it
            self.generics[g] = _sv_name(gname)
            # untyped: the parameter takes the type of the override (`.width(NUM_REQS)`, `.hold_previous(1'b0)`); no
            # default when VHDL has none, so an instance that does not give it is an error on the SV side too
            params.append(f"parameter {_sv_name(gname)}" + (f" = {lit}" if lit is not None else ""))
        ports = []
        for p in w.chain(N.Get_Port_Chain(self.node)):
            pname = w.ident(p)
            saved = (dict(self.funcs), len(self.func_text))
            try:
                rng, unpacked = self.range_text(field(w, p, "Subtype_Indication"))
            except _Untranslatable as exc:
                self.funcs, self.func_text = saved[0], self.func_text[:saved[1]]   # no half-translated functions
                wd = default_widths.get(pname)
                unpacked = ""
                if wd is not None and _flat(w, field(w, p, "Subtype_Indication")):
                    rng = f" [{wd - 1}:0]" if wd > 1 else ""
                else:
                    rng = ""
                    self.problems.append(
                        f"port '{pname}': {exc or 'its type'} cannot be expressed for the SystemVerilog side, which sees "
                        f"it as 1 bit wide (GHDL's elaboration of each instance gives the real width)")
            ports.append(f"{directions.get(N.Get_Mode(p), 'inout')} logic{rng} {_sv_name(pname)}{unpacked}")
        head = f"module {self.name}" + (f" #({', '.join(params)})" if params else "")
        body = "".join(self.func_text)
        return f"{head} ({', '.join(ports)});\n{body}endmodule\n"

    def range_text(self, ind: int) -> tuple[str, str]:
        """(packed, unpacked) dimensions of a port subtype: ``(" [l:r]", "")`` for a vector, ``("", "")`` for one bit,
        ``(" [5:0]", " [l:r]")`` for an array of 6-bit vectors (lanes), ``(" [31:0]", " [a:b][c:d]")`` for a 2-level
        array of 32-bit vectors. Arrays of vectors are UNPACKED arrays of packed elements, as the SV side declares
        lanes (``logic [5:0] x [4]``); flattening them would lose the element width."""
        sh = shape(self.w, ind)
        if sh is None:
            k = self.w.kind(ind) if ind else "Null_Iir"
            name = self.w.ident(field(self.w, ind, "Named_Entity")) if k in ("Simple_Name", "Selected_Name") else ""
            raise _Untranslatable(f"type '{name}'" if name else f"its type ({k})")
        ranges, leaf = sh
        dims = [self._dim(r) for r in ranges]
        if leaf == "int":
            return " [31:0]", "".join(dims)
        if not dims:
            return "", ""
        return dims[-1], "".join(dims[:-1])

    def _dim(self, r: int) -> str:
        return f" [{self.expr(limit(self.w, r, 'Left'), None)}:{self.expr(limit(self.w, r, 'Right'), None)}]"

    # ------------------------------------------------------------------------------------------------ expressions
    def expr(self, e: int, scope: dict[int, str] | None) -> str:
        """An SV constant expression. ``scope``: the names of a translated function (None: the entity's generics)."""
        N, w = self.N, self.w
        if not e or e == N.Null_Iir:
            raise _Untranslatable("an expression GHDL did not keep")
        k = w.kind(e)
        if k == "Integer_Literal":
            return str(N.Get_Value(e))
        if k == "Parenthesis_Expression":
            return f"({self.expr(field(w, e, "Expression"), scope)})"
        if k in ("Simple_Name", "Selected_Name", "Character_Literal"):
            ent = field(w, e, "Named_Entity")
            if ent == N.Null_Iir:
                raise _Untranslatable(f"'{w.ident(e)}'")
            if scope is not None and ent in scope:
                return scope[ent]
            if scope is None and ent in self.generics:
                return self.generics[ent]
            ek = w.kind(ent)
            if ek == "Enumeration_Literal":
                v = {"true": "1", "false": "0", "'0'": "1'b0", "'1'": "1'b1", "0": "1'b0", "1": "1'b1"}.get(w.ident(ent))
                if v is None:
                    raise _Untranslatable(f"the literal {w.ident(ent)}")
                return v
            if ek == "Constant_Declaration":   # a package constant: its value (it cannot depend on a generic)
                v = w.ev(field(w, ent, "Default_Value"), {})
                if isinstance(v, bool):
                    return "1" if v else "0"
                if isinstance(v, int):
                    return str(v)
            raise _Untranslatable(f"'{w.ident(ent)}'")
        if k == "Negation_Operator":
            return f"(-{self.expr(field(w, e, "Operand"), scope)})"
        if k == "Identity_Operator":
            return self.expr(field(w, e, "Operand"), scope)
        if k == "Not_Operator":
            return f"(!{self.expr(field(w, e, "Operand"), scope)})"
        if k == "Modulus_Operator":   # VHDL mod takes the sign of the right operand; SV % that of the left
            a, b = self.expr(field(w, e, "Left"), scope), self.expr(field(w, e, "Right"), scope)
            return f"((({a}) % ({b}) + ({b})) % ({b}))"
        if k in _BIN:
            return f"({self.expr(field(w, e, "Left"), scope)} {_BIN[k]} {self.expr(field(w, e, "Right"), scope)})"
        if k == "Function_Call":
            return self.call(e, scope)
        raise _Untranslatable(f"the expression ({k.replace('_', ' ').lower()})")

    def call(self, e: int, scope: dict[int, str] | None) -> str:
        N, w = self.N, self.w
        impl = field(w, e, "Implementation")
        if impl == N.Null_Iir:
            raise _Untranslatable("a call")
        formals = list(w.chain(field(w, impl, "Interface_Declaration_Chain")))
        args: dict[int, str] = {}
        pos = 0
        for a in w.chain(field(w, e, "Parameter_Association_Chain")):
            if w.kind(a) != "Association_Element_By_Expression":
                raise _Untranslatable(f"a call of '{w.ident(impl)}'")
            f = field(w, a, "Formal")
            if f != N.Null_Iir:
                fe = field(w, f, "Named_Entity")
                if fe not in formals:
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
            else:
                if pos >= len(formals):
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
                fe = formals[pos]
                pos += 1
            args[fe] = self.expr(field(w, a, "Actual"), scope)
        for f in formals:
            if f not in args:
                d = field(w, f, "Default_Value")
                if d == N.Null_Iir:
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
                args[f] = self.expr(d, None)
        vals = [args[f] for f in formals]
        name = w.ident(impl)
        if field(w, impl, "Subprogram_Body") == N.Null_Iir:
            if name in ("minimum", "maximum") and len(vals) == 2:
                op = "<" if name == "minimum" else ">"
                return f"(({vals[0]}) {op} ({vals[1]}) ? ({vals[0]}) : ({vals[1]}))"
            raise _Untranslatable(f"the function '{name}' (no body)")
        return f"{self.function(impl)}({', '.join(vals)})"

    # -------------------------------------------------------------------------------------------------- functions
    def _type_name(self, mark: int) -> str:
        N, w = self.N, self.w
        if mark == N.Null_Iir:
            return ""
        t = field(w, mark, "Named_Entity") if w.kind(mark) in ("Simple_Name", "Selected_Name") else N.Null_Iir
        return w.ident(t) if t != N.Null_Iir else ""

    def function(self, impl: int) -> str:
        """The SV name of a translated VHDL function (translated once per declaration)."""
        if impl in self.funcs:
            return self.funcs[impl]
        N, w = self.N, self.w
        name = w.ident(impl)
        if self._type_name(field(w, impl, "Return_Type_Mark")) not in _INT_TYPES:
            raise _Untranslatable(f"the function '{name}' (it does not return an integer)")
        sv = f"vhdl_{name}_{len(self.funcs)}"
        self.funcs[impl] = sv          # before the body: a recursive call refers to itself
        scope: dict[int, str] = {}
        formals = []
        for f in w.chain(field(w, impl, "Interface_Declaration_Chain")):
            if self._type_name(field(w, f, "Subtype_Indication")) not in _INT_TYPES:
                raise _Untranslatable(f"the function '{name}' (parameter '{w.ident(f)}' is not an integer)")
            scope[f] = _sv_name(w.ident(f))
            formals.append(f"input integer {scope[f]}")
        body = field(w, impl, "Subprogram_Body")
        decls, inits = [], []
        for d in w.chain(field(w, body, "Declaration_Chain")):
            dk = w.kind(d)
            if dk not in ("Variable_Declaration", "Constant_Declaration"):
                raise _Untranslatable(f"the function '{name}' (a local {dk.replace('_', ' ').lower()})")
            if self._type_name(field(w, d, "Subtype_Indication")) not in _INT_TYPES:
                raise _Untranslatable(f"the function '{name}' (local '{w.ident(d)}' is not an integer)")
            scope[d] = _sv_name(w.ident(d))
            decls.append(f"    integer {scope[d]};\n")
            dv = field(w, d, "Default_Value")
            if dv != N.Null_Iir:
                inits.append(f"    {scope[d]} = {self.expr(dv, scope)};\n")
        stmts = self.statements(field(w, body, "Sequential_Statement_Chain"), scope, "    ", [])
        self.func_text.append(f"  function automatic integer {sv}({', '.join(formals)});\n"
                              + "".join(decls) + "".join(inits) + stmts + "  endfunction\n")
        return sv

    def statements(self, chain: int, scope: dict[int, str], ind: str, loops: list[int]) -> str:
        N, w = self.N, self.w
        out = []
        for s in w.chain(chain):
            k = w.kind(s)
            if k == "Return_Statement":
                out.append(f"{ind}return {self.expr(field(w, s, "Expression"), scope)};\n")
            elif k == "Variable_Assignment_Statement":
                t = field(w, s, "Target")
                te = field(w, t, "Named_Entity") if w.kind(t) == "Simple_Name" else N.Null_Iir
                if te not in scope:
                    raise _Untranslatable("an assignment")
                out.append(f"{ind}{scope[te]} = {self.expr(field(w, s, "Expression"), scope)};\n")
            elif k == "If_Statement":
                c, first = s, True
                while c != N.Null_Iir:
                    cond = field(w, c, "Condition")
                    kw = "if" if first else "end else if"
                    if cond == N.Null_Iir:
                        out.append(f"{ind}end else begin\n")
                    else:
                        out.append(f"{ind}{kw} ({self.expr(cond, scope)}) begin\n")
                    out.append(self.statements(field(w, c, "Sequential_Statement_Chain"), scope, ind + "  ", loops))
                    first = False
                    c = field(w, c, "Else_Clause")
                out.append(f"{ind}end\n")
            elif k == "While_Loop_Statement":
                cond = field(w, s, "Condition")
                c = self.expr(cond, scope) if cond != N.Null_Iir else "1"
                out.append(f"{ind}while ({c}) begin\n"
                           + self.statements(field(w, s, "Sequential_Statement_Chain"), scope, ind + "  ", [*loops, s])
                           + f"{ind}end\n")
            elif k == "For_Loop_Statement":
                spec = field(w, s, "Parameter_Specification")
                rng = field(w, spec, "Subtype_Indication") or field(w, spec, "Discrete_Range")
                if w.kind(rng).endswith("_Subtype_Definition"):
                    rng = field(w, rng, "Range_Constraint")
                if rng == N.Null_Iir or w.kind(rng) != "Range_Expression":
                    raise _Untranslatable("a for loop")
                i = _sv_name(w.ident(spec))
                scope = {**scope, spec: i}
                lo, hi = self.expr(limit(w, rng, "Left"), scope), self.expr(limit(w, rng, "Right"), scope)
                cmp, step = (">=", "--") if N.Get_Direction(rng) == 1 else ("<=", "++")
                out.append(f"{ind}for (integer {i} = {lo}; {i} {cmp} {hi}; {i}{step}) begin\n"
                           + self.statements(field(w, s, "Sequential_Statement_Chain"), scope, ind + "  ", [*loops, s])
                           + f"{ind}end\n")
            elif k in ("Exit_Statement", "Next_Statement"):
                lab = field(w, s, "Loop_Label")
                if not loops or (lab != N.Null_Iir and field(w, lab, "Named_Entity") != loops[-1]):
                    raise _Untranslatable("an exit / next of an outer loop")
                word = "break" if k == "Exit_Statement" else "continue"
                cond = field(w, s, "Condition")
                out.append(f"{ind}if ({self.expr(cond, scope)}) {word};\n" if cond != N.Null_Iir else f"{ind}{word};\n")
            elif k in ("Null_Statement", "Assertion_Statement", "Report_Statement"):
                continue
            else:
                raise _Untranslatable(f"a {k.replace('_', ' ').lower()}")
        return "".join(out)
