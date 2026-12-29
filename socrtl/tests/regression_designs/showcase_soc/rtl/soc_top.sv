module soc_top #(
    parameter int DATA_W = 128,
    parameter int ADDR_W = 40
) (
    input  logic        clk_sys,
    input  logic        clk_gpu,
    input  logic        rst_sys_n,
    input  logic        rst_gpu_n,
    input  logic        dft_en,       // reaches the GPCs through 4 hierarchy levels
    input  logic        scan_mode,    // NOT connected to u_gpu.scan_mode (promotion demo)
    output logic [31:0] status_o,
    output logic        uart_txd      // from the VHDL UART inside u_mixed
);
    logic [ADDR_W-1:0] cpu_awaddr, gpu_awaddr, ddr_awaddr;
    logic              cpu_awvalid, cpu_awready, gpu_awvalid, gpu_awready, ddr_awvalid, ddr_awready;
    logic [DATA_W-1:0] cpu_wdata, gpu_wdata, ddr_wdata;
    logic              irq_gpu, irq_smmu;
    logic [23:0]       cfg_bus;
    logic [31:0]       gpu_status;

    cpu #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_cpu (
        .clk       (clk_sys),
        .rst_n     (rst_sys_n),
        .m_awaddr  (cpu_awaddr),
        .m_awvalid (cpu_awvalid),
        .m_awready (cpu_awready),
        .m_wdata   (cpu_wdata),
        .irq_i     ({irq_smmu, irq_gpu}),
        .cfg_o     (cfg_bus)
    );

    cluster_top #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_cluster (
        .clk       (clk_gpu),
        .rst_n     (rst_gpu_n),
        .test_mode (dft_en),
        .cfg_bus   (cfg_bus),
        .m_awaddr  (gpu_awaddr),
        .m_awvalid (gpu_awvalid),
        .m_awready (gpu_awready),
        .m_wdata   (gpu_wdata),
        .irq       (irq_gpu),
        .status    (gpu_status)
    );

    noc #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_noc (
        .clk        (clk_sys),
        .rst_n      (rst_sys_n),
        .s0_awaddr  (cpu_awaddr),
        .s0_awvalid (cpu_awvalid),
        .s0_awready (cpu_awready),
        .s0_wdata   (cpu_wdata),
        .s1_awaddr  (gpu_awaddr),
        .s1_awvalid (gpu_awvalid),
        .s1_awready (gpu_awready),
        .s1_wdata   (gpu_wdata),
        .m_awaddr   (ddr_awaddr),
        .m_awvalid  (ddr_awvalid),
        .m_awready  (ddr_awready),
        .m_wdata    (ddr_wdata)
    );

    smmu u_smmu (
        .clk    (clk_sys),
        .rst_n  (rst_sys_n),
        .bypass (1'b1),
        .irq    (irq_smmu)
    );

    ddr #(.ADDR_W(ADDR_W), .DATA_W(DATA_W)) u_ddr (
        .clk     (clk_sys),
        .rst_n   (rst_sys_n),
        .awaddr  (ddr_awaddr),
        .awvalid (ddr_awvalid),
        .awready (ddr_awready),
        .wdata   (ddr_wdata)
    );

    // ---- showcase additions: AXI/APB subsystem, mixed VHDL + SV subsystem, 100-core array
    logic        irq_axi;
    logic [7:0]  mixed_rd;
    logic [31:0] many_q;
    logic        many_v;
    logic [99:0] many_irq;
    logic        aon_pwr_ok;

    aon_top u_aon (                      // always-on power branch: 10 levels deep (u_aon ... u_rst_sync.u_ff)
        .clk      (clk_sys),
        .rst_n    (rst_sys_n),
        .pwr_ok_o (aon_pwr_ok)
    );

    axi_soc u_axi (                      // logical AXI / APB interfaces (Interfaces panel, compatibility table)
        .clk       (clk_sys),
        .rst_n     (rst_sys_n),
        .scan_mode (scan_mode),
        .gpu_irq   (irq_axi)
    );

    msoc_top #(.LANES(4)) u_mixed (     // VHDL (uart_tx, fifo_sync, mux4) inside SystemVerilog
        .clk      (clk_sys),
        .rst      (!rst_sys_n),
        .pld      (cfg_bus[7:0]),
        .send     (cpu_awvalid),
        .lane_sel (cfg_bus[9:8]),
        .txd      (uart_txd),
        .rd       (mixed_rd)
    );

    proto_ss u_proto (                   // AXI3 / AXI4 / AXI4-Lite / AHB / APB master-slave pairs
        .clk   (clk_sys),
        .rst_n (rst_sys_n)
    );

    mc_array u_many (                    // 100 sibling cores: drill in for the big-scope behaviour
        .clk     (clk_sys),
        .rst_n   (rst_sys_n),
        .d_i     (gpu_status),
        .v_i     (gpu_awvalid),
        .cfg_i   (cfg_bus[7:0]),
        .scan_en (dft_en),
        .q_o     (many_q),
        .v_o     (many_v),
        .irq     (many_irq)
    );

    assign status_o = gpu_status ^ {24'd0, cfg_bus[7:0]} ^ many_q ^ {23'd0, mixed_rd, irq_axi ^ many_v ^ (|many_irq) ^ aon_pwr_ok};
endmodule
