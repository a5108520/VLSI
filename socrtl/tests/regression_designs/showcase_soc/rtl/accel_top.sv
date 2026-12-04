module accel_top #(
    parameter int ADDR_W = 40,
    parameter int DATA_W = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    input  logic              scan_enable,
    input  logic [15:0]       cfg_i,
    output logic [ADDR_W-1:0] m_awaddr,
    output logic              m_awvalid,
    input  logic              m_awready,
    output logic [DATA_W-1:0] m_wdata,
    output logic              irq,
    output logic [31:0]       status
);
    logic [31:0] st;
    logic        accel_orphan;      // INTENTIONAL: never driven
    logic        iso0, iso1;

    assign st     = {16'd0, cfg_i};
    assign status = {st[31:3], iso1, iso0, accel_orphan};

    // DEMO (soc_v1_rs): two power controllers whose `rs` input is still dangling
    pwr_ctl u_pwr0 (
        .clk   (clk),
        .req_i (scan_enable),
        .iso_o (iso0)
    );

    pwr_ctl u_pwr1 (
        .clk   (clk),
        .rs    (),
        .req_i (cfg_i[0]),
        .iso_o (iso1)
    );

    gpu_top #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_gpu (
        .clk       (clk),
        .rst_n     (rst_n),
        .dft_in    (scan_enable),
        .scan_mode (),              // INTENTIONAL: unconnected, promoted in a later phase
        .tie_lo    (1'b0),          // INTENTIONAL: constant-connected input
        .cfg_i     (cfg_i[7:0]),
        .m_awaddr  (m_awaddr),
        .m_awvalid (m_awvalid),
        .m_awready (m_awready),
        .m_wdata   (m_wdata),
        .irq       (irq)
    );
endmodule
