// SV top with two instances of the VHDL entity at different widths (5 and 16 requesters)
module rr_top #(parameter int NUM_REQS = 5, parameter int NUM_REQS_B = 16) (
  input  logic [NUM_REQS-1:0]           req_valid,
  input  logic [$clog2(NUM_REQS)-1:0]   prev_req_rr,
  output logic [$clog2(NUM_REQS)-1:0]   curr_req_rr,
  input  logic [NUM_REQS_B-1:0]         b_valid,
  input  logic [$clog2(NUM_REQS_B)-1:0] b_prev,
  output logic [$clog2(NUM_REQS_B)-1:0] b_next,
  output logic                          b_any
);
  img_round_robin_index_arch1 #(
      .width         (NUM_REQS),
      .hold_previous (1'b0)
  ) i_img_round_robin_index_arch1_curr_req (
      .valids         (req_valid),
      .previous_index (prev_req_rr),
      .next_index     (curr_req_rr)
  );

  img_round_robin_index_arch1 #(
      .width         (NUM_REQS_B),
      .hold_previous (1'b0)
  ) i_rr_b (
      .valids         (b_valid),
      .previous_index (b_prev),
      .next_index     (b_next)
  );

  img_round_robin_index_arch1_ #(.width(NUM_REQS_B)) i_any (.valids(b_valid), .any_valid(b_any));
endmodule
