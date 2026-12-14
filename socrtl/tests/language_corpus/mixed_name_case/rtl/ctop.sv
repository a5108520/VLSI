// SV names are case-sensitive: the VHDL entity must be declared with the spellings used here
module ctop (input logic clk, output logic [9:0] a);
  twiddle_addvolume #(.ADDRESS_W(10)) i_twiddle (.CLK(clk), .ADDR(a));
endmodule
