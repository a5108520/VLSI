// SV top using a VHDL entity whose port range calls a function of an instantiated VHDL-2008 package
module f08_top (input logic clk, input logic [11:0] d, output logic [11:0] q);
  scaled_reg #(.width(4)) u_reg (.clk(clk), .d(d), .q(q));
endmodule
