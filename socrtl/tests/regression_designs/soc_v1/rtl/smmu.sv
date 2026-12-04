module smmu (
    input  logic clk,
    input  logic rst_n,
    input  logic bypass,
    output logic irq
);
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) irq <= 1'b0;
        else        irq <= ~bypass;
    end
endmodule
