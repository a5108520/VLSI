// Leaf block of the first end-to-end use case.
module gpc_top (
    input logic clk,
    input logic rst_n
);

    logic [3:0] count;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) count <= '0;
        else        count <= count + 1'b1;
    end

endmodule
