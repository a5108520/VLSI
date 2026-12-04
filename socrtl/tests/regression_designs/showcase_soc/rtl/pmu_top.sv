// always-on branch, level 2 below soc_top
module pmu_top (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    pwr_seq u_pwr_seq (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
