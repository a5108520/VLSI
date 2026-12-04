module cluster_top #(
    parameter int ADDR_W = 40,
    parameter int DATA_W = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    input  logic              test_mode,
    input  logic [23:0]       cfg_bus,
    output logic [ADDR_W-1:0] m_awaddr,
    output logic              m_awvalid,
    input  logic              m_awready,
    output logic [DATA_W-1:0] m_wdata,
    output logic              irq,
    output logic [31:0]       status
);
    accel_top #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_accel (
        .clk         (clk),
        .rst_n       (rst_n),
        .scan_enable (test_mode),
        .cfg_i       (cfg_bus),     // INTENTIONAL: 24-bit net into a 16-bit port
        .m_awaddr    (m_awaddr),
        .m_awvalid   (m_awvalid),
        .m_awready   (m_awready),
        .m_wdata     (m_wdata),
        .irq         (irq),
        .status      (status)
    );
endmodule
