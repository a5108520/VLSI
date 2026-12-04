// always-on branch, level 4 below soc_top
module pwr_domain_ctl (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    iso_island u_isl (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
