// always-on branch, level 9 below soc_top
module rst_sync (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    sync_ff u_ff (
        .clk      (clk),
        .rst_n    (rst_n),
        .wake_i   (),
        .pwr_ok_o (pwr_ok_o)
    );
endmodule
