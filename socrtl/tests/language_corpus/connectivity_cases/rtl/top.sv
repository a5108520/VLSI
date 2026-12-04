module leaf8 (
    input  logic [7:0] d,
    output logic [7:0] q
);
    assign q = d;
endmodule

module leafs (
    input  logic signed [3:0] s_in,
    output logic [7:0]        wide_o
);
    assign wide_o = s_in;                 // implicit SIGN extension
endmodule

module leafio (inout wire io);
endmodule

module legacy (.ext(int_n));              // non-ANSI: port name differs from internal name
    input int_n;
endmodule

module top (
    input  logic [3:0]        a4,
    input  logic signed [3:0] sa,
    input  logic [15:0]       vec,
    input  logic [1:0]        idx,
    output logic [7:0]        o8,
    output logic [7:0]        ow,
    output logic [7:0]        o_dyn,
    inout  wire               pad
);
    logic [0:7] asc;                      // ascending range
    logic [7:0] arr_q;
    logic [7:0] mem [0:3];                // unpacked array
    logic [7:0] from_mem;

    assign asc[0:3] = vec[3:0];           // select on an ascending vector
    assign asc[4:7] = vec[7:4];
    assign from_mem = mem[1];             // unpacked-array element

    logic [11:0] z12;                     // 6-bit concatenation into 12 bits: zero extension
    logic [7:0]  rep8;                    // replicated slice
    logic [3:0]  trunc4;                  // 8-bit concatenation into 4 bits: truncation
    logic [9:0]  nested;                  // concatenation containing a replication and a constant
    assign z12    = {a4, 2'b01};
    assign rep8   = {4{a4[1:0]}};
    assign trunc4 = {a4, a4};
    assign nested = { {2{a4[0]}}, 4'hA, a4[3:2], a4[1:0] };

    leaf8  u_cast (.d(8'(a4)),            .q(o8));      // explicit cast
    leaf8  u_dyn  (.d(vec[idx*8 +: 8]),   .q(o_dyn));   // dynamic select
    leafs  u_sign (.s_in(sa),             .wide_o(ow));
    leafio u_io   (.io(pad));
    legacy u_leg  (.ext(a4[0]));

    always_comb begin : blk
        logic [7:0] tmp;                  // block-local variable: not an endpoint
        tmp   = vec[7:0];
        arr_q = tmp;
    end
endmodule
