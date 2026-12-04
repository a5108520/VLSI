// Power controller: two copies inside accel_top (soc_top > u_cluster > u_accel > u_pwr0 / u_pwr1).
// DEMO: `rs` (remote reset) is an input that nothing drives yet.
module pwr_ctl (
    input  logic clk,
    input  logic rs,
    input  logic req_i,
    output logic iso_o
);
    always_ff @(posedge clk) begin
        if (rs) iso_o <= 1'b1;
        else    iso_o <= req_i;
    end
endmodule
