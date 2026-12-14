// lane ALUs fed by slices of unpacked arrays (as rgx_usc3_itr_iup feeds rgx_usc3_itr_alu), and a block with a named
// lane type and two-level arrays (as rgx_tag2 uses)
module alu_top #(parameter int INSTANCES_IN_BLOCK = 4, parameter int ALUS = 2) (
  input  logic [5:0]  x_frac [ALUS*INSTANCES_IN_BLOCK],
  input  logic [5:0]  y_frac [ALUS*INSTANCES_IN_BLOCK],
  output logic [31:0] z      [ALUS*INSTANCES_IN_BLOCK],
  input  logic [31:0] nest   [2][4],
  input  logic [31:0] grid   [2][4],
  output logic [11:0] lod    [4],
  output logic [31:0] first
);
  for (genvar ALU = 0; ALU < ALUS; ALU++) begin : g_alu
    lane_alu #(.lanes(INSTANCES_IN_BLOCK)) u_alu (
      .x_lsbs (x_frac[ALU*INSTANCES_IN_BLOCK +: INSTANCES_IN_BLOCK]),
      .y_lsbs (y_frac[ALU*INSTANCES_IN_BLOCK +: INSTANCES_IN_BLOCK]),
      .z      (z[ALU*INSTANCES_IN_BLOCK +: INSTANCES_IN_BLOCK])
    );
  end

  lane_mix u_mix (.lod(lod), .nest(nest), .grid(grid), .first(first));
endmodule
