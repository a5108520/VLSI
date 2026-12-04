// SV top with VHDL blocks (uart_tx, fifo_sync, mux4) and a generate array of SV lanes.
module msoc_top #(
    parameter int LANES = 4
) (
    input  logic       clk,
    input  logic       rst,
    input  logic [7:0] pld,
    input  logic       send,
    input  logic [1:0] lane_sel,
    output logic       txd,
    output logic [7:0] rd
);
    logic [LANES*8-1:0] lane_bus;
    logic [1:0]         sel_w;
    logic               cfg_en;
    logic [7:0]         mux_y, fifo_q;
    logic               fifo_full, fifo_empty, uart_busy;
    logic               spare_flag;          // INTENTIONAL: never driven

    cfg_regs u_cfg (.clk(clk), .rst(rst), .sel_i(lane_sel), .sel_o(sel_w), .en_o(cfg_en));

    for (genvar i = 0; i < LANES; i++) begin : g_lane
        crc_lane u_lane (.clk(clk), .d(pld), .q(lane_bus[i*8 +: 8]));
    end

    mux4 u_mux (                                   // VHDL
        .in0(lane_bus[7:0]),   .in1(lane_bus[15:8]),
        .in2(lane_bus[23:16]), .in3(lane_bus[31:24]),
        .sel(sel_w),           .y(mux_y)
    );

    fifo_sync u_fifo (                             // VHDL
        .clk(clk), .rst(rst),
        .wr_en(cfg_en),
        .rd_en(),                                  // INTENTIONAL: unconnected input
        .din(mux_y[3:0]),                          // INTENTIONAL: 4 bits into an 8-bit port
        .dout(fifo_q), .full(fifo_full), .empty(fifo_empty)
    );

    uart_tx u_uart (                               // VHDL
        .clk(clk), .rst(rst),
        .data(fifo_q), .start(send),
        .tx(txd), .busy(uart_busy)
    );

    assign rd = fifo_q ^ {8{uart_busy | spare_flag}};
endmodule
