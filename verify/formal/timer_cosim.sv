`timescale 1ns / 1ps
// BUG-165: pbe_line's Manchester receiver with a random line, printing its timer state and
// inputs every clock, so that timer_check.cpp can check timer_step.h (the model the exhaustive
// enumeration timer_reach.cpp uses) against the RTL, clock by clock.
// Plusargs: +P=period_m1 +SYNC=hex +SEED=n +CLOCKS=n +OUT=file
module timer_cosim;
  logic clk = 0, rst_n = 0;
  always #5 clk = ~clk;
  logic a_in = 1'b0, a_early = 1'b0, clear = 1'b0;
  logic [15:0] period = 16'd5;
  logic [7:0]  sync = 8'hD5;
  pbe_line dut (.clk, .rst_n, .clear, .cfg(8'h23), .cfg2(8'd0), .sync, .period_m1(period),
                .out_msb_first(1'b0), .in_msb_first(1'b0), .a_in, .a_early, .b_in(!a_in), .ctl(1'b0),
                .ctl_param(5'd0), .drive(), .a_out(), .b_out(), .tx_put(1'b0), .tx_end(1'b0),
                .tx_data(8'd0), .tx_ready(), .rx_valid(), .rx_data(), .rx_take(1'b1), .frame_end(), .err());
  integer fd, seed = 1, clocks = 100000, hold = 0, p_arg = 5, s_arg = 'hD5;
  string out = "timer_cosim.txt";
  initial begin
    if ($value$plusargs("P=%d", p_arg)) ;
    if ($value$plusargs("SYNC=%h", s_arg)) ;
    if ($value$plusargs("SEED=%d", seed)) ;
    if ($value$plusargs("CLOCKS=%d", clocks)) ;
    if ($value$plusargs("OUT=%s", out)) ;
    period = p_arg[15:0]; sync = s_arg[7:0];
    fd = $fopen(out, "w");
    $fdisplay(fd, "P %0d SYNC %0d", period, sync);
    repeat (3) @(posedge clk);
    rst_n = 1;
    for (int k = 0; k < clocks; k++) begin
      @(negedge clk);
      // next clock's line: hold a level for a random time, mostly near the bit time's
      // multiples of a half (Manchester), sometimes short, sometimes long (carrier loss)
      if (hold == 0) begin
        int r, n;
        r = $urandom(seed) % 100; seed = seed + 1;
        n = period + 1;
        if (r < 60) hold = (n / 2) * (1 + $urandom % 2) + ($urandom % 3) - 1;
        else if (r < 85) hold = 1 + $urandom % (3 * n);
        else if (r < 97) hold = 1 + $urandom % 2;
        else hold = 1 + $urandom % (24 * n);
        if (hold < 1) hold = 1;
        a_early = ($urandom % 2) ? !a_in : a_in;   // the edge already there half a clock early
        a_in = !a_in;
      end else begin
        hold = hold - 1;
        a_early = a_in;
      end
      #1;
      // the state the next rising edge starts from, and the inputs it sees (after they settle)
      $fdisplay(fd, "%0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d", dut.rs == 2'd1,
                $signed(dut.mcnt), $signed(dut.p_tau), $signed(dut.m_b), $signed(dut.m_t), dut.p_v, dut.p_force,
                dut.m_gear, dut.hunting, dut.a_d ^ dut.minv, dut.m_edge, dut.m_early, dut.m_once,
                dut.m_hit && dut.m_mid && dut.hunting);
    end
    $fclose(fd);
    $finish;
  end
endmodule
