module noc #(
    parameter int ADDR_W = 40,
    parameter int DATA_W = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    input  logic [ADDR_W-1:0] s0_awaddr,
    input  logic              s0_awvalid,
    output logic              s0_awready,
    input  logic [DATA_W-1:0] s0_wdata,
    input  logic [ADDR_W-1:0] s1_awaddr,
    input  logic              s1_awvalid,
    output logic              s1_awready,
    input  logic [DATA_W-1:0] s1_wdata,
    output logic [ADDR_W-1:0] m_awaddr,
    output logic              m_awvalid,
    input  logic              m_awready,
    output logic [DATA_W-1:0] m_wdata
);
    assign m_awaddr   = s0_awvalid ? s0_awaddr : s1_awaddr;
    assign m_awvalid  = s0_awvalid | s1_awvalid;
    assign m_wdata    = s0_awvalid ? s0_wdata : s1_wdata;
    assign s0_awready = m_awready;
    assign s1_awready = m_awready & ~s0_awvalid;
endmodule
