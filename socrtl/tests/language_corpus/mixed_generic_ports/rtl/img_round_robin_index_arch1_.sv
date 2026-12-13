// a DIFFERENT design unit whose name differs only by the trailing underscore: it must never stand in for the VHDL entity
module img_round_robin_index_arch1_ #(parameter int width = 2) (
  input  logic [width-1:0] valids,
  output logic             any_valid
);
  assign any_valid = |valids;
endmodule
