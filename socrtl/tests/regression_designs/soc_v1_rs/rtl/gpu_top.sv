module gpu_top #(
    parameter int GPC_NUM = 4,
    parameter int ADDR_W  = 40,
    parameter int DATA_W  = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    input  logic              dft_in,
    input  logic              scan_mode,
    input  logic              tie_lo,
    input  logic [7:0]        cfg_i,
    output logic [ADDR_W-1:0] m_awaddr,
    output logic              m_awvalid,
    input  logic              m_awready,
    output logic [DATA_W-1:0] m_wdata,
    output logic              irq
);
    logic [GPC_NUM*8-1:0] bus;
    logic [GPC_NUM-1:0]   gpc_done;
    logic [3:0]           hdr;
    logic [11:0]          payload;
    logic                 enable;

    assign hdr     = cfg_i[3:0];
    assign payload = {4'd0, cfg_i};
    assign enable  = tie_lo | dft_in;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) bus <= '0;
        else        bus <= bus + 1'b1;
    end

    for (genvar i = 0; i < GPC_NUM; i++) begin : g_gpc
        gpc_top u_gpc (
            .clk         (clk),
            .rst_n       (rst_n),
            .scan_en     (dft_in),
            .scan_mode_i (scan_mode),
            .data_i      (bus[i*8 +: 8]),
            .hdr_i       ({hdr[3:0], payload[11:0]}),
            .mask_i      ({8{enable}}),
            .en_i        (dft_in | scan_mode),
            .done_o      (gpc_done[i])
        );
    end

    assign m_awaddr  = {{(ADDR_W-GPC_NUM*8){1'b0}}, bus};
    assign m_awvalid = |gpc_done;
    assign m_wdata   = {(DATA_W/8){bus[7:0]}};
    assign irq       = &gpc_done;
endmodule
