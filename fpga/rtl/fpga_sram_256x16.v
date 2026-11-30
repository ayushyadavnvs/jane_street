// FPGA model of the IHP SRAM macro RM_IHPSG13_1P_256x16_c2_bm_bist (D118).
//
// Same module name and ports as the macro (macros/RM_IHPSG13_1P_256x16_c2_bm_bist), so the
// FPGA build compiles src/pbe_pmem_sram.sv unchanged and runs the same RTL as the ASIC. It
// replaces both the black box (src/sram_bb.v) and IHP's behavioural model; never compile it
// together with either.
//
// Timing, as IHP's behavioural core (RM_IHPSG13_1P_core_behavioral_bm_bist.v):
//   - everything happens at the rising edge of A_CLK, and only while A_MEN = 1;
//   - a read (A_REN = 1, A_WEN = 0) puts the word at A_ADDR on A_DOUT after that edge
//     (synchronous read, one clock of latency, no output register after it);
//   - A_DOUT keeps its value in every clock that does not read (the memory disabled, or
//     neither enable, or a write with A_REN = 0: the case the chip uses, REN = !WEN).
// In Xilinx terms this is a single-port block RAM in NO_CHANGE mode with byte write enables
// (UG901's "byte-wide write enable, no change" template): the output latch holds during a
// write. Yosys' synth_xilinx and Vivado both map it to one RAMB18 (256 x 16 is a fraction of
// one).
//
// Differences from the macro, both outside what the chip does (checked in simulation by the
// assertions below and by fpga/sim/tb_sram_equiv.sv against IHP's model):
//   - A_BM is a bit mask in the macro; here it must be whole bytes (0x00 or 0xFF in each
//     half). The chip writes one byte at a time: 0xFF00 or 0x00FF (pbe_pmem_sram).
//   - A write with A_REN = 1 (write-through in the macro) does not update A_DOUT here. The chip
//     ties A_REN = !A_WEN, so it never does this.
//   - The BIST port is ignored (the chip ties it off: A_BIST_EN = 0). A_DLY is not used.
//   - Initial contents are 0 on the FPGA (IHP's model starts unknown, the real macro random).
`default_nettype none
module RM_IHPSG13_1P_256x16_c2_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [7:0]  A_ADDR,
    input  wire [15:0] A_DIN,
    input  wire        A_DLY,
    output reg  [15:0] A_DOUT,
    input  wire [15:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [7:0]  A_BIST_ADDR,
    input  wire [15:0] A_BIST_DIN,
    input  wire [15:0] A_BIST_BM
);
  (* ram_style = "block" *) reg [15:0] mem [0:255];

  wire [1:0] we = {A_WEN & A_BM[15], A_WEN & A_BM[7]};  // byte enables (whole-byte masks)

  integer i;
  initial begin
    for (i = 0; i < 256; i = i + 1) mem[i] = 16'h0000;
    A_DOUT = 16'h0000;
  end

  always @(posedge A_CLK) begin
    if (A_MEN && (A_WEN || A_REN)) begin
      if (A_WEN) begin
        if (we[1]) mem[A_ADDR][15:8] <= A_DIN[15:8];
        if (we[0]) mem[A_ADDR][7:0]  <= A_DIN[7:0];
      end else begin
        A_DOUT <= mem[A_ADDR];
      end
    end
  end

`ifndef SYNTHESIS
  // The uses this model does not cover: fail loudly in simulation.
  always @(posedge A_CLK) begin
    if (A_MEN === 1'b1 && A_WEN === 1'b1) begin
      if (A_REN !== 1'b0)
        $fatal(1, "%m ERROR: write with A_REN = 1 (write-through) is not modelled at %0t", $time);
      if ((A_BM[15:8] != 8'h00 && A_BM[15:8] != 8'hFF) || (A_BM[7:0] != 8'h00 && A_BM[7:0] != 8'hFF))
        $fatal(1, "%m ERROR: A_BM = %h is not whole bytes at %0t", A_BM, $time);
    end
    if (A_BIST_EN !== 1'b0) $fatal(1, "%m ERROR: the BIST port is not modelled (A_BIST_EN = %b)", A_BIST_EN);
  end
`endif

  wire _unused = &{1'b0, A_DLY, A_BM[14:8], A_BM[6:0], A_BIST_CLK, A_BIST_EN, A_BIST_MEN,
                   A_BIST_WEN, A_BIST_REN, A_BIST_ADDR, A_BIST_DIN, A_BIST_BM};
endmodule
`default_nettype wire
