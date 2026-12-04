module cpu #(
    parameter int ADDR_W = 40,
    parameter int DATA_W = 128
) (
    input  logic              clk,
    input  logic              rst_n,
    output logic [ADDR_W-1:0] m_awaddr,
    output logic              m_awvalid,
    input  logic              m_awready,
    output logic [DATA_W-1:0] m_wdata,
    input  logic [1:0]        irq_i,
    output logic [23:0]       cfg_o
);
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            m_awaddr  <= '0;
            m_awvalid <= 1'b0;
            m_wdata   <= '0;
            cfg_o     <= '0;
        end else begin
            m_awaddr  <= m_awaddr + 1'b1;
            m_awvalid <= m_awready | irq_i[0];
            m_wdata   <= {m_wdata[DATA_W-2:0], irq_i[1]};
            cfg_o     <= cfg_o + 1'b1;
        end
    end
endmodule
