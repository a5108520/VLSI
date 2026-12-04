// GPU core: leaf of the deep chain  soc_top > u_cluster > u_accel > u_gpu > g_gpc[i].u_gpc
// DEMO (soc_v1_rs): `rs` (remote reset) is an input of all 4 generate copies that nothing drives yet.
module gpc_top (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        rs,
    input  logic        scan_en,
    input  logic        scan_mode_i,
    input  logic [7:0]  data_i,
    input  logic [15:0] hdr_i,
    input  logic [7:0]  mask_i,
    input  logic        en_i,
    output logic        done_o
);
    logic [7:0] acc;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) acc <= 8'h00;
        else if (rs) acc <= 8'h00;
        else        acc <= (data_i & mask_i) ^ hdr_i[7:0];
    end

    assign done_o = (&acc) | en_i | scan_en | scan_mode_i;
endmodule
