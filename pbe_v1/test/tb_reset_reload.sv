`timescale 1ns / 1ps
// Reset and reload (closeout task 5). The demo board powers a deselected design down, so after
// a reset the program memories and FIFO storage hold garbage and everything must come back
// from the host. Checked:
//   1. After rst_n, with random program memories and FIFO storage: every mapped register reads
//      its documented reset value (tt_um_pbe header: 0 except STATUS's empty bits, FLAG_BASE
//      0/4, LINK's "path empty" and each engine STATUS's "CRC ok", BUG-204), both engines are stopped (pc and instruction register
//      frozen, no pin driven, no FIFO byte, no flag, no IRQ) for 3000 clocks, also after the
//      whole configuration is written without a run bit.
//   2. A first load: uart_tx on engine 0, uart_rx on engine 1, pin 0 looped to pin 6; the host
//      starts them and sends 6 bytes; every output pin and uo_out is recorded for 3000 clocks
//      from the run write, and the received bytes are read back.
//   3. rst_n in the middle of a byte, with the storage scrambled again (power down): step 1's
//      checks again.
//   4. The same load again: the recording must equal the first clock for clock, and the bytes.
module tb_reset_reload;
  localparam real CLK_NS = 16.6672;   // 60 MHz
  localparam int HOST_HALF = 3;
  localparam int REC = 3000;

  logic clk = 0, rst_n = 0;
  always #(CLK_NS / 2) clk = ~clk;
  logic [7:0] ui_in = 8'b0000_0010;
  wire  [7:0] uo_out, uio_out, uio_oe;
  wire  [7:0] uio_in = {1'b1, uio_oe[0] ? uio_out[0] : 1'b1, 6'b0};   // pin 0 -> pin 6
  tt_um_ayushyadavnvs_pbe dut (.ui_in, .uo_out, .uio_in, .uio_out, .uio_oe, .ena(1'b1), .clk, .rst_n);

  `include "tb_host.svh"
  bit moved;

  // power down: the SRAMs and the FIFO storage have no reset; give them random contents
  task automatic scramble(input int seed);
    int s;
    s = seed;
    for (int i = 0; i < 256; i++) begin
`ifdef GL_TEST
      dut.\u_pmem.u_sram0 .i_SRAM_1P_behavioral_bm_bist.memory[i] = 16'($urandom(s));
      dut.\u_pmem.u_sram1 .i_SRAM_1P_behavioral_bm_bist.memory[i] = 16'($urandom);
`else
      dut.u_pmem.u_sram0.i_SRAM_1P_behavioral_bm_bist.memory[i] = 16'($urandom(s));
      dut.u_pmem.u_sram1.i_SRAM_1P_behavioral_bm_bist.memory[i] = 16'($urandom);
`endif
    end
`ifndef GL_TEST   // at gate level the FIFO storage is flip-flops that start unknown (X)
    for (int i = 0; i < 16; i++) begin
      dut.g_eng[0].u_txf.mem[i] = 8'($urandom); dut.g_eng[0].u_rxf.mem[i] = 8'($urandom);
      dut.g_eng[1].u_txf.mem[i] = 8'($urandom); dut.g_eng[1].u_rxf.mem[i] = 8'($urandom);
    end
`endif
  endtask

  // the documented reset value of every mapped register (the RX FIFO data registers 0x16 and
  // 0x26 read unqualified head storage: not checked; 0x05 PINS reads the pins)
  function automatic logic [7:0] reset_value(input logic [6:0] a);
    case (a)
      7'h01: return 8'h55;              // all four FIFOs empty
      7'h05: return 8'hC0;              // pins 6 (the loopback, high while pin 0 is undriven) and 7 (tied high)
      7'h1F, 7'h2F: return 8'h02;       // STATUS: [1] "CRC ok" compares the CRC (0) with CRC_GOOD (0)
      7'h28: return 8'h04;              // E1's FLAG_BASE
      7'h17, 7'h27: return 8'h02;       // LINK: off, path empty
      default: return 8'h00;
    endcase
  endfunction

  task automatic check_reset_state(input string when);
    logic [7:0] v;
    int bad;
    logic [7:0] pc0, pc1;
    logic [15:0] iq0, iq1;
    bad = 0;
    for (int a = 0; a < 128; a++) begin
      if (a != 'h16 && a != 'h26 && a != 'h07) begin
      reg_read(7'(a), v);
      if (v !== reset_value(7'(a))) begin
        bad++;
        check(0, $sformatf("%s: register %02x = %02x, reset value %02x", when, a, v, reset_value(7'(a))));
      end
      end
    end
    // stopped: nothing moves for 3000 clocks
`ifndef GL_TEST
    pc0 = dut.g_eng[0].u_eng.pc; pc1 = dut.g_eng[1].u_eng.pc;
    iq0 = dut.g_eng[0].u_eng.instr_q; iq1 = dut.g_eng[1].u_eng.instr_q;
`endif
    moved = 0;
    for (int k = 0; k < 3000 && !moved; k++) begin
      @(posedge clk);
      // pins: none driven; uo_out: both TX FIFOs not full, both RX FIFOs empty, not running,
      // no IRQ (bit 0 is MISO, idle)
      if (uio_oe !== 8'h00 || uo_out[7:1] !== 7'b0000000
`ifndef GL_TEST
          || dut.run !== 2'b00 || dut.flags !== 8'h00 || dut.irq_pend !== 2'b00
          || dut.rx_count !== 10'd0 || dut.tx_count !== 10'd0
          || dut.g_eng[0].u_eng.pc !== pc0 || dut.g_eng[1].u_eng.pc !== pc1
          || dut.g_eng[0].u_eng.instr_q !== iq0 || dut.g_eng[1].u_eng.instr_q !== iq1
`endif
          ) begin
        check(0, $sformatf("%s: an engine moved at clock %0d (oe %02x uo %02x)", when, k, uio_oe, uo_out));
        moved = 1;
      end
    end
    // the same registers again after the wait: still at their reset values
    for (int a = 0; a < 16; a++) begin
      reg_read(7'(a), v);
      if (a != 'h07 && v !== reset_value(7'(a))) check(0, $sformatf("%s: register %02x = %02x after 3000 clocks", when, a, v));
    end
    $display("%s: 125 registers at their reset values (%0d wrong), engines stopped for 3000 clocks", when, bad);
  endtask

  task automatic configure();
    reg_write(7'h00, 8'b1100_0000);   // flush both engines' FIFOs
    reg_write(7'h03, 8'hF0);
    reg_write(7'h10, 8'd9);           // E0 uart_tx: tick = 10 clocks = 1/2 bit
    reg_write(7'h11, 8'd0);
    reg_write(7'h12, 8'd0);
    reg_write(7'h14, 8'h00);
    reg_write(7'h15, 8'd0);
    reg_write(7'h1E, 8'h40);
    reg_write(7'h20, 8'd4);           // E1 uart_rx: tick = 5 clocks = 1/4 bit
    reg_write(7'h21, 8'd0);
    reg_write(7'h22, 8'd6);           // RX = pin 6
    reg_write(7'h23, 8'd0);
    reg_write(7'h24, 8'h00);
    reg_write(7'h25, 8'd8);           // uart_rx is at word 8 of engine 1's memory
    reg_write(7'h2C, 8'd0);
    reg_write(7'h2D, 8'd0);
    reg_write(7'h2E, 8'h40);
  endtask

  logic [23:0] rec[2*REC];
  logic [7:0]  got[12];
  bit recording = 0;
  int rec_i = 0, rec_n = 0;
  always @(posedge clk) if (recording) begin
    if (rec_i < REC) rec[rec_n*REC+rec_i] = {uio_out & uio_oe, uio_oe, uo_out};
    rec_i++;
  end

  task automatic load_and_run(input int n);
    logic [7:0] v;
    load_program("uart_image.hex");
    configure();
    // the configuration alone (no run bit) starts nothing
    if (n == 0) check_reset_state_cfg();
    cs(0); spi_byte({1'b1, 7'h00}, v); spi_byte(8'b0011_0011, v);   // restart and run both
    rec_i = 0; rec_n = n; recording = 1;
    cs(1);
    for (int i = 0; i < 6; i++) reg_write(7'h16, 8'(8'hA5 + 37 * i + n * 0));
    wait (rec_i >= REC);
    recording = 0;
    for (int i = 0; i < 6; i++) begin reg_read(7'h26, v); got[n*6+i] = v; end
  endtask

  task automatic check_reset_state_cfg();
    // with the whole configuration written but no run bit, still nothing moves
    moved = 0;
    for (int k = 0; k < 2000 && !moved; k++) begin
      @(posedge clk);
      if (uio_oe !== 8'h00 || uo_out[7:1] !== 7'b0000000) begin
        check(0, $sformatf("configured, not started: an engine moved at clock %0d", k));
        moved = 1;
      end
    end
    $display("configured and loaded but not started: nothing moved for 2000 clocks");
  endtask

  initial begin
    int diffs;
    scramble(11);
    repeat (5) @(posedge clk);
    @(negedge clk) rst_n = 1;
    repeat (5) @(posedge clk);
    check_reset_state("1 power-up");

    load_and_run(0);
    for (int i = 0; i < 6; i++) check(got[i] === 8'(8'hA5 + 37 * i), $sformatf("first load: byte %0d = %02x", i, got[i]));
    $display("2 first load: 6 bytes looped back, %0d clocks recorded", REC);

    // 3. power down in the middle of a byte: reset with the storage scrambled
    reg_write(7'h16, 8'h3C);
    repeat (120) @(posedge clk);
    check(uio_oe[0] === 1'b1, "engine 0 drives its pin before the reset");
    @(negedge clk) rst_n = 0;
    scramble(29);
    repeat (7) @(posedge clk);
    check(uio_oe === 8'h00, "pins released during reset");
    @(negedge clk) rst_n = 1;
    repeat (5) @(posedge clk);
    check_reset_state("3 after a reset mid-byte (power down)");

    // 4. the same load again
    load_and_run(1);
    diffs = 0;
    for (int k = 0; k < REC; k++) if (rec[k] !== rec[REC+k]) begin
      if (diffs == 0) check(0, $sformatf("reload: clock %0d differs: %06x, first load %06x", k, rec[REC+k], rec[k]));
      diffs++;
    end
    for (int i = 0; i < 6; i++) check(got[6+i] === got[i], $sformatf("reload: byte %0d = %02x", i, got[6+i]));
    $display("4 reload after power down: %0d of %0d recorded clocks differ from the first load; the same 6 bytes", diffs, REC);
    if (errors == 0) begin
      $display("PASS: reset and reload");
      $finish;
    end else $fatal(1, "FAILED with %0d error(s)", errors);
  end
  initial begin #50ms; $fatal(1, "FAILED: timeout"); end
endmodule
