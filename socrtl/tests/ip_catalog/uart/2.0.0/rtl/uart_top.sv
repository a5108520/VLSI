module uart_top #(
    parameter int DATA_WIDTH = 8
) (
    input  logic                  clk,
    input  logic                  rst_n,
    input  logic                  rxd,
    output logic                  txd,
    input  logic                  s_apb_psel,
    input  logic                  s_apb_penable,
    input  logic                  s_apb_pwrite,
    input  logic [11:0]           s_apb_paddr,
    input  logic [31:0]           s_apb_pwdata,
    output logic [31:0]           s_apb_prdata,
    output logic                  s_apb_pready,
    input  logic                  clk_en,
    input  logic                  scan_mode,
    output logic                  irq
);
    logic [DATA_WIDTH-1:0] shift;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n)          shift <= '0;
        else if (scan_mode || !clk_en)  shift <= '0;
        else                 shift <= {shift[DATA_WIDTH-2:0], rxd};
    end
    assign txd = shift[DATA_WIDTH-1];
    assign s_apb_prdata = 32'(shift);
    assign s_apb_pready = s_apb_psel & s_apb_penable;
    assign irq = s_apb_pwrite & (|s_apb_paddr) & (|s_apb_pwdata);
endmodule
