module axi_soc (
    input  logic clk,
    input  logic rst_n,
    input  logic scan_mode,
    output logic gpu_irq
);
    logic [7:0] awid;
    logic [47:0] awaddr;
    logic [7:0] awlen;
    logic [2:0] awsize;
    logic [1:0] awburst;
    logic awvalid;
    logic awready;
    logic [3:0] awuser;
    logic [127:0] wdata;
    logic [15:0] wstrb;
    logic wlast;
    logic wvalid;
    logic wready;
    logic [5:0] bid;
    logic [1:0] bresp;
    logic bvalid;
    logic bready;
    logic [7:0] arid;
    logic [47:0] araddr;
    logic [7:0] arlen;
    logic [2:0] arsize;
    logic [1:0] arburst;
    logic arvalid;
    logic arready;
    logic [5:0] rid;
    logic [127:0] rdata;
    logic [1:0] rresp;
    logic rlast;
    logic rvalid;
    logic rready;
    logic apb_n_psel;
    logic apb_n_penable;
    logic apb_n_pwrite;
    logic [31:0] apb_n_paddr;
    logic [31:0] apb_n_pwdata;
    logic [31:0] apb_n_prdata;
    logic apb_n_pready;

    gpu_ip u_gpu (
        .clk(clk), .rst_n(rst_n), .scan_mode(scan_mode), .irq(gpu_irq),
        .axi_m_awid(awid),
        .axi_m_awaddr(awaddr),
        .axi_m_awlen(awlen),
        .axi_m_awsize(awsize),
        .axi_m_awburst(awburst),
        .axi_m_awvalid(awvalid),
        .axi_m_awready(awready),
        .axi_m_awuser(awuser),
        .axi_m_wdata(wdata),
        .axi_m_wstrb(wstrb),
        .axi_m_wlast(wlast),
        .axi_m_wvalid(wvalid),
        .axi_m_wready(wready),
        .axi_m_bid(bid),
        .axi_m_bresp(bresp),
        .axi_m_bvalid(bvalid),
        .axi_m_bready(bready),
        .axi_m_arid(arid),
        .axi_m_araddr(araddr),
        .axi_m_arlen(arlen),
        .axi_m_arsize(arsize),
        .axi_m_arburst(arburst),
        .axi_m_arvalid(arvalid),
        .axi_m_arready(arready),
        .axi_m_rid(rid),
        .axi_m_rdata(rdata),
        .axi_m_rresp(rresp),
        .axi_m_rlast(rlast),
        .axi_m_rvalid(rvalid),
        .axi_m_rready(rready)
    );

    noc_ip u_noc (
        .clk(clk), .rst_n(rst_n),
        .gpu_s_awid(awid),
        .gpu_s_awaddr(awaddr),
        .gpu_s_awlen(awlen),
        .gpu_s_awsize(awsize),
        .gpu_s_awburst(awburst),
        .gpu_s_awvalid(awvalid),
        .gpu_s_awready(awready),
        .gpu_s_wdata(wdata),
        .gpu_s_wstrb(wstrb),
        .gpu_s_wlast(wlast),
        .gpu_s_wvalid(wvalid),
        .gpu_s_wready(wready),
        .gpu_s_bid(bid),
        .gpu_s_bresp(bresp),
        .gpu_s_bvalid(bvalid),
        .gpu_s_bready(bready),
        .gpu_s_arid(arid),
        .gpu_s_araddr(araddr),
        .gpu_s_arlen(arlen),
        .gpu_s_arsize(arsize),
        .gpu_s_arburst(arburst),
        .gpu_s_arvalid(arvalid),
        .gpu_s_arready(arready),
        .gpu_s_rid(rid),
        .gpu_s_rdata(rdata),
        .gpu_s_rresp(rresp),
        .gpu_s_rlast(rlast),
        .gpu_s_rvalid(rvalid),
        .gpu_s_rready(rready)
    );

    apb_bridge u_apbm (
        .clk(clk), .rst_n(rst_n),
        .apb_psel(apb_n_psel),
        .apb_penable(apb_n_penable),
        .apb_pwrite(apb_n_pwrite),
        .apb_paddr(apb_n_paddr),
        .apb_pwdata(apb_n_pwdata),
        .apb_prdata(apb_n_prdata),
        .apb_pready(apb_n_pready)
    );

    apb_periph u_apbs (
        .clk(clk), .rst_n(rst_n),
        .apb_psel(apb_n_psel),
        .apb_penable(apb_n_penable),
        .apb_pwrite(apb_n_pwrite),
        .apb_paddr(apb_n_paddr),
        .apb_pwdata(apb_n_pwdata),
        .apb_prdata(apb_n_prdata),
        .apb_pready(apb_n_pready)
    );
endmodule
