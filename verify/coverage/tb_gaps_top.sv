`timescale 1ns / 1ps
// Coverage closure (D145) through the chip's pins and host port: the RTL points the 40 benches
// leave unhit at the top level.
//   a. every writable register of both engines (0x10-0x4F) and PIN_OWN, FLAGS written with 0xFF,
//      read back, then 0x00 (engines stopped); this includes engine 1's LINK with its flush bit.
//   b. both engines run FLAG 0..3 SET, FLAG 0..3 CLR, PIN 0..7 DRV1 / DRV0 / REL at every
//      FLAG_BASE 0..7; physical pin 7 is seen driven high, driven low and released.
//   c. CAN (can_node.pbe on both engines, as tb_can sets them up, 1 Mbit/s): noise on both RXD
//      pins makes receiver errors until both nodes are error-passive (REC >= 128); then engine 1
//      sends a frame with its RXD held recessive (every dominant bit it sends reads back
//      recessive): bit errors to bus-off (TEC > 255), and with the bus recessive it recovers
//      (128 x 11 recessive bits: TEC and REC back to 0). Engine 1's RX records are flushed with
//      its LINK flush bit meanwhile.
//   d. one bus for both engines: arbitration between them, and frames engine 0 acknowledges.
module tb_gaps_top;
  localparam real CLK_NS = 16.6672;  // 60 MHz
  localparam int HOST_HALF = 3;
  logic clk = 0, rst_n = 0;
  always #(CLK_NS / 2) clk = ~clk;
  logic [7:0] ui_in = 8'b0000_0010;
  logic [7:0] uio_in = 8'hFF;
  wire  [7:0] uo_out, uio_out, uio_oe;
  tt_um_ayushyadavnvs_pbe dut (
      .ui_in, .uo_out, .uio_in, .uio_out, .uio_oe, .ena(1'b1), .clk, .rst_n
  );
  `include "tb_host.svh"

  // physical pin 7: driven high, driven low, released
  int p7_hi = 0, p7_lo = 0, p7_rel = 0;
  always @(posedge clk) begin
    if (uio_oe[7] && uio_out[7]) p7_hi++;
    if (uio_oe[7] && !uio_out[7]) p7_lo++;
  end
  always @(negedge uio_oe[7]) p7_rel++;

  // RXD of engine 0 (pin 1) and engine 1 (pin 3): recessive, or noise (one level per bit)
  bit noise = 0, shared = 0;
  // d: one bus, both TXD pins wired-AND, both RXD pins read it
  wire bus = !(uio_oe[0] && !uio_out[0]) && !(uio_oe[2] && !uio_out[2]);
  always @(negedge clk) if (shared) begin uio_in[1] = bus; uio_in[3] = bus; end
  always begin
    repeat (60) @(negedge clk);
    if (shared) ;
    else if (noise) begin uio_in[1] = $urandom_range(0, 3) != 0; uio_in[3] = $urandom_range(0, 3) != 0; end
    else begin uio_in[1] = 1; uio_in[3] = 1; end
  end

  task automatic read_can(input int e, output int tec, output int rec, output logic [7:0] st);
    logic [7:0] lo, r;
    reg_read(e ? 7'h45 : 7'h35, lo);
    reg_read(e ? 7'h46 : 7'h36, r);
    reg_read(e ? 7'h47 : 7'h37, st);
    tec = {st[0], lo};
    rec = r;
  endtask

  initial begin
    logic [7:0] d;
    int tec0, rec0, tec1, rec1;
    logic [7:0] st0, st1;
    bit saw_busoff;
    logic [15:0] prog[33] = '{16'hC000, 16'hC010, 16'hC020, 16'hC030, 16'hC800, 16'hC810, 16'hC820,
        16'hC830, 16'h0080, 16'h0000, 16'h0100, 16'h0480, 16'h0400, 16'h0500, 16'h0880, 16'h0800,
        16'h0900, 16'h0C80, 16'h0C00, 16'h0D00, 16'h1080, 16'h1000, 16'h1100, 16'h1480, 16'h1400,
        16'h1500, 16'h1880, 16'h1800, 16'h1900, 16'h1C80, 16'h1C00, 16'h1D00, 16'h6000};
    repeat (5) @(posedge clk);
    @(negedge clk) rst_n = 1;
    repeat (5) @(posedge clk);

    // ---- a ----
    for (int v = 0; v < 2; v++) begin
      logic [7:0] val;
      val = v ? 8'h00 : 8'hFF;
      reg_write(7'h03, val);
      reg_write(7'h04, val);
      for (int a = 7'h10; a < 7'h50; a++) reg_write(7'(a), val);
      reg_read(7'h10, d); check(d == val, $sformatf("a: CLKDIV[7:0] reads %02x after writing %02x", d, val));
      reg_read(7'h21, d); check(d == val, $sformatf("a: engine 1 CLKDIV[31:24] reads %02x", d));
      reg_read(7'h2C, d); check(d == val, $sformatf("a: engine 1 TIMEOUT[23:16] reads %02x", d));
      reg_read(7'h25, d); check(d == val, $sformatf("a: engine 1 START_PC reads %02x", d));
      reg_read(7'h28, d); check(d == (val & 8'h07), $sformatf("a: engine 1 FLAG_BASE reads %02x", d));
      reg_read(7'h27, d); check(d[0] == val[0], $sformatf("a: engine 1 LINK reads %02x", d));
    end
    reg_write(7'h00, 8'hF0);   // stop, restart and flush both engines (the walk pushed TX bytes)

    // ---- b ----
    for (int e = 0; e < 2; e++) for (int w = 0; w < 33; w++) pm_write(e, w, prog[w]);
    reg_write(7'h03, 8'h00);   // every pin belongs to engine 0
    for (int k = 0; k < 8; k++) begin
      reg_write(7'h18, 8'(k));
      reg_write(7'h28, 8'(7 - k));
      reg_write(7'h00, 8'h33);   // restart and run both
      repeat (400) @(posedge clk);
      reg_write(7'h00, 8'h00);
      if (k == 3) reg_write(7'h03, 8'hFF);   // then every pin belongs to engine 1
    end
    check(p7_hi > 0 && p7_lo > 0 && p7_rel > 0, $sformatf("b: pin 7 high %0d low %0d released %0d", p7_hi, p7_lo, p7_rel));

    // ---- c ----
    load_program("can_image.hex");
    reg_write(7'h00, 8'hF0);
    for (int e = 0; e < 2; e++) begin
      logic [6:0] b, p;
      b = e ? 7'h20 : 7'h10;
      p = e ? 7'h40 : 7'h30;
      reg_write(b + 0, 8'd59);              // 60 clocks a bit
      reg_write(b + 1, 8'd0);
      reg_write(b + 2, e ? 8'd2 : 8'd0);   // PIN_BASE
      reg_write(b + 3, 8'd1);              // JMP_PIN = RXD
      reg_write(b + 4, 8'h03);             // MSB first
      reg_write(b + 5, e ? 8'd128 : 8'd0);  // START_PC
      reg_write(b + 8, e ? 8'd4 : 8'd0);   // FLAG_BASE as after reset (E1 at flag 4)
      reg_write(b + 9, 8'h99);             // CRC-15/CAN
      reg_write(b + 10, 8'h45);
      reg_write(b + 11, 8'h8E);
      reg_write(b + 12, 8'h00);
      reg_write(b + 13, 8'h00);
      reg_write(b + 14, 8'h40 | 8'd45);
      reg_write(p + 0, 8'h2D);             // LINE
      reg_write(p + 4, 8'hF2);             // LINE2: CAN, follower, wait for bus idle, RXD = base + 1
    end
    reg_write(7'h03, 8'b0000_1100);      // pins 2, 3 belong to engine 1
    reg_write(7'h00, 8'h33);             // restart and run both
    // receiver errors from noise; the RX FIFOs are flushed now and then (nobody reads them)
    noise = 1;
    for (int i = 0; i < 300; i++) begin
      repeat (1000) @(posedge clk);
      if (i % 20 == 0) reg_write(7'h00, 8'hC3);
    end
    noise = 0;
    read_can(0, tec0, rec0, st0);
    read_can(1, tec1, rec1, st1);
    $display("  c: after noise: engine 0 TEC %0d REC %0d, engine 1 TEC %0d REC %0d", tec0, rec0, tec1, rec1);
    check(rec0 >= 128 && rec1 >= 128, "c: noise did not make both receivers error-passive");
    // engine 1 sends with its RXD recessive: bit errors to bus-off, then recovery
    repeat (2000) @(posedge clk);
    reg_write(7'h00, 8'hF3);   // restart, flush and run both (the counters survive a restart, D68)
    repeat (2000) @(posedge clk);
    fifo_send(1, 8'h12); fifo_send(1, 8'h30); fifo_send(1, 8'h10); fifo_send(1, 8'h20); fifo_send(1, 8'hA5);
    flag_set(1, 0);
    saw_busoff = 0;
    for (int i = 0; i < 400 && !saw_busoff; i++) begin
      repeat (500) @(posedge clk);
      // each attempt gives an RX record; LINK[1] of engine 1 flushes its RX FIFO (and engine 0's
      // TX FIFO, unused here), not the frame waiting in its own TX FIFO (D102)
      reg_write(7'h27, 8'h02);
      read_can(1, tec1, rec1, st1);
      if (st1[2]) saw_busoff = 1;
    end
    check(saw_busoff, $sformatf("c: engine 1 not bus-off (TEC %0d state %b)", tec1, st1));
    flag_clear(1, 0);
    repeat (128 * 11 * 60 + 20000) @(posedge clk);
    read_can(1, tec1, rec1, st1);
    $display("  c: engine 1 after recovery: TEC %0d REC %0d state %b", tec1, rec1, st1[2:0]);
    check(!st1[2] && tec1 < 128, "c: engine 1 did not recover from bus-off");

    // ---- d ----
    // one bus: engine 0 (ID 0x100) and engine 1 (ID 0x200) send at once; engine 1 loses
    // arbitration, then sends after engine 0 and engine 0 acknowledges it: engine 1's TEC
    // counts down, engine 0's REC drops from above 127 to 119 at its first good frame
    shared = 1;
    reg_write(7'h00, 8'hF3);
    repeat (3000) @(posedge clk);
    for (int i = 0; i < 12; i++) begin
      fifo_send(0, 8'h10); fifo_send(0, 8'h00); fifo_send(0, 8'h00); fifo_send(0, 8'h20); fifo_send(0, 8'h5A);
      fifo_send(1, 8'h20); fifo_send(1, 8'h00); fifo_send(1, 8'h00); fifo_send(1, 8'h20); fifo_send(1, 8'hA5);
      reg_write(7'h08, 8'h11);   // FLAG0 of both engines at once
      repeat (20000) @(posedge clk);
      for (int k = 0; k < 16; k++) begin reg_read(7'h16, d); reg_read(7'h26, d); end   // the records
    end
    read_can(0, tec0, rec0, st0);
    read_can(1, tec1, rec1, st1);
    $display("  d: engine 0 TEC %0d REC %0d, engine 1 TEC %0d REC %0d", tec0, rec0, tec1, rec1);
    check(rec0 <= 119 && tec1 < 56, "d: engine 1's frames were not received and acknowledged");
    shared = 0;
    reg_write(7'h00, 8'h00);

    if (errors == 0) begin
      $display("PASS: coverage closure, chip level");
      $finish;
    end else $fatal(1, "FAILED with %0d error(s)", errors);
  end
  initial begin #100ms; $fatal(1, "watchdog"); end
endmodule
