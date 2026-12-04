// Each block is labelled with the finding it must (or must NOT) produce.
module child (
    input  wire [3:0] d,
    output wire [3:0] q
);
    assign q = d;
endmodule

module top (
    input  wire [3:0]  a,
    input  wire [3:0]  b,
    input  wire        sel,
    input  wire        in_conflict,
    input  wire [3:0]  in_bus,
    output wire [7:0]  o_multi,
    output wire [7:0]  o_partial,
    output logic [3:0] o_proc,
    output wire [7:0]  o_trunc,
    output wire [7:0]  o_ext,
    output wire [7:0]  o_clean,
    output wire [7:0]  o_flag
);
    // CONN004: bits [3:2] of `multi` are driven by two continuous assignments
    wire [7:0] multi;
    assign multi[3:0] = a;
    assign multi[5:2] = b;
    assign multi[7:6] = 2'b00;
    assign o_multi    = multi;

    // CONN006: only the low nibble of `partial` is driven
    wire [7:0] partial;
    assign partial[3:0] = a;
    assign o_partial    = partial;

    // NOT CONN004: several assignments in ONE process are one driver
    always_comb begin
        o_proc = a;
        if (sel) o_proc = b;
    end

    // CONN009: two child outputs on one net
    wire [3:0] clash;
    child u_c1 (.d(a), .q(clash));
    child u_c2 (.d(b), .q(clash));
    assign o_clean = {clash, clash};

    // CONN002: unconnected output; output into a net nobody reads
    wire [3:0] dead;
    child u_c3 (.d(a), .q());
    child u_c4 (.d(b), .q(dead));

    // CONN008: a child output drives the parent's input port; the module drives its own input
    child u_c5 (.d(a), .q(in_bus));
    assign in_conflict = 1'b1;

    // CONN005: extension (2 -> 4), truncation (8 -> 4), output truncation and output extension
    wire [3:0] sink1, sink2, sink3;
    wire [1:0] narrow;
    wire [7:0] wide;
    child u_c6 (.d(a[1:0]), .q(sink1));
    child u_c7 (.d(multi),  .q(sink2));
    child u_c8 (.d(a),      .q(narrow));
    child u_c9 (.d(a),      .q(wide));

    // CONN012: truncation 12 -> 8 and extension 4 -> 8 in assignments
    assign o_trunc = {a, b, a};
    assign o_ext   = a;

    // NOT CONN012: a constant, and the 1-bit result of a relational operator
    wire [7:0] k8;
    assign k8     = 8'hFF;
    assign o_flag = (a == b);

    // keep the sinks "used" so only the intended CONN002 appear
    assign sink3 = sink1 ^ sink2 ^ narrow ^ wide[3:0] ^ k8[3:0];
    wire unused_sink = ^sink3;
endmodule
