// always-on branch leaf (level 10 below soc_top): wake_i is still open - route it from the top (connect --promote)
module sync_ff (
    input  logic clk, rst_n,
    input  logic wake_i,
    output logic pwr_ok_o
);
    logic [1:0] s;
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) s <= '0; else s <= {s[0], wake_i};
    assign pwr_ok_o = s[1];
endmodule
