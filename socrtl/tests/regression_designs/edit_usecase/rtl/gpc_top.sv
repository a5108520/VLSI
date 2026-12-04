// The GPU core already has a DFT scan_mode input; gpu_top does not wire it yet.
module gpc_top (
    input logic clk,
    input logic rst_n,
    input logic scan_mode
);

    logic [3:0] count;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n || scan_mode) count <= '0;
        else                     count <= count + 1'b1;
    end

endmodule
