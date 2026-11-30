// Lint-only stand-ins for what Vivado generates (the block design's wrapper) and provides
// (IOBUF), so `make -C fpga lint` can check the board tops with Verilator. Not for synthesis.
/* verilator lint_off UNDRIVEN */
/* verilator lint_off UNUSEDSIGNAL */
(* blackbox *)
module pbe_bd_wrapper (
    input wire sys_clk, output wire clk60, output wire resetn, input wire irq,
    output wire [31:0] M_AXI_awaddr, output wire [2:0] M_AXI_awprot, output wire M_AXI_awvalid,
    input  wire M_AXI_awready, output wire [31:0] M_AXI_wdata, output wire [3:0] M_AXI_wstrb,
    output wire M_AXI_wvalid, input wire M_AXI_wready, input wire [1:0] M_AXI_bresp,
    input  wire M_AXI_bvalid, output wire M_AXI_bready, output wire [31:0] M_AXI_araddr,
    output wire [2:0] M_AXI_arprot, output wire M_AXI_arvalid, input wire M_AXI_arready,
    input  wire [31:0] M_AXI_rdata, input wire [1:0] M_AXI_rresp, input wire M_AXI_rvalid,
    output wire M_AXI_rready,
    inout wire [14:0] DDR_addr, inout wire [2:0] DDR_ba, inout wire DDR_cas_n, inout wire DDR_ck_n,
    inout wire DDR_ck_p, inout wire DDR_cke, inout wire DDR_cs_n, inout wire [3:0] DDR_dm,
    inout wire [31:0] DDR_dq, inout wire [3:0] DDR_dqs_n, inout wire [3:0] DDR_dqs_p,
    inout wire DDR_odt, inout wire DDR_ras_n, inout wire DDR_reset_n, inout wire DDR_we_n,
    inout wire FIXED_IO_ddr_vrn, inout wire FIXED_IO_ddr_vrp, inout wire [53:0] FIXED_IO_mio,
    inout wire FIXED_IO_ps_clk, inout wire FIXED_IO_ps_porb, inout wire FIXED_IO_ps_srstb
);
endmodule
// Xilinx's IOBUF, for lint only
module IOBUF (inout wire IO, input wire I, output wire O, input wire T);
  assign IO = T ? 1'bz : I;
  assign O = IO;
endmodule
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNDRIVEN */
