`timescale 1ns/1ps
// Coverage closure (D145): the RTL points the 40 benches leave unhit, at unit level.
//   A. pbe_bsync (CAN coder) under random stimulus that keeps the engine's side of the contract
//      (one of OUT / IN / LINECTL per clock, OUT only when tx_ready, IN only with a unit, a
//      dropped unit only instead of an instruction, configuration changed only while the coder
//      is cleared, as the engine does when stopped) and a bus that is quiet, noisy, held
//      dominant, or a partner that ACKs; then a very long bit (CLKDIV 0xFFFF).
//      Checked on every clock: an active error flag drives dominant; a silent node or a
//      bus-off node does not drive; passive follows the counters (ISO 11898-1, D68).
//   B. pbe_line: Manchester receive of preamble + SFD with mid-bit edges one clock early or
//      late (D101's averages below zero), SYNC ending in two ones, and a bit of 65536 clocks.
//   C. pbe_engine: IN in bit mode MSB first, OUTOD through the coder, CRCRST in the clock of a
//      line error (non-CAN), and of arbitration loss, bit error and frame sent (CAN mode).
module tb_gaps_units;
  logic clk = 0, rst_n = 0;
  always #5 clk = ~clk;
  int errors = 0;
  task automatic check(input bit ok, input string msg);
    if (!ok) begin errors++; $display("  FAIL: %s", msg); end
  endtask

  // ------------------------------------------------------------------ A: pbe_bsync
  logic        b_clear = 1, b_put = 0, b_take = 0, b_ctl = 0, b_drop = 0, b_crc = 0, b_a = 1;
  logic        b_omsb = 0, b_imsb = 0;
  logic [7:0]  b_cfg = 8'h2D, b_cfg2 = 8'h00, b_data = 0;
  logic [15:0] b_per = 16'd3;
  logic [4:0]  b_par = 0;
  wire         b_drive, b_ready, b_rxv, b_end, b_err, b_step, b_bit, b_arb, b_berr, b_sent, b_pas, b_boff;
  wire [7:0]   b_rxd, b_rec;
  wire [8:0]   b_tec;
  pbe_bsync u_bs (.clk, .rst_n, .clear(b_clear), .cfg(b_cfg), .cfg2(b_cfg2), .period_m1(b_per),
    .out_msb_first(b_omsb), .in_msb_first(b_imsb), .a_in(b_a), .drive(b_drive), .tx_put(b_put),
    .tx_data(b_data), .tx_ready(b_ready), .rx_valid(b_rxv), .rx_data(b_rxd), .rx_take(b_take),
    .frame_end(b_end), .err(b_err), .ctl(b_ctl), .ctl_param(b_par), .drop(b_drop), .crc_ok(b_crc),
    .crc_step(b_step), .crc_bit(b_bit), .arb_lost(b_arb), .bit_err(b_berr), .sent(b_sent),
    .tec(b_tec), .rec(b_rec), .passive(b_pas), .busoff(b_boff));

  // the bus: 0 quiet (recessive), 1 random levels per bit, 2 held dominant, 3 an ACKing partner
  // that also sends random dominant bits, 4 a pin that ignores this node (reads recessive)
  int bus_mode = 0, bit_left = 0;
  logic other = 1;
  bit   bs_on = 0, bs_check = 0;
  int   n_arb = 0, n_berr = 0, n_sent = 0, n_boff = 0, n_pas = 0, n_flag = 0;
  always @(negedge clk) if (bs_on) begin
    // the other node's level, one value per bit time
    if (bit_left == 0) begin
      bit_left = b_per + 1;
      case (bus_mode)
        0: other = 1;
        1: other = $urandom_range(0, 1);
        2: other = 0;
        3: other = ($urandom_range(0, 15) != 0);
        default: other = 1;
      endcase
    end
    bit_left--;
    // the partner ACKs in the ACK slot (and only there)
    b_a = (bus_mode == 4) ? other
        : ((other && !(bus_mode == 3 && u_bs.cs == 3'd3 && u_bs.tpos == 4'd1)) && !b_drive);
    // the engine: at most one transfer per clock
    b_put = 0; b_take = 0; b_ctl = 0; b_drop = 0;
    case ($urandom_range(0, 9))
      0, 1, 2: if (b_ready) begin
             b_put = 1;
             b_data = $urandom;
             if ($urandom_range(0, 1)) begin
               if (b_omsb) b_data[7] = 0; else b_data[0] = 0;  // a dominant first bit starts a frame
             end
           end
      3, 4: if (b_rxv && $urandom_range(0, 3) != 0) b_take = 1;
      5: if ($urandom_range(0, 15) == 0) begin
           b_ctl = 1;
           b_par = $urandom;
         end
      6: if ($urandom_range(0, 63) == 0) b_drop = 1;
      default: ;
    endcase
    if ($urandom_range(0, 2047) == 0) b_crc = !b_crc;
  end
  always @(posedge clk) if (bs_on && bs_check && rst_n && !b_clear) begin
    if (u_bs.cs == 3'd4 && u_bs.flag_on && !u_bs.flag_pas) check(b_drive, "active error flag not dominant");
    if (u_bs.cs == 3'd2 && u_bs.silent) check(!b_drive, "a silent node drives in a frame");
    if (b_boff) check(!b_drive, "a bus-off node drives");
    check(b_pas == (b_tec >= 128 || b_rec >= 128), "passive does not follow TEC/REC");
    n_arb += b_arb; n_berr += b_berr; n_sent += b_sent;
    n_boff += b_boff;
    n_pas += b_pas;
    n_flag += (u_bs.cs == 3'd4);
  end
  task automatic bs_phase(input int clocks, input int mode);
    // the coder is cleared (the engine stopped) while its configuration changes
    @(negedge clk) b_clear = 1;
    repeat (3) @(negedge clk);
    case ($urandom_range(0, 7))
      0: b_cfg = 8'h0D; 1: b_cfg = 8'h2D; 2: b_cfg = 8'h05; 3: b_cfg = 8'h25;
      4: b_cfg = 8'h09; 5: b_cfg = 8'h29; 6: b_cfg = 8'h01; default: b_cfg = 8'h21;
    endcase
    b_cfg2 = {$urandom_range(0, 1) ? 1'b1 : 1'b0, $urandom_range(0, 1) ? 1'b1 : 1'b0, 3'b000, 3'($urandom_range(0, 3))};
    b_per = $urandom_range(0, 1) ? 16'd3 : 16'd7;
    b_omsb = $urandom_range(0, 1);
    b_imsb = $urandom_range(0, 1);
    bus_mode = mode;
    @(negedge clk) b_clear = 0;
    repeat (clocks) @(negedge clk);
  endtask

  // ------------------------------------------------------------------ B: pbe_line
  logic        l_clear = 0, l_put = 0, l_end = 0, l_a = 0, l_ae = 0;
  logic [7:0]  l_cfg = 8'h23, l_cfg2 = 8'h00, l_sync = 8'hD5, l_data = 0;
  int          l_bias = 0;   // 0: mid-bit edges moved at random; -1 / +1: all one clock early / late
  logic [15:0] l_per = 16'd5;
  wire         l_drive, l_ao, l_bo, l_ready, l_rxv, l_fe, l_err;
  wire [7:0]   l_rxd;
  pbe_line u_ln (.clk, .rst_n, .clear(l_clear), .cfg(l_cfg), .cfg2(l_cfg2), .sync(l_sync),
    .period_m1(l_per), .out_msb_first(1'b0), .in_msb_first(1'b0), .a_in(l_a), .a_early(l_ae),
    .b_in(!l_a), .ctl(1'b0), .ctl_param(5'd0), .drive(l_drive), .a_out(l_ao), .b_out(l_bo),
    .tx_put(l_put), .tx_end(l_end), .tx_data(l_data), .tx_ready(l_ready), .rx_valid(l_rxv),
    .rx_data(l_rxd), .rx_take(1'b1), .frame_end(l_fe), .err(l_err));
  int l_bytes = 0;
  logic [7:0] l_got[$];
  always @(posedge clk) if (l_rxv) begin l_bytes++; l_got.push_back(l_rxd); end
  // one Manchester half (polarity 0: a 1 is low then high), `len` clocks
  task automatic half(input bit level, input int len);
    @(negedge clk) begin l_a = level; l_ae = level; end
    repeat (len - 1) @(negedge clk);
  endtask
  // a frame: preamble bytes, SFD, a payload; each half 3 clocks, moved -2..+2 clocks at random
  task automatic mframe(input int npre, input logic [7:0] pay);
    logic [7:0] by;
    int j0, j1;
    for (int k = 0; k < npre + 2; k++) begin
      by = (k < npre) ? 8'h55 : (k == npre) ? 8'hD5 : pay;
      for (int i = 0; i < 8; i++) begin
        j0 = (l_bias != 0) ? l_bias : $urandom_range(0, 2) - 1;
        j1 = -j0;
        half(!by[i], 3 + j0);
        half(by[i], 3 + j1);
      end
    end
    half(1, 18);   // TP_IDL: 3 bit times high
    half(0, 30);   // the line rests at its idle level
  endtask

  // ------------------------------------------------------------------ C: pbe_engine
  logic        e_run = 0, e_restart = 0, e_lclr = 0, e_aclr = 0, e_bclr = 0, e_sclr = 0;
  logic        e_imsb = 0;
  logic [7:0]  e_lcfg = 8'h40, e_ccfg = 8'h01, e_ccfg2 = 8'h00, e_pin = 8'hFF;
  logic [15:0] e_div = 16'd3;
  logic [2:0]  e_pbase = 3'd0;
  logic [15:0] pmem[256];
  wire  [7:0]  e_pc, e_out, e_oe, e_status;
  pbe_engine u_en (.clk, .rst_n, .run(e_run), .restart(e_restart), .clkdiv(e_div), .pin_base(e_pbase),
    .jmp_pin(3'd1), .out_msb_first(1'b0), .in_msb_first(e_imsb), .start_pc(8'd0), .crc_poly(32'h4599),
    .crc_wide(1'b0), .crc_cfg(8'h8E), .timeout(16'd0), .line_cfg(e_lcfg), .coder_cfg(e_ccfg),
    .coder_cfg2(e_ccfg2), .sync(8'd0), .crc_good(32'd0), .host_crc_init(1'b0), .host_tmo_clr(1'b0),
    .host_ovf_clr(1'b0), .host_lerr_clr(e_lclr), .host_arb_clr(e_aclr), .host_berr_clr(e_bclr),
    .host_sent_clr(e_sclr), .status(e_status), .crc_now(), .can_tec(), .can_rec(), .can_state(),
    .pc(e_pc), .pc_copy(), .instr(pmem[e_pc]), .pm_wr(1'b0), .pins_in(e_pin), .pins_in_n(e_pin),
    .pins_out(e_out), .pins_oe(e_oe), .tx_data(8'h00), .tx_empty(1'b1), .tx_pop(), .tx_mark(),
    .tx_rewind(), .rx_data(), .rx_full(1'b0), .rx_push(), .flags(4'd0), .flag_set(), .flag_clr(), .irq());
  // CAN bus for the engine: its TX (pin 0, dominant = driven low) wired-AND with a partner that
  // ACKs and, with e_noise, sometimes sends a dominant bit (quiet and noisy phases alternate)
  bit e_can = 0, e_noise = 0;
  int e_bitleft = 0;
  logic e_other = 1;
  wire e_tx_dom = e_oe[0] && !e_out[0];
  int e_crcrst_err = 0, e_crcrst_arb = 0, e_crcrst_berr = 0, e_crcrst_sent = 0;
  always @(negedge clk) if (e_can) begin
    if (e_bitleft == 0) begin
      // the partner's own clock: 15-17 clocks a bit, so its edges move against this node's
      // bit timer and engine tick (resynchronization changes their phase, as on a real bus)
      e_bitleft = e_div + $urandom_range(0, 2);
      e_other = !(e_noise && $urandom_range(0, 11) == 0);
    end
    e_bitleft--;
    e_pin[1] = e_other && !(u_en.u_bsync.cs == 3'd3 && u_en.u_bsync.tpos == 4'd1) && !e_tx_dom;  // ACK
  end
  // CRCRST executed in the clock of an event: the status bit keeps the event
  wire e_crcrst = u_en.exec && u_en.op == 3'd7 && u_en.ext_op == 3'd0;
  always @(posedge clk) if (rst_n) begin
    if (e_crcrst && u_en.l_err && !u_en.bsm) e_crcrst_err++;
    if (e_crcrst && u_en.bsm && u_en.s_arb) e_crcrst_arb++;
    if (e_crcrst && u_en.bsm && u_en.s_berr) e_crcrst_berr++;
    if (e_crcrst && u_en.bsm && u_en.s_sent) e_crcrst_sent++;
  end
  task automatic eload(input logic [15:0] w[], input logic [7:0] lcfg, ccfg, ccfg2);
    @(negedge clk) e_run = 0;
    for (int i = 0; i < 256; i++) pmem[i] = 16'hD800;   // NOP
    foreach (w[i]) pmem[i] = w[i];
    e_lcfg = lcfg; e_ccfg = ccfg; e_ccfg2 = ccfg2;
    @(negedge clk) begin e_run = 1; e_restart = 1; end
    @(negedge clk) e_restart = 0;
  endtask

  initial begin
    int nb0;
    repeat (3) @(negedge clk);
    rst_n = 1;

    // ---- A ----
    bs_on = 1; bs_check = 1;
    for (int k = 0; k < 160; k++) bs_phase($urandom_range(2000, 12000), k % 5);
    // the error counters to saturation: receiver errors from noise, then a long quiet bus
    bs_phase(150000, 1);
    bs_phase(60000, 0);
    // a very long bit: the timer's high bits
    @(negedge clk) b_clear = 1;
    b_cfg = 8'h0D; b_cfg2 = 8'h03; bus_mode = 0;
    b_per = 16'hFFFF;
    @(negedge clk) b_clear = 0;
    repeat (140000) @(negedge clk);
    b_per = 16'h1FFF;   // and a change of CLKDIV (the sample point follows, D66)
    repeat (20000) @(negedge clk);
    // every sample point with the longest periods (the sample offset's high bits)
    for (int sp = 0; sp < 4; sp++) for (int k = 0; k < 2; k++) begin
      @(negedge clk) begin b_cfg2 = 8'(sp); b_per = k ? 16'hFFFE : 16'h0007; end
      repeat (3) @(negedge clk);
    end
    @(negedge clk) b_per = 16'h0007;
    bs_on = 0;
    @(negedge clk) b_clear = 1;
    $display("  A: arb lost %0d, bit errors %0d, frames sent %0d, clocks passive %0d, bus-off %0d, in a flag %0d", n_arb, n_berr, n_sent, n_pas, n_boff, n_flag);
    check(n_arb > 0 && n_berr > 0 && n_sent > 0 && n_pas > 0 && n_flag > 0, "A: CAN events missing");

    // ---- B ----
    // SYNC 0x03 (ends in two ones): the receiver's repeat rule; the frame is not delivered
    l_sync = 8'h03;
    half(0, 30);
    mframe(2, 8'hA5);
    // SYNC 0xD5: two frames with jitter; each delivers its payload
    l_sync = 8'hD5;
    repeat (40) @(negedge clk);
    l_got.delete();
    mframe(3, 8'h3C);
    mframe(3, 8'hC3);
    repeat (60) @(negedge clk);
    check(l_got.size() == 2 && l_got[0] == 8'h3C && l_got[1] == 8'hC3,
          $sformatf("B: jittered Manchester frames: got %p, expected 3C C3", l_got));
    // every mid-bit edge one clock early, then late (16.7 ns, beyond 802.3's 13.5 ns): D101's
    // averages go below zero; payloads of repeated bits put a boundary before every mid-bit edge
    l_got.delete();
    l_bias = -1; mframe(3, 8'h00); mframe(3, 8'hFF);
    l_bias = 1;  mframe(3, 8'h00); mframe(3, 8'hFF);
    l_bias = 0;
    repeat (60) @(negedge clk);
    $display("  B: frames with every mid-bit edge one clock early / late gave %0d bytes", l_got.size());
    // every sample point with the longest periods (combinational offsets), line idle
    for (int sp = 0; sp < 8; sp++) for (int k = 0; k < 2; k++) begin
      @(negedge clk) begin l_cfg2 = 8'(sp); l_per = k ? 16'hFFFE : 16'h0005; end
      repeat (3) @(negedge clk);
    end
    l_cfg2 = 8'h00; l_per = 16'd5;
    // a 65536-clock bit: the transmit counter's high bits
    l_cfg = 8'h01; l_per = 16'hFFFF;
    @(negedge clk) begin l_put = 1; l_data = 8'h01; end
    @(negedge clk) l_put = 0;
    repeat (3 * 65536 + 100) @(negedge clk);
    @(negedge clk) l_end = 1;
    @(negedge clk) l_end = 0;
    repeat (100) @(negedge clk);

    // ---- C ----
    // IN, bit mode, MSB first: the bits shift in at bit 0
    e_imsb = 1;
    eload('{16'h2000, 16'h6000}, 8'h40, 8'h01, 8'h00);   // loop: IN 0; JMP loop
    e_pin = 8'hFE;
    repeat (8) begin
      repeat (4) @(negedge clk);
      e_pin[0] = $urandom_range(0, 1);
    end
    e_pin[0] = 1;
    repeat (200) @(negedge clk);
    // OUTOD through the coder (NRZ, bit mode), then on every pin base in pair mode (LINE[4])
    eload('{16'h0280, 16'h6000}, 8'h40, 8'h01, 8'h00);   // loop: PIN 0, OUTOD; JMP loop
    repeat (200) @(negedge clk);
    for (int pb = 0; pb < 8; pb++) begin
      e_pbase = 3'(pb);
      eload('{16'h0280, 16'h6000}, 8'h40, 8'h11, 8'h00);
      repeat (200) @(negedge clk);
    end
    e_pbase = 3'd0;
    // CRCRST in the clock of a line error: received bits never taken overrun every bit
    eload('{16'hE000, 16'h6000}, 8'h40, 8'h01, 8'h00);   // loop: CRCRST; JMP loop
    e_pin = 8'hFF;
    repeat (30) begin
      @(negedge clk) e_pin[0] = 0;
      repeat ($urandom_range(20, 60)) begin
        repeat (4) @(negedge clk);
        e_pin[0] = $urandom_range(0, 1);
      end
      e_pin[0] = 1;
      repeat (60) @(negedge clk);
    end
    check(e_crcrst_err > 0, "C: no CRCRST in the clock of a line error");
    // CAN mode (16 clocks a bit, 75 % sample point), CRCRST executed while events come.
    // (S) a start of frame and the tail; the program waits for the frame end in a CRCRST loop
    //   (both units start dominant: the one still queued starts the next frame):
    //   PIN 0, DRV1; loop: LINECTL W8, ARB; SET OSR, 0x2A; PIN 0, OUT; PIN 0, OUT;
    //   LINECTL STUFFOFF; wt: CRCRST; JLINE loop; JMP wt                   (TIMEOUT_PC = loop)
    // (AB) the program waits in the CRCRST loop through the whole frame; the arbitration window
    //   is off for the second unit, so a dominant bit on a recessive one is a bit error there:
    //   PIN 0, DRV1; loop: LINECTL W8, ARB; SET OSR, 0x2A; PIN 0, OUT; LINECTL W8;
    //   SET OSR, 0x55; PIN 0, OUT; w1: CRCRST; JLINE loop; JMP w1         (TIMEOUT_PC = loop)
    e_can = 1; e_div = 16'd15;
    for (int prog = 0; prog < 2; prog++) begin
      if (prog == 0)
        eload('{16'h0080, 16'hFCF0, 16'h92A0, 16'h0200, 16'h0200, 16'hFD10, 16'hE000, 16'hF810,
                16'h6060}, 8'h40 | 8'd1, 8'h2D, 8'h32);
      else
        eload('{16'h0080, 16'hFCF0, 16'h92A0, 16'h0200, 16'hFC70, 16'h9550, 16'h0200, 16'hE000,
                16'hF810, 16'h6070}, 8'h40 | 8'd1, 8'h2D, 8'h32);
      repeat (40) begin
        e_noise = 0;
        repeat (15000) @(negedge clk);
        e_noise = 1;
        repeat (5000) @(negedge clk);
      end
    end
    e_can = 0;
    @(negedge clk) e_run = 0;
    $display("  C: CRCRST with a line error %0d, arbitration lost %0d, bit error %0d, frame sent %0d",
             e_crcrst_err, e_crcrst_arb, e_crcrst_berr, e_crcrst_sent);
    check(e_crcrst_arb > 0 && e_crcrst_berr > 0 && e_crcrst_sent > 0, "C: CAN events with CRCRST missing");

    if (errors == 0) $display("PASS: coverage closure, unit level");
    else $fatal(1, "FAILED with %0d error(s)", errors);
    $finish;
  end
  initial begin #50ms; $fatal(1, "watchdog"); end
endmodule
