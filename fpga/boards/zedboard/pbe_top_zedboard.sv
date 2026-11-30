// Top level for the ZedBoard (Zynq-7020) (D117, D125): the block design (fpga/vivado/bd.tcl:
// the Zynq-7000 PS, a 60 MHz clock from the board's 100 MHz oscillator GCLK through an MMCM,
// the reset, an AXI SmartConnect to M_AXI_GP0 at 0x43C0_0000) and pbe_fpga_core.
// The four PL Pmods (JE is wired to the PS's MIO, not to the fabric):
//   JA: uio[7:0], the protocol pins (tristate: driven while uio_oe)
//   JB: uo_out[7:0], the chip's outputs (MISO/Q0, IRQ/Q1, running/Q2-Q3, RX data, TX full)
//   JC: the host port as pbe_axi_host drives it, for a logic analyser: SCK, CS_n, MOSI/D0,
//       D1, D2, D3, the chip's rst_n, 0 (MISO/Q0..Q3 are on JB)
//   JD: an external host (D127, pbe_axi_host CTRL.EXT_HOST): JD1 SCK, JD2 CS_n (pulled up),
//       JD3 MOSI/D0, JD4 D1, JD7 D2, JD8 D3; JD9, JD10 = ui_in[6], ui_in[7] (unused by the
//       chip). With JB (MISO/Q0..Q3, IRQ, flow-control pins) a Raspberry Pi Pico running
//       host/micropython/pbe_tt.py drives the chip as the demo board's RP2350 will.
// LD0-LD7 show uo_out. Pin map: fpga/boards/zedboard/pbe_zedboard.xdc and fpga/README.md.
`default_nettype none
module pbe_top_zedboard (
    input  wire        sys_clk,   // GCLK, 100 MHz (Y9)
    inout  wire [7:0]  ja,        // uio[7:0]
    output wire [7:0]  jb,        // uo_out[7:0]
    output wire [7:0]  jc,        // host port monitor
    input  wire [7:0]  jd,        // external host, ui_in[7:6]
    output wire [7:0]  led,       // uo_out[7:0]
    // the PS's fixed pins (DDR and MIO), passed through to the block design
    inout  wire [14:0] DDR_addr,
    inout  wire [2:0]  DDR_ba,
    inout  wire        DDR_cas_n,
    inout  wire        DDR_ck_n,
    inout  wire        DDR_ck_p,
    inout  wire        DDR_cke,
    inout  wire        DDR_cs_n,
    inout  wire [3:0]  DDR_dm,
    inout  wire [31:0] DDR_dq,
    inout  wire [3:0]  DDR_dqs_n,
    inout  wire [3:0]  DDR_dqs_p,
    inout  wire        DDR_odt,
    inout  wire        DDR_ras_n,
    inout  wire        DDR_reset_n,
    inout  wire        DDR_we_n,
    inout  wire        FIXED_IO_ddr_vrn,
    inout  wire        FIXED_IO_ddr_vrp,
    inout  wire [53:0] FIXED_IO_mio,
    inout  wire        FIXED_IO_ps_clk,
    inout  wire        FIXED_IO_ps_porb,
    inout  wire        FIXED_IO_ps_srstb
);
  wire        clk, resetn, irq;
  wire [31:0] awaddr, wdata, araddr, rdata;
  wire [2:0]  awprot, arprot;
  wire [3:0]  wstrb;
  wire [1:0]  bresp, rresp;
  wire        awvalid, awready, wvalid, wready, bvalid, bready, arvalid, arready, rvalid, rready;

  pbe_bd_wrapper u_bd (
      .sys_clk(sys_clk), .clk60(clk), .resetn(resetn), .irq(irq),
      .M_AXI_awaddr(awaddr), .M_AXI_awprot(awprot), .M_AXI_awvalid(awvalid), .M_AXI_awready(awready),
      .M_AXI_wdata(wdata), .M_AXI_wstrb(wstrb), .M_AXI_wvalid(wvalid), .M_AXI_wready(wready),
      .M_AXI_bresp(bresp), .M_AXI_bvalid(bvalid), .M_AXI_bready(bready),
      .M_AXI_araddr(araddr), .M_AXI_arprot(arprot), .M_AXI_arvalid(arvalid), .M_AXI_arready(arready),
      .M_AXI_rdata(rdata), .M_AXI_rresp(rresp), .M_AXI_rvalid(rvalid), .M_AXI_rready(rready),
      .DDR_addr, .DDR_ba, .DDR_cas_n, .DDR_ck_n, .DDR_ck_p, .DDR_cke, .DDR_cs_n, .DDR_dm, .DDR_dq,
      .DDR_dqs_n, .DDR_dqs_p, .DDR_odt, .DDR_ras_n, .DDR_reset_n, .DDR_we_n,
      .FIXED_IO_ddr_vrn, .FIXED_IO_ddr_vrp, .FIXED_IO_mio, .FIXED_IO_ps_clk, .FIXED_IO_ps_porb,
      .FIXED_IO_ps_srstb);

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
      .irq, .ui_spare(jd[7:6]), .uo_out, .uio_in, .uio_out, .uio_oe, .ext_ui(jd[5:0]), .host_ui,
      .chip_rst_n);

  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : g_uio
      IOBUF u_buf (.IO(ja[i]), .I(uio_out[i]), .O(uio_in[i]), .T(!uio_oe[i]));
    end
  endgenerate

  assign jb  = uo_out;
  assign led = uo_out;
  assign jc  = {1'b0, chip_rst_n, host_ui[5:3], host_ui[2], host_ui[1], host_ui[0]};

  wire _unused = &{1'b0, awaddr[31:8], araddr[31:8], awprot, arprot};
endmodule
`default_nettype wire
