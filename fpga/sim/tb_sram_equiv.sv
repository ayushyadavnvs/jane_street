`timescale 1ns / 1ps
// The FPGA model of the SRAM macro (fpga/rtl/fpga_sram_256x16.v) against IHP's behavioural core
// (macros/.../RM_IHPSG13_1P_core_behavioral_bm_bist.v, the model every chip testbench uses):
// the same random clock-by-clock stimulus into both, A_DOUT compared after every edge.
// The stimulus covers what the macro's contract allows and the chip can do: the memory enable on
// and off, reads, writes with A_REN = 0, idle clocks (neither enable), whole-byte masks (0xFF00,
// 0x00FF, 0xFFFF, 0x0000), back-to-back reads and writes of the same address. Every word is
// written first, so neither model holds an unknown word.
module tb_sram_equiv;
  logic clk = 0;
  always #5 clk = ~clk;

  logic        men, wen, ren;
  logic [7:0]  addr;
  logic [15:0] din, bm;
  wire  [15:0] dout_ref, dout_fpga;

  SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(8)) u_ref (
      .A_ADDR(addr), .A_DIN(din), .A_BM(bm), .A_MEN(men), .A_WEN(wen), .A_REN(ren), .A_CLK(clk),
      .A_DLY(1'b1), .A_DOUT(dout_ref), .A_BIST_EN(1'b0), .A_BIST_ADDR(8'h00),
      .A_BIST_DIN(16'h0000), .A_BIST_BM(16'h0000), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
      .A_BIST_REN(1'b0), .A_BIST_CLK(1'b0));

  RM_IHPSG13_1P_256x16_c2_bm_bist u_fpga (
      .A_CLK(clk), .A_MEN(men), .A_WEN(wen), .A_REN(ren), .A_ADDR(addr), .A_DIN(din),
      .A_DLY(1'b1), .A_DOUT(dout_fpga), .A_BM(bm), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0),
      .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0), .A_BIST_ADDR(8'h00),
      .A_BIST_DIN(16'h0000), .A_BIST_BM(16'h0000));

  int errors = 0, reads = 0, writes = 0, holds = 0;
  int seed = 1;
  function automatic logic [15:0] mask(input int k);
    case (k)
      0: return 16'hFF00;
      1: return 16'h00FF;
      2: return 16'hFFFF;
      default: return 16'h0000;
    endcase
  endfunction

  initial begin
    if ($value$plusargs("seed=%d", seed)) ;
    void'($urandom(seed));
    men = 1; wen = 0; ren = 0; addr = 0; din = 0; bm = 16'hFFFF;
    // fill both memories, then read one word so both outputs are known
    for (int a = 0; a < 256; a++) begin
      @(negedge clk);
      wen = 1; ren = 0; addr = 8'(a); din = 16'($urandom); bm = 16'hFFFF;
    end
    @(negedge clk);
    wen = 0; ren = 1; addr = 0;
    @(negedge clk);
    for (int i = 0; i < 200000; i++) begin
      // compare what the last edge produced
      if (dout_ref !== dout_fpga) begin
        errors++;
        if (errors < 10)
          $display("  FAIL: clock %0d: IHP model %h, FPGA model %h", i, dout_ref, dout_fpga);
      end
      // the next clock's inputs
      men  = ($urandom % 8) != 0;
      wen  = ($urandom % 3) == 0;
      ren  = wen ? 1'b0 : (($urandom % 4) != 0);
      addr = ($urandom % 4 == 0) ? addr : 8'($urandom % 16);  // a small range: many collisions
      din  = 16'($urandom);
      bm   = mask($urandom % 4);
      if (men && wen) writes++;
      else if (men && ren) reads++;
      else holds++;
      @(negedge clk);
    end
    $display("SRAM model equivalence: %0d reads, %0d writes, %0d holding clocks, %0d mismatches",
             reads, writes, holds, errors);
    if (errors == 0) $display("PASS");
    else $display("FAIL");
    $finish;
  end
endmodule
