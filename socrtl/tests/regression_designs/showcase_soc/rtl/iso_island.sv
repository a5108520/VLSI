// always-on branch, level 5: two switch banks from ONE generate statement
module iso_island (
    input  logic clk, rst_n,
    output logic pwr_ok_o
);
    logic [1:0] ok;
    for (genvar b = 0; b < 2; b++) begin : g_bank
        sw_bank u_sw_bank (.clk(clk), .rst_n(rst_n), .pwr_ok_o(ok[b]));
    end
    assign pwr_ok_o = &ok;
endmodule
