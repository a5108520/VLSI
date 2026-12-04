module cfg_regs (
    input  logic       clk,
    input  logic       rst,
    input  logic [1:0] sel_i,
    output logic [1:0] sel_o,
    output logic       en_o
);
    always_ff @(posedge clk) begin
        if (rst) begin sel_o <= 2'd0; en_o <= 1'b0; end
        else     begin sel_o <= sel_i; en_o <= 1'b1; end
    end
endmodule
