module leaf #(parameter int N = 2, parameter int W = 4) (
    input  logic         clk,
    input  logic [W-1:0] d,
    output logic [N-1:0] q
);
    logic [W-1:0] r;
    wire          en = d[0];
    always_ff @(posedge clk) r <= d;
    assign q = {N{en}};
endmodule

module unused_mod (input logic a);
endmodule

module wrap (
    input  logic       clk,
    input  logic [3:0] d,
    output logic [1:0] q
);
    leaf u_imp (.*);
endmodule

module top #(parameter int DATA_W = 8) (
    input logic              clk,
    input logic [DATA_W-1:0] data
);
    logic [1:0] q_main, q_wrap;

    leaf #(.N(2), .W(DATA_W)) u_main (.clk(clk), .d(data), .q(q_main));

    for (genvar i = 0; i < 2; i++) begin : g_lane
        logic [DATA_W-1:0] lane_d;
        assign lane_d = data;
        leaf #(.N(1), .W(DATA_W)) u_lane (.clk(clk), .d(lane_d), .q());
    end

    leaf u_arr [2] (.clk(clk), .d(data[3:0]), .q());

    wrap u_wrap (.clk(clk), .d(data[3:0]), .q(q_wrap));
endmodule
