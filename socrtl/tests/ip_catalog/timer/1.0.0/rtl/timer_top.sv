module timer_top #(
    parameter int WIDTH = 16
) (
    input  logic clk,
    input  logic rst_n,
    input  logic enable,
    output logic irq
);
    logic [WIDTH-1:0] cnt;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n)      cnt <= '0;
        else if (enable) cnt <= cnt + 1'b1;
    end
    assign irq = &cnt;
endmodule
