// always-on branch, level 8 below soc_top
module sw_cell (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    rst_sync u_rst_sync (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
