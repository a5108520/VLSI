package pk;
    typedef logic [1:0] t_e;
endpackage

interface bus_if (input logic clk);
    logic valid;
    modport sink (input valid);
endinterface

module consumer (input logic clk, bus_if.sink b);
endmodule

module top (input logic clk);
    bus_if   bi (clk);
    consumer u_c (.clk(clk), .b(bi));
endmodule
