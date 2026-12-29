// AXI3 master (showcase protocol pair)
module axi3_master_ip (
    input  logic        clk,
    input  logic        rst_n,
    output logic [3:0] m_axi_awid,
    output logic [31:0] m_axi_awaddr,
    output logic [3:0] m_axi_awlen,
    output logic [2:0] m_axi_awsize,
    output logic [1:0] m_axi_awburst,
    output logic [1:0] m_axi_awlock,
    output logic [3:0] m_axi_awcache,
    output logic [2:0] m_axi_awprot,
    output logic m_axi_awvalid,
    input  logic m_axi_awready,
    output logic [3:0] m_axi_wid,
    output logic [31:0] m_axi_wdata,
    output logic [3:0] m_axi_wstrb,
    output logic m_axi_wlast,
    output logic m_axi_wvalid,
    input  logic m_axi_wready,
    input  logic [3:0] m_axi_bid,
    input  logic [1:0] m_axi_bresp,
    input  logic m_axi_bvalid,
    output logic m_axi_bready,
    output logic [3:0] m_axi_arid,
    output logic [31:0] m_axi_araddr,
    output logic [3:0] m_axi_arlen,
    output logic [2:0] m_axi_arsize,
    output logic [1:0] m_axi_arburst,
    output logic [1:0] m_axi_arlock,
    output logic [3:0] m_axi_arcache,
    output logic [2:0] m_axi_arprot,
    output logic m_axi_arvalid,
    input  logic m_axi_arready,
    input  logic [3:0] m_axi_rid,
    input  logic [31:0] m_axi_rdata,
    input  logic [1:0] m_axi_rresp,
    input  logic m_axi_rlast,
    input  logic m_axi_rvalid,
    output logic m_axi_rready
);
    assign m_axi_awid = '0;
    assign m_axi_awaddr = '0;
    assign m_axi_awlen = '0;
    assign m_axi_awsize = '0;
    assign m_axi_awburst = '0;
    assign m_axi_awlock = '0;
    assign m_axi_awcache = '0;
    assign m_axi_awprot = '0;
    assign m_axi_awvalid = '0;
    assign m_axi_wid = '0;
    assign m_axi_wdata = '0;
    assign m_axi_wstrb = '0;
    assign m_axi_wlast = '0;
    assign m_axi_wvalid = '0;
    assign m_axi_bready = '0;
    assign m_axi_arid = '0;
    assign m_axi_araddr = '0;
    assign m_axi_arlen = '0;
    assign m_axi_arsize = '0;
    assign m_axi_arburst = '0;
    assign m_axi_arlock = '0;
    assign m_axi_arcache = '0;
    assign m_axi_arprot = '0;
    assign m_axi_arvalid = '0;
    assign m_axi_rready = '0;
endmodule

// AXI3 slave (showcase protocol pair)
module axi3_slave_ip (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [3:0] s_axi_awid,
    input  logic [31:0] s_axi_awaddr,
    input  logic [3:0] s_axi_awlen,
    input  logic [2:0] s_axi_awsize,
    input  logic [1:0] s_axi_awburst,
    input  logic [1:0] s_axi_awlock,
    input  logic [3:0] s_axi_awcache,
    input  logic [2:0] s_axi_awprot,
    input  logic s_axi_awvalid,
    output logic s_axi_awready,
    input  logic [3:0] s_axi_wid,
    input  logic [31:0] s_axi_wdata,
    input  logic [3:0] s_axi_wstrb,
    input  logic s_axi_wlast,
    input  logic s_axi_wvalid,
    output logic s_axi_wready,
    output logic [3:0] s_axi_bid,
    output logic [1:0] s_axi_bresp,
    output logic s_axi_bvalid,
    input  logic s_axi_bready,
    input  logic [3:0] s_axi_arid,
    input  logic [31:0] s_axi_araddr,
    input  logic [3:0] s_axi_arlen,
    input  logic [2:0] s_axi_arsize,
    input  logic [1:0] s_axi_arburst,
    input  logic [1:0] s_axi_arlock,
    input  logic [3:0] s_axi_arcache,
    input  logic [2:0] s_axi_arprot,
    input  logic s_axi_arvalid,
    output logic s_axi_arready,
    output logic [3:0] s_axi_rid,
    output logic [31:0] s_axi_rdata,
    output logic [1:0] s_axi_rresp,
    output logic s_axi_rlast,
    output logic s_axi_rvalid,
    input  logic s_axi_rready
);
    assign s_axi_awready = '0;
    assign s_axi_wready = '0;
    assign s_axi_bid = '0;
    assign s_axi_bresp = '0;
    assign s_axi_bvalid = '0;
    assign s_axi_arready = '0;
    assign s_axi_rid = '0;
    assign s_axi_rdata = '0;
    assign s_axi_rresp = '0;
    assign s_axi_rlast = '0;
    assign s_axi_rvalid = '0;
endmodule

// AXI4 master (showcase protocol pair)
module axi4_master_ip (
    input  logic        clk,
    input  logic        rst_n,
    output logic [3:0] m_axi_awid,
    output logic [31:0] m_axi_awaddr,
    output logic [7:0] m_axi_awlen,
    output logic [2:0] m_axi_awsize,
    output logic [1:0] m_axi_awburst,
    output logic m_axi_awlock,
    output logic [3:0] m_axi_awcache,
    output logic [2:0] m_axi_awprot,
    output logic [3:0] m_axi_awqos,
    output logic [3:0] m_axi_awregion,
    output logic m_axi_awvalid,
    input  logic m_axi_awready,
    output logic [31:0] m_axi_wdata,
    output logic [3:0] m_axi_wstrb,
    output logic m_axi_wlast,
    output logic m_axi_wvalid,
    input  logic m_axi_wready,
    input  logic [3:0] m_axi_bid,
    input  logic [1:0] m_axi_bresp,
    input  logic m_axi_bvalid,
    output logic m_axi_bready,
    output logic [3:0] m_axi_arid,
    output logic [31:0] m_axi_araddr,
    output logic [7:0] m_axi_arlen,
    output logic [2:0] m_axi_arsize,
    output logic [1:0] m_axi_arburst,
    output logic m_axi_arlock,
    output logic [3:0] m_axi_arcache,
    output logic [2:0] m_axi_arprot,
    output logic [3:0] m_axi_arqos,
    output logic [3:0] m_axi_arregion,
    output logic m_axi_arvalid,
    input  logic m_axi_arready,
    input  logic [3:0] m_axi_rid,
    input  logic [31:0] m_axi_rdata,
    input  logic [1:0] m_axi_rresp,
    input  logic m_axi_rlast,
    input  logic m_axi_rvalid,
    output logic m_axi_rready
);
    assign m_axi_awid = '0;
    assign m_axi_awaddr = '0;
    assign m_axi_awlen = '0;
    assign m_axi_awsize = '0;
    assign m_axi_awburst = '0;
    assign m_axi_awlock = '0;
    assign m_axi_awcache = '0;
    assign m_axi_awprot = '0;
    assign m_axi_awqos = '0;
    assign m_axi_awregion = '0;
    assign m_axi_awvalid = '0;
    assign m_axi_wdata = '0;
    assign m_axi_wstrb = '0;
    assign m_axi_wlast = '0;
    assign m_axi_wvalid = '0;
    assign m_axi_bready = '0;
    assign m_axi_arid = '0;
    assign m_axi_araddr = '0;
    assign m_axi_arlen = '0;
    assign m_axi_arsize = '0;
    assign m_axi_arburst = '0;
    assign m_axi_arlock = '0;
    assign m_axi_arcache = '0;
    assign m_axi_arprot = '0;
    assign m_axi_arqos = '0;
    assign m_axi_arregion = '0;
    assign m_axi_arvalid = '0;
    assign m_axi_rready = '0;
endmodule

// AXI4 slave (showcase protocol pair)
module axi4_slave_ip (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [3:0] s_axi_awid,
    input  logic [31:0] s_axi_awaddr,
    input  logic [7:0] s_axi_awlen,
    input  logic [2:0] s_axi_awsize,
    input  logic [1:0] s_axi_awburst,
    input  logic s_axi_awlock,
    input  logic [3:0] s_axi_awcache,
    input  logic [2:0] s_axi_awprot,
    input  logic [3:0] s_axi_awqos,
    input  logic [3:0] s_axi_awregion,
    input  logic s_axi_awvalid,
    output logic s_axi_awready,
    input  logic [31:0] s_axi_wdata,
    input  logic [3:0] s_axi_wstrb,
    input  logic s_axi_wlast,
    input  logic s_axi_wvalid,
    output logic s_axi_wready,
    output logic [3:0] s_axi_bid,
    output logic [1:0] s_axi_bresp,
    output logic s_axi_bvalid,
    input  logic s_axi_bready,
    input  logic [3:0] s_axi_arid,
    input  logic [31:0] s_axi_araddr,
    input  logic [7:0] s_axi_arlen,
    input  logic [2:0] s_axi_arsize,
    input  logic [1:0] s_axi_arburst,
    input  logic s_axi_arlock,
    input  logic [3:0] s_axi_arcache,
    input  logic [2:0] s_axi_arprot,
    input  logic [3:0] s_axi_arqos,
    input  logic [3:0] s_axi_arregion,
    input  logic s_axi_arvalid,
    output logic s_axi_arready,
    output logic [3:0] s_axi_rid,
    output logic [31:0] s_axi_rdata,
    output logic [1:0] s_axi_rresp,
    output logic s_axi_rlast,
    output logic s_axi_rvalid,
    input  logic s_axi_rready
);
    assign s_axi_awready = '0;
    assign s_axi_wready = '0;
    assign s_axi_bid = '0;
    assign s_axi_bresp = '0;
    assign s_axi_bvalid = '0;
    assign s_axi_arready = '0;
    assign s_axi_rid = '0;
    assign s_axi_rdata = '0;
    assign s_axi_rresp = '0;
    assign s_axi_rlast = '0;
    assign s_axi_rvalid = '0;
endmodule

// AXI4-Lite master (showcase protocol pair)
module axil_master_ip (
    input  logic        clk,
    input  logic        rst_n,
    output logic [31:0] m_axi_awaddr,
    output logic [2:0] m_axi_awprot,
    output logic m_axi_awvalid,
    input  logic m_axi_awready,
    output logic [31:0] m_axi_wdata,
    output logic [3:0] m_axi_wstrb,
    output logic m_axi_wvalid,
    input  logic m_axi_wready,
    input  logic [1:0] m_axi_bresp,
    input  logic m_axi_bvalid,
    output logic m_axi_bready,
    output logic [31:0] m_axi_araddr,
    output logic [2:0] m_axi_arprot,
    output logic m_axi_arvalid,
    input  logic m_axi_arready,
    input  logic [31:0] m_axi_rdata,
    input  logic [1:0] m_axi_rresp,
    input  logic m_axi_rvalid,
    output logic m_axi_rready
);
    assign m_axi_awaddr = '0;
    assign m_axi_awprot = '0;
    assign m_axi_awvalid = '0;
    assign m_axi_wdata = '0;
    assign m_axi_wstrb = '0;
    assign m_axi_wvalid = '0;
    assign m_axi_bready = '0;
    assign m_axi_araddr = '0;
    assign m_axi_arprot = '0;
    assign m_axi_arvalid = '0;
    assign m_axi_rready = '0;
endmodule

// AXI4-Lite slave (showcase protocol pair)
module axil_slave_ip (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [31:0] s_axi_awaddr,
    input  logic [2:0] s_axi_awprot,
    input  logic s_axi_awvalid,
    output logic s_axi_awready,
    input  logic [31:0] s_axi_wdata,
    input  logic [3:0] s_axi_wstrb,
    input  logic s_axi_wvalid,
    output logic s_axi_wready,
    output logic [1:0] s_axi_bresp,
    output logic s_axi_bvalid,
    input  logic s_axi_bready,
    input  logic [31:0] s_axi_araddr,
    input  logic [2:0] s_axi_arprot,
    input  logic s_axi_arvalid,
    output logic s_axi_arready,
    output logic [31:0] s_axi_rdata,
    output logic [1:0] s_axi_rresp,
    output logic s_axi_rvalid,
    input  logic s_axi_rready
);
    assign s_axi_awready = '0;
    assign s_axi_wready = '0;
    assign s_axi_bresp = '0;
    assign s_axi_bvalid = '0;
    assign s_axi_arready = '0;
    assign s_axi_rdata = '0;
    assign s_axi_rresp = '0;
    assign s_axi_rvalid = '0;
endmodule

// AHB master (showcase protocol pair)
module ahb_master_ip (
    input  logic        clk,
    input  logic        rst_n,
    output logic [31:0] m_ahb_haddr,
    output logic [1:0] m_ahb_htrans,
    output logic m_ahb_hwrite,
    output logic [2:0] m_ahb_hsize,
    output logic [2:0] m_ahb_hburst,
    output logic [3:0] m_ahb_hprot,
    output logic m_ahb_hmastlock,
    output logic [31:0] m_ahb_hwdata,
    input  logic [31:0] m_ahb_hrdata,
    input  logic m_ahb_hready,
    input  logic m_ahb_hresp
);
    assign m_ahb_haddr = '0;
    assign m_ahb_htrans = '0;
    assign m_ahb_hwrite = '0;
    assign m_ahb_hsize = '0;
    assign m_ahb_hburst = '0;
    assign m_ahb_hprot = '0;
    assign m_ahb_hmastlock = '0;
    assign m_ahb_hwdata = '0;
endmodule

// AHB slave (showcase protocol pair)
module ahb_slave_ip (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [31:0] s_ahb_haddr,
    input  logic [1:0] s_ahb_htrans,
    input  logic s_ahb_hwrite,
    input  logic [2:0] s_ahb_hsize,
    input  logic [2:0] s_ahb_hburst,
    input  logic [3:0] s_ahb_hprot,
    input  logic s_ahb_hmastlock,
    input  logic [31:0] s_ahb_hwdata,
    output logic [31:0] s_ahb_hrdata,
    output logic s_ahb_hready,
    output logic s_ahb_hresp
);
    assign s_ahb_hrdata = '0;
    assign s_ahb_hready = '0;
    assign s_ahb_hresp = '0;
endmodule

// APB master (showcase protocol pair)
module apb_master_ip (
    input  logic        clk,
    input  logic        rst_n,
    output logic m_apb_psel,
    output logic m_apb_penable,
    output logic m_apb_pwrite,
    output logic [31:0] m_apb_paddr,
    output logic [31:0] m_apb_pwdata,
    output logic [3:0] m_apb_pstrb,
    output logic [2:0] m_apb_pprot,
    input  logic [31:0] m_apb_prdata,
    input  logic m_apb_pready,
    input  logic m_apb_pslverr
);
    assign m_apb_psel = '0;
    assign m_apb_penable = '0;
    assign m_apb_pwrite = '0;
    assign m_apb_paddr = '0;
    assign m_apb_pwdata = '0;
    assign m_apb_pstrb = '0;
    assign m_apb_pprot = '0;
endmodule

// APB slave (showcase protocol pair)
module apb_slave_ip (
    input  logic        clk,
    input  logic        rst_n,
    input  logic s_apb_psel,
    input  logic s_apb_penable,
    input  logic s_apb_pwrite,
    input  logic [31:0] s_apb_paddr,
    input  logic [31:0] s_apb_pwdata,
    input  logic [3:0] s_apb_pstrb,
    input  logic [2:0] s_apb_pprot,
    output logic [31:0] s_apb_prdata,
    output logic s_apb_pready,
    output logic s_apb_pslverr
);
    assign s_apb_prdata = '0;
    assign s_apb_pready = '0;
    assign s_apb_pslverr = '0;
endmodule

module proto_ss (
    input logic clk,
    input logic rst_n
);
    logic [3:0] axi3_awid;
    logic [31:0] axi3_awaddr;
    logic [3:0] axi3_awlen;
    logic [2:0] axi3_awsize;
    logic [1:0] axi3_awburst;
    logic [1:0] axi3_awlock;
    logic [3:0] axi3_awcache;
    logic [2:0] axi3_awprot;
    logic axi3_awvalid;
    logic axi3_awready;
    logic [3:0] axi3_wid;
    logic [31:0] axi3_wdata;
    logic [3:0] axi3_wstrb;
    logic axi3_wlast;
    logic axi3_wvalid;
    logic axi3_wready;
    logic [3:0] axi3_bid;
    logic [1:0] axi3_bresp;
    logic axi3_bvalid;
    logic axi3_bready;
    logic [3:0] axi3_arid;
    logic [31:0] axi3_araddr;
    logic [3:0] axi3_arlen;
    logic [2:0] axi3_arsize;
    logic [1:0] axi3_arburst;
    logic [1:0] axi3_arlock;
    logic [3:0] axi3_arcache;
    logic [2:0] axi3_arprot;
    logic axi3_arvalid;
    logic axi3_arready;
    logic [3:0] axi3_rid;
    logic [31:0] axi3_rdata;
    logic [1:0] axi3_rresp;
    logic axi3_rlast;
    logic axi3_rvalid;
    logic axi3_rready;
    logic [3:0] axi4_awid;
    logic [31:0] axi4_awaddr;
    logic [7:0] axi4_awlen;
    logic [2:0] axi4_awsize;
    logic [1:0] axi4_awburst;
    logic axi4_awlock;
    logic [3:0] axi4_awcache;
    logic [2:0] axi4_awprot;
    logic [3:0] axi4_awqos;
    logic [3:0] axi4_awregion;
    logic axi4_awvalid;
    logic axi4_awready;
    logic [31:0] axi4_wdata;
    logic [3:0] axi4_wstrb;
    logic axi4_wlast;
    logic axi4_wvalid;
    logic axi4_wready;
    logic [3:0] axi4_bid;
    logic [1:0] axi4_bresp;
    logic axi4_bvalid;
    logic axi4_bready;
    logic [3:0] axi4_arid;
    logic [31:0] axi4_araddr;
    logic [7:0] axi4_arlen;
    logic [2:0] axi4_arsize;
    logic [1:0] axi4_arburst;
    logic axi4_arlock;
    logic [3:0] axi4_arcache;
    logic [2:0] axi4_arprot;
    logic [3:0] axi4_arqos;
    logic [3:0] axi4_arregion;
    logic axi4_arvalid;
    logic axi4_arready;
    logic [3:0] axi4_rid;
    logic [31:0] axi4_rdata;
    logic [1:0] axi4_rresp;
    logic axi4_rlast;
    logic axi4_rvalid;
    logic axi4_rready;
    logic [31:0] axil_awaddr;
    logic [2:0] axil_awprot;
    logic axil_awvalid;
    logic axil_awready;
    logic [31:0] axil_wdata;
    logic [3:0] axil_wstrb;
    logic axil_wvalid;
    logic axil_wready;
    logic [1:0] axil_bresp;
    logic axil_bvalid;
    logic axil_bready;
    logic [31:0] axil_araddr;
    logic [2:0] axil_arprot;
    logic axil_arvalid;
    logic axil_arready;
    logic [31:0] axil_rdata;
    logic [1:0] axil_rresp;
    logic axil_rvalid;
    logic axil_rready;
    logic [31:0] ahb_haddr;
    logic [1:0] ahb_htrans;
    logic ahb_hwrite;
    logic [2:0] ahb_hsize;
    logic [2:0] ahb_hburst;
    logic [3:0] ahb_hprot;
    logic ahb_hmastlock;
    logic [31:0] ahb_hwdata;
    logic [31:0] ahb_hrdata;
    logic ahb_hready;
    logic ahb_hresp;
    logic apb_psel;
    logic apb_penable;
    logic apb_pwrite;
    logic [31:0] apb_paddr;
    logic [31:0] apb_pwdata;
    logic [3:0] apb_pstrb;
    logic [2:0] apb_pprot;
    logic [31:0] apb_prdata;
    logic apb_pready;
    logic apb_pslverr;
    axi3_master_ip u_axi3_master (
        .clk (clk),
        .rst_n (rst_n),
        .m_axi_awid (axi3_awid),
        .m_axi_awaddr (axi3_awaddr),
        .m_axi_awlen (axi3_awlen),
        .m_axi_awsize (axi3_awsize),
        .m_axi_awburst (axi3_awburst),
        .m_axi_awlock (axi3_awlock),
        .m_axi_awcache (axi3_awcache),
        .m_axi_awprot (axi3_awprot),
        .m_axi_awvalid (axi3_awvalid),
        .m_axi_awready (axi3_awready),
        .m_axi_wid (axi3_wid),
        .m_axi_wdata (axi3_wdata),
        .m_axi_wstrb (axi3_wstrb),
        .m_axi_wlast (axi3_wlast),
        .m_axi_wvalid (axi3_wvalid),
        .m_axi_wready (axi3_wready),
        .m_axi_bid (axi3_bid),
        .m_axi_bresp (axi3_bresp),
        .m_axi_bvalid (axi3_bvalid),
        .m_axi_bready (axi3_bready),
        .m_axi_arid (axi3_arid),
        .m_axi_araddr (axi3_araddr),
        .m_axi_arlen (axi3_arlen),
        .m_axi_arsize (axi3_arsize),
        .m_axi_arburst (axi3_arburst),
        .m_axi_arlock (axi3_arlock),
        .m_axi_arcache (axi3_arcache),
        .m_axi_arprot (axi3_arprot),
        .m_axi_arvalid (axi3_arvalid),
        .m_axi_arready (axi3_arready),
        .m_axi_rid (axi3_rid),
        .m_axi_rdata (axi3_rdata),
        .m_axi_rresp (axi3_rresp),
        .m_axi_rlast (axi3_rlast),
        .m_axi_rvalid (axi3_rvalid),
        .m_axi_rready (axi3_rready)
    );
    axi3_slave_ip u_axi3_slave (
        .clk (clk),
        .rst_n (rst_n),
        .s_axi_awid (axi3_awid),
        .s_axi_awaddr (axi3_awaddr),
        .s_axi_awlen (axi3_awlen),
        .s_axi_awsize (axi3_awsize),
        .s_axi_awburst (axi3_awburst),
        .s_axi_awlock (axi3_awlock),
        .s_axi_awcache (axi3_awcache),
        .s_axi_awprot (axi3_awprot),
        .s_axi_awvalid (axi3_awvalid),
        .s_axi_awready (axi3_awready),
        .s_axi_wid (axi3_wid),
        .s_axi_wdata (axi3_wdata),
        .s_axi_wstrb (axi3_wstrb),
        .s_axi_wlast (axi3_wlast),
        .s_axi_wvalid (axi3_wvalid),
        .s_axi_wready (axi3_wready),
        .s_axi_bid (axi3_bid),
        .s_axi_bresp (axi3_bresp),
        .s_axi_bvalid (axi3_bvalid),
        .s_axi_bready (axi3_bready),
        .s_axi_arid (axi3_arid),
        .s_axi_araddr (axi3_araddr),
        .s_axi_arlen (axi3_arlen),
        .s_axi_arsize (axi3_arsize),
        .s_axi_arburst (axi3_arburst),
        .s_axi_arlock (axi3_arlock),
        .s_axi_arcache (axi3_arcache),
        .s_axi_arprot (axi3_arprot),
        .s_axi_arvalid (axi3_arvalid),
        .s_axi_arready (axi3_arready),
        .s_axi_rid (axi3_rid),
        .s_axi_rdata (axi3_rdata),
        .s_axi_rresp (axi3_rresp),
        .s_axi_rlast (axi3_rlast),
        .s_axi_rvalid (axi3_rvalid),
        .s_axi_rready (axi3_rready)
    );
    axi4_master_ip u_axi4_master (
        .clk (clk),
        .rst_n (rst_n),
        .m_axi_awid (axi4_awid),
        .m_axi_awaddr (axi4_awaddr),
        .m_axi_awlen (axi4_awlen),
        .m_axi_awsize (axi4_awsize),
        .m_axi_awburst (axi4_awburst),
        .m_axi_awlock (axi4_awlock),
        .m_axi_awcache (axi4_awcache),
        .m_axi_awprot (axi4_awprot),
        .m_axi_awqos (axi4_awqos),
        .m_axi_awregion (axi4_awregion),
        .m_axi_awvalid (axi4_awvalid),
        .m_axi_awready (axi4_awready),
        .m_axi_wdata (axi4_wdata),
        .m_axi_wstrb (axi4_wstrb),
        .m_axi_wlast (axi4_wlast),
        .m_axi_wvalid (axi4_wvalid),
        .m_axi_wready (axi4_wready),
        .m_axi_bid (axi4_bid),
        .m_axi_bresp (axi4_bresp),
        .m_axi_bvalid (axi4_bvalid),
        .m_axi_bready (axi4_bready),
        .m_axi_arid (axi4_arid),
        .m_axi_araddr (axi4_araddr),
        .m_axi_arlen (axi4_arlen),
        .m_axi_arsize (axi4_arsize),
        .m_axi_arburst (axi4_arburst),
        .m_axi_arlock (axi4_arlock),
        .m_axi_arcache (axi4_arcache),
        .m_axi_arprot (axi4_arprot),
        .m_axi_arqos (axi4_arqos),
        .m_axi_arregion (axi4_arregion),
        .m_axi_arvalid (axi4_arvalid),
        .m_axi_arready (axi4_arready),
        .m_axi_rid (axi4_rid),
        .m_axi_rdata (axi4_rdata),
        .m_axi_rresp (axi4_rresp),
        .m_axi_rlast (axi4_rlast),
        .m_axi_rvalid (axi4_rvalid),
        .m_axi_rready (axi4_rready)
    );
    axi4_slave_ip u_axi4_slave (
        .clk (clk),
        .rst_n (rst_n),
        .s_axi_awid (axi4_awid),
        .s_axi_awaddr (axi4_awaddr),
        .s_axi_awlen (axi4_awlen),
        .s_axi_awsize (axi4_awsize),
        .s_axi_awburst (axi4_awburst),
        .s_axi_awlock (axi4_awlock),
        .s_axi_awcache (axi4_awcache),
        .s_axi_awprot (axi4_awprot),
        .s_axi_awqos (axi4_awqos),
        .s_axi_awregion (axi4_awregion),
        .s_axi_awvalid (axi4_awvalid),
        .s_axi_awready (axi4_awready),
        .s_axi_wdata (axi4_wdata),
        .s_axi_wstrb (axi4_wstrb),
        .s_axi_wlast (axi4_wlast),
        .s_axi_wvalid (axi4_wvalid),
        .s_axi_wready (axi4_wready),
        .s_axi_bid (axi4_bid),
        .s_axi_bresp (axi4_bresp),
        .s_axi_bvalid (axi4_bvalid),
        .s_axi_bready (axi4_bready),
        .s_axi_arid (axi4_arid),
        .s_axi_araddr (axi4_araddr),
        .s_axi_arlen (axi4_arlen),
        .s_axi_arsize (axi4_arsize),
        .s_axi_arburst (axi4_arburst),
        .s_axi_arlock (axi4_arlock),
        .s_axi_arcache (axi4_arcache),
        .s_axi_arprot (axi4_arprot),
        .s_axi_arqos (axi4_arqos),
        .s_axi_arregion (axi4_arregion),
        .s_axi_arvalid (axi4_arvalid),
        .s_axi_arready (axi4_arready),
        .s_axi_rid (axi4_rid),
        .s_axi_rdata (axi4_rdata),
        .s_axi_rresp (axi4_rresp),
        .s_axi_rlast (axi4_rlast),
        .s_axi_rvalid (axi4_rvalid),
        .s_axi_rready (axi4_rready)
    );
    axil_master_ip u_axil_master (
        .clk (clk),
        .rst_n (rst_n),
        .m_axi_awaddr (axil_awaddr),
        .m_axi_awprot (axil_awprot),
        .m_axi_awvalid (axil_awvalid),
        .m_axi_awready (axil_awready),
        .m_axi_wdata (axil_wdata),
        .m_axi_wstrb (axil_wstrb),
        .m_axi_wvalid (axil_wvalid),
        .m_axi_wready (axil_wready),
        .m_axi_bresp (axil_bresp),
        .m_axi_bvalid (axil_bvalid),
        .m_axi_bready (axil_bready),
        .m_axi_araddr (axil_araddr),
        .m_axi_arprot (axil_arprot),
        .m_axi_arvalid (axil_arvalid),
        .m_axi_arready (axil_arready),
        .m_axi_rdata (axil_rdata),
        .m_axi_rresp (axil_rresp),
        .m_axi_rvalid (axil_rvalid),
        .m_axi_rready (axil_rready)
    );
    axil_slave_ip u_axil_slave (
        .clk (clk),
        .rst_n (rst_n),
        .s_axi_awaddr (axil_awaddr),
        .s_axi_awprot (axil_awprot),
        .s_axi_awvalid (axil_awvalid),
        .s_axi_awready (axil_awready),
        .s_axi_wdata (axil_wdata),
        .s_axi_wstrb (axil_wstrb),
        .s_axi_wvalid (axil_wvalid),
        .s_axi_wready (axil_wready),
        .s_axi_bresp (axil_bresp),
        .s_axi_bvalid (axil_bvalid),
        .s_axi_bready (axil_bready),
        .s_axi_araddr (axil_araddr),
        .s_axi_arprot (axil_arprot),
        .s_axi_arvalid (axil_arvalid),
        .s_axi_arready (axil_arready),
        .s_axi_rdata (axil_rdata),
        .s_axi_rresp (axil_rresp),
        .s_axi_rvalid (axil_rvalid),
        .s_axi_rready (axil_rready)
    );
    ahb_master_ip u_ahb_master (
        .clk (clk),
        .rst_n (rst_n),
        .m_ahb_haddr (ahb_haddr),
        .m_ahb_htrans (ahb_htrans),
        .m_ahb_hwrite (ahb_hwrite),
        .m_ahb_hsize (ahb_hsize),
        .m_ahb_hburst (ahb_hburst),
        .m_ahb_hprot (ahb_hprot),
        .m_ahb_hmastlock (ahb_hmastlock),
        .m_ahb_hwdata (ahb_hwdata),
        .m_ahb_hrdata (ahb_hrdata),
        .m_ahb_hready (ahb_hready),
        .m_ahb_hresp (ahb_hresp)
    );
    ahb_slave_ip u_ahb_slave (
        .clk (clk),
        .rst_n (rst_n),
        .s_ahb_haddr (ahb_haddr),
        .s_ahb_htrans (ahb_htrans),
        .s_ahb_hwrite (ahb_hwrite),
        .s_ahb_hsize (ahb_hsize),
        .s_ahb_hburst (ahb_hburst),
        .s_ahb_hprot (ahb_hprot),
        .s_ahb_hmastlock (ahb_hmastlock),
        .s_ahb_hwdata (ahb_hwdata),
        .s_ahb_hrdata (ahb_hrdata),
        .s_ahb_hready (ahb_hready),
        .s_ahb_hresp (ahb_hresp)
    );
    apb_master_ip u_apb_master (
        .clk (clk),
        .rst_n (rst_n),
        .m_apb_psel (apb_psel),
        .m_apb_penable (apb_penable),
        .m_apb_pwrite (apb_pwrite),
        .m_apb_paddr (apb_paddr),
        .m_apb_pwdata (apb_pwdata),
        .m_apb_pstrb (apb_pstrb),
        .m_apb_pprot (apb_pprot),
        .m_apb_prdata (apb_prdata),
        .m_apb_pready (apb_pready),
        .m_apb_pslverr (apb_pslverr)
    );
    apb_slave_ip u_apb_slave (
        .clk (clk),
        .rst_n (rst_n),
        .s_apb_psel (apb_psel),
        .s_apb_penable (apb_penable),
        .s_apb_pwrite (apb_pwrite),
        .s_apb_paddr (apb_paddr),
        .s_apb_pwdata (apb_pwdata),
        .s_apb_pstrb (apb_pstrb),
        .s_apb_pprot (apb_pprot),
        .s_apb_prdata (apb_prdata),
        .s_apb_pready (apb_pready),
        .s_apb_pslverr (apb_pslverr)
    );
endmodule
