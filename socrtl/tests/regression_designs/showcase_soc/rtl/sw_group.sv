// always-on branch, level 7 below soc_top
module sw_group (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    sw_cell u_sw_cell (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
