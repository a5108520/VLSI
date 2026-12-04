module noc_ip #(
    parameter int ID_W = 6,
    parameter int ADDR_W = 48,
    parameter int DATA_W = 128
) (
    input  logic clk,
    input  logic rst_n,
    input logic [ID_W-1:0] gpu_s_awid,
    input logic [ADDR_W-1:0] gpu_s_awaddr,
    input logic [7:0] gpu_s_awlen,
    input logic [2:0] gpu_s_awsize,
    input logic [1:0] gpu_s_awburst,
    input logic gpu_s_awvalid,
    output logic gpu_s_awready,
    input logic [DATA_W-1:0] gpu_s_wdata,
    input logic [DATA_W/8-1:0] gpu_s_wstrb,
    input logic gpu_s_wlast,
    input logic gpu_s_wvalid,
    output logic gpu_s_wready,
    output logic [ID_W-1:0] gpu_s_bid,
    output logic [1:0] gpu_s_bresp,
    output logic gpu_s_bvalid,
    input logic gpu_s_bready,
    input logic [ID_W-1:0] gpu_s_arid,
    input logic [ADDR_W-1:0] gpu_s_araddr,
    input logic [7:0] gpu_s_arlen,
    input logic [2:0] gpu_s_arsize,
    input logic [1:0] gpu_s_arburst,
    input logic gpu_s_arvalid,
    output logic gpu_s_arready,
    output logic [ID_W-1:0] gpu_s_rid,
    output logic [DATA_W-1:0] gpu_s_rdata,
    output logic [1:0] gpu_s_rresp,
    output logic gpu_s_rlast,
    output logic gpu_s_rvalid,
    input logic gpu_s_rready
);
    assign gpu_s_awready = 1;
    assign gpu_s_wready = 1;
    assign gpu_s_bid = 0;
    assign gpu_s_bresp = 0;
    assign gpu_s_bvalid = 0;
    assign gpu_s_arready = 1;
    assign gpu_s_rid = 0;
    assign gpu_s_rdata = 0;
    assign gpu_s_rresp = 0;
    assign gpu_s_rlast = 0;
    assign gpu_s_rvalid = 0;
endmodule
