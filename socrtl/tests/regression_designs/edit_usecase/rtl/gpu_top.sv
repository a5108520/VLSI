module gpu_top (
    input logic clk,
    input logic rst_n
);

    gpc_top u_gpc0 (
        .clk(clk),
        .rst_n(rst_n)
    );

endmodule
