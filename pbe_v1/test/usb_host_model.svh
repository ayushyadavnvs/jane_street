// The USB low-speed host model of tb_usb (moved here unchanged so that the FPGA prototype's
// simulation, fpga/sim/usb_host_bench.sv, enumerates a device with the same host, D121).
// The including module provides: clk, bus[7:0] (the resolved pins: D- = bus[0], D+ = bus[1]),
// uio_oe, ext_drive[7:0] / ext_val[7:0] (the host drives pins 0 and 1 through them), BIT_NS,
// USB_CLK (chip clocks per bit) and the task check(ok, msg).
  // ---------------- USB helpers ----------------
  // CRC16 over u_data (the PID is not covered): returns the field, low byte sent first
  logic [7:0] u_data[$];
  function automatic logic [15:0] usb_crc16();
    logic [15:0] c, f;
    logic [7:0] b;
    c = 16'hFFFF;
    foreach (u_data[i]) begin
      b = u_data[i];
      for (int k = 0; k < 8; k++) c = {c[14:0], 1'b0} ^ ((b[k] ^ c[15]) ? 16'h8005 : 16'h0);
    end
    for (int k = 0; k < 16; k++) f[k] = ~c[15-k];
    return f;
  endfunction
  // token bytes 2 and 3 for an address and endpoint (CRC5: poly 0x05, init all ones, inverted)
  function automatic logic [15:0] usb_tok(input logic [6:0] addr, input logic [3:0] ep);
    logic [10:0] v;
    logic [4:0]  c, f;
    v = {ep, addr};
    c = 5'h1F;
    for (int k = 0; k < 11; k++) c = {c[3:0], 1'b0} ^ ((v[k] ^ c[4]) ? 5'h05 : 5'h0);
    for (int k = 0; k < 5; k++) f[k] = ~c[4-k];
    return {f, v};
  endfunction

  // ---------------- USB host model: send ----------------
  logic [7:0] h_pkt[$];   // PID and the rest, without SYNC
  real h_pct = 0;         // bit rate error in percent
  int  h_bad_stuff = 0;   // the first stuffed bit: 1 leave it out, 2 send it as a 1 (wrong value)
  realtime t_host_j;      // when the host's last EOP turned to J
  task automatic hs_line(input int st);  // 0 SE0, 1 J, 2 K
    ext_drive[1:0] = 2'b11;
    ext_val[0] = st == 1;
    ext_val[1] = st == 2;
  endtask
  task automatic hs_send;
    real tb;
    int k, ones;
    logic [7:0] cur;
    tb = BIT_NS / (1.0 + h_pct / 100.0);
    k = 1;  // J
    ones = 0;
    for (int i = -1; i < h_pkt.size(); i++) begin
      cur = (i < 0) ? 8'h80 : h_pkt[i];
      for (int b = 0; b < 8; b++) begin
        if (!cur[b]) k = 3 - k;
        hs_line(k);
        #(tb);
        ones = cur[b] ? ones + 1 : 0;
        if (ones == 6) begin
          if (h_bad_stuff != 1) begin
            if (h_bad_stuff != 2) k = 3 - k;  // a stuffed 0 changes the level, a wrong 1 keeps it
            hs_line(k);
            #(tb);
          end
          h_bad_stuff = 0;
          ones = 0;
        end
      end
    end
    hs_line(0);
    #(2 * tb);
    hs_line(1);
    t_host_j = $realtime;
    #(tb);
    ext_drive[1:0] = 2'b00;
  endtask
  task automatic hs_keepalive;  // a bare EOP, as a low-speed host sends every millisecond
    hs_line(0);
    #(2 * BIT_NS);
    hs_line(1);
    #(BIT_NS);
    ext_drive[1:0] = 2'b00;
  endtask

  // ---------------- USB host model: receive ----------------
  // Waits up to 16 bit times for the device; decodes with the chip's clock (USB_CLK a bit),
  // re-centring on every D- edge. r_pkt gets the bytes (PID first), r_ok says a packet came.
  logic [7:0] r_pkt[$];
  bit r_ok;
  real tt_min = 1e9, tt_max = 0;
  int r_bad = 0;
  task automatic hs_recv;
    int phase, ones, nbits, wait_clk;
    bit last, prev, in_sync, b, se0;
    logic [7:0] sh;
    real tt;
    r_pkt.delete();
    r_ok = 0;
    wait_clk = 0;
    while (!(bus[1] && !bus[0]) && wait_clk < 16 * USB_CLK) begin  // K starts the SYNC
      @(posedge clk);
      wait_clk++;
    end
    if (bus[1] && !bus[0]) begin : got_k
    tt = ($realtime - t_host_j) / BIT_NS;
    if (tt < tt_min) tt_min = tt;
    if (tt > tt_max) tt_max = tt;
    phase = 0;
    ones = 0;
    nbits = 0;
    last = 0;   // D- is low (K)
    prev = 1;   // the level before SYNC: J
    in_sync = 1;
    se0 = 0;
    while (!se0) begin
      @(posedge clk);
      if (bus[0] != last) begin
        last = bus[0];
        phase = 0;
      end else phase++;
      if (phase % USB_CLK == USB_CLK / 2) begin
        if (!bus[0] && !bus[1]) se0 = 1;
        else begin
          b = (bus[0] == prev);
          prev = bus[0];
          if (in_sync) begin
            if (b) begin
              in_sync = 0;
              ones = 1;
            end
          end else if (ones == 6) begin
            if (b) begin
              r_bad++;
              $display("  FAIL: USB host: device sent no stuffed 0 after six 1s");
            end
            ones = 0;
          end else begin
            sh = {b, sh[7:1]};
            nbits++;
            ones = b ? ones + 1 : 0;
            if (nbits % 8 == 0) r_pkt.push_back(sh);
          end
        end
      end
    end
    // EOP: SE0 for 2 bits (we saw it at mid-bit), then J
    wait_clk = USB_CLK / 2;
    while (!bus[0] && !bus[1]) begin
      @(posedge clk);
      wait_clk++;
    end
    check(wait_clk >= 2 * USB_CLK - 4 && wait_clk <= 2 * USB_CLK + 4,
          $sformatf("USB host: device EOP SE0 lasted %0d clocks", wait_clk));
    check(bus[0] && !bus[1], "USB host: no J after the device's SE0");
    check(nbits % 8 == 0, $sformatf("USB host: device packet of %0d bits", nbits));
    repeat (40) @(posedge clk);
    check(uio_oe[1:0] == 2'b00, "USB host: device did not release the bus after its EOP");
    r_ok = 1;
    end
  endtask

  // ---------------- transactions ----------------
  logic [6:0] dev_addr = 0;
  int n_timeouts = 0;
  task automatic hs_token(input logic [7:0] pid, input logic [6:0] addr);
    logic [15:0] t;
    t = usb_tok(addr, 0);
    h_pkt = '{pid, t[7:0], t[15:8]};
    hs_send;
  endtask
  task automatic hs_data(input logic [7:0] pid, input bit flip);  // u_data with its CRC16
    logic [15:0] c;
    c = usb_crc16();
    h_pkt.delete();
    h_pkt.push_back(pid);
    foreach (u_data[i]) h_pkt.push_back(u_data[i]);
    h_pkt.push_back(c[7:0]);
    h_pkt.push_back(c[15:8]);
    if (flip) h_pkt[1] = h_pkt[1] ^ 8'h04;
    hs_send;
  endtask
  task automatic gap;  // between transactions: a little time, sometimes a keep-alive
    repeat (200) @(posedge clk);
  endtask

  // the request of the next control transfer (array ports are not supported by Icarus 12)
  logic [7:0] req[$];

  // SETUP stage: retried until the device ACKs (a host gives up after 3 errors)
  task automatic hs_setup;
    int tries;
    tries = 0;
    do begin
      hs_token(8'h2D, dev_addr);
      u_data.delete();
      foreach (req[i]) u_data.push_back(req[i]);
      hs_data(8'hC3, 0);
      hs_recv;
      tries++;
      gap;
    end while (!(r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'hD2) && tries < 3);
    check(r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'hD2, "USB: SETUP not ACKed");
  endtask

  // IN: retried while the device NAKs. in_pkt gets the data, in_res: 0 data, 1 STALL, 2 nothing
  logic [7:0] in_pkt[$];
  int in_res;
  logic [7:0] in_pid;
  bit h_lose_ack = 0;  // the next IN data packet gets no ACK (as if the ACK were lost)
  task automatic hs_in;
    int tries;
    logic [15:0] c, got;
    tries = 0;
    in_res = 2;
    do begin
      hs_token(8'h69, dev_addr);
      hs_recv;
      tries++;
      if (r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'h5A) repeat (400) @(posedge clk);  // NAK
    end while (r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'h5A && tries < 200);
    if (r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'h1E) begin
      in_res = 1;
      gap;
    end else if (r_ok) begin : data
    check(r_pkt.size() >= 3 && (r_pkt[0] == 8'hC3 || r_pkt[0] == 8'h4B),
          $sformatf("USB: IN answered with %0d bytes, PID %02x", r_pkt.size(), r_pkt.size() ? r_pkt[0] : 8'h00));
    in_pid = r_pkt[0];
    u_data.delete();
    for (int i = 1; i + 2 < r_pkt.size(); i++) u_data.push_back(r_pkt[i]);
    c = usb_crc16();
    got = {r_pkt[r_pkt.size()-1], r_pkt[r_pkt.size()-2]};
    check(got == c, $sformatf("USB: device DATA CRC16 %04x, expected %04x", got, c));
    in_pkt.delete();
    foreach (u_data[i]) in_pkt.push_back(u_data[i]);
    in_res = 0;
    if (h_lose_ack) h_lose_ack = 0;
    else begin
      h_pkt = '{8'hD2};  // ACK
      hs_send;
    end
    gap;
    end
  endtask

  // OUT: a data packet with out_data, retried until ACKed
  logic [7:0] out_data[$];
  task automatic hs_out(input logic [7:0] pid);
    int tries;
    tries = 0;
    do begin
      hs_token(8'hE1, dev_addr);
      u_data = out_data;  // (hs_setup uses u_data for the request: BUG-029)
      hs_data(pid, 0);
      hs_recv;
      tries++;
      gap;
    end while (!(r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'hD2) && tries < 3);
    check(r_ok && r_pkt.size() == 1 && r_pkt[0] == 8'hD2, "USB: OUT not ACKed");
  endtask

  // control read: SETUP, IN data stages until a short packet or wLength, OUT status
  logic [7:0] ctl_in[$];
  int ctl_stalled;
  task automatic ctl_read;
    int want;
    logic [7:0] expect_pid;
    want = {req[7], req[6]};
    ctl_in.delete();
    ctl_stalled = 0;
    hs_setup;
    expect_pid = 8'h4B;  // DATA1 first
    begin : stages  // (Icarus 12 has no return in tasks: disable the block instead)
      do begin
        hs_in;
        if (in_res == 1) begin
          ctl_stalled = 1;
          disable stages;
        end
        check(in_res == 0, "USB: no answer to IN in a control read");
        if (in_res != 0) disable stages;
        check(in_pid == expect_pid, $sformatf("USB: data stage PID %02x, expected %02x", in_pid, expect_pid));
        expect_pid = expect_pid ^ 8'h88;  // DATA1 <-> DATA0
        foreach (in_pkt[i]) ctl_in.push_back(in_pkt[i]);
      end while (in_pkt.size() == 8 && ctl_in.size() < want);
      out_data.delete();
      hs_out(8'h4B);  // status stage: OUT DATA1, zero length
    end
  endtask

  // control with no data stage, or a write: SETUP, OUT data, IN status (zero length)
  task automatic ctl_write(input bit with_data);
    hs_setup;
    if (with_data) hs_out(8'h4B);  // out_data holds the data
    hs_in;
    check(in_res == 0 && in_pkt.size() == 0 && in_pid == 8'h4B, "USB: status stage is not a DATA1 ZLP");
  endtask

