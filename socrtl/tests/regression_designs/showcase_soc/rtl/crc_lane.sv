module crc_lane (
    input  logic       clk,
    input  logic [7:0] d,
    output logic [7:0] q
);
    always_ff @(posedge clk) q <= {d[6:0], d[7]} ^ 8'h1D;
endmodule
