// always-on branch, level 3 below soc_top
module pwr_seq (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    pwr_domain_ctl u_dom_ctl (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
