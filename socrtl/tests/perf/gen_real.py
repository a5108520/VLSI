"""Generate a large, realistic GPU-style SoC for measuring the logic view (generated on demand, not a regression design).

    python -m socrtl.tests.perf.gen_real OUT_DIR [--gpus 4]

soc_top > u_gpu<g> (4x gpu_top) > g_gpc[j] (4x gpc) > g_core[i] (4x shader_core) > ALU, register file (16 slices), FSM, 2 pipe stages,
FIFO pointers, CRC. Real logic, not empty wrappers: case statements, priority muxes, indexed selects, enables, synchronous and
asynchronous resets, comparators, adders, reductions, address decoding, a config register block.
About 400 instances per GPU.
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

ALU = """module alu #(parameter int W = 32) (
    input  logic [W-1:0] a, b,
    input  logic [3:0]   op,
    output logic [W-1:0] y,
    output logic         zero, ovf
);
    logic [W:0] sum, diff;
    logic [W-1:0] r;
    assign sum  = {1'b0, a} + {1'b0, b};
    assign diff = {1'b0, a} - {1'b0, b};
    always_comb begin
        case (op)
            4'd0:    r = sum[W-1:0];
            4'd1:    r = diff[W-1:0];
            4'd2:    r = a & b;
            4'd3:    r = a | b;
            4'd4:    r = a ^ b;
            4'd5:    r = a << b[4:0];
            4'd6:    r = a >> b[4:0];
            4'd7:    r = ($signed(a) < $signed(b)) ? {{(W-1){1'b0}}, 1'b1} : '0;
            default: r = '0;
        endcase
    end
    assign y    = r;
    assign zero = (r == '0);
    assign ovf  = (op == 4'd0) ? (a[W-1] == b[W-1]) && (r[W-1] != a[W-1])
                : (op == 4'd1) ? (a[W-1] != b[W-1]) && (r[W-1] != a[W-1])
                : 1'b0;
endmodule
"""

REG_SLICE = """module reg_slice #(parameter int W = 32) (
    input  logic clk, rst_n, en,
    input  logic [W-1:0] d,
    output logic [W-1:0] q
);
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) q <= '0;
        else if (en) q <= d;
endmodule
"""

REG_FILE = """module reg_file #(parameter int W = 32, parameter int N = 16, parameter int AW = 4) (
    input  logic clk, rst_n, we,
    input  logic [AW-1:0] waddr, raddr0, raddr1,
    input  logic [W-1:0]  wdata,
    output logic [W-1:0]  rdata0, rdata1
);
    logic [N*W-1:0] flat;
    logic [N-1:0]   wsel;
    logic bp0, bp1;
    for (genvar i = 0; i < N; i++) begin : g_r
        assign wsel[i] = we & (waddr == AW'(i));
        reg_slice #(.W(W)) u_r (.clk(clk), .rst_n(rst_n), .en(wsel[i]), .d(wdata), .q(flat[i*W +: W]));
    end
    assign bp0 = we & (waddr == raddr0);
    assign bp1 = we & (waddr == raddr1);
    assign rdata0 = bp0 ? wdata : flat[raddr0*W +: W];
    assign rdata1 = bp1 ? wdata : flat[raddr1*W +: W];
endmodule
"""

FIFO = """module fifo_ctrl #(parameter int AW = 3) (
    input  logic clk, rst_n, push, pop,
    output logic full, empty,
    output logic [AW:0]   count,
    output logic [AW-1:0] wptr, rptr
);
    logic [AW:0] wp, rp;
    logic do_push, do_pop;
    assign do_push = push & ~full;
    assign do_pop  = pop & ~empty;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp <= '0;
            rp <= '0;
        end else begin
            if (do_push) wp <= wp + 1'b1;
            if (do_pop)  rp <= rp + 1'b1;
        end
    end
    assign count = wp - rp;
    assign empty = (wp == rp);
    assign full  = (wp[AW] != rp[AW]) && (wp[AW-1:0] == rp[AW-1:0]);
    assign wptr  = wp[AW-1:0];
    assign rptr  = rp[AW-1:0];
endmodule
"""

ARB = """module arbiter4 (
    input  logic clk, rst_n,
    input  logic [3:0] req,
    output logic [3:0] grant,
    output logic any_o
);
    logic [1:0] last;
    assign grant = req[0] ? 4'b0001 : req[1] ? 4'b0010 : req[2] ? 4'b0100 : req[3] ? 4'b1000 : 4'b0000;
    assign any_o = |req;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) last <= 2'd0;
        else if (any_o) last <= {grant[3] | grant[2], grant[3] | grant[1]};
endmodule
"""

DECODE = """module addr_decode (
    input  logic [31:0] addr,
    input  logic valid,
    output logic sel_ram, sel_cfg, sel_uart, sel_gpu, err
);
    assign sel_ram  = valid && (addr[31:28] == 4'h8);
    assign sel_cfg  = valid && (addr[31:12] == 20'h40000);
    assign sel_uart = valid && (addr[31:8]  == 24'h400100);
    assign sel_gpu  = valid && (addr[31:24] == 8'h50);
    assign err      = valid & ~(sel_ram | sel_cfg | sel_uart | sel_gpu);
endmodule
"""

FSM = """module core_fsm (
    input  logic clk, rst_n, start, done_i, err_i,
    output logic busy, irq,
    output logic [1:0] stage_o
);
    localparam logic [2:0] IDLE = 3'd0, FETCH = 3'd1, EXEC = 3'd2, WB = 3'd3, FAULT = 3'd4;
    logic [2:0] st, nx;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) st <= IDLE;
        else        st <= nx;
    always_comb begin
        nx = st;
        case (st)
            IDLE:    if (start) nx = FETCH;
            FETCH:   nx = err_i ? FAULT : EXEC;
            EXEC:    if (done_i) nx = WB;
            WB:      nx = IDLE;
            FAULT:   nx = IDLE;
            default: nx = IDLE;
        endcase
    end
    assign busy    = (st != IDLE);
    assign stage_o = st[1:0];
    assign irq     = (st == FAULT);
endmodule
"""

PIPE = """module pipe_stage #(parameter int W = 32) (
    input  logic clk, rst_n, flush, en, vin,
    input  logic [W-1:0] d,
    output logic [W-1:0] q,
    output logic vout
);
    always_ff @(posedge clk) begin
        if (flush || !rst_n) begin
            q    <= '0;
            vout <= 1'b0;
        end else if (en) begin
            q    <= d;
            vout <= vin;
        end
    end
endmodule
"""

RST = """module rst_sync (
    input  logic clk, arst_n,
    output logic rst_n
);
    logic s1, s2;
    always_ff @(posedge clk or negedge arst_n) begin
        if (!arst_n) begin
            s1 <= 1'b0;
            s2 <= 1'b0;
        end else begin
            s1 <= 1'b1;
            s2 <= s1;
        end
    end
    assign rst_n = s2;
endmodule
"""

CORE = """module shader_core #(parameter int W = 32) (
    input  logic clk, rst_n,
    input  logic [31:0] instr,
    input  logic instr_v,
    input  logic [W-1:0] mem_rdata,
    input  logic mem_ack,
    output logic [W-1:0] res_o,
    output logic res_v,
    output logic mem_req,
    output logic [W-1:0] mem_addr,
    output logic busy, irq,
    output logic [31:0] dbg
);
    logic [3:0] op, rd, ra, rb, rd_q;
    logic use_imm;
    logic [W-1:0] imm, rd0, rd1, opb, alu_y, exec_q, wb_data;
    logic busy_w, irq_w, start, alu_done, alu_ovf, alu_zero;
    logic [1:0] stage;
    logic p1_v, p2_v, is_load, is_store, is_load_q, is_store_q, wb_v;
    logic [5:0] meta_d, meta_q;
    logic ff_full, ff_empty;
    logic [3:0] ff_count;
    logic [2:0] ff_w, ff_r;
    logic [7:0] crc_q, crc_n;

    assign op = instr[31:28];
    assign rd = instr[27:24];
    assign ra = instr[23:20];
    assign rb = instr[19:16];
    assign use_imm = instr[15];
    assign imm = {{(W-16){instr[14]}}, instr[14:0], 1'b0};
    assign start = instr_v & ~busy_w;
    assign is_load  = (op == 4'd8);
    assign is_store = (op == 4'd9);
    assign alu_done = busy_w & (stage == 2'd2);
    assign opb = use_imm ? imm : rd1;

    core_fsm u_fsm (.clk(clk), .rst_n(rst_n), .start(start), .done_i(alu_done), .err_i(alu_ovf & ~instr[14]),
                    .busy(busy_w), .irq(irq_w), .stage_o(stage));
    reg_file #(.W(W), .N(16), .AW(4)) u_rf (.clk(clk), .rst_n(rst_n), .we(wb_v), .waddr(rd_q), .raddr0(ra), .raddr1(rb),
                    .wdata(wb_data), .rdata0(rd0), .rdata1(rd1));
    alu #(.W(W)) u_alu (.a(rd0), .b(opb), .op(op), .y(alu_y), .zero(alu_zero), .ovf(alu_ovf));

    assign meta_d = {is_load, is_store, rd};
    pipe_stage #(.W(W)) u_p1 (.clk(clk), .rst_n(rst_n), .flush(irq_w), .en(1'b1), .vin(alu_done), .d(alu_y), .q(exec_q), .vout(p1_v));
    pipe_stage #(.W(6)) u_p2 (.clk(clk), .rst_n(rst_n), .flush(irq_w), .en(1'b1), .vin(alu_done), .d(meta_d), .q(meta_q), .vout(p2_v));
    assign is_load_q  = meta_q[5];
    assign is_store_q = meta_q[4];
    assign rd_q       = meta_q[3:0];
    assign wb_v    = p1_v & p2_v & ~is_store_q & (~is_load_q | mem_ack);
    assign wb_data = is_load_q ? mem_rdata : exec_q;

    fifo_ctrl #(.AW(3)) u_ff (.clk(clk), .rst_n(rst_n), .push(is_load & start), .pop(mem_ack), .full(ff_full), .empty(ff_empty),
                    .count(ff_count), .wptr(ff_w), .rptr(ff_r));
    crc8 u_crc (.d(alu_y[7:0]), .c(crc_q), .n(crc_n));
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) crc_q <= 8'hFF;
        else if (p1_v) crc_q <= crc_n;

    assign res_o    = wb_data;
    assign res_v    = wb_v;
    assign mem_req  = p1_v & is_load_q & ~ff_empty;
    assign mem_addr = exec_q;
    assign busy     = busy_w;
    assign irq      = irq_w | (alu_ovf & p1_v);
    assign dbg      = {15'b0, crc_q, stage, busy_w, ff_empty, ff_full, ff_count};
endmodule
"""

REQ_MUX = """module req_mux4 #(parameter int AW = 32) (
    input  logic clk, rst_n,
    input  logic [3:0] req,
    input  logic [4*AW-1:0] addr_flat,
    input  logic ack_i,
    output logic [3:0] ack,
    output logic req_o,
    output logic [AW-1:0] addr_o
);
    logic [3:0] grant;
    logic [1:0] idx;
    arbiter4 u_arb (.clk(clk), .rst_n(rst_n), .req(req), .grant(grant), .any_o(req_o));
    assign idx    = {grant[3] | grant[2], grant[3] | grant[1]};
    assign addr_o = addr_flat[idx*AW +: AW];
    assign ack    = {4{ack_i}} & grant;
endmodule
"""

GPC = """module gpc #(parameter int ID = 0) (
    input  logic clk, rst_n,
    input  logic [31:0] instr_i,
    input  logic instr_v_i,
    input  logic [31:0] rdata_i,
    input  logic ack_i,
    output logic [31:0] res_o,
    output logic res_v_o, req_o,
    output logic [31:0] addr_o,
    output logic busy_o, irq_o,
    output logic [3:0] sel_o
);
    logic [3:0] c_req, c_ack, c_busy, c_irq, c_rv;
    logic [4*32-1:0] c_addr, c_res;
    logic [31:0] sum01, sum23;
    logic dec_ram, dec_cfg, dec_uart, dec_gpu, dec_err;
    for (genvar i = 0; i < 4; i++) begin : g_core
        shader_core #(.W(32)) u_core (.clk(clk), .rst_n(rst_n), .instr(instr_i ^ 32'(i + ID)), .instr_v(instr_v_i),
            .mem_rdata(rdata_i), .mem_ack(c_ack[i]), .res_o(c_res[i*32 +: 32]), .res_v(c_rv[i]), .mem_req(c_req[i]),
            .mem_addr(c_addr[i*32 +: 32]), .busy(c_busy[i]), .irq(c_irq[i]), .dbg());
    end
    req_mux4 #(.AW(32)) u_mux (.clk(clk), .rst_n(rst_n), .req(c_req), .addr_flat(c_addr), .ack_i(ack_i), .ack(c_ack),
        .req_o(req_o), .addr_o(addr_o));
    addr_decode u_dec (.addr(addr_o), .valid(req_o), .sel_ram(dec_ram), .sel_cfg(dec_cfg), .sel_uart(dec_uart),
        .sel_gpu(dec_gpu), .err(dec_err));
    assign sum01   = c_res[31:0]  + c_res[63:32];
    assign sum23   = c_res[95:64] + c_res[127:96];
    assign res_o   = sum01 + sum23;
    assign res_v_o = |c_rv;
    assign busy_o  = |c_busy;
    assign irq_o   = (|c_irq) | dec_err;
    assign sel_o   = {dec_gpu, dec_uart, dec_cfg, dec_ram};
endmodule
"""

GPU = """module gpu_top #(parameter int ID = 0) (
    input  logic clk, rst_n,
    input  logic [31:0] instr_i,
    input  logic instr_v_i,
    input  logic [31:0] rdata_i,
    input  logic ack_i,
    output logic [31:0] res_o,
    output logic req_o,
    output logic [31:0] addr_o,
    output logic busy_o, irq_o, err_o
);
    logic [3:0] p_req, p_ack, p_busy, p_irq;
    logic [4*32-1:0] p_addr, p_res;
    logic [31:0] sum01, sum23;
    logic dec_ram, dec_cfg, dec_uart, dec_gpu, dec_err;
    for (genvar j = 0; j < 4; j++) begin : g_gpc
        logic [3:0] sel;
        logic rv;
        gpc #(.ID(ID * 4 + j)) u_gpc (.clk(clk), .rst_n(rst_n), .instr_i(instr_i), .instr_v_i(instr_v_i), .rdata_i(rdata_i),
            .ack_i(p_ack[j]), .res_o(p_res[j*32 +: 32]), .res_v_o(rv), .req_o(p_req[j]), .addr_o(p_addr[j*32 +: 32]),
            .busy_o(p_busy[j]), .irq_o(p_irq[j]), .sel_o(sel));
    end
    req_mux4 #(.AW(32)) u_mux (.clk(clk), .rst_n(rst_n), .req(p_req), .addr_flat(p_addr), .ack_i(ack_i), .ack(p_ack),
        .req_o(req_o), .addr_o(addr_o));
    addr_decode u_dec (.addr(addr_o), .valid(req_o), .sel_ram(dec_ram), .sel_cfg(dec_cfg), .sel_uart(dec_uart),
        .sel_gpu(dec_gpu), .err(dec_err));
    assign sum01  = p_res[31:0]  + p_res[63:32];
    assign sum23  = p_res[95:64] + p_res[127:96];
    assign res_o  = sum01 ^ sum23;
    assign busy_o = |p_busy;
    assign irq_o  = (|p_irq) | dec_err;
    assign err_o  = dec_err & ~dec_gpu;
endmodule
"""

CFG = """module cfg_regs (
    input  logic clk, rst_n, we,
    input  logic [15:0] addr,
    input  logic [31:0] wdata, status,
    output logic [31:0] rdata,
    output logic [7:0]  gpu_en,
    output logic [31:0] irq_mask
);
    logic [31:0] ctrl, mask;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ctrl <= 32'h0000_00FF;
            mask <= '0;
        end else if (we) begin
            case (addr[7:2])
                6'd0:    ctrl <= wdata;
                6'd1:    mask <= wdata;
                default: ;
            endcase
        end
    end
    always_comb begin
        case (addr[7:2])
            6'd0:    rdata = ctrl;
            6'd1:    rdata = mask;
            6'd2:    rdata = status;
            default: rdata = '0;
        endcase
    end
    assign gpu_en   = ctrl[7:0];
    assign irq_mask = mask;
endmodule
"""

SOC = """module soc_top #(parameter int NGPU = @NGPU@) (
    input  logic clk, arst_n,
    input  logic [31:0] instr_i,
    input  logic instr_v_i,
    input  logic [31:0] rdata_i,
    input  logic ack_i,
    input  logic [15:0] cfg_addr,
    input  logic [31:0] cfg_wdata,
    input  logic cfg_we,
    output logic [31:0] cfg_rdata,
    output logic [31:0] res_o,
    output logic [31:0] mem_addr_o,
    output logic mem_req_o, busy_o, irq_o
);
    logic rst_n;
    logic [7:0]  gpu_en;
    logic [31:0] irq_mask, status;
    logic [NGPU-1:0] g_busy, g_irq, g_req, g_err;
    logic [NGPU*32-1:0] g_addr, g_res;
    logic [(NGPU+1)*32-1:0] addr_ch, res_ch;
    rst_sync u_rs (.clk(clk), .arst_n(arst_n), .rst_n(rst_n));
    for (genvar g = 0; g < NGPU; g++) begin : g_gpu
        gpu_top #(.ID(g)) u_gpu (.clk(clk), .rst_n(rst_n), .instr_i(instr_i), .instr_v_i(instr_v_i & gpu_en[g % 8]),
            .rdata_i(rdata_i), .ack_i(ack_i), .res_o(g_res[g*32 +: 32]), .req_o(g_req[g]), .addr_o(g_addr[g*32 +: 32]),
            .busy_o(g_busy[g]), .irq_o(g_irq[g]), .err_o(g_err[g]));
        assign addr_ch[(g+1)*32 +: 32] = g_req[g] ? g_addr[g*32 +: 32] : addr_ch[g*32 +: 32];
        assign res_ch[(g+1)*32 +: 32]  = res_ch[g*32 +: 32] + g_res[g*32 +: 32];
    end
    assign addr_ch[31:0] = '0;
    assign res_ch[31:0]  = '0;
    assign mem_addr_o = addr_ch[NGPU*32 +: 32];
    assign res_o      = res_ch[NGPU*32 +: 32];
    assign mem_req_o  = |g_req;
    assign busy_o     = |g_busy;
    assign irq_o      = (|(g_irq & ~irq_mask[NGPU-1:0])) | (|g_err);
    assign status     = {busy_o, irq_o, 30'd0};
    cfg_regs u_cfg (.clk(clk), .rst_n(rst_n), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .status(status),
        .rdata(cfg_rdata), .gpu_en(gpu_en), .irq_mask(irq_mask));
endmodule
"""


def crc8() -> str:
    rnd = random.Random(8)
    lines = []
    for b in range(8):
        d = sorted(rnd.sample(range(8), 4))
        c = sorted(rnd.sample(range(8), 3))
        terms = [f"d[{i}]" for i in d] + [f"c[{i}]" for i in c]
        lines.append(f"    assign n[{b}] = " + " ^ ".join(terms) + ";")
    return ("module crc8 (\n    input  logic [7:0] d, c,\n    output logic [7:0] n\n);\n" + "\n".join(lines) + "\nendmodule\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--gpus", type=int, default=4)
    a = ap.parse_args()
    rtl = a.out / "rtl"
    rtl.mkdir(parents=True, exist_ok=True)
    mods = {"alu": ALU, "reg_slice": REG_SLICE, "reg_file": REG_FILE, "fifo_ctrl": FIFO, "arbiter4": ARB, "addr_decode": DECODE,
            "core_fsm": FSM, "pipe_stage": PIPE, "rst_sync": RST, "crc8": crc8(), "shader_core": CORE, "req_mux4": REQ_MUX,
            "gpc": GPC, "gpu_top": GPU, "cfg_regs": CFG, "soc_top": SOC.replace("@NGPU@", str(a.gpus))}
    for name, text in mods.items():
        (rtl / f"{name}.sv").write_text(text, encoding="utf-8", newline="\n")
    files = "\n".join(f"      - rtl/{n}.sv" for n in mods)
    (a.out / "project.yaml").write_text(
        f'schema_version: "1.0"\nproject:\n  name: real_soc\n  top: soc_top\nsources:\n  - language: systemverilog\n    files:\n{files}\n',
        encoding="utf-8", newline="\n")
    print(f"wrote {len(mods)} modules, {a.gpus} GPU(s) to {a.out}")


if __name__ == "__main__":
    main()