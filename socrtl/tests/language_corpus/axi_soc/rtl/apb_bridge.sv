module apb_bridge #(
    parameter int DUMMY = 0
) (
    input  logic clk,
    input  logic rst_n,
    output logic apb_psel,
    output logic apb_penable,
    output logic apb_pwrite,
    output logic [31:0] apb_paddr,
    output logic [31:0] apb_pwdata,
    input logic [31:0] apb_prdata,
    input logic apb_pready
);
    assign apb_psel = 0;
    assign apb_penable = 0;
    assign apb_pwrite = 0;
    assign apb_paddr = 0;
    assign apb_pwdata = 0;
endmodule
