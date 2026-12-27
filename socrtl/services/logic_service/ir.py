"""Normalized logic IR: one operator-level graph of the glue logic of ONE elaborated instance.

Built on demand from the stored expression trees and process trees (never from names, never at startup). Every
node keeps where it came from (expression ids, source region, instance path) so it can be traced back to the RTL;
anything that cannot be modelled is an explicit ``PROCESS`` / ``UNKNOWN`` node with a ``reason``, never a guess.
The same graph feeds the abstract, functional and detailed views and the trace.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Op(StrEnum):
    # leaves
    SIGNAL = "SIGNAL"          # a port / net / variable of the elaborated design (endpoint)
    CONST = "CONST"
    # bitwise / logical
    AND = "AND"; OR = "OR"; XOR = "XOR"; XNOR = "XNOR"; NAND = "NAND"; NOR = "NOR"; NOT = "NOT"
    LAND = "LAND"; LOR = "LOR"; LNOT = "LNOT"                      # logical (1-bit truth value), not bitwise
    RAND = "RAND"; ROR = "ROR"; RXOR = "RXOR"                      # reductions (one operand -> 1 bit)
    RNAND = "RNAND"; RNOR = "RNOR"; RXNOR = "RXNOR"
    # comparison
    EQ = "EQ"; NE = "NE"; CEQ = "CEQ"; CNE = "CNE"; WEQ = "WEQ"; WNE = "WNE"
    LT = "LT"; LE = "LE"; GT = "GT"; GE = "GE"                      # ``signed`` on the node says how they compare
    # arithmetic / shift
    ADD = "ADD"; SUB = "SUB"; MUL = "MUL"; DIV = "DIV"; MOD = "MOD"; POW = "POW"; NEG = "NEG"; PLUS = "PLUS"
    SHL = "SHL"; SHR = "SHR"; ASHL = "ASHL"; ASHR = "ASHR"
    # structure
    MUX = "MUX"                # pins: sel, true, false
    CONCAT = "CONCAT"; REPLICATE = "REPLICATE"
    BIT_SELECT = "BIT_SELECT"; PART_SELECT = "PART_SELECT"
    DYN_SELECT = "DYN_SELECT"  # select whose index is not a constant: the index is NOT in the stored tree (reason says so)
    ZEXT = "ZEXT"; SEXT = "SEXT"; TRUNC = "TRUNC"                  # width changes
    SIGNED = "SIGNED"; UNSIGNED = "UNSIGNED"                       # $signed / $unsigned
    # sequential
    DFF = "DFF"                # pins: d, clk, [rst], [en]; params: reset kind / polarity / value, clock edge
    # not modelled
    PROCESS = "PROCESS"        # a procedural block (or a part of one) that is kept as ONE opaque node
    UNKNOWN = "UNKNOWN"        # an expression that is not modelled (a call, a member access, ...)
    EXPAND = "EXPAND"          # boundary of a partial graph: more logic exists behind it (progressive expansion)


# slang enum spellings + GHDL/VHDL symbol & keyword spellings (Expression.op) -> Op.
BINARY_OPS: dict[str, Op] = {
    "BinaryAnd": Op.AND, "BinaryOr": Op.OR, "BinaryXor": Op.XOR, "BinaryXnor": Op.XNOR,
    "LogicalAnd": Op.LAND, "LogicalOr": Op.LOR,
    "Equality": Op.EQ, "Inequality": Op.NE, "CaseEquality": Op.CEQ, "CaseInequality": Op.CNE,
    "WildcardEquality": Op.WEQ, "WildcardInequality": Op.WNE,
    "LessThan": Op.LT, "LessThanEqual": Op.LE, "GreaterThan": Op.GT, "GreaterThanEqual": Op.GE,
    "Add": Op.ADD, "Subtract": Op.SUB, "Multiply": Op.MUL, "Divide": Op.DIV, "Mod": Op.MOD, "Power": Op.POW,
    "LogicalShiftLeft": Op.SHL, "LogicalShiftRight": Op.SHR,
    "ArithmeticShiftLeft": Op.ASHL, "ArithmeticShiftRight": Op.ASHR,
    # GHDL / VHDL symbol & keyword spellings
    "&": Op.AND, "and": Op.AND, "|": Op.OR, "or": Op.OR, "^": Op.XOR, "xor": Op.XOR,
    "~^": Op.XNOR, "xnor": Op.XNOR, "~&": Op.NAND, "nand": Op.NAND, "~|": Op.NOR, "nor": Op.NOR,
    "&&": Op.LAND, "||": Op.LOR,
    "==": Op.EQ, "=": Op.EQ, "!=": Op.NE, "/=": Op.NE, "===": Op.CEQ, "!==": Op.CNE,
    "<": Op.LT, "<=": Op.LE, ">": Op.GT, ">=": Op.GE,
    "+": Op.ADD, "-": Op.SUB, "*": Op.MUL, "/": Op.DIV, "%": Op.MOD, "mod": Op.MOD, "rem": Op.MOD, "**": Op.POW,
    "<<": Op.SHL, ">>": Op.SHR, "<<<": Op.ASHL, ">>>": Op.ASHR,
}
UNARY_OPS: dict[str, Op] = {
    "BitwiseNot": Op.NOT, "LogicalNot": Op.LNOT, "Minus": Op.NEG, "Plus": Op.PLUS,
    "BitwiseAnd": Op.RAND, "BitwiseOr": Op.ROR, "BitwiseXor": Op.RXOR,
    "BitwiseNand": Op.RNAND, "BitwiseNor": Op.RNOR, "BitwiseXnor": Op.RXNOR,
    # GHDL / VHDL symbol & keyword spellings
    "~": Op.NOT, "not": Op.NOT, "!": Op.LNOT, "-": Op.NEG, "+": Op.PLUS,
    "&": Op.RAND, "|": Op.ROR, "^": Op.RXOR, "~&": Op.RNAND, "~|": Op.RNOR, "~^": Op.RXNOR,
}
# Op -> short symbol drawn inside the node
SYMBOL: dict[Op, str] = {
    Op.AND: "AND", Op.OR: "OR", Op.XOR: "XOR", Op.XNOR: "XNOR", Op.NAND: "NAND", Op.NOR: "NOR", Op.NOT: "NOT",
    Op.LAND: "&&", Op.LOR: "||",
    Op.LNOT: "!", Op.RAND: "REDUCE AND", Op.ROR: "REDUCE OR", Op.RXOR: "REDUCE XOR", Op.RNAND: "REDUCE NAND",
    Op.RNOR: "REDUCE NOR", Op.RXNOR: "REDUCE XNOR", Op.EQ: "EQ", Op.NE: "NE", Op.CEQ: "===", Op.CNE: "!==",
    Op.WEQ: "==?", Op.WNE: "!=?", Op.LT: "LT", Op.LE: "LE", Op.GT: "GT", Op.GE: "GE", Op.ADD: "+", Op.SUB: "-",
    Op.MUL: "*", Op.DIV: "/", Op.MOD: "%", Op.POW: "**", Op.NEG: "-", Op.PLUS: "+", Op.SHL: "<<", Op.SHR: ">>",
    Op.ASHL: "<<<", Op.ASHR: ">>>", Op.MUX: "MUX", Op.CONCAT: "{ }", Op.REPLICATE: "{n{ }}",
    Op.BIT_SELECT: "[ ]", Op.PART_SELECT: "[:]", Op.DYN_SELECT: "[?]", Op.ZEXT: "ZEXT", Op.SEXT: "SEXT",
    Op.TRUNC: "TRUNC", Op.SIGNED: "$signed", Op.UNSIGNED: "$unsigned", Op.DFF: "DFF", Op.PROCESS: "PROCESS",
    Op.UNKNOWN: "?", Op.EXPAND: "+ Expand more", Op.SIGNAL: "", Op.CONST: "",
}


class Pin(_M):
    """One input of a node. ``src`` is the node that drives it (None: not driven inside this graph / cut off)."""

    name: str                       # a, b, sel, true, false, d, clk, rst, en, in0, in1, ...
    src: str | None = None
    lo: int = 0                     # which bits of the source feed this pin: [lo +: width]
    width: int | None = None


class LogicNode(_M):
    id: str                         # stable: <instance id>/L:<kind>:<expression or process id>[/n]
    op: Op
    label: str = ""                 # signal name / constant text / operator symbol
    width: int | None = None
    signed: bool = False
    pins: tuple[Pin, ...] = ()
    instance_path: str = ""
    language: str = "SV"
    endpoint_id: str | None = None  # SIGNAL: the elaborated endpoint
    const: str | None = None        # CONST: the value as the RTL writes it
    params: dict[str, str] = Field(default_factory=dict)   # op specific: index_lo, sel_width, count, edge, reset_*, ...
    expression_ids: tuple[str, ...] = ()   # the stored expressions this node was built from (provenance, may be several)
    region_id: str | None = None    # source region of the (first) expression: file / line / column
    expr_text: str | None = None    # the original RTL text
    process_tree_id: str | None = None
    reason: str | None = None       # why a PROCESS / UNKNOWN / DYN_SELECT node is not modelled further
    param_context: dict[str, str] = Field(default_factory=dict)   # the instance's parameter values this was elaborated with
    is_output: bool = False         # SIGNAL: a sink of the region (driven by this logic)
    is_input: bool = False          # SIGNAL: a source of the region (read by this logic, driven elsewhere)


class Boundary(_M):
    """Logic that was not extracted because a limit was reached: expanding it continues from here, deterministically."""

    id: str
    node_id: str                    # the EXPAND node
    pending: tuple[str, ...]        # expression / process ids still to extract, in the order they would be taken
    reason: str


class LogicGraph(_M):
    graph_id: str                   # derived from the region, snapshot and what was extracted (cache key part)
    snapshot_id: str
    instance_path: str
    nodes: tuple[LogicNode, ...] = ()
    boundaries: tuple[Boundary, ...] = ()
    partial: bool = False           # True while a Boundary exists: the picture is NOT complete
    notes: tuple[str, ...] = ()
    limits: dict[str, int] = Field(default_factory=dict)

    def by_id(self) -> dict[str, LogicNode]:
        return {n.id: n for n in self.nodes}