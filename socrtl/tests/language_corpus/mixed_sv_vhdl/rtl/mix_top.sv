module mix_top (
    input  logic       clk,
    output logic [3:0] q_o
);
    logic [3:0] cnt_w;
    sv_cnt u_cnt (.clk(clk), .cnt(cnt_w));
    vleaf  u_v   (.clk(clk), .d(cnt_w), .q(q_o));
endmodule
