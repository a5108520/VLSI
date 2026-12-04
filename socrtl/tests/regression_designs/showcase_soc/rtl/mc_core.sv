// many-core array core: clk / rst_n / cfg_i / scan_en reach all 100 cores (high-fanout nets -> net flags)
module mc_core (
    input  logic        clk, rst_n,
    input  logic [31:0] d_i,
    input  logic        v_i,
    input  logic [7:0]  cfg_i,
    input  logic        scan_en,
    output logic [31:0] q_o,
    output logic        v_o,
    output logic        irq_o
);
    logic [31:0] q0; logic v0;
    mc_leaf u_leaf (.clk(clk), .rst_n(rst_n), .d_i(d_i), .v_i(v_i), .q_o(q0), .v_o(v0));
    assign q_o = q0 ^ {24'd0, cfg_i};
    assign v_o = v0;
    assign irq_o = v0 & scan_en;
endmodule
