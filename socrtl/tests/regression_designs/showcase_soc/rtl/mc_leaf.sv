// many-core array leaf (showcase: a big scope of 100 sibling instances)
module mc_leaf (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    output logic [31:0] q_o,
    output logic        v_o
);
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin q_o <= '0; v_o <= 1'b0; end
        else begin q_o <= d_i + 32'd1; v_o <= v_i; end
endmodule
