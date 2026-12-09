`timescale 1ns / 1ps
// A second root compiled next to a blind-benchmark bench (-DTB=tb_x): with +VCD it dumps the
// chip's pin levels (the bench's uio_in, which every blind bench wires to the bus) and logs
// every host register write (REG), FIFO write (TX) and read (RX) as "FIFO <W|R> <engine> <byte> <time ps>", so
// blind_verify.py can compare sigrok's decoding of the pins with what the host sent and got.
// The bench itself is not changed.
module blind_probe;
  initial if ($test$plusargs("VCD")) begin
    $dumpfile("blind_pins.vcd");
    $dumpvars(0, `TB.dut.uio_in);
  end
  always @(posedge `TB.dut.clk) if ($test$plusargs("VCD")) begin
    if (`TB.dut.wr_en && (`TB.dut.wr_addr == 7'h16 || `TB.dut.wr_addr == 7'h26))
      $display("FIFO W %0d %02x %0t", `TB.dut.wr_addr == 7'h26, `TB.dut.wr_data, $time);
    if (`TB.dut.wr_en && `TB.dut.wr_addr != 7'h07 && `TB.dut.wr_addr != 7'h16 && `TB.dut.wr_addr != 7'h26)
      $display("REG %02x %02x %0t", `TB.dut.wr_addr, `TB.dut.wr_data, $time);
    if (`TB.dut.rd_done && (`TB.dut.rd_addr == 7'h16 || `TB.dut.rd_addr == 7'h26))
      $display("FIFO R %0d %02x %0t", `TB.dut.rd_addr == 7'h26,
               `TB.dut.rd_addr == 7'h26 ? `TB.dut.rx_dout[15:8] : `TB.dut.rx_dout[7:0], $time);
  end
endmodule
