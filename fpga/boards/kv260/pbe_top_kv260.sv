// Top level for the Kria KV260 (D117, D125): the block design (fpga/vivado/bd.tcl: the
// Zynq UltraScale+ PS, a 60 MHz clock from pl_clk0 through an MMCM, the reset, an AXI
// SmartConnect to M_AXI_HPM0_LPD at 0x8000_0000) and pbe_fpga_core. The board's one Pmod
// (J2, 8 I/O) carries the protocol pins uio[7:0]; the chip's other pins stay inside.
// Pin map: fpga/boards/kv260/pbe_kv260.xdc and fpga/README.md.
`default_nettype none
module pbe_top_kv260 (
    inout wire [7:0] pmod   // uio[7:0]
);
  wire        clk, resetn, irq;
  wire [31:0] awaddr, wdata, araddr, rdata;
  wire [2:0]  awprot, arprot;
  wire [3:0]  wstrb;
  wire [1:0]  bresp, rresp;
  wire        awvalid, awready, wvalid, wready, bvalid, bready, arvalid, arready, rvalid, rready;

  pbe_bd_wrapper u_bd (
      .clk60(clk), .resetn(resetn), .irq(irq),
      .M_AXI_awaddr(awaddr), .M_AXI_awprot(awprot), .M_AXI_awvalid(awvalid), .M_AXI_awready(awready),
      .M_AXI_wdata(wdata), .M_AXI_wstrb(wstrb), .M_AXI_wvalid(wvalid), .M_AXI_wready(wready),
      .M_AXI_bresp(bresp), .M_AXI_bvalid(bvalid), .M_AXI_bready(bready),
      .M_AXI_araddr(araddr), .M_AXI_arprot(arprot), .M_AXI_arvalid(arvalid), .M_AXI_arready(arready),
      .M_AXI_rdata(rdata), .M_AXI_rresp(rresp), .M_AXI_rvalid(rvalid), .M_AXI_rready(rready));

  wire [7:0] uio_in, uio_out, uio_oe, uo_out;
  wire [5:0] host_ui;
  wire       chip_rst_n;

  pbe_fpga_core u_core (
      .clk, .resetn,
      .s_axi_awaddr(awaddr[7:0]), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
      .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
      .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
      .s_axi_araddr(araddr[7:0]), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
      .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
      .irq, .ui_spare(2'b00), .uo_out, .uio_in, .uio_out, .uio_oe,
      .ext_ui(6'b000010), .host_ui, .chip_rst_n);  // no pins for an external host on the KV260

  // the protocol pins: driven while uio_oe, read always (the chip synchronizes them)
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : g_uio
      IOBUF u_buf (.IO(pmod[i]), .I(uio_out[i]), .O(uio_in[i]), .T(!uio_oe[i]));
    end
  endgenerate

  wire _unused = &{1'b0, awaddr[31:8], araddr[31:8], awprot, arprot, uo_out, host_ui, chip_rst_n};
endmodule
`default_nettype wire
