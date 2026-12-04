module gpu_ip #(
    parameter int ID_W = 8,
    parameter int ADDR_W = 48,
    parameter int DATA_W = 128,
    parameter int USER_W = 4
) (
    input  logic clk,
    input  logic rst_n,
    input  logic scan_mode,
    output logic irq,
    output logic [ID_W-1:0] axi_m_awid,
    output logic [ADDR_W-1:0] axi_m_awaddr,
    output logic [7:0] axi_m_awlen,
    output logic [2:0] axi_m_awsize,
    output logic [1:0] axi_m_awburst,
    output logic axi_m_awvalid,
    input logic axi_m_awready,
    output logic [USER_W-1:0] axi_m_awuser,
    output logic [DATA_W-1:0] axi_m_wdata,
    output logic [DATA_W/8-1:0] axi_m_wstrb,
    output logic axi_m_wlast,
    output logic axi_m_wvalid,
    input logic axi_m_wready,
    input logic [ID_W-1:0] axi_m_bid,
    input logic [1:0] axi_m_bresp,
    input logic axi_m_bvalid,
    output logic axi_m_bready,
    output logic [ID_W-1:0] axi_m_arid,
    output logic [ADDR_W-1:0] axi_m_araddr,
    output logic [7:0] axi_m_arlen,
    output logic [2:0] axi_m_arsize,
    output logic [1:0] axi_m_arburst,
    output logic axi_m_arvalid,
    input logic axi_m_arready,
    input logic [ID_W-1:0] axi_m_rid,
    input logic [DATA_W-1:0] axi_m_rdata,
    input logic [1:0] axi_m_rresp,
    input logic axi_m_rlast,
    input logic axi_m_rvalid,
    output logic axi_m_rready
);
    assign axi_m_awid = 0;
    assign axi_m_awaddr = 0;
    assign axi_m_awlen = 0;
    assign axi_m_awsize = 0;
    assign axi_m_awburst = 0;
    assign axi_m_awvalid = 0;
    assign axi_m_awuser = 0;
    assign axi_m_wdata = 0;
    assign axi_m_wstrb = 0;
    assign axi_m_wlast = 0;
    assign axi_m_wvalid = 0;
    assign axi_m_bready = 1;
    assign axi_m_arid = 0;
    assign axi_m_araddr = 0;
    assign axi_m_arlen = 0;
    assign axi_m_arsize = 0;
    assign axi_m_arburst = 0;
    assign axi_m_arvalid = 0;
    assign axi_m_rready = 1;
    assign irq = scan_mode;
endmodule
