// The board-independent part of the FPGA prototype (D117): the chip, unchanged
// (tt_um_ayushyadavnvs_pbe from src/), its host port driven by pbe_axi_host, and the reset.
// The board tops (fpga/boards/*/pbe_top_*.sv) add the processor system (block design) and the
// I/O buffers; the simulation top (fpga/sim/pbe_sim_top.sv) adds pull-ups and device models.
//
// Clock: one 60 MHz clock for everything (the AXI port, pbe_axi_host, the chip).
// Reset: `resetn` (the processor system's, already synchronous to clk) and pbe_axi_host's
// CHIP_RESET bit. The chip's rst_n is asserted at once and released two clocks after both are
// high (a reset synchronizer: the chip's reset is asynchronous, its release must not be).
// ena = 1. ui_in[7:6], which the chip does not use, come from the board (ui_spare).
// Host port: pbe_axi_host's sequencer, or (CTRL.EXT_HOST, D127) the board pins ext_ui, so an
// external microcontroller can drive the chip as the demo board's RP2350 would.
`default_nettype none
module pbe_fpga_core #(
    parameter int CLK_HZ = 60_000_000
) (
    input  wire logic        clk,
    input  wire logic        resetn,
    // AXI4-Lite slave (pbe_axi_host)
    input  wire logic [7:0]  s_axi_awaddr,
    input  wire logic        s_axi_awvalid,
    output logic        s_axi_awready,
    input  wire logic [31:0] s_axi_wdata,
    input  wire logic [3:0]  s_axi_wstrb,
    input  wire logic        s_axi_wvalid,
    output logic        s_axi_wready,
    output logic [1:0]  s_axi_bresp,
    output logic        s_axi_bvalid,
    input  wire logic        s_axi_bready,
    input  wire logic [7:0]  s_axi_araddr,
    input  wire logic        s_axi_arvalid,
    output logic        s_axi_arready,
    output logic [31:0] s_axi_rdata,
    output logic [1:0]  s_axi_rresp,
    output logic        s_axi_rvalid,
    input  wire logic        s_axi_rready,
    output logic        irq,
    // the chip's pins
    input  wire logic [1:0]  ui_spare,   // ui_in[7:6]
    output logic [7:0]  uo_out,
    input  wire logic [7:0]  uio_in,
    output logic [7:0]  uio_out,
    output logic [7:0]  uio_oe,
    input  wire logic [5:0]  ext_ui,     // an external host's {D3, D2, D1, MOSI/D0, CS_n, SCK}
    output logic [5:0]  host_ui,    // ui_in[5:0] as the chip sees them (for a debug Pmod)
    output logic        chip_rst_n
);
  logic chip_rst_req_n;
  logic ext_host;
  logic [5:0] axi_ui;

  pbe_axi_host #(.CLK_HZ(CLK_HZ)) u_host (
      .clk, .resetn,
      .s_axi_awaddr, .s_axi_awvalid, .s_axi_awready, .s_axi_wdata, .s_axi_wstrb, .s_axi_wvalid,
      .s_axi_wready, .s_axi_bresp, .s_axi_bvalid, .s_axi_bready, .s_axi_araddr, .s_axi_arvalid,
      .s_axi_arready, .s_axi_rdata, .s_axi_rresp, .s_axi_rvalid, .s_axi_rready, .irq,
      .chip_rst_n(chip_rst_req_n), .ext_host, .host_ui(axi_ui), .uo_out, .uio_in, .uio_oe);
  assign host_ui = ext_host ? ext_ui : axi_ui;

  // reset synchronizer: asserted asynchronously, released on clk
  logic [1:0] rst_sync;
  wire        rst_async_n = resetn && chip_rst_req_n;
  always_ff @(posedge clk or negedge rst_async_n) begin
    if (!rst_async_n) rst_sync <= 2'b00;
    else rst_sync <= {rst_sync[0], 1'b1};
  end
  assign chip_rst_n = rst_sync[1];

  tt_um_ayushyadavnvs_pbe u_chip (
      .ui_in  ({ui_spare, host_ui}),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (1'b1),
      .clk    (clk),
      .rst_n  (chip_rst_n)
  );
endmodule
`default_nettype wire
