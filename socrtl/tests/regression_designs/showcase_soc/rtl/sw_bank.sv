// always-on branch, level 6 below soc_top
module sw_bank (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    sw_group u_sw_grp (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
