// always-on branch, level 1 below soc_top
module aon_top (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    pmu_top u_pmu (
        .clk      (clk),
        .rst_n    (rst_n),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
