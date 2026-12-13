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


def one_range(w: Any, arr: int) -> int | None:
    """The Range_Expression of a one-dimensional array subtype: its index constraint as written, else its index
    subtype (an element subtype from a type declaration may only have the latter); None if not one-dimensional."""
    from pyGHDL.libghdl.vhdl import flists

    N = w.N
    for lst in (N.Get_Index_Constraint_List(arr), N.Get_Index_Subtype_List(arr)):
        if lst == N.Null_Iir or lst == 0:
            continue
        if flists.Length(lst) != 1:
            return None
        c = flists.Get_Nth_Element(lst, 0)
        if c != N.Null_Iir and w.kind(c).endswith("_Subtype_Definition"):
            c = N.Get_Range_Constraint(c)
        if c != N.Null_Iir and w.kind(c) == "Range_Expression":
            return c
    return None


def element_kind(w: Any, ind: int) -> str | None:
    """What an array subtype holds: "bit" (std_logic, bit, boolean), "int", "vector" (a one-dimensional array of
    bits, such as std_logic_vector(5 downto 0)), "other"; None if ``ind`` is not an array subtype."""
    N = w.N
    if ind == N.Null_Iir or w.kind(ind) != "Array_Subtype_Definition":
        return None
    e = N.Get_Element_Subtype(ind)
    if e == N.Null_Iir:
        return "other"
    k = w.kind(e)
    if k in ("Enumeration_Type_Definition", "Enumeration_Subtype_Definition"):
        return "bit"
    if k in ("Integer_Type_Definition", "Integer_Subtype_Definition"):
        return "int"
    if k in ("Array_Subtype_Definition", "Array_Type_Definition"):
        sub = N.Get_Element_Subtype(e)
        if sub != N.Null_Iir and w.kind(sub) in ("Enumeration_Type_Definition", "Enumeration_Subtype_Definition"):
            return "vector" if k == "Array_Subtype_Definition" else "other"   # an unconstrained element: no width
    return "other"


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
        for g in w.chain(N.Get_Generic_Chain(self.node)):
            gname = w.ident(g)
            d = N.Get_Default_Value(g)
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
                rng, unpacked = self.range_text(N.Get_Subtype_Indication(p))
            except _Untranslatable as exc:
                self.funcs, self.func_text = saved[0], self.func_text[:saved[1]]   # no half-translated functions
                wd = default_widths.get(pname)
                unpacked = ""
                if wd is not None and element_kind(w, N.Get_Subtype_Indication(p)) in ("bit", None):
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
        ``(" [5:0]", " [l:r]")`` for an array of 6-bit vectors (lanes). An array of vectors is an UNPACKED array of
        packed elements, as the SV side declares lanes (``logic [5:0] x [4]``); flattening it to ``[l:r]`` would keep
        the lane count as the bit width and lose the element width."""
        N, w = self.N, self.w
        k = w.kind(ind)
        if k in ("Simple_Name", "Selected_Name"):
            t = N.Get_Named_Entity(ind)
            tname = w.ident(t) if t != N.Null_Iir else w.ident(ind)
            if tname in ("std_logic", "std_ulogic", "bit", "boolean"):
                return "", ""
            if tname in ("integer", "natural", "positive"):
                return " [31:0]", ""
            raise _Untranslatable(f"type '{tname}'")
        if k == "Array_Subtype_Definition":
            outer = self._range(ind, None)
            elem = element_kind(w, ind)
            if elem == "bit":
                return outer, ""
            if elem == "int":
                return " [31:0]", outer
            if elem == "vector":
                return self._range(N.Get_Element_Subtype(ind), None), outer
            raise _Untranslatable("its element type")
        raise _Untranslatable(f"its type ({k})")

    def _range(self, arr: int, scope: dict[int, str] | None) -> str:
        """`` [l:r]`` of a one-dimensional array subtype (its index constraint as written, else its index subtype)."""
        N, w = self.N, self.w
        r = one_range(w, arr)
        if r is None:
            raise _Untranslatable("its index range")
        return f" [{self.expr(N.Get_Left_Limit_Expr(r), scope)}:{self.expr(N.Get_Right_Limit_Expr(r), scope)}]"

    # ------------------------------------------------------------------------------------------------ expressions
    def expr(self, e: int, scope: dict[int, str] | None) -> str:
        """An SV constant expression. ``scope``: the names of a translated function (None: the entity's generics)."""
        N, w = self.N, self.w
        k = w.kind(e)
        if k == "Integer_Literal":
            return str(N.Get_Value(e))
        if k == "Parenthesis_Expression":
            return f"({self.expr(N.Get_Expression(e), scope)})"
        if k in ("Simple_Name", "Selected_Name", "Character_Literal"):
            ent = N.Get_Named_Entity(e)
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
                v = w.ev(N.Get_Default_Value(ent), {})
                if isinstance(v, bool):
                    return "1" if v else "0"
                if isinstance(v, int):
                    return str(v)
            raise _Untranslatable(f"'{w.ident(ent)}'")
        if k == "Negation_Operator":
            return f"(-{self.expr(N.Get_Operand(e), scope)})"
        if k == "Identity_Operator":
            return self.expr(N.Get_Operand(e), scope)
        if k == "Not_Operator":
            return f"(!{self.expr(N.Get_Operand(e), scope)})"
        if k == "Modulus_Operator":   # VHDL mod takes the sign of the right operand; SV % that of the left
            a, b = self.expr(N.Get_Left(e), scope), self.expr(N.Get_Right(e), scope)
            return f"((({a}) % ({b}) + ({b})) % ({b}))"
        if k in _BIN:
            return f"({self.expr(N.Get_Left(e), scope)} {_BIN[k]} {self.expr(N.Get_Right(e), scope)})"
        if k == "Function_Call":
            return self.call(e, scope)
        raise _Untranslatable(f"the expression ({k.replace('_', ' ').lower()})")

    def call(self, e: int, scope: dict[int, str] | None) -> str:
        N, w = self.N, self.w
        impl = N.Get_Implementation(e)
        if impl == N.Null_Iir:
            raise _Untranslatable("a call")
        formals = list(w.chain(N.Get_Interface_Declaration_Chain(impl)))
        args: dict[int, str] = {}
        pos = 0
        for a in w.chain(N.Get_Parameter_Association_Chain(e)):
            if w.kind(a) != "Association_Element_By_Expression":
                raise _Untranslatable(f"a call of '{w.ident(impl)}'")
            f = N.Get_Formal(a)
            if f != N.Null_Iir:
                fe = N.Get_Named_Entity(f)
                if fe not in formals:
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
            else:
                if pos >= len(formals):
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
                fe = formals[pos]
                pos += 1
            args[fe] = self.expr(N.Get_Actual(a), scope)
        for f in formals:
            if f not in args:
                d = N.Get_Default_Value(f)
                if d == N.Null_Iir:
                    raise _Untranslatable(f"a call of '{w.ident(impl)}'")
                args[f] = self.expr(d, None)
        vals = [args[f] for f in formals]
        name = w.ident(impl)
        if N.Get_Subprogram_Body(impl) == N.Null_Iir:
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
        t = N.Get_Named_Entity(mark) if w.kind(mark) in ("Simple_Name", "Selected_Name") else N.Null_Iir
        return w.ident(t) if t != N.Null_Iir else ""

    def function(self, impl: int) -> str:
        """The SV name of a translated VHDL function (translated once per declaration)."""
        if impl in self.funcs:
            return self.funcs[impl]
        N, w = self.N, self.w
        name = w.ident(impl)
        if self._type_name(N.Get_Return_Type_Mark(impl)) not in _INT_TYPES:
            raise _Untranslatable(f"the function '{name}' (it does not return an integer)")
        sv = f"vhdl_{name}_{len(self.funcs)}"
        self.funcs[impl] = sv          # before the body: a recursive call refers to itself
        scope: dict[int, str] = {}
        formals = []
        for f in w.chain(N.Get_Interface_Declaration_Chain(impl)):
            if self._type_name(N.Get_Subtype_Indication(f)) not in _INT_TYPES:
                raise _Untranslatable(f"the function '{name}' (parameter '{w.ident(f)}' is not an integer)")
            scope[f] = _sv_name(w.ident(f))
            formals.append(f"input integer {scope[f]}")
        body = N.Get_Subprogram_Body(impl)
        decls, inits = [], []
        for d in w.chain(N.Get_Declaration_Chain(body)):
            dk = w.kind(d)
            if dk not in ("Variable_Declaration", "Constant_Declaration"):
                raise _Untranslatable(f"the function '{name}' (a local {dk.replace('_', ' ').lower()})")
            if self._type_name(N.Get_Subtype_Indication(d)) not in _INT_TYPES:
                raise _Untranslatable(f"the function '{name}' (local '{w.ident(d)}' is not an integer)")
            scope[d] = _sv_name(w.ident(d))
            decls.append(f"    integer {scope[d]};\n")
            dv = N.Get_Default_Value(d)
            if dv != N.Null_Iir:
                inits.append(f"    {scope[d]} = {self.expr(dv, scope)};\n")
        stmts = self.statements(N.Get_Sequential_Statement_Chain(body), scope, "    ", [])
        self.func_text.append(f"  function automatic integer {sv}({', '.join(formals)});\n"
                              + "".join(decls) + "".join(inits) + stmts + "  endfunction\n")
        return sv

    def statements(self, chain: int, scope: dict[int, str], ind: str, loops: list[int]) -> str:
        N, w = self.N, self.w
        out = []
        for s in w.chain(chain):
            k = w.kind(s)
            if k == "Return_Statement":
                out.append(f"{ind}return {self.expr(N.Get_Expression(s), scope)};\n")
            elif k == "Variable_Assignment_Statement":
                t = N.Get_Target(s)
                te = N.Get_Named_Entity(t) if w.kind(t) == "Simple_Name" else N.Null_Iir
                if te not in scope:
                    raise _Untranslatable("an assignment")
                out.append(f"{ind}{scope[te]} = {self.expr(N.Get_Expression(s), scope)};\n")
            elif k == "If_Statement":
                c, first = s, True
                while c != N.Null_Iir:
                    cond = N.Get_Condition(c)
                    kw = "if" if first else "end else if"
                    if cond == N.Null_Iir:
                        out.append(f"{ind}end else begin\n")
                    else:
                        out.append(f"{ind}{kw} ({self.expr(cond, scope)}) begin\n")
                    out.append(self.statements(N.Get_Sequential_Statement_Chain(c), scope, ind + "  ", loops))
                    first = False
                    c = N.Get_Else_Clause(c)
                out.append(f"{ind}end\n")
            elif k == "While_Loop_Statement":
                cond = N.Get_Condition(s)
                c = self.expr(cond, scope) if cond != N.Null_Iir else "1"
                out.append(f"{ind}while ({c}) begin\n"
                           + self.statements(N.Get_Sequential_Statement_Chain(s), scope, ind + "  ", [*loops, s])
                           + f"{ind}end\n")
            elif k == "For_Loop_Statement":
                spec = N.Get_Parameter_Specification(s)
                rng = N.Get_Subtype_Indication(spec)
                if w.kind(rng).endswith("_Subtype_Definition"):
                    rng = N.Get_Range_Constraint(rng)
                if rng == N.Null_Iir or w.kind(rng) != "Range_Expression":
                    raise _Untranslatable("a for loop")
                i = _sv_name(w.ident(spec))
                scope = {**scope, spec: i}
                lo, hi = self.expr(N.Get_Left_Limit_Expr(rng), scope), self.expr(N.Get_Right_Limit_Expr(rng), scope)
                cmp, step = (">=", "--") if N.Get_Direction(rng) == 1 else ("<=", "++")
                out.append(f"{ind}for (integer {i} = {lo}; {i} {cmp} {hi}; {i}{step}) begin\n"
                           + self.statements(N.Get_Sequential_Statement_Chain(s), scope, ind + "  ", [*loops, s])
                           + f"{ind}end\n")
            elif k in ("Exit_Statement", "Next_Statement"):
                lab = N.Get_Loop_Label(s)
                if not loops or (lab != N.Null_Iir and N.Get_Named_Entity(lab) != loops[-1]):
                    raise _Untranslatable("an exit / next of an outer loop")
                word = "break" if k == "Exit_Statement" else "continue"
                cond = N.Get_Condition(s)
                out.append(f"{ind}if ({self.expr(cond, scope)}) {word};\n" if cond != N.Null_Iir else f"{ind}{word};\n")
            elif k in ("Null_Statement", "Assertion_Statement", "Report_Statement"):
                continue
            else:
                raise _Untranslatable(f"a {k.replace('_', ' ').lower()}")
        return "".join(out)
