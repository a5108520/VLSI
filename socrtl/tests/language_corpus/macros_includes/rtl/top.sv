`include "defs.svh"
module top (input logic clk);
    `MK_SIG(from_macro)
`ifdef USE_FEATURE
    logic feature_on;
`endif
    inc_mod u_inc (.a(clk));
endmodule
