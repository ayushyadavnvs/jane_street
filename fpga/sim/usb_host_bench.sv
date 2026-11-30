`timescale 1ns / 1ps
// The USB low-speed host of tb_usb (pbe_v1/test/usb_host_model.svh, the same tasks) as a module
// for the FPGA prototype's simulation (D121): when `start` rises it enumerates the device on
// pins 0 (D-) and 1 (D+) the way tb_usb does, with the device firmware running in Python
// (host/examples/usb_device.py over the pbe library and pbe_axi_host), not in the testbench:
//   bus reset and keep-alive, GET_DESCRIPTOR(device) at address 0 (host +1.5 %), SET_ADDRESS,
//   tokens for the old address ignored, GET_DESCRIPTOR(device, configuration 9 and all),
//   SET_CONFIGURATION, an unsupported request STALLed, vendor write and read back, a lost ACK
//   (the same DATA1 sent again), a 10 ms bus reset (address 0 again).
// `done` rises at the end; `errors` counts failed checks; the descriptors are inputs-free
// constants that the Python firmware must serve (the same as tb_usb's).
module usb_host_bench (
    input  logic       clk,
    input  logic [7:0] bus,
    input  logic [7:0] uio_oe,
    input  logic       start,
    output logic [7:0] ext_drive,
    output logic [7:0] ext_val,
    output logic       done,
    output int         errors_out,
    output int         stage      // the step reached, for the log
);
  localparam real BIT_NS = 1.0e9 / 1.5e6;
  localparam int  USB_CLK = 40;  // chip clocks per low-speed bit at 60 MHz

  int errors = 0;
  task automatic check(input bit ok, input string msg);
    if (!ok) begin
      errors++;
      $display("  FAIL: %s", msg);
    end
  endtask

  initial begin
    ext_drive = '0;
    ext_val   = '0;
    done      = 0;
    stage     = 0;
  end
  assign errors_out = errors;

  `include "usb_host_model.svh"

  int contention = 0;
  always @(posedge clk) if ((uio_oe[1:0] & ext_drive[1:0]) != 0) contention++;

  logic [7:0] dev_desc[$], cfg_desc[$];

  initial begin
    dev_desc = '{8'h12, 8'h01, 8'h10, 8'h01, 8'hFF, 8'h00, 8'h00, 8'h08, 8'h34, 8'h12,
                 8'h78, 8'h56, 8'h00, 8'h01, 8'h00, 8'h00, 8'h00, 8'h01};
    cfg_desc = '{8'h09, 8'h02, 8'h12, 8'h00, 8'h01, 8'h01, 8'h00, 8'h80, 8'h32,
                 8'h09, 8'h04, 8'h00, 8'h00, 8'h00, 8'hFF, 8'h00, 8'h00, 8'h00};
    @(posedge start);
    repeat (100) @(posedge clk);
    check(bus[0] && !bus[1] && uio_oe[1:0] == 0, "USB: bus not idle in J with the device released");

    stage = 1;  // bus reset and a keep-alive: nothing comes back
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

    stage = 2;  // GET_DESCRIPTOR(device, 64) at address 0, host at +1.5 %
    h_pct = 1.5;
    req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h40, 8'h00};
    ctl_read;
    check(ctl_in.size() == 18, $sformatf("USB: device descriptor %0d bytes", ctl_in.size()));
    foreach (ctl_in[i]) if (i < 18) check(ctl_in[i] === dev_desc[i], $sformatf("USB: device descriptor byte %0d", i));
    $display("  GET_DESCRIPTOR(device) at address 0: %0d bytes", ctl_in.size());

    stage = 3;  // SET_ADDRESS(0x15)
    h_pct = -1.5;
    req = '{8'h00, 8'h05, 8'h15, 8'h00, 8'h00, 8'h00, 8'h00, 8'h00};
    ctl_write(0);
    #(2ms);                             // USB 2.0 9.2.6.3: the device has 2 ms to switch
    dev_addr = 7'h15;
    hs_token(8'h69, 0);
    hs_recv;
    check(!r_ok, "USB: device answered an IN for address 0 after SET_ADDRESS");
    gap;
    $display("  SET_ADDRESS(0x15); address 0 ignored after it");

    stage = 4;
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

    stage = 5;
    req = '{8'h00, 8'h09, 8'h01, 8'h00, 8'h00, 8'h00, 8'h00, 8'h00};
    ctl_write(0);
    $display("  SET_CONFIGURATION(1)");
    h_pct = -1.5;
    req = '{8'h80, 8'h06, 8'h02, 8'h03, 8'h09, 8'h04, 8'h40, 8'h00};  // a string: not supported
    ctl_read;
    check(ctl_stalled == 1, "USB: unsupported request not STALLed");
    $display("  an unsupported request: STALL");

    stage = 6;  // vendor write of 3 bytes, read back reversed with 0x55 appended
    req = '{8'h40, 8'h01, 8'h00, 8'h00, 8'h00, 8'h00, 8'h03, 8'h00};
    out_data = '{8'hAA, 8'hBB, 8'hCC};
    ctl_write(1);
    h_pct = 1.5;
    req = '{8'hC0, 8'h02, 8'h00, 8'h00, 8'h00, 8'h00, 8'h04, 8'h00};
    ctl_read;
    check(ctl_in.size() == 4 && ctl_in[0] == 8'hCC && ctl_in[1] == 8'hBB && ctl_in[2] == 8'hAA && ctl_in[3] == 8'h55,
          "USB: vendor read did not return the written data");
    $display("  vendor write (OUT data) and read back");

    stage = 7;  // a lost ACK: the same DATA1 packet again
    begin
      logic [7:0] first[$];
      h_pct = 0;
      req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h12, 8'h00};
      ctl_in.delete();
      hs_setup;
      h_lose_ack = 1;
      hs_in;
      check(in_res == 0 && in_pid == 8'h4B && in_pkt.size() == 8, "USB: first DATA1 packet of the descriptor");
      first.delete();
      foreach (in_pkt[i]) first.push_back(in_pkt[i]);
      hs_in;
      check(in_res == 0 && in_pid == 8'h4B, $sformatf("USB: after a lost ACK the device sent PID %02x, expected DATA1 again", in_pid));
      check(in_pkt.size() == first.size(), "USB: resent packet length");
      foreach (first[i]) if (i < in_pkt.size()) check(in_pkt[i] === first[i], $sformatf("USB: resent byte %0d differs", i));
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
      $display("  a lost ACK: the device sent the same DATA1 again");
    end

    stage = 8;  // a 10 ms bus reset: back at address 0
    hs_line(0);
    #(10ms);
    hs_line(1);
    #(BIT_NS);
    ext_drive[1:0] = 0;
    #(1ms);
    dev_addr = 0;
    req = '{8'h80, 8'h06, 8'h00, 8'h01, 8'h00, 8'h00, 8'h40, 8'h00};
    ctl_read;
    check(ctl_in.size() == 18, $sformatf("USB: device descriptor at address 0 after a bus reset: %0d bytes", ctl_in.size()));
    $display("  a 10 ms bus reset: back at address 0");

    check(contention == 0, $sformatf("USB: host and device drove the bus at once for %0d clocks", contention));
    check(r_bad == 0, "USB: stuffing errors in the device's packets");
    check(tt_min >= 2.0 && tt_max <= 7.5, $sformatf("USB: device turnaround %0.2f to %0.2f bit times", tt_min, tt_max));
    $display("  USB host model: %0d error(s), turnaround %0.2f to %0.2f bit times", errors, tt_min, tt_max);
    stage = 9;
    done = 1;
  end
endmodule
