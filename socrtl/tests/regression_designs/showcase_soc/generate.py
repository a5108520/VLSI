"""Regenerate showcase_soc (rtl/ + project.yaml) from the regression fixtures it combines:
soc_v1_rs (soc_v1 + deep rs fan-out), axi_soc (AXI/APB), mixed_soc (VHDL + SV), plus a 100-core array and a 10-level
always-on power branch generated here.   python socrtl/tests/regression_designs/showcase_soc/generate.py
"""
import shutil
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
T = D.parents[1]
if (D / "rtl").exists():
    shutil.rmtree(D / "rtl")
(D / "rtl").mkdir()
for src in [T/"regression_designs/soc_v1_rs/rtl", T/"language_corpus/axi_soc/rtl", T/"language_corpus/mixed_soc/rtl"]:
    for f in src.iterdir():
        if f.suffix in (".sv", ".vhd"): shutil.copy(f, D / "rtl" / f.name)
N = 100
(D/"rtl/mc_leaf.sv").write_text("""// many-core array leaf (showcase: a big scope of 100 sibling instances)
module mc_leaf (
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
""")
(D/"rtl/mc_core.sv").write_text("""// many-core array core: clk / rst_n / cfg_i / scan_en reach all 100 cores (high-fanout nets -> net flags)
module mc_core (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic        irq_o
);
    logic [31:0] q0; logic v0;
    mc_leaf u_leaf (.clk(clk), .rst_n(rst_n), .d_i(d_i), .v_i(v_i), .q_o(q0), .v_o(v0));
    assign q_o = q0 ^ {24'd0, cfg_i};
    assign v_o = v0;
    assign irq_o = v0 & scan_en;
endmodule
""")
body = []
for j in range(N):
    d = "d_i" if j == 0 else f"q_{j-1}"; v = "v_i" if j == 0 else f"v_{j-1}"
    body.append(f"    logic [31:0] q_{j}; logic v_{j};\n    mc_core u_core{j} (.clk(clk), .rst_n(rst_n), .d_i({d}), .v_i({v}), .cfg_i(cfg_i), .scan_en(scan_en), .q_o(q_{j}), .v_o(v_{j}), .irq_o(irq[{j}]));")
(D/"rtl/mc_array.sv").write_text(f"""// many-core array: {N} explicit sibling instances in a chain (showcase: big-scope layout, net flags, level of detail)
module mc_array (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic [{N-1}:0] irq
);
""" + "\n".join(body) + f"""
    assign q_o = q_{N-1};
    assign v_o = v_{N-1};
endmodule
""")

# ---- always-on power branch: 10 levels below soc_top (with a generate block in the middle)
LEVELS = [("aon_top", "u_pmu"), ("pmu_top", "u_pwr_seq"), ("pwr_seq", "u_dom_ctl"), ("pwr_domain_ctl", "u_isl"),
          ("iso_island", None), ("sw_bank", "u_sw_grp"), ("sw_group", "u_sw_cell"), ("sw_cell", "u_rst_sync"),
          ("rst_sync", "u_ff"), ("sync_ff", None)]
aon_files = []
for k, (mod, child) in enumerate(LEVELS):
    nxt = LEVELS[k + 1][0] if k + 1 < len(LEVELS) else None
    if mod == "sync_ff":   # the leaf, level 10: its wake_i is left open by rst_sync (deep CONN001, routing demo)
        text = """// always-on branch leaf (level 10 below soc_top): wake_i is still open - route it from the top (connect --promote)
module sync_ff (
    input  logic clk, rst_n,
    input  logic wake_i,
    output logic pwr_ok_o
);
    logic [1:0] s;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) s <= '0; else s <= {s[0], wake_i};
    assign pwr_ok_o = s[1];
endmodule
"""
    elif mod == "iso_island":   # a generate block in the middle of the chain: 2 banks
        text = f"""// always-on branch, level 5: two switch banks from ONE generate statement
module iso_island (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    logic [1:0] ok;
    for (genvar b = 0; b < 2; b++) begin : g_bank
        {nxt} u_sw_bank (.clk(clk), .rst_n(rst_n), .pwr_ok_o(ok[b]));
    end
    assign pwr_ok_o = &ok;
endmodule
"""
    else:
        wake = "        .wake_i   (),\n" if nxt == "sync_ff" else ""
        text = f"""// always-on branch, level {k + 1} below soc_top
module {mod} (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    {nxt} {child} (
        .clk      (clk),
        .rst_n    (rst_n),
{wake}        .pwr_ok_o (pwr_ok_o)
    );
endmodule
""".replace("\\n", "\n")
    (D / "rtl" / f"{mod}.sv").write_text(text)
    aon_files.append(mod)

top = (D/"rtl/soc_top.sv").read_text()
top = top.replace("    output logic [31:0] status_o\n);", "    output logic [31:0] status_o,\n    output logic        uart_txd      // from the VHDL UART inside u_mixed\n);", 1)
top = top.replace("    assign status_o = gpu_status ^ {24'd0, cfg_bus[7:0]};",
"""    // ---- showcase additions: AXI/APB subsystem, mixed VHDL + SV subsystem, 100-core array
    logic        irq_axi;
    logic [7:0]  mixed_rd;
    logic [31:0] many_q;
    logic        many_v;
    logic [99:0] many_irq;
    logic        aon_pwr_ok;

    aon_top u_aon (                      // always-on power branch: 10 levels deep (u_aon ... u_rst_sync.u_ff)
        .clk      (clk_sys),
        .rst_n    (rst_sys_n),
        .pwr_ok_o (aon_pwr_ok)
    );

    axi_soc u_axi (                      // logical AXI / APB interfaces (Interfaces panel, compatibility table)
        .clk       (clk_sys),
        .rst_n     (rst_sys_n),
        .scan_mode (scan_mode),
        .gpu_irq   (irq_axi)
    );

    msoc_top #(.LANES(4)) u_mixed (     // VHDL (uart_tx, fifo_sync, mux4) inside SystemVerilog
        .clk      (clk_sys),
        .rst      (!rst_sys_n),
        .pld      (cfg_bus[7:0]),
        .send     (cpu_awvalid),
        .lane_sel (cfg_bus[9:8]),
        .txd      (uart_txd),
        .rd       (mixed_rd)
    );

    mc_array u_many (                    // 100 sibling cores: drill in for the big-scope behaviour
        .clk     (clk_sys),
        .rst_n   (rst_sys_n),
        .d_i     (gpu_status),
        .v_i     (gpu_awvalid),
        .cfg_i   (cfg_bus[7:0]),
        .scan_en (dft_en),
        .q_o     (many_q),
        .v_o     (many_v),
        .irq     (many_irq)
    );

    assign status_o = gpu_status ^ {24'd0, cfg_bus[7:0]} ^ many_q ^ {23'd0, mixed_rd, irq_axi ^ many_v ^ (|many_irq) ^ aon_pwr_ok};""", 1)
# protocol pairs: one master and one slave per bus, for Spec Studio / Interfaces ("Add from existing RTL")
sys.path.insert(0, str(D.parents[3]))
from socrtl.services.spec_interfaces import signals  # noqa: E402

PAIRS = [("axi3", "AXI3", "axi"), ("axi4", "AXI4", "axi"), ("axil", "AXI4-Lite", "axi"), ("ahb", "AHB", "ahb"), ("apb", "APB", "apb")]
nets, insts, mods = [], [], []
for tag, protocol, short in PAIRS:
    for role, prefix in (("master", f"m_{short}"), ("slave", f"s_{short}")):
        ports, ties, pins = ["    input  logic        clk", "    input  logic        rst_n"], [], ["        .clk (clk)", "        .rst_n (rst_n)"]
        for name, width, flow in signals({"name": prefix, "protocol": protocol}):
            out = (flow == "m2s") == (role == "master")
            rng = f"[{width - 1}:0] " if width > 1 else ""
            ports.append(f"    {'output' if out else 'input ':<6} logic {rng}{name}")
            if out:
                ties.append(f"    assign {name} = '0;")
            member = name[len(prefix) + 1:]
            pins.append(f"        .{name} ({tag}_{member})")
            if role == "master":
                nets.append(f"    logic {rng}{tag}_{member};")
        mod = f"{tag}_{role}_ip"
        mods.append(f"// {protocol} {role} (showcase protocol pair)\nmodule {mod} (\n" + ",\n".join(ports) + "\n);\n" + "\n".join(ties) + "\nendmodule\n")
        insts.append(f"    {mod} u_{tag}_{role} (\n" + ",\n".join(pins) + "\n    );")
mods.append("module proto_ss (\n    input logic clk,\n    input logic rst_n\n);\n" + "\n".join(nets + insts) + "\nendmodule\n")
(D/"rtl/proto_ss.sv").write_text("\n".join(mods))
assert top.count("    mc_array u_many (") == 1
top = top.replace("    mc_array u_many (", "    proto_ss u_proto (                   // AXI3 / AXI4 / AXI4-Lite / AHB / APB master-slave pairs\n"
                  "        .clk   (clk_sys),\n        .rst_n (rst_sys_n)\n    );\n\n    mc_array u_many (")
(D/"rtl/soc_top.sv").write_text(top)
sv = ["gpc_top","gpu_top","pwr_ctl","accel_top","cluster_top","cpu","noc","smmu","ddr",
      "gpu_ip","noc_ip","apb_bridge","apb_periph","axi_soc","crc_lane","cfg_regs","msoc_top",
      "mc_leaf","mc_core","mc_array","proto_ss"] + list(reversed(aon_files)) + ["soc_top"]
(D/"project.yaml").write_text("""schema_version: "1.0"
# showcase_soc: ONE design with every demo scenario (see README "Showcase SoC"). Not a test fixture of exact counts
# beyond test_showcase.py: soc_v1 / soc_v1_rs / axi_soc / mixed_soc stay the regression fixtures.
project:
  name: showcase_soc
  top: soc_top
sources:
  - language: vhdl
    files: [rtl/soc_types.vhd, rtl/uart_tx.vhd, rtl/fifo_sync.vhd, rtl/mux4.vhd]
  - language: systemverilog
    files:
""" + "".join(f"      - rtl/{m}.sv\n" for m in sv))
print(f"showcase_soc: {len(list((D / 'rtl').iterdir()))} files regenerated in {D / 'rtl'}")
