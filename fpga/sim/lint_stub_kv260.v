// Lint-only stand-ins for what Vivado generates (the block design's wrapper) and provides
// (IOBUF), so `make -C fpga lint` can check the board tops with Verilator. Not for synthesis.
/* verilator lint_off UNDRIVEN */
/* verilator lint_off UNUSEDSIGNAL */
(* blackbox *)
module pbe_bd_wrapper (
    output wire clk60, output wire resetn, input wire irq,
    output wire [31:0] M_AXI_awaddr, output wire [2:0] M_AXI_awprot, output wire M_AXI_awvalid,
    input  wire M_AXI_awready, output wire [31:0] M_AXI_wdata, output wire [3:0] M_AXI_wstrb,
    output wire M_AXI_wvalid, input wire M_AXI_wready, input wire [1:0] M_AXI_bresp,
    input  wire M_AXI_bvalid, output wire M_AXI_bready, output wire [31:0] M_AXI_araddr,
    output wire [2:0] M_AXI_arprot, output wire M_AXI_arvalid, input wire M_AXI_arready,
    input  wire [31:0] M_AXI_rdata, input wire [1:0] M_AXI_rresp, input wire M_AXI_rvalid,
    output wire M_AXI_rready
);
endmodule
// Xilinx's IOBUF, for lint only
module IOBUF (inout wire IO, input wire I, output wire O, input wire T);
  assign IO = T ? 1'bz : I;
  assign O = IO;
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNDRIVEN */
