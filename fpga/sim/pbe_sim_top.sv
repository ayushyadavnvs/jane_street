`timescale 1ps / 1ps
// Simulation top of the FPGA prototype (D120): what the board's fabric holds (pbe_fpga_core:
// pbe_axi_host and the chip, with the FPGA model of the SRAM macro), an AXI4-Lite master that
// Python drives one access at a time (axil_master_bfm), and the outside world of the protocol
// pins: pull resistors, a loopback wire, pins Python can drive, and tb_usb's USB host model.
// The clock (60 MHz) and the processor system's reset are made here, so Python never waits
// on single clock edges. Used by host/pbe/backends/sim.py and host/tests (cocotb).
module pbe_sim_top (
    // Python's register-access port
    input  logic        cmd_go,
    input  logic        cmd_we,
    input  logic [7:0]  cmd_addr,
    input  logic [31:0] cmd_wdata,
    output logic        cmd_done,
    output logic [31:0] rsp_data,
    output logic        irq,
    // the pins' surroundings
    input  logic [7:0]  pull,       // 1: pull-up, 0: pull-down (an undriven pin's level)
    input  logic [7:0]  ext_drive,  // Python drives pin i to ext_val[i]
    input  logic [7:0]  ext_val,
    input  logic        loop01,     // a wire from pin 0 to pin 1 (UART loopback)
    input  logic [31:0] jumpers,    // per pin i, bits 4i+3..4i: [3] = 1: a wire from pin [2:0] to pin i
    input  logic        can_and,    // a CAN bus: pins 1 and 5 (RXD) = pin 0 AND pin 4 (TXD)
    input  logic        usb_start,  // start tb_usb's host model on pins 0 (D-) and 1 (D+)
    input  logic [5:0]  ext_ui,     // an external host's pins (CTRL.EXT_HOST): the RP2350 code
    output logic        usb_done,
    output int          usb_errors,
    output int          usb_stage,
    output logic [7:0]  bus,        // the pins' levels
    output logic [7:0]  uo_out,
    output logic        host_cs_n,  // the host port's CS_n, as the chip sees it
    output logic        clk,
    output logic        resetn
);
  localparam int HALF_PS = 8333;  // 60 MHz (16.666 ns)
  initial clk = 1'b0;
  always #(HALF_PS) clk = ~clk;
  initial begin
    resetn = 1'b0;
    repeat (10) @(posedge clk);
    resetn = 1'b1;
  end

  logic [7:0]  awaddr, araddr;
  logic        awvalid, awready, wvalid, wready, bvalid, bready, arvalid, arready, rvalid, rready;
  logic [31:0] wdata, rdata;
  logic [3:0]  wstrb;
  logic [1:0]  bresp, rresp;

  axil_master_bfm u_bfm (
      .clk, .resetn, .cmd_go, .cmd_we, .cmd_addr, .cmd_wdata, .cmd_done, .rsp_data,
      .m_awaddr(awaddr), .m_awvalid(awvalid), .m_awready(awready), .m_wdata(wdata),
      .m_wstrb(wstrb), .m_wvalid(wvalid), .m_wready(wready), .m_bresp(bresp), .m_bvalid(bvalid),
      .m_bready(bready), .m_araddr(araddr), .m_arvalid(arvalid), .m_arready(arready),
      .m_rdata(rdata), .m_rresp(rresp), .m_rvalid(rvalid), .m_rready(rready));

  logic [7:0] uio_out, uio_oe;
  logic [5:0] host_ui;
  logic       chip_rst_n;
  assign host_cs_n = host_ui[1];

  pbe_fpga_core u_core (
      .clk, .resetn,
      .s_axi_awaddr(awaddr), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
      .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
      .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
      .s_axi_araddr(araddr), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
      .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
      .irq, .ui_spare(2'b00), .uo_out, .uio_in(bus), .uio_out, .uio_oe, .ext_ui, .host_ui,
      .chip_rst_n);

  // the USB host model drives pins 0 and 1 while it sends
  logic [7:0] usb_drive, usb_val;
  usb_host_bench u_usb (
      .clk, .bus, .uio_oe, .start(usb_start), .ext_drive(usb_drive), .ext_val(usb_val),
      .done(usb_done), .errors_out(usb_errors), .stage(usb_stage));

  // pin resolution: the chip, else an external driver (wired-AND: any driver low wins over a
  // released pin), else a wire from another pin, else the pull. The wires and the CAN bus
  // read the driven levels (lvl), so a pin is never computed from itself.
  wire [7:0] drv = ext_drive | usb_drive;
  wire [7:0] val = ~((ext_drive & ~ext_val) | (usb_drive & ~usb_val));
  logic [7:0] lvl;  // what drives each pin from the chip or a driver, else its pull
  always_comb begin
    for (int i = 0; i < 8; i++)
      lvl[i] = uio_oe[i] ? uio_out[i] : drv[i] ? val[i] : pull[i];
  end
  always_comb begin
    for (int i = 0; i < 8; i++) begin
      if (uio_oe[i]) bus[i] = uio_out[i];
      else if (drv[i]) bus[i] = val[i];
      else if (i == 1 && loop01) bus[i] = lvl[0];
      else if (can_and && (i == 1 || i == 5)) bus[i] = lvl[0] & lvl[4];
      else if (jumpers[4*i+3]) bus[i] = lvl[jumpers[4*i +: 3]];
      else bus[i] = pull[i];
    end
  end
endmodule
