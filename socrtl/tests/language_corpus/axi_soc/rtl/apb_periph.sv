module apb_periph #(
    parameter int DUMMY = 0
) (
    input  logic clk,
    input  logic rst_n,
    input logic apb_psel,
    input logic apb_penable,
    input logic apb_pwrite,
    input logic [31:0] apb_paddr,
    input logic [31:0] apb_pwdata,
    output logic [31:0] apb_prdata,
    output logic apb_pready
);
    assign apb_prdata = 0;
    assign apb_pready = 1;
endmodule
