`timescale 1ns / 1ps
// UART <-> I2C bridge (D103), random commands (BRIDGE_VERIFICATION_TODO.md 6): the models of
// tb_bridge (a UART terminal, an I2C register target at 0x50 with registers 0xF0-0xFF
// write-protected) driven by random command sequences, every reply checked against a
// reference written here from the command format in bridge_i2c.pbe's header (not from the
// program): 'W' A n d1..dn and 'R' A n with random addresses (0x50 present, others absent),
// lengths 0-12, writes into the protected registers, unknown command bytes.
// Plusargs: +SEED=n (default 1), +CMDS=n (default 40), +PPM=n terminal baud error in ppm
// (default 0; +-30000 = +-3 %), +STRETCH=n target clock stretch in clocks (default 150),
// +VCD dumps the bus pins for sigrok (verify/golden-model/sigrok/bridge_verify.py), and the
// bench prints every command (CMD) and reply (REPLY) for it.
module tb_bridge_random;
  localparam real CLK_NS = 16.6672;   // 60 MHz
  localparam int HOST_HALF = 3;
  real bit_ns = 1.0e9 / 115200.0;
  logic clk = 0, rst_n = 0;
  always #(CLK_NS / 2) clk = ~clk;

  logic [7:0] ui_in = 8'b0000_0010;
  wire  [7:0] uo_out, uio_out, uio_oe;

  // pins: 0 chip TXD, 1 chip RXD, 2 SDA, 3 SCL (open drain with pull-ups)
  logic uart_rx_line = 1;                  // the terminal's TXD
  logic t_sda = 1, t_scl = 1;              // the target's open-drain outputs (1 = released)
  wire  sda = !(uio_oe[2] && !uio_out[2]) && t_sda;
  wire  scl = !(uio_oe[3] && !uio_out[3]) && t_scl;
  wire  chip_txd = uio_oe[0] ? uio_out[0] : 1'b1;
  wire [7:0] uio_in = {4'b1111, scl, sda, uart_rx_line, chip_txd};

  tt_um_ayushyadavnvs_pbe dut (
      .ui_in, .uo_out, .uio_in, .uio_out, .uio_oe, .ena(1'b1), .clk, .rst_n
  );

  `include "tb_host.svh"

  // the host stays out of the data path: no CS_n low after setup
  bit setup_done = 0;
  int host_after = 0;
  always @(negedge ui_in[1]) if (setup_done) host_after++;

  // ---------------- UART terminal ----------------
  task automatic uart_send(input logic [7:0] b);
    uart_rx_line = 0;
    #(bit_ns);
    for (int i = 0; i < 8; i++) begin
      uart_rx_line = b[i];
      #(bit_ns);
    end
    uart_rx_line = 1;
    #(bit_ns);
  endtask
  logic [7:0] uart_got[$];
  int frame_errors = 0;
  initial begin : uart_receiver
    logic [7:0] b;
    forever begin
      @(negedge chip_txd);
      if (rst_n && setup_done) begin
        #(bit_ns / 2);
        if (chip_txd) frame_errors++;                    // start bit gone at its middle
        else begin
          for (int i = 0; i < 8; i++) begin
            #(bit_ns);
            b[i] = chip_txd;
          end
          #(bit_ns);
          if (!chip_txd) frame_errors++;                 // stop bit
          uart_got.push_back(b);
        end
      end
    end
  end

  // ---------------- I2C target at 0x50 ----------------
  localparam logic [6:0] T_ADDR = 7'h50;
  int STRETCH = 150;
  typedef enum {T_IDLE, T_ADR, T_REG, T_WDATA, T_RDATA, T_IGNORE} t_st_t;
  t_st_t t_st = T_IDLE;
  logic [7:0] mem[256];
  logic [7:0] t_ptr, t_sh;
  int t_bit = 0, n_start = 0, n_stop = 0, n_stretch = 0;
  bit t_ack = 0;
  initial for (int i = 0; i < 256; i++) mem[i] = 8'(i ^ 8'h5A);

  always @(negedge sda) if (scl && setup_done) begin   // START (or repeated START)
    t_st = T_ADR; t_bit = 0; t_sda = 1; n_start++;
  end
  always @(posedge sda) if (scl && setup_done) begin   // STOP
    t_st = T_IDLE; t_sda = 1; n_stop++;
  end
  always @(posedge scl) if (t_st != T_IDLE && t_st != T_IGNORE) begin
    t_bit++;
    if (t_bit <= 8 && t_st != T_RDATA) t_sh = {t_sh[6:0], sda};
    if (t_bit == 9 && t_st == T_RDATA && sda) t_st = T_IGNORE;  // NACK: the controller is done
  end
  always @(negedge scl) if (t_st != T_IDLE && t_st != T_IGNORE) begin
    if (t_bit == 8) begin
      t_ack = 1;
      case (t_st)
        T_ADR:   if (t_sh[7:1] == T_ADDR) begin if (t_sh[0]) t_st = T_RDATA; else t_st = T_REG; end
                 else begin t_st = T_IGNORE; t_ack = 0; end
        T_REG:   begin t_ptr = t_sh; t_st = T_WDATA; end
        T_WDATA: if (t_ptr >= 8'hF0) t_ack = 0;           // write-protected: NACK, not stored
                 else begin mem[t_ptr] = t_sh; t_ptr++; end
        default: t_ack = 0;                               // reading: the controller ACKs
      endcase
      t_sda = !t_ack;
    end else if (t_bit == 9) begin
      t_bit = 0;
      if (t_st == T_RDATA) begin
        t_sh = mem[t_ptr];
        t_ptr++;
        t_sda = t_sh[7];
      end else t_sda = 1;
    end else if (t_st == T_RDATA && t_bit >= 1) t_sda = t_sh[7 - t_bit];
    if (t_bit == 4 || t_bit == 8) begin                   // clock stretching
      t_scl = 0;
      n_stretch++;
      repeat (STRETCH) @(posedge clk);
      t_scl = 1;
    end
  end
  // a read: the first data bit goes out when the address's ACK clock ends
  always @(negedge scl) if (t_st == T_RDATA && t_bit == 0 && t_ack) begin
    t_ack = 0;
  end

  // SCL against fast mode: low >= 1.3 us, high >= 0.6 us (a stretched low is the target's)
  realtime scl_fell = 0, scl_rose = 0, min_low = 1e9, min_high = 1e9;
  always @(posedge scl) if (setup_done) begin
    if (scl_fell > 0 && $realtime - scl_fell < min_low) min_low = $realtime - scl_fell;
    scl_rose = $realtime;
  end
  always @(negedge scl) if (setup_done) begin
    if (scl_rose > 0 && $realtime - scl_rose < min_high) min_high = $realtime - scl_rose;
    scl_fell = $realtime;
  end


  // ---------------- the reference: the command format, from bridge_i2c.pbe's header ----------------
  logic [7:0] ref_mem[256];
  int ref_ptr = -1;               // the target's register pointer; -1 unknown
  logic [7:0] exp_q[$];
  int n_cmds = 0, n_checked = 0, kinds[8];

  task automatic expect_reply(input string what, input int timeout_bits = 2000);
    int t;
    t = 0;
    while (uart_got.size() < exp_q.size() && t < timeout_bits) begin #(bit_ns); t++; end
    #(bit_ns * 12);
    begin
      string g, e;
      bit ok;
      g = ""; e = "";
      ok = uart_got.size() == exp_q.size();
      foreach (uart_got[i]) g = {g, $sformatf("%02x ", uart_got[i])};
      foreach (exp_q[i]) e = {e, $sformatf("%02x ", exp_q[i])};
      if (ok) foreach (exp_q[i]) if (uart_got[i] !== exp_q[i]) ok = 0;
      check(ok, $sformatf("%s: reply %s, expected %s", what, g, e));
      $display("REPLY %s", g);
      n_checked++;
    end
    uart_got.delete();
    exp_q.delete();
  endtask

  logic [7:0] cq[$], dq[$];       // the command being sent; a write's data bytes
  task automatic send_cmd(input string what);
    string s;
    s = "";
    for (int i = 0; i < cq.size(); i++) s = {s, $sformatf("%02x ", cq[i])};
    $display("CMD %s", s);
    for (int i = 0; i < cq.size(); i++) uart_send(cq[i]);
    expect_reply($sformatf("%0d %s [%s]", n_cmds, what, s));
    n_cmds++;
  endtask

  // a write: the reply the format specifies, and the reference memory updated
  task automatic do_write(input logic [7:0] a);
    cq.delete(); cq.push_back(8'h57); cq.push_back(a); cq.push_back(8'(dq.size()));
    for (int i = 0; i < dq.size(); i++) cq.push_back(dq[i]);
    if (a[7:1] != T_ADDR) exp_q.push_back(8'h01);
    else begin
      bit nack;
      nack = 0;
      if (dq.size() > 0) ref_ptr = dq[0];
      for (int i = 1; i < dq.size() && !nack; i++)
        if (ref_ptr >= 'hF0) nack = 1;
        else begin ref_mem[ref_ptr] = dq[i]; ref_ptr = (ref_ptr + 1) % 256; end
      exp_q.push_back(nack ? 8'h02 : 8'h00);
    end
    send_cmd("W");
  endtask

  task automatic do_read(input logic [7:0] a, input int n);
    cq.delete(); cq.push_back(8'h52); cq.push_back(a); cq.push_back(8'(n));
    if (a[7:1] != T_ADDR) exp_q.push_back(8'h01);
    else begin
      exp_q.push_back(8'h00);
      for (int i = 0; i < n; i++) begin exp_q.push_back(ref_mem[ref_ptr]); ref_ptr = (ref_ptr + 1) % 256; end
      if (n == 0) ref_ptr = (ref_ptr + 1) % 256;   // one byte clocked and dropped (BUG-209)
    end
    send_cmd("R");
  endtask

  initial begin
    int seed, cmds, ppm;
    seed = 1; cmds = 40; ppm = 0;
    if ($value$plusargs("SEED=%d", seed)) ;
    if ($value$plusargs("CMDS=%d", cmds)) ;
    if ($value$plusargs("PPM=%d", ppm)) ;
    if ($value$plusargs("STRETCH=%d", STRETCH)) ;
    $display("seed %0d", seed);
    bit_ns = 1.0e9 / (115200.0 * (1.0 + ppm / 1.0e6));
    for (int i = 0; i < 256; i++) ref_mem[i] = 8'(i ^ 8'h5A);
    if ($test$plusargs("VCD")) begin
      $dumpfile("tb_bridge_random_pins.vcd");
      $dumpvars(0, uart_rx_line, chip_txd, sda, scl);
    end
    void'($urandom(seed));
    $display("bridge random: seed %0d, %0d commands, terminal %0d ppm, stretch %0d clocks", seed, cmds, ppm, STRETCH);
    repeat (5) @(posedge clk);
    @(negedge clk) rst_n = 1;
    repeat (5) @(posedge clk);
    load_program("bridge_image.hex");
    reg_write(7'h00, 8'hF0);
    reg_write(7'h10, 8'd32); reg_write(7'h11, 8'd0); reg_write(7'h12, 8'd0);
    reg_write(7'h13, 8'd1);  reg_write(7'h14, 8'h00); reg_write(7'h15, 8'd0);
    reg_write(7'h20, 8'd21); reg_write(7'h21, 8'd0); reg_write(7'h22, 8'd2);
    reg_write(7'h23, 8'd0);  reg_write(7'h24, 8'h03); reg_write(7'h25, 8'd0);
    reg_write(7'h03, 8'h0C);
    reg_write(7'h17, 8'h01); reg_write(7'h27, 8'h01);
    reg_write(7'h00, 8'h30); reg_write(7'h00, 8'h03);
    repeat (HOST_HALF * 4) @(negedge clk);
    setup_done = 1;
    #(bit_ns * 4);
    for (int k = 0; k < cmds; k++) begin
      int kind, n;
      logic [7:0] a, r;
      kind = $urandom_range(0, 9);
      a = ($urandom_range(0, 3) == 0) ? 8'($urandom_range(0, 127) << 1) : 8'hA0;
      n = $urandom_range(0, 12);
      dq.delete();
      if (kind <= 3) begin                                   // a write, maybe into 0xF0-0xFF
        r = ($urandom_range(0, 2) == 0) ? 8'($urandom_range(8'hE8, 8'hFF)) : 8'($urandom);
        if (n > 0) dq.push_back(r);
        for (int i = 1; i < n; i++) dq.push_back(8'($urandom));
        kinds[0]++;
        do_write(a);
      end else if (kind <= 7) begin                          // a read (pointer set first if unknown)
        if (ref_ptr < 0 && a == 8'hA0) begin dq.push_back(8'($urandom)); do_write(8'hA0); dq.delete(); end
        kinds[1]++;
        do_read(a | 8'h01, n);
      end else if (kind == 8) begin                          // a probe
        kinds[2]++;
        do_write(a);
      end else begin                                         // an unknown command byte
        logic [7:0] u;
        do u = 8'($urandom); while (u == 8'h57 || u == 8'h52);
        cq.delete(); cq.push_back(u);
        exp_q.push_back(8'hFF);
        kinds[3]++;
        send_cmd("unknown");
      end
    end
    for (int i = 0; i < 256; i++)
      if (mem[i] !== ref_mem[i]) check(0, $sformatf("target register %02x = %02x, reference %02x", i, mem[i], ref_mem[i]));
    check(frame_errors == 0, $sformatf("UART: %0d framing errors", frame_errors));
    check(host_after == 0, $sformatf("the host made %0d transactions after setup", host_after));
    check(min_low >= 1300.0, $sformatf("I2C: SCL low %0.0f ns < 1.3 us", min_low));
    check(min_high >= 600.0, $sformatf("I2C: SCL high %0.0f ns < 0.6 us", min_high));
    $display("%0d commands (%0d writes, %0d reads, %0d probes, %0d unknown), %0d replies checked, %0d STARTs, %0d stretches",
             n_cmds, kinds[0], kinds[1], kinds[2], kinds[3], n_checked, n_start, n_stretch);
    if (errors == 0) begin
      $display("PASS: UART <-> I2C bridge, random commands");
      $finish;
    end else $fatal(1, "FAILED with %0d error(s)", errors);
  end
  initial begin
    #5s;
    $fatal(1, "FAILED: timeout");
  end
endmodule
