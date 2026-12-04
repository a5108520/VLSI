module sv_cnt (
    input  logic       clk,
    output logic [3:0] cnt
);
    always_ff @(posedge clk) cnt <= cnt + 4'd1;
endmodule
