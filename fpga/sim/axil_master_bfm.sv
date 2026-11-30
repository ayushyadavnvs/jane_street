// AXI4-Lite master for simulation: the Python side (host/pbe/backends/sim.py) puts one access
// on cmd_* and pulses cmd_go; the bus handshakes run here in Verilog, and cmd_done pulses with
// the read data in rsp_data. One Python trigger per register access instead of one per clock.
`default_nettype none
module axil_master_bfm (
    input  logic        clk,
    input  logic        resetn,
    input  logic        cmd_go,     // pulse (one clock)
    input  logic        cmd_we,
    input  logic [7:0]  cmd_addr,
    input  logic [31:0] cmd_wdata,
    output logic        cmd_done,   // pulse (one clock) when the access has finished
    output logic [31:0] rsp_data,
    output logic [7:0]  m_awaddr,
    output logic        m_awvalid,
    input  logic        m_awready,
    output logic [31:0] m_wdata,
    output logic [3:0]  m_wstrb,
    output logic        m_wvalid,
    input  logic        m_wready,
    input  logic [1:0]  m_bresp,
    input  logic        m_bvalid,
    output logic        m_bready,
    output logic [7:0]  m_araddr,
    output logic        m_arvalid,
    input  logic        m_arready,
    input  logic [31:0] m_rdata,
    input  logic [1:0]  m_rresp,
    input  logic        m_rvalid,
    output logic        m_rready
);
  assign m_wstrb  = 4'hF;
  assign m_bready = 1'b1;
  assign m_rready = 1'b1;
  wire _unused = &{1'b0, m_bresp, m_rresp};

  always_ff @(posedge clk) begin
    if (!resetn) begin
      m_awvalid <= 1'b0;
      m_wvalid  <= 1'b0;
      m_arvalid <= 1'b0;
      cmd_done  <= 1'b0;
      rsp_data  <= '0;
      m_awaddr  <= '0;
      m_araddr  <= '0;
      m_wdata   <= '0;
    end else begin
      cmd_done <= 1'b0;
      if (cmd_go) begin
        if (cmd_we) begin
          m_awaddr  <= cmd_addr;
          m_wdata   <= cmd_wdata;
          m_awvalid <= 1'b1;
          m_wvalid  <= 1'b1;
        end else begin
          m_araddr  <= cmd_addr;
          m_arvalid <= 1'b1;
        end
      end
      if (m_awvalid && m_awready) m_awvalid <= 1'b0;
      if (m_wvalid && m_wready) m_wvalid <= 1'b0;
      if (m_arvalid && m_arready) m_arvalid <= 1'b0;
      if (m_bvalid) cmd_done <= 1'b1;
      if (m_rvalid) begin
        cmd_done <= 1'b1;
        rsp_data <= m_rdata;
      end
    end
  end
endmodule
`default_nettype wire
