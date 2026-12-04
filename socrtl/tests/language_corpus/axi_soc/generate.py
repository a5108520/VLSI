"""Regenerates rtl/*.sv of the axi_soc design (the AXI port lists are long and regular).

    python generate.py

Design: gpu_ip (AXI4 master, ID 8, AWUSER) -> noc_ip (AXI4 slave, ID 6)  [ID_WIDTH mismatch],
and apb_bridge (APB master) -> apb_periph (APB slave) [compatible], plus clock/reset/irq/DFT ports.
"""

from pathlib import Path

HERE = Path(__file__).parent / "rtl"
HERE.mkdir(exist_ok=True)

# (name, width expression using ID/ADDR/DATA/USER params, flow as seen from the MASTER)
AW = [("awid", "ID_W", "out"), ("awaddr", "ADDR_W", "out"), ("awlen", "8", "out"),
      ("awsize", "3", "out"), ("awburst", "2", "out"), ("awvalid", "1", "out"), ("awready", "1", "in")]
W = [("wdata", "DATA_W", "out"), ("wstrb", "DATA_W/8", "out"), ("wlast", "1", "out"),
     ("wvalid", "1", "out"), ("wready", "1", "in")]
B = [("bid", "ID_W", "in"), ("bresp", "2", "in"), ("bvalid", "1", "in"), ("bready", "1", "out")]
AR = [("arid", "ID_W", "out"), ("araddr", "ADDR_W", "out"), ("arlen", "8", "out"),
      ("arsize", "3", "out"), ("arburst", "2", "out"), ("arvalid", "1", "out"), ("arready", "1", "in")]
R = [("rid", "ID_W", "in"), ("rdata", "DATA_W", "in"), ("rresp", "2", "in"), ("rlast", "1", "in"),
     ("rvalid", "1", "in"), ("rready", "1", "out")]
USER = [("awuser", "USER_W", "out")]


def width(w):
    return "" if w == "1" else f"[{w}-1:0] " if not w.isdigit() and "/" not in w else (
        f"[{w}-1:0] " if "/" in w else f"[{int(w) - 1}:0] ")


def ports(prefix, signals, flip):
    lines = []
    for n, w, d in signals:
        direction = {"out": "output", "in": "input"}[d if not flip else ("in" if d == "out" else "out")]
        lines.append(f"    {direction} logic {width(w)}{prefix}{n}")
    return lines


def drive(prefix, signals, flip, ctrl):
    """Drive every output of this side so only intentional defects remain."""
    out = []
    for n, w, d in signals:
        outgoing = (d == "out") != flip
        if outgoing:
            out.append(f"    assign {prefix}{n} = {'1' if n.endswith('ready') else '0'};")
    return out


def module(name, params, port_lines, body):
    p = ",\n".join(f"    parameter int {k} = {v}" for k, v in params)
    return f"module {name} #(\n{p}\n) (\n{',\n'.join(port_lines)}\n);\n{chr(10).join(body)}\nendmodule\n"


common = ["    input  logic clk", "    input  logic rst_n"]

# ---- master: GPU-like AXI4 master with AWUSER, an interrupt and a scan_mode input
all_m = AW + USER + W + B + AR + R
gpu = module(
    "gpu_ip", [("ID_W", 8), ("ADDR_W", 48), ("DATA_W", 128), ("USER_W", 4)],
    common + ["    input  logic scan_mode", "    output logic irq"] + ports("axi_m_", all_m, False),
    drive("axi_m_", all_m, False, None) + ["    assign irq = scan_mode;"])

# ---- slave: NoC-like AXI4 slave, narrower ID, no AWUSER
all_s = AW + W + B + AR + R
noc = module(
    "noc_ip", [("ID_W", 6), ("ADDR_W", 48), ("DATA_W", 128)],
    common + ports("gpu_s_", all_s, True),
    drive("gpu_s_", all_s, True, None))

apb_sig = [("psel", "1", "out"), ("penable", "1", "out"), ("pwrite", "1", "out"),
           ("paddr", "32", "out"), ("pwdata", "32", "out"), ("prdata", "32", "in"), ("pready", "1", "in")]
apb_m = module("apb_bridge", [("DUMMY", 0)], common + ports("apb_", apb_sig, False),
               drive("apb_", apb_sig, False, None))
apb_s = module("apb_periph", [("DUMMY", 0)], common + ports("apb_", apb_sig, True),
               drive("apb_", apb_sig, True, None))

# ---- top: wires everything by name
nets = []
conns_m, conns_s = [], []
for n, w, d in all_m:
    if n in ("awuser",):
        nets.append(("awuser", "[3:0] "))
        conns_m.append(f"        .axi_m_{n}(awuser)")
        continue
    wid = {"ID_W": "[7:0] ", "ADDR_W": "[47:0] ", "DATA_W": "[127:0] ", "DATA_W/8": "[15:0] "}.get(w, "")
    if not wid and w not in ("1",):
        wid = f"[{int(w) - 1}:0] "
    # IDs coming back from the 6-bit slave are 6 bits wide
    if n in ("bid", "rid"):
        wid = "[5:0] "
    nets.append((n, wid))
    conns_m.append(f"        .axi_m_{n}({n})")
    conns_s.append(f"        .gpu_s_{n}({n})")
decl = "\n".join(f"    logic {w}{n};" for n, w in nets)
apb_nets = "\n".join(f"    logic {width(w)}apb_n_{n};" for n, w, _ in apb_sig)
top = f"""module axi_soc (
    input  logic clk,
    input  logic rst_n,
    input  logic scan_mode,
    output logic gpu_irq
);
{decl}
{apb_nets}

    gpu_ip u_gpu (
        .clk(clk), .rst_n(rst_n), .scan_mode(scan_mode), .irq(gpu_irq),
{',\n'.join(conns_m)}
    );

    noc_ip u_noc (
        .clk(clk), .rst_n(rst_n),
{',\n'.join(conns_s)}
    );

    apb_bridge u_apbm (
        .clk(clk), .rst_n(rst_n),
{',\n'.join(f'        .apb_{n}(apb_n_{n})' for n, _, _ in apb_sig)}
    );

    apb_periph u_apbs (
        .clk(clk), .rst_n(rst_n),
{',\n'.join(f'        .apb_{n}(apb_n_{n})' for n, _, _ in apb_sig)}
    );
endmodule
"""
for name, text in (("gpu_ip", gpu), ("noc_ip", noc), ("apb_bridge", apb_m), ("apb_periph", apb_s),
                   ("axi_soc", top)):
    (HERE / f"{name}.sv").write_text(text, encoding="utf-8")
(HERE.parent / "project.yaml").write_text("""schema_version: "1.0"
project:
  name: axi_soc
  top: axi_soc
sources:
  - language: systemverilog
    files:
      - rtl/gpu_ip.sv
      - rtl/noc_ip.sv
      - rtl/apb_bridge.sv
      - rtl/apb_periph.sv
      - rtl/axi_soc.sv
""", encoding="utf-8")
print("generated", [p.name for p in HERE.iterdir()])
