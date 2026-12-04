module ddr #(
    parameter int ADDR_W = 40,
    parameter int DATA_W = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    input  logic [ADDR_W-1:0] awaddr,
    input  logic              awvalid,
    output logic              awready,
    input  logic [DATA_W-1:0] wdata
);
    assign awready = awvalid & rst_n;
endmodule
