"""Generate a large synthetic SoC for performance work (not a regression design: generated on demand).

    python -m socrtl.tests.perf.gen_big OUT_DIR [--subsystems 16] [--cores 32] [--leaves 4]

soc_top > u_ss<i> (subsystem_<i>, distinct modules) > u_core<j> (core, explicit instances) > u_leaf<k> (leaf).
Every core has a bus of ports, so a subsystem scope shows `cores` nodes with many wires (the schematic stress case).
"""

from __future__ import annotations

import argparse
from pathlib import Path


def leaf() -> str:
    return """module leaf (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    output logic [31:0] q_o,
    output logic        v_o
);
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin q_o <= '0; v_o <= 1'b0; end
        else begin q_o <= d_i + 32'd1; v_o <= v_i; end
endmodule
"""


def core(leaves: int) -> str:
    inst = []
    prev_d, prev_v = "d_i", "v_i"
    for k in range(leaves):
        inst.append(f"    logic [31:0] q{k}; logic v{k};\n"
                    f"    leaf u_leaf{k} (.clk(clk), .rst_n(rst_n), .d_i({prev_d}), .v_i({prev_v}), .q_o(q{k}), .v_o(v{k}));")
        prev_d, prev_v = f"q{k}", f"v{k}"
    return f"""module core (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic        irq_o
);
{chr(10).join(inst)}
    assign q_o = {prev_d} ^ {{24'd0, cfg_i}};
    assign v_o = {prev_v};
    assign irq_o = {prev_v} & scan_en;
endmodule
"""


def subsystem(i: int, cores: int) -> str:
    lines = []
    for j in range(cores):
        src_d = "d_i" if j == 0 else f"q_{j - 1}"
        src_v = "v_i" if j == 0 else f"v_{j - 1}"
        lines.append(f"    logic [31:0] q_{j}; logic v_{j};\n"
                     f"    core u_core{j} (.clk(clk), .rst_n(rst_n), .d_i({src_d}), .v_i({src_v}), .cfg_i(cfg_i), "
                     f".scan_en(scan_en), .q_o(q_{j}), .v_o(v_{j}), .irq_o(irq[{j}]));")
    return f"""module subsystem_{i} (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic [{cores - 1}:0] irq
);
{chr(10).join(lines)}
    assign q_o = q_{cores - 1};
    assign v_o = v_{cores - 1};
endmodule
"""


def top(subsystems: int, cores: int) -> str:
    lines = []
    for i in range(subsystems):
        src_d = "d_i" if i == 0 else f"q_{i - 1}"
        src_v = "v_i" if i == 0 else f"v_{i - 1}"
        lines.append(f"    logic [31:0] q_{i}; logic v_{i};\n"
                     f"    subsystem_{i} u_ss{i} (.clk(clk), .rst_n(rst_n), .d_i({src_d}), .v_i({src_v}), .cfg_i(cfg_i), "
                     f".scan_en(scan_en), .q_o(q_{i}), .v_o(v_{i}), .irq(irq_{i}));")
    irq_decl = "\n".join(f"    logic [{cores - 1}:0] irq_{i};" for i in range(subsystems))
    irq_or = " | ".join(f"(|irq_{i})" for i in range(subsystems))
    return f"""module soc_top (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic        irq_o
);
{irq_decl}
{chr(10).join(lines)}
    assign q_o = q_{subsystems - 1};
    assign v_o = v_{subsystems - 1};
    assign irq_o = {irq_or};
endmodule
"""


def generate(out: Path, subsystems: int = 16, cores: int = 32, leaves: int = 4) -> Path:
    rtl = out / "rtl"
    rtl.mkdir(parents=True, exist_ok=True)
    files = {"leaf.sv": leaf(), "core.sv": core(leaves)}
    for i in range(subsystems):
        files[f"subsystem_{i}.sv"] = subsystem(i, cores)
    files["soc_top.sv"] = top(subsystems, cores)
    for name, text in files.items():
        (rtl / name).write_text(text, encoding="utf-8")
    listing = "\n".join(f"      - rtl/{n}" for n in files)
    (out / "project.yaml").write_text(f"""schema_version: "1.0"
project:
  name: big_soc
  top: soc_top
sources:
  - language: systemverilog
    files:
{listing}
""", encoding="utf-8")
    return out / "project.yaml"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--subsystems", type=int, default=16)
    ap.add_argument("--cores", type=int, default=32)
    ap.add_argument("--leaves", type=int, default=4)
    a = ap.parse_args()
    print(generate(a.out, a.subsystems, a.cores, a.leaves))
