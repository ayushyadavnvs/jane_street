`timescale 1ns / 1ps
// End-to-end test of the USB low-speed device (programs/usb_dev.pbe on engine 0), through the
// chip's pins only.
//
//  - A USB host model drives D- (pin 0) and D+ (pin 1), with its bit rate off by +-1.5 %, and
//    decodes what the device sends (NRZI, unstuffing, CRC16 checked here, independently).
//    Every device reply must start 2 to 7.5 bit times after the host's EOP, and host and
//    device must never drive the bus at the same time.
//  - A device firmware model on the host port answers the records the engine reports
//    (IRQ-driven): descriptors, SET_ADDRESS (it rewrites the address in the program), a
//    vendor write and read, and STALL for what it does not support. On a timer it queues an
//    IN packet again when its ACK does not come, and handles a bus reset (SE0 >= 2.5 us).
//  - The host enumerates the device: GET_DESCRIPTOR (device, configuration), SET_ADDRESS,
//    SET_CONFIGURATION, an unsupported request, vendor requests; and checks that the device
//    ignores a corrupted SETUP, a packet with a stuffing error, tokens for another address and a
//    token with a bad CRC5, and keep-alive EOPs. Then a lost ACK (the device must resend the
//    same DATA1 packet) and a 10 ms bus reset (the device must answer at address 0 again).
module tb_usb;
  localparam real CLK_NS = 16.6672;  // 60 MHz: a USB low-speed bit is 40 clocks
  localparam int HOST_HALF = 8;
  localparam real BIT_NS = 1.0e9 / 1.5e6;
  localparam int  USB_CLK = 40;  // clocks per low-speed bit at 60 MHz (32 at 48 MHz, D92)

  logic clk = 0, rst_n = 0;
  always #(CLK_NS / 2) clk = ~clk;

  logic [7:0] ui_in = 8'b0000_0010;
  wire  [7:0] uo_out, uio_out, uio_oe;
  logic [7:0] ext_drive = '0, ext_val = '0;
  // D- (pin 0) has the device's 1.5 kohm pull-up, D+ (pin 1) the host's pull-down: idle is J
  localparam logic [7:0] PULL = 8'b1111_1101;
  wire  [7:0] bus = (uio_oe & uio_out) | (~uio_oe & ext_drive & ext_val) | (~uio_oe & ~ext_drive & PULL);

  tt_um_ayushyadavnvs_pbe dut (
      .ui_in, .uo_out, .uio_in(bus), .uio_out, .uio_oe, .ena(1'b1), .clk, .rst_n
  );

  // Verification-only scalar pins and phase markers; disabled for normal tests.
`ifdef PBE_SIGROK
  integer sigrok_phase = 0;
  wire p0 = bus[0], p1 = bus[1], p2 = bus[2], p3 = bus[3];
  wire p4 = bus[4], p5 = bus[5], p6 = bus[6], p7 = bus[7];
  initial begin
    $dumpfile("tb_usb_pins.vcd");
    $dumpvars(0, p0, p1, p2, p3, p4, p5, p6, p7, sigrok_phase);
  end
`endif

  `include "tb_host.svh"

  int contention = 0;
  always @(posedge clk) if ((uio_oe[1:0] & ext_drive[1:0]) != 0) contention++;

  `include "usb_host_model.svh"

  // ---------------- device firmware model (on the host port) ----------------
  logic [7:0] dev_desc[$], cfg_desc[$], vendor_mem[$];
  logic [7:0] fw_tx[$], rec[$];
  int  fw_want, fw_sent, fw_toggle, fw_setups = 0, fw_bad = 0, fw_acks = 0;
  bit  fw_reading = 0, fw_zlp = 0, fw_writing = 0, fw_run = 0, fw_hold = 0;
  logic [6:0] fw_addr_pending = 0;
  bit  fw_set_addr = 0;
  int  fw_vlen;
  int  fw_resends = 0, fw_resets = 0;  // IN packets queued again (BUG-041), bus resets seen (BUG-042)

  // A word of engine 0's program (a < 128): load_program leaves PM_ADDR_H at 0 (engine 0, words
  // 0-127), so only PM_ADDR is written, as before D82; the firmware's timing is unchanged.
  task automatic pm_write_word(input int a, input logic [15:0] w);
    logic [7:0] d;
    reg_write(7'h06, 8'(2 * a));
    cs(0);
    spi_byte({1'b1, 7'h07}, d);
    spi_byte(w[15:8], d);
    spi_byte(w[7:0], d);
    cs(1);
  endtask
  // The IN packet in the TX FIFO, kept until the host ACKs it: if the ACK does not come, the
  // firmware queues it again, same DATA PID (BUG-041)
  logic [7:0] fw_last[$];
  bit  fw_unacked = 0;
  realtime fw_drained_at = 0;  // when the TX FIFO was first seen empty with fw_unacked (0: not yet)
  task automatic fw_put;  // fw_last into the TX FIFO, then FLAG0
    logic [7:0] d;
    cs(0);
    spi_byte({1'b1, 7'h16}, d);
    foreach (fw_last[i]) spi_byte(fw_last[i], d);
    cs(1);
    fw_unacked = 1;
    fw_drained_at = 0;
    flag_set(0, 0);
  endtask
  task automatic fw_queue;  // the next IN packet of the reply
    int n;
    n = fw_tx.size() < 8 ? fw_tx.size() : 8;
    fw_last.delete();
    fw_last.push_back(fw_toggle ? 8'h4B : 8'hC3);
    for (int i = 0; i < n; i++) fw_last.push_back(fw_tx.pop_front());
    fw_sent += n;
    fw_zlp = 0;
    fw_toggle ^= 1;
    fw_put;
  endtask
  task automatic fw_status_zlp;  // the IN status stage of a no-data or write request
    fw_tx.delete();
    fw_toggle = 1;
    fw_reading = 0;
    fw_queue;
  endtask
  task automatic fw_setup;  // rec holds [2D] [C3] [8 bytes] [crc] [crc] [count] [status]
    logic [7:0] rt, rq, wvh, wvl;
    rt = rec[2];
    rq = rec[3];
    wvl = rec[4];
    wvh = rec[5];
    fw_want = {rec[9], rec[8]};
    fw_setups++;
    reg_write(7'h0E, 8'h01);  // drop a stale reply; not the RX FIFO: an OUT may already be arriving
    fw_unacked = 0;
    flag_clear(0, 0);
    flag_clear(0, 1);
    fw_writing = 0;
    fw_reading = 0;
    if (rt == 8'h80 && rq == 8'h06 && (wvh == 8'h01 || wvh == 8'h02)) begin  // GET_DESCRIPTOR
      fw_tx.delete();
      if (wvh == 8'h01) foreach (dev_desc[i]) fw_tx.push_back(dev_desc[i]);
      else foreach (cfg_desc[i]) fw_tx.push_back(cfg_desc[i]);
      while (fw_tx.size() > fw_want) d_drop();
      fw_reading = 1;
      fw_sent = 0;
      fw_toggle = 1;
      fw_queue;
    end else if (rt == 8'h00 && rq == 8'h05) begin  // SET_ADDRESS: takes effect after the status stage
      fw_addr_pending = wvl[6:0];
      fw_set_addr = 1;
      fw_status_zlp;
    end else if (rt == 8'h00 && rq == 8'h09) begin  // SET_CONFIGURATION
      fw_status_zlp;
    end else if (rt == 8'h40 && rq == 8'h01) begin  // vendor write: data follows
      fw_writing = 1;
      fw_vlen = fw_want;
      vendor_mem.delete();
    end else if (rt == 8'hC0 && rq == 8'h02) begin  // vendor read: what was written, reversed
      fw_tx.delete();
      for (int i = vendor_mem.size() - 1; i >= 0; i--) fw_tx.push_back(vendor_mem[i]);
      fw_tx.push_back(8'h55);
      while (fw_tx.size() > fw_want) d_drop();
      fw_reading = 1;
      fw_sent = 0;
      fw_toggle = 1;
      fw_queue;
    end else flag_set(0, 1);  // not supported: STALL
  endtask
  task automatic d_drop;
    logic [7:0] d;
    d = fw_tx.pop_back();
  endtask
  // One record from the RX FIFO, in rec: [D2], or [tag] [DATA PID] [n bytes] [255 - n] [status]
  task automatic fw_record;
    logic [7:0] st;
    if (rec.size() == 1 && rec[0] == 8'hD2) begin  // the host ACKed our IN packet
      fw_acks++;
      fw_unacked = 0;
      flag_clear(0, 0);
      if (fw_set_addr) begin                        // SET_ADDRESS status stage done: switch
        logic [15:0] t;
        t = usb_tok(fw_addr_pending, 0);
        pm_write_word(6, 16'h9000 | {4'h0, t[7:0], 4'h0});
        pm_write_word(9, 16'h9000 | {4'h0, t[15:8], 4'h0});
        fw_set_addr = 0;
      end else if (fw_reading && (fw_tx.size() > 0 || (fw_sent % 8 == 0 && fw_sent < fw_want && !fw_zlp)))
        fw_queue;
    end else begin
      st = rec[rec.size()-1];
      if (!st[1] || st[4]) fw_bad++;                // bad CRC or line error: not ACKed, sent again
      else if (rec[0] == 8'h2D && rec.size() == 14) fw_setup;
      else if (rec[0] == 8'hE1 && fw_writing) begin
        for (int k = 2; k < rec.size() - 4; k++) vendor_mem.push_back(rec[k]);
        if (vendor_mem.size() >= fw_vlen) begin
          fw_writing = 0;
          fw_status_zlp;
        end
      end
    end
  endtask

  // Bus reset (BUG-042): SE0 for 2.5 us or more. The firmware puts the device back at address
  // 0 (program words 6 and 9), drops the reply and the flags, and forgets its state.
  bit fw_in_reset = 0;
  task automatic fw_bus_reset;
    pm_write_word(6, 16'h9000);  // SET OSR, 0x00: address 0
    pm_write_word(9, 16'h9100);  // SET OSR, 0x10: endpoint 0 and the CRC5 for address 0
    reg_write(7'h0E, 8'h01);     // flush the TX FIFO
    reg_write(7'h09, 8'h07);     // clear FLAG0 (IN queued), FLAG1 (STALL) and FLAG2
    fw_tx.delete();
    fw_reading = 0;
    fw_writing = 0;
    fw_zlp = 0;
    fw_set_addr = 0;
    fw_unacked = 0;
    fw_resets++;
  endtask

  // The firmware's timer, every 50 us when no record waits: a bus reset, and an IN packet that
  // has left the TX FIFO (TX_COUNT = 0) without an ACK record for 100 us is queued again.
  // One register read takes about 6 us, so two reads that both see SE0 are 2.5 us apart; EOPs
  // (1.33 us of SE0) are at least ~12 us apart, so two of them cannot pass for a reset.
  task automatic fw_poll;
    logic [7:0] p, cnt;
    realtime t;
    reg_read(7'h05, p);  // PINS: D- is pin 0, D+ pin 1
    if (p[1:0] == 2'b00) begin
      t = $realtime;
      reg_read(7'h05, p);
      if (p[1:0] == 2'b00 && $realtime - t >= 2500) begin
        if (!fw_in_reset) fw_bus_reset;
        fw_in_reset = 1;
      end
    end else fw_in_reset = 0;
    if (fw_unacked) begin
      reg_read(7'h0C, cnt);  // TX_COUNT
      if (cnt != 0) fw_drained_at = 0;
      else if (fw_drained_at == 0) fw_drained_at = $realtime;
      else if ($realtime - fw_drained_at >= 100000 && !uo_out[1]) begin  // no record waiting
        fw_resends++;
        fw_put;
      end
    end
  endtask

  // IRQ-driven: read how many bytes wait (RX_COUNT), read exactly those in one burst, split
  // them into records from the end (a status byte is below 0x20, an ACK record is 0xD2), and
  // handle the records in order. Otherwise the timer (fw_poll). One process, like a firmware
  // main loop, so the two never race.
  logic [7:0] fw_buf[$];
  int fw_ends[$];
  int fw_records = 0, fw_max_pile = 0;
  realtime fw_next_poll = 0;
  initial forever begin
    @(posedge clk);
    if (fw_run && !fw_hold && !uo_out[1] && $realtime >= fw_next_poll) begin
      fw_next_poll = $realtime + 50000;
      fw_poll;
    end else if (fw_run && !fw_hold && uo_out[1]) begin
      logic [7:0] cnt, d, b;
      int j, c, from;
      reg_write(7'h02, 8'h01);  // clear the IRQ first: a record arriving meanwhile raises it again
      reg_read(7'h0A, cnt);
      fw_buf.delete();
      if (cnt != 0) begin
        cs(0);
        spi_byte({1'b0, 7'h16}, d);
        for (int i = 0; i < cnt; i++) begin
          spi_byte(8'h00, d);
          fw_buf.push_back(d);
        end
        cs(1);
      end
      flag_clear(0, 2);
      // record boundaries, found from the end
      fw_ends.delete();
      j = fw_buf.size() - 1;
      while (j >= 0) begin
        fw_ends.push_front(j);
        b = fw_buf[j];
        if (b == 8'hD2) j = j - 1;
        else begin
          c = 255 - fw_buf[j-1];
          j = j - 1 - c - 3;  // [tag] [pid] [c bytes] [count] [status]
        end
      end
      if (fw_ends.size() > fw_max_pile) fw_max_pile = fw_ends.size();
      check(j == -1, $sformatf("USB firmware: %0d bytes do not split into records", fw_buf.size()));
      from = 0;
      foreach (fw_ends[k]) begin
        rec.delete();
        for (int i = from; i <= fw_ends[k]; i++) rec.push_back(fw_buf[i]);
        from = fw_ends[k] + 1;
        fw_records++;
        fw_record;
      end
    end
  end

  // ---------------- the test ----------------
`ifdef PBE_PROTOCOL_REFERENCE
  `include "usb_reference.svh"
`endif

  initial begin
`ifndef PBE_SIGROK
    if ($test$plusargs("vcd")) begin
      $dumpfile("tb_usb.vcd");
      $dumpvars(0, tb_usb);
    end
`endif
    dev_desc = '{8'h12, 8'h01, 8'h10, 8'h01, 8'hFF, 8'h00, 8'h00, 8'h08, 8'h34, 8'h12,
                 8'h78, 8'h56, 8'h00, 8'h01, 8'h00, 8'h00, 8'h00, 8'h01};
    cfg_desc = '{8'h09, 8'h02, 8'h12, 8'h00, 8'h01, 8'h01, 8'h00, 8'h80, 8'h32,
                 8'h09, 8'h04, 8'h00, 8'h00, 8'h00, 8'hFF, 8'h00, 8'h00, 8'h00};
    repeat (5) @(posedge clk);
    @(negedge clk) rst_n = 1;  // released between edges, not at one (BUG-102)
    repeat (5) @(posedge clk);

    // CRC helpers against the known values (docs/USB_NOTES.md)
    begin
      logic [15:0] c, t;
      u_data = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h40, 8'h00};
      c = usb_crc16();
      t = usb_tok(0, 0);
      check(c == 16'h94DD && t == 16'h1000, $sformatf("testbench CRCs: %04x %04x", c, t));
    end

`ifdef PBE_SIGROK
    sigrok_phase = 11;
`endif
    $display("Test 11: USB low-speed device (engine 0, D- pin 0, D+ pin 1) enumerated by a host model");
    load_program("usb_image.hex");
    reg_write(7'h03, 8'h00);
    reg_write(7'h10, USB_CLK - 1);      // bit time 40 clocks
    reg_write(7'h11, 0);
    reg_write(7'h12, 0);
    reg_write(7'h14, 2'b00);            // LSB first
    reg_write(7'h15, 0);
    reg_write(7'h19, 8'h05);            // CRC16 0x8005, all ones, reversed, fed by OUT and IN
    reg_write(7'h1A, 8'h80);
    reg_write(7'h1B, 8'hFF);
    reg_write(7'h1E, 8'h40);            // no parity
    reg_write(7'h30, 8'h36);            // line coder: bytes, pair, stuff after 6 ones, NRZI
    reg_write(7'h31, 8'h80);            // SYNC
    reg_write(7'h32, 8'h0D);            // CRC good value 0x800d (CRC16 sent inverted)
    reg_write(7'h33, 8'h80);
    reg_write(7'h00, 8'b0001_0001);     // restart + run E0
    fw_run = 1;
    repeat (100) @(posedge clk);
    check(bus[0] && !bus[1] && uio_oe[1:0] == 0, "USB: bus not idle in J with the device released");

`ifdef PBE_PROTOCOL_REFERENCE
    usb_reference;
    $finish;
`endif

    // bus reset and a keep-alive: nothing must come back
    hs_line(0);
    #(20000);
    hs_line(1);
    t_host_j = $realtime;
    #(BIT_NS);
    ext_drive[1:0] = 0;
    hs_recv;
    check(!r_ok, "USB: device answered a bus reset");
    hs_keepalive;
    hs_recv;
    check(!r_ok, "USB: device answered a keep-alive");

    // GET_DESCRIPTOR(device, 64) at address 0, host at +1.5 %
    h_pct = 1.5;
    req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h40, 8'h00};
    ctl_read;
    check(ctl_in.size() == 18, $sformatf("USB: device descriptor %0d bytes", ctl_in.size()));
    foreach (ctl_in[i]) if (i < 18) check(ctl_in[i] === dev_desc[i], $sformatf("USB: device descriptor byte %0d", i));
    $display("  GET_DESCRIPTOR(device) at address 0: 18 bytes in 3 packets");

`ifdef PBE_SIGROK
    sigrok_phase = 110;
`endif
    // a corrupted SETUP is not ACKed (the host model retries it), a stuffing error neither
    h_pct = -1.5;
    begin
      int bad0;
      bad0 = fw_bad;
      hs_token(8'h2D, 0);
      u_data = '{8'h80, 8'h06, 8'h00, 8'h02, 8'h00, 8'h00, 8'h09, 8'h00};
      hs_data(8'hC3, 1);                  // a flipped bit
      hs_recv;
      check(!r_ok, "USB: device ACKed a SETUP with a bad CRC");
      gap;
      hs_token(8'h2D, 0);
      u_data = '{8'hFF, 8'hFF, 8'h00, 8'h02, 8'h00, 8'h00, 8'h09, 8'h00};
      h_bad_stuff = 1;                    // six 1s and no stuffed 0
      hs_data(8'hC3, 0);
      hs_recv;
      check(!r_ok, "USB: device ACKed a packet with a stuffing error");
      gap;
      // a stuff bit with the wrong value: the data and the CRC16 arrive intact (BUG-040)
      hs_token(8'h2D, 0);
      u_data = '{8'hFF, 8'hFF, 8'h00, 8'h02, 8'h00, 8'h00, 8'h09, 8'h00};
      h_bad_stuff = 2;                    // six 1s, then a 1 where the stuffed 0 belongs
      hs_data(8'hC3, 0);
      hs_recv;
      check(!r_ok, "USB: device ACKed a packet with a wrong stuff bit (data and CRC intact)");
      gap;
      repeat (15000) @(posedge clk);  // the firmware reads 14-byte records: ~2000 clocks each
      check(fw_bad == bad0 + 3, $sformatf("USB: firmware saw %0d bad records, expected 3", fw_bad - bad0));
      $display("  a SETUP with a flipped bit, one with a missing and one with a wrong stuff bit: not ACKed, reported as bad");
      // the firmware busy: two (corrupted) OUT records pile up in the RX FIFO and are split apart
      bad0 = fw_bad;
      fw_hold = 1;
      for (int k = 0; k < 2; k++) begin
        hs_token(8'hE1, 0);
        u_data.delete();
        hs_data(8'h4B, 1);
        hs_recv;
        check(!r_ok, "USB: device ACKed an OUT with a bad CRC");
        gap;
      end
      fw_hold = 0;
      repeat (6000) @(posedge clk);
      check(fw_max_pile >= 2, $sformatf("USB: records did not pile up (%0d at most)", fw_max_pile));
      check(fw_bad == bad0 + 2, $sformatf("USB: firmware split %0d bad records out of the pile, expected 2", fw_bad - bad0));
      $display("  two records piled up while the firmware was busy: split apart from the end");
    end

`ifdef PBE_SIGROK
    sigrok_phase = 111;
`endif
    // SET_ADDRESS(0x15), then everything at the new address
    req = '{8'h00, 8'h05, 8'h15, 8'h00, 8'h00, 8'h00, 8'h00, 8'h00};
    ctl_write(0);
    repeat (6000) @(posedge clk);       // the firmware switches the address (USB allows 2 ms)
    dev_addr = 7'h15;
    $display("  SET_ADDRESS(0x15)");

`ifdef PBE_SIGROK
    sigrok_phase = 112;
`endif
    // tokens for the old address and with a bad CRC5 are ignored
    hs_token(8'h69, 0);
    hs_recv;
    check(!r_ok, "USB: device answered an IN for address 0 after SET_ADDRESS");
    gap;
    begin
      logic [15:0] t;
      t = usb_tok(dev_addr, 0) ^ 16'h0800;  // a CRC5 bit flipped
      h_pkt = '{8'h69, t[7:0], t[15:8]};
      hs_send;
      hs_recv;
      check(!r_ok, "USB: device answered a token with a bad CRC5");
      gap;
    end
    $display("  tokens for address 0 and with a bad CRC5: ignored");

`ifdef PBE_SIGROK
    sigrok_phase = 113;
`endif
    h_pct = 0;
    req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h12, 8'h00};
    ctl_read;
    check(ctl_in.size() == 18, $sformatf("USB: device descriptor at the new address: %0d bytes", ctl_in.size()));
    h_pct = 1.5;
    req = '{8'h80, 8'h06, 8'h00, 8'h02, 8'h00, 8'h00, 8'h09, 8'h00};
    ctl_read;
    check(ctl_in.size() == 9, $sformatf("USB: configuration descriptor (9): %0d bytes", ctl_in.size()));
    req = '{8'h80, 8'h06, 8'h00, 8'h02, 8'h00, 8'h00, 8'hFF, 8'h00};
    ctl_read;
    check(ctl_in.size() == 18, $sformatf("USB: configuration descriptor (all): %0d bytes", ctl_in.size()));
    foreach (ctl_in[i]) if (i < 18) check(ctl_in[i] === cfg_desc[i], $sformatf("USB: configuration byte %0d", i));
    $display("  GET_DESCRIPTOR(device, configuration 9 and 18 bytes) at the new address");

`ifdef PBE_SIGROK
    sigrok_phase = 114;
`endif
    hs_keepalive;
    hs_recv;
    check(!r_ok, "USB: device answered a keep-alive");

    req = '{8'h00, 8'h09, 8'h01, 8'h00, 8'h00, 8'h00, 8'h00, 8'h00};
    ctl_write(0);
    $display("  SET_CONFIGURATION(1)");

    h_pct = -1.5;
    req = '{8'h80, 8'h06, 8'h02, 8'h03, 8'h09, 8'h04, 8'h40, 8'h00};  // a string: not supported
    ctl_read;
    check(ctl_stalled == 1, "USB: unsupported request not STALLed");
    $display("  an unsupported request: STALL");

    // vendor write of 3 bytes, then read them back (the firmware reverses them, adds 0x55)
    req = '{8'h40, 8'h01, 8'h00, 8'h00, 8'h00, 8'h00, 8'h03, 8'h00};
    out_data = '{8'hAA, 8'hBB, 8'hCC};
    ctl_write(1);
    check(vendor_mem.size() == 3 && vendor_mem[0] == 8'hAA && vendor_mem[2] == 8'hCC, "USB: vendor write data");
    h_pct = 1.5;
    req = '{8'hC0, 8'h02, 8'h00, 8'h00, 8'h00, 8'h00, 8'h04, 8'h00};
    ctl_read;
    check(ctl_in.size() == 4 && ctl_in[0] == 8'hCC && ctl_in[1] == 8'hBB && ctl_in[2] == 8'hAA && ctl_in[3] == 8'h55,
          "USB: vendor read did not return the written data");
    $display("  vendor write (OUT data) and read back");

`ifdef PBE_SIGROK
    sigrok_phase = 115;
`endif
    // the host's ACK for an IN data packet is lost (BUG-041): the firmware queues the same
    // packet again, and the device sends the same DATA1 packet when the host asks again
    begin
      logic [7:0] first[$];
      int resends0;
      resends0 = fw_resends;
      h_pct = 0;
      req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h12, 8'h00};
      ctl_in.delete();
      hs_setup;
      h_lose_ack = 1;
      hs_in;
      check(in_res == 0 && in_pid == 8'h4B && in_pkt.size() == 8, "USB: first DATA1 packet of the descriptor");
      first.delete();
      foreach (in_pkt[i]) first.push_back(in_pkt[i]);
      hs_in;                              // NAKed until the firmware has queued it again
      check(in_res == 0 && in_pid == 8'h4B, $sformatf("USB: after a lost ACK the device sent PID %02x (res %0d), expected DATA1 again", in_pid, in_res));
      check(in_pkt.size() == first.size(), $sformatf("USB: after a lost ACK the device sent %0d bytes, first %0d", in_pkt.size(), first.size()));
      foreach (first[i]) if (i < in_pkt.size()) check(in_pkt[i] === first[i], $sformatf("USB: resent byte %0d differs", i));
      check(fw_resends == resends0 + 1, $sformatf("USB: firmware resent %0d packets, expected 1", fw_resends - resends0));
      foreach (in_pkt[i]) ctl_in.push_back(in_pkt[i]);
      hs_in;
      check(in_res == 0 && in_pid == 8'hC3, "USB: second packet after the resend is not DATA0");
      foreach (in_pkt[i]) ctl_in.push_back(in_pkt[i]);
      hs_in;
      check(in_res == 0 && in_pid == 8'h4B, "USB: third packet after the resend is not DATA1");
      foreach (in_pkt[i]) ctl_in.push_back(in_pkt[i]);
      out_data.delete();
      hs_out(8'h4B);
      check(ctl_in.size() == 18, $sformatf("USB: descriptor after a lost ACK: %0d bytes", ctl_in.size()));
      foreach (ctl_in[i]) if (i < 18) check(ctl_in[i] === dev_desc[i], $sformatf("USB: descriptor byte %0d after a lost ACK", i));
      $display("  a lost ACK: the firmware queued the packet again, the device resent the same DATA1");
    end

`ifdef PBE_SIGROK
    sigrok_phase = 116;
`endif
    // bus reset (BUG-042): 10 ms of SE0 puts the device back at address 0
    begin
      int resets0;
      resets0 = fw_resets;
      hs_line(0);
      #(10ms);
      hs_line(1);
      #(BIT_NS);
      ext_drive[1:0] = 0;
      repeat (200) @(posedge clk);
      check(fw_resets == resets0 + 1, $sformatf("USB: firmware saw %0d bus resets, expected 1", fw_resets - resets0));
      dev_addr = 0;
      req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h40, 8'h00};
      ctl_read;
      check(ctl_in.size() == 18, $sformatf("USB: device descriptor at address 0 after a bus reset: %0d bytes", ctl_in.size()));
      foreach (ctl_in[i]) if (i < 18) check(ctl_in[i] === dev_desc[i], $sformatf("USB: descriptor byte %0d after a bus reset", i));
      $display("  a 10 ms bus reset: back at address 0, GET_DESCRIPTOR works again");
    end

`ifdef PBE_SIGROK
    sigrok_phase = 117;
`endif
    // A token with a wrong stuff bit but intact bytes is ignored (BUG-101). USB 1.1 §7.1.9: seven
    // 1s in a row are a bit stuffing error and the packet is ignored; §8.7.1: a corrupted packet
    // (bit stuffing is one of the token's checks, besides the PID check and CRC5) is ignored with
    // any data or field that came with it, so the function sends no handshake and no data.
    // Address 0x3F puts six 1s into the token's second byte (a stuffed 0 follows them).
    begin
      logic [15:0] t;
      int bad0, setups0;
      req = '{8'h00, 8'h05, 8'h3F, 8'h00, 8'h00, 8'h00, 8'h00, 8'h00};  // SET_ADDRESS(0x3F)
      ctl_write(0);
      repeat (6000) @(posedge clk);
      dev_addr = 7'h3F;
      req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h12, 8'h00};
      ctl_read;                           // tokens with a correct stuff bit work
      check(ctl_in.size() == 18, $sformatf("USB: device descriptor at address 0x3F: %0d bytes", ctl_in.size()));
      t = usb_tok(dev_addr, 0);
      // IN: no NAK, no data
      h_pkt = '{8'h69, t[7:0], t[15:8]};
      h_bad_stuff = 2;                    // six 1s, then a 1 where the stuffed 0 belongs
      hs_send;
      hs_recv;
      check(!r_ok, $sformatf("USB: device answered an IN token with a wrong stuff bit (%0d bytes, PID %02x)",
                             r_pkt.size(), r_pkt.size() ? r_pkt[0] : 8'h00));
      gap;
      // SETUP with a wrong stuff bit, then an intact DATA0: no ACK, the record reported bad
      bad0 = fw_bad;
      setups0 = fw_setups;
      h_pkt = '{8'h2D, t[7:0], t[15:8]};
      h_bad_stuff = 2;
      hs_send;
      u_data = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h12, 8'h00};
      hs_data(8'hC3, 0);
      hs_recv;
      check(!r_ok, "USB: device ACKed a SETUP whose token had a wrong stuff bit");
      gap;
      // OUT with a wrong stuff bit, then an intact zero-length DATA1: no ACK either
      h_pkt = '{8'hE1, t[7:0], t[15:8]};
      h_bad_stuff = 2;
      hs_send;
      u_data.delete();
      hs_data(8'h4B, 0);
      hs_recv;
      check(!r_ok, "USB: device ACKed an OUT whose token had a wrong stuff bit");
      gap;
      repeat (15000) @(posedge clk);
      check(fw_setups == setups0, $sformatf("USB: firmware took %0d SETUP(s) from a token with a wrong stuff bit", fw_setups - setups0));
      check(fw_bad == bad0 + 2, $sformatf("USB: firmware saw %0d bad records after the bad tokens, expected 2", fw_bad - bad0));
      ctl_read;                           // and the device still works
      check(ctl_in.size() == 18, $sformatf("USB: device descriptor after the bad tokens: %0d bytes", ctl_in.size()));
      $display("  address 0x3F: IN, SETUP and OUT tokens with a wrong stuff bit (bytes intact) ignored");
    end

    fw_run = 0;
    check(contention == 0, $sformatf("USB: host and device drove the bus at the same time for %0d clocks", contention));
    check(r_bad == 0, "USB: stuffing errors in the device's packets");
    check(tt_min >= 2.0 && tt_max <= 7.5, $sformatf("USB: device turnaround %0.2f to %0.2f bit times, allowed 2 to 7.5", tt_min, tt_max));
    $display("  %0d SETUPs, %0d IN packets ACKed, %0d records (up to %0d at once); turnaround %0.2f to %0.2f bit times",
             fw_setups, fw_acks, fw_records, fw_max_pile, tt_min, tt_max);

    if (errors == 0) begin
      $display("PASS");
      $finish;
    end else $fatal(1, "FAILED with %0d error(s)", errors);
  end

  initial begin
    #60ms;
    $fatal(1, "FAILED: timeout");
  end
endmodule
