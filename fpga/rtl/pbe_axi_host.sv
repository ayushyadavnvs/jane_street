// pbe_axi_host: the chip's host port driven from an AXI4-Lite bus (D119). Test
// infrastructure for the FPGA prototype, not part of the chip.
//
// The ARM cores (or the simulation backend of host/pbe) write the bytes of one SPI transaction
// into a TX FIFO and start it; the sequencer drives SCK, CS_n and MOSI (or D0..D3 in quad mode)
// into the chip's ui_in and samples MISO (Q0..Q3) on uo_out, exactly as the testbenches' host
// (pbe_v1/test/tb_host.svh) and the RP2350 do. Received bytes go to an RX FIFO.
//
// A transaction is XFER = {R, W}: W bytes written (the command byte and any data, popped from
// the TX FIFO), then R bytes read (0x00 sent, the bytes received pushed into the RX FIFO).
// So a register write is W = 2, R = 0; a register read W = 1, R = 1; a burst read of n FIFO
// bytes W = 1, R = n. If the TX FIFO runs empty during the write bytes, or the RX FIFO is full
// before a read byte, the sequencer waits with SCK low (the chip's port is static: SCK may
// pause anywhere), so transactions longer than the FIFOs can be streamed.
//
// Two helpers for protocols faster than software (D124):
//   - FLOW (CTRL[9:8]): before each data byte of a write, wait while the chip's TX-full pin
//     of the selected engine (uo_out[6 + e]) is high. A burst into a FIFO data register then
//     never overflows the chip's 16-byte TX FIFO (Ethernet and WS2812 transmit).
//   - DRAIN (CTRL[11:10]): while no software transaction is waiting, and engine e's RX-data
//     pin (uo_out[4 + e]) is high, the sequencer itself reads RX_COUNT (0x0A + e) and then
//     exactly that many bytes of the FIFO (0x16 / 0x26, the chip's rule: never more than
//     RX_COUNT in a burst) into a third FIFO, the drain FIFO (DRAINDATA). Ethernet receive at
//     1.25 MB/s, logic-analyser captures. A drain gets a turn between software transactions,
//     and inside a FLOW burst: while the burst waits for the chip's TX FIFO, the peripheral
//     ends it (CS_n high), drains, and goes on with a new transaction that repeats the command
//     byte (a FIFO data register streams, so the split bursts write the same bytes). FLOW is
//     only for bursts into a streaming register (0x07, 0x16, 0x26).
//
// One clock domain: the bus, the sequencer and the chip all run on the same clock (60 MHz on
// the boards), so nothing crosses a clock domain. SCK's half period is SCK_DIV clocks
// (at least 4: the chip needs SCK <= clk / 8). A beat: data out, SCK_DIV clocks with SCK low,
// SCK rises and MISO is sampled in the same clock, SCK_DIV clocks high, SCK falls. CS_n falls
// SCK_DIV clocks before the first beat and rises SCK_DIV clocks after the last, then stays
// high at least SCK_DIV clocks.
//
// Registers (32 bits, byte offsets; reset values in brackets):
//   0x00 ID        R   0x50424548 ("PBEH")
//   0x04 VERSION   R   0x00010000
//   0x08 CTRL      RW  [0] QUAD: 4 lanes (set it after the chip's HOSTCFG write; the chip
//                          switches at the next CS_n high) [0]
//                      [1] CHIP_RESET: 1 holds the chip's rst_n low [0]
//                      [2] IRQ_EN: the chip's IRQ drives `irq` [0]
//                      [3] DONE_IRQ_EN: the end of a transaction drives `irq` [0]
//                      [9:8] FLOW per engine [0]; [11:10] DRAIN per engine [0]
//                      [12] EXT_HOST: the chip's host port is driven from outside (the
//                          `ext_host` output switches ui_in[5:0] to board pins in
//                          pbe_fpga_core: an RP2040/RP2350 board can play the Tiny Tapeout
//                          demo board's RP2350, D127); the sequencer's outputs are unused [0]
//                      W1, read as 0: [4] RECOVER: 8 SCK pulses with CS_n high (the chip's
//                          quad-mode recovery), [5] flush the TX FIFO, [6] flush the RX FIFO,
//                          [7] flush the drain FIFO
//   0x0C SCK_DIV   RW  [15:0] SCK half period in clocks; values below 4 act as 4 [4]
//   0x10 STATUS    R   [0] BUSY (a software transaction or recovery waiting or running),
//                      [1] CHIP_IRQ (uo_out[1], held while CS_n is low), [2] DONE,
//                      [3] TX empty, [4] TX full, [5] RX empty, [6] RX full, [7] ERR (XFER
//                      written while busy), [15:8] uo_out, [23:16] the protocol pins
//                      (uio_in), [31:24] uio_oe
//   0x14 TXDATA    W   [7:0] push a byte into the TX FIFO
//   0x18 RXDATA    R   [7:0] the oldest RX byte, popped by the read; [31] = 1: the FIFO was
//                      empty (nothing popped)
//   0x1C XFER      W   [15:0] W, [31:16] R: start a transaction (ignored, and ERR set, while
//                      busy; ignored if W = 0). It waits for a drain transaction to finish.
//   0x20 LEVELS    R   [15:0] bytes in the TX FIFO, [31:16] bytes in the RX FIFO
//   0x24 IRQSTAT   RW1C [0] DONE (a software transaction or recovery ended), [1] ERR;
//                      read [2] CHIP_IRQ
//   0x28 TIMER     R   free-running clock counter (wraps at 2**32)
//   0x2C CLK_HZ    R   the clock frequency, the CLK_HZ parameter
//   0x30 FIFO_DEPTH R  bytes each FIFO's memory holds
//   0x34 DRAINDATA R   [7:0] the oldest drained byte, popped; [31] = 1: empty; [30:28] the
//                      engine it came from is not recorded (drain one engine at a time)
//   0x38 DRAINLEVEL R  [15:0] bytes in the drain FIFO, [31:16] drain bursts done (wraps)
//
// irq = (IRQ_EN & CHIP_IRQ) | (DONE_IRQ_EN & DONE). Unmapped reads return 0; the AXI
// responses are always OKAY.
`default_nettype none
module pbe_axi_host #(
    parameter int CLK_HZ = 60_000_000,
    parameter int FIFO_AW = 11  // 2048-byte FIFOs (one RAMB18 each)
) (
    input  wire logic        clk,
    input  wire logic        resetn,
    // AXI4-Lite slave
    input  wire logic [7:0]  s_axi_awaddr,
    input  wire logic        s_axi_awvalid,
    output logic        s_axi_awready,
    input  wire logic [31:0] s_axi_wdata,
    input  wire logic [3:0]  s_axi_wstrb,
    input  wire logic        s_axi_wvalid,
    output logic        s_axi_wready,
    output logic [1:0]  s_axi_bresp,
    output logic        s_axi_bvalid,
    input  wire logic        s_axi_bready,
    input  wire logic [7:0]  s_axi_araddr,
    input  wire logic        s_axi_arvalid,
    output logic        s_axi_arready,
    output logic [31:0] s_axi_rdata,
    output logic [1:0]  s_axi_rresp,
    output logic        s_axi_rvalid,
    input  wire logic        s_axi_rready,
    output logic        irq,
    // the chip's host port
    output logic        chip_rst_n,  // CTRL.CHIP_RESET, to be ANDed with the system reset
    output logic        ext_host,    // CTRL.EXT_HOST
    output logic [5:0]  host_ui,     // ui_in[5:0]: {D3, D2, D1, MOSI/D0, CS_n, SCK}
    input  wire logic [7:0]  uo_out,
    input  wire logic [7:0]  uio_in,
    input  wire logic [7:0]  uio_oe
);
  localparam logic [31:0] ID = 32'h5042_4548;
  localparam logic [31:0] VERSION = 32'h0001_0000;
  localparam logic [15:0] DEPTH = 16'(1 << FIFO_AW);

  // ---------------- registers ----------------
  logic        quad, chip_reset, irq_en, done_irq_en;
  logic [1:0]  flow, drain_en;
  logic        ext_host_q;
  logic [15:0] sck_div;
  logic        done, err, done_set, done_clr, err_set, err_clr;
  logic [31:0] timer;
  logic        chip_irq;
  logic [15:0] drain_bursts;

  // ---------------- FIFOs ----------------
  logic        tx_push, tx_pop, tx_empty, tx_full, tx_flush;
  logic        rx_push, rx_pop, rx_empty, rx_full, rx_flush;
  logic        dr_push, dr_pop, dr_empty, dr_full, dr_flush;
  logic [7:0]  tx_q, rx_q, dr_q, tx_din, rx_din;
  logic [15:0] tx_level, rx_level, dr_level;

  pbe_axi_fifo #(.AW(FIFO_AW)) u_txf (
      .clk, .rst(!resetn || tx_flush), .push(tx_push), .din(tx_din), .pop(tx_pop),
      .q(tx_q), .empty(tx_empty), .full(tx_full), .level(tx_level));
  pbe_axi_fifo #(.AW(FIFO_AW)) u_rxf (
      .clk, .rst(!resetn || rx_flush), .push(rx_push), .din(rx_din), .pop(rx_pop),
      .q(rx_q), .empty(rx_empty), .full(rx_full), .level(rx_level));
  pbe_axi_fifo #(.AW(FIFO_AW)) u_drf (
      .clk, .rst(!resetn || dr_flush), .push(dr_push), .din(rx_din), .pop(dr_pop),
      .q(dr_q), .empty(dr_empty), .full(dr_full), .level(dr_level));

  // ---------------- sequencer ----------------
  typedef enum logic [2:0] {S_IDLE, S_CS_SETUP, S_FETCH, S_LO, S_HI, S_CS_HOLD, S_CS_IDLE}
      state_t;
  state_t      st;
  logic [15:0] cnt;            // clocks left in the current phase
  logic [15:0] w_left, r_left; // bytes still to send / read
  logic [7:0]  tx_sh, rx_sh;
  logic [2:0]  beat;           // beats left in this byte after the current one
  logic        reading;        // the current byte is a read byte
  logic        recovering;     // the 8-pulse recovery (CS_n high)
  logic        sck, cs_n;
  logic        sw_pending, rec_pending;  // a software transaction / recovery waits to start
  logic [15:0] xfer_w, xfer_r;
  logic        first_byte;     // the next byte is the command byte
  logic [3:0]  flow_ok;        // clocks the selected TX-full pins have been low (saturates)
  // drain: owner of the running transaction, its phase (0: RX_COUNT, 1: the bytes), engine
  logic        drain, drain_ph, drain_e, drain_next;
  logic [4:0]  drain_cnt;
  logic        sw_resume;      // a software burst was split for a drain: go on with it
  logic        resend_cmd;     // its next byte is the command byte again
  logic        prefer_drain;   // a software transaction just ended: a waiting drain goes first
  logic [7:0]  sw_cmd;         // the software transaction's command byte
  logic [15:0] sw_w_rem, sw_r_rem;  // a split burst's bytes still to send / read

  wire [15:0] half = (sck_div < 16'd4) ? 16'd4 : sck_div;
  wire        last_phase = (cnt <= 16'd1);
  wire        sw_busy = sw_pending || rec_pending || sw_resume || (st != S_IDLE && !drain);
  wire [7:0]  drain_cmd = drain_ph ? (drain_e ? 8'h26 : 8'h16) : (drain_e ? 8'h0B : 8'h0A);

  // MOSI / D0..D3: quad puts tx_sh[7:4] on D3..D0, single puts tx_sh[7] on MOSI
  assign host_ui = {quad ? tx_sh[7:5] : 3'b000, quad ? tx_sh[4] : tx_sh[7], cs_n, sck};
  assign chip_rst_n = !chip_reset;
  assign ext_host = ext_host_q;

  // the chip's IRQ is uo_out[1] while CS_n is high (in quad mode it is Q1 while CS_n is low)
  always_ff @(posedge clk) begin
    if (!resetn) chip_irq <= 1'b0;
    else if (cs_n) chip_irq <= uo_out[1];
  end

  // flow control: the TX-full pins must have been low for 4 clocks in S_FETCH. The previous
  // byte's last SCK edge was SCK_DIV (>= 4) clocks before S_FETCH; the chip's TX-full output
  // follows it 6 clocks later (2 synchronizer stages, the byte's write pulse, the FIFO push,
  // its count), so 4 + 4 clocks cover it with 2 to spare (tb_eth's host waits 6).
  wire flow_wait = !drain && (w_left != 0) && !first_byte && !resend_cmd && (flow_ok < 4'd4);
  always_ff @(posedge clk) begin
    if (!resetn || st != S_FETCH || |(flow & uo_out[7:6])) flow_ok <= '0;
    else if (flow_ok != 4'hF) flow_ok <= flow_ok + 1'b1;
  end
  // a read byte needs room for its byte, counting the one pushed as the previous byte ended
  // (a drain burst checks its room before it starts)
  wire fetch_ok = (w_left != 0) ? (drain || resend_cmd || (!tx_empty && !flow_wait))
                                : (drain || rx_level < DEPTH);
  assign tx_pop = (st == S_FETCH) && !drain && !resend_cmd && (w_left != 0) && fetch_ok;

  // a drain burst may start: enabled, the engine's RX-data pin high, room for 16 bytes
  wire [1:0] drain_want = drain_en & uo_out[5:4];
  wire       drain_room = dr_level <= DEPTH - 16'd17;
  wire       drain_sel = (drain_want == 2'b11) ? drain_next : drain_want[1];
  wire       drain_go = |drain_want && drain_room;
  // split a FLOW burst that is waiting on a full TX FIFO when a drain is wanted
  wire       split = !drain && !first_byte && !resend_cmd && (w_left != 0) && |(flow & uo_out[7:6])
                     && drain_go;

  always_ff @(posedge clk) begin
    if (!resetn) begin
      st         <= S_IDLE;
      cnt        <= '0;
      w_left     <= '0;
      r_left     <= '0;
      tx_sh      <= '0;
      rx_sh      <= '0;
      beat       <= '0;
      reading    <= 1'b0;
      recovering <= 1'b0;
      first_byte <= 1'b0;
      sck        <= 1'b0;
      cs_n       <= 1'b1;
      rx_push    <= 1'b0;
      dr_push    <= 1'b0;
      rx_din     <= '0;
      done_set   <= 1'b0;
      drain      <= 1'b0;
      drain_ph   <= 1'b0;
      drain_e    <= 1'b0;
      drain_next <= 1'b0;
      drain_cnt  <= '0;
      drain_bursts <= '0;
      sw_resume  <= 1'b0;
      resend_cmd <= 1'b0;
      prefer_drain <= 1'b0;
      sw_cmd     <= '0;
      sw_w_rem   <= '0;
      sw_r_rem   <= '0;
    end else begin
      rx_push  <= 1'b0;
      dr_push  <= 1'b0;
      done_set <= 1'b0;
      if (cnt != 0) cnt <= cnt - 1'b1;
      case (st)
        S_IDLE: begin
          sck <= 1'b0;
          if (drain_go && (prefer_drain || !(sw_pending || sw_resume))) begin
            // drain: read RX_COUNT first
            drain      <= 1'b1;
            drain_ph   <= 1'b0;
            drain_e    <= drain_sel;
            drain_next <= !drain_sel;
            prefer_drain <= 1'b0;
            w_left     <= 16'd1;
            r_left     <= 16'd1;
            recovering <= 1'b0;
            first_byte <= 1'b1;
            cs_n       <= 1'b0;
            cnt        <= half;
            st         <= S_CS_SETUP;
          end else if (sw_resume) begin             // the rest of a split burst
            sw_resume  <= 1'b0;
            resend_cmd <= 1'b1;
            w_left     <= sw_w_rem + 1'b1;          // the command byte again
            r_left     <= sw_r_rem;
            drain      <= 1'b0;
            first_byte <= 1'b1;
            cs_n       <= 1'b0;
            cnt        <= half;
            st         <= S_CS_SETUP;
          end else if (sw_pending) begin
            w_left     <= xfer_w;
            r_left     <= xfer_r;
            recovering <= 1'b0;
            drain      <= 1'b0;
            first_byte <= 1'b1;
            cs_n       <= 1'b0;
            cnt        <= half;
            st         <= S_CS_SETUP;
          end else if (rec_pending) begin
            recovering <= 1'b1;
            drain      <= 1'b0;
            tx_sh      <= '0;
            beat       <= 3'd7;   // 8 pulses
            cnt        <= half;
            st         <= S_LO;
          end
        end
        S_CS_SETUP: if (last_phase) st <= S_FETCH;
        S_FETCH: begin  // load the next byte (wait for TX data / RX room)
          if (split) begin
            sw_resume <= 1'b1;
            sw_w_rem  <= w_left;
            sw_r_rem  <= r_left;
            prefer_drain <= 1'b1;
            cnt       <= half;
            st        <= S_CS_HOLD;
          end else if (fetch_ok) begin
            reading    <= (w_left == 0);
            first_byte <= 1'b0;
            resend_cmd <= 1'b0;
            if (first_byte && !drain && !resend_cmd) sw_cmd <= tx_q;
            tx_sh      <= (w_left == 0) ? 8'h00 : drain ? drain_cmd : resend_cmd ? sw_cmd : tx_q;
            if (w_left != 0) w_left <= w_left - 1'b1;
            else r_left <= r_left - 1'b1;
            beat       <= quad ? 3'd1 : 3'd7;
            cnt        <= half;
            st         <= S_LO;
          end
        end
        S_LO: if (last_phase) begin  // SCK rises; sample Q
          sck   <= 1'b1;
          rx_sh <= quad ? {rx_sh[3:0], uo_out[3:0]} : {rx_sh[6:0], uo_out[0]};
          cnt   <= half;
          st    <= S_HI;
        end
        S_HI: if (last_phase) begin  // SCK falls; next beat, or the byte is done
          sck   <= 1'b0;
          tx_sh <= quad ? {tx_sh[3:0], 4'h0} : {tx_sh[6:0], 1'b0};
          cnt   <= half;
          if (beat != 0) begin
            beat <= beat - 1'b1;
            st   <= S_LO;
          end else if (recovering) begin
            st <= S_CS_IDLE;
          end else begin
            if (reading) begin
              rx_din <= rx_sh;
              if (!drain) rx_push <= 1'b1;
              else if (!drain_ph) drain_cnt <= rx_sh[4:0];
              else dr_push <= 1'b1;
            end
            st <= (w_left == 0 && r_left == 0) ? S_CS_HOLD : S_FETCH;
          end
        end
        S_CS_HOLD: if (last_phase) begin
          cs_n <= 1'b1;
          cnt  <= half;
          st   <= S_CS_IDLE;
        end
        S_CS_IDLE: if (last_phase) begin
          if (drain && !drain_ph && drain_cnt != 0) begin  // the bytes: exactly RX_COUNT
            drain_ph   <= 1'b1;
            w_left     <= 16'd1;
            r_left     <= 16'(drain_cnt);
            first_byte <= 1'b1;
            cs_n       <= 1'b0;
            cnt        <= half;
            st         <= S_CS_SETUP;
          end else begin
            if (drain && drain_ph) drain_bursts <= drain_bursts + 1'b1;
            if (!drain && !sw_resume) begin
              done_set     <= 1'b1;
              prefer_drain <= 1'b1;
            end
            drain      <= 1'b0;
            recovering <= 1'b0;
            st         <= S_IDLE;
          end
        end
        default: st <= S_IDLE;
      endcase
    end
  end

  // ---------------- AXI4-Lite ----------------
  // One write at a time: the address and data are accepted together, then the response.
  logic        aw_ok, w_ok;
  logic [7:0]  aw_addr_q;
  logic [31:0] w_data_q;

  assign s_axi_bresp = 2'b00;
  assign s_axi_rresp = 2'b00;

  wire       wr_fire = aw_ok && w_ok && !s_axi_bvalid;
  wire [7:0] wa = aw_addr_q;

  always_ff @(posedge clk) begin
    if (!resetn) begin
      aw_ok <= 1'b0;
      w_ok  <= 1'b0;
      aw_addr_q <= '0;
      w_data_q  <= '0;
      s_axi_bvalid <= 1'b0;
    end else begin
      if (s_axi_awready && s_axi_awvalid) begin
        aw_ok <= 1'b1;
        aw_addr_q <= s_axi_awaddr;
      end
      if (s_axi_wready && s_axi_wvalid) begin
        w_ok <= 1'b1;
        w_data_q <= s_axi_wdata;
      end
      if (wr_fire) begin
        aw_ok <= 1'b0;
        w_ok  <= 1'b0;
        s_axi_bvalid <= 1'b1;
      end else if (s_axi_bvalid && s_axi_bready) s_axi_bvalid <= 1'b0;
    end
  end
  assign s_axi_awready = !aw_ok && !s_axi_bvalid;
  assign s_axi_wready  = !w_ok && !s_axi_bvalid;

  // register writes (wstrb is ignored: software writes whole 32-bit words)
  always_ff @(posedge clk) begin
    if (!resetn) begin
      quad        <= 1'b0;
      chip_reset  <= 1'b0;
      irq_en      <= 1'b0;
      done_irq_en <= 1'b0;
      flow        <= 2'b00;
      drain_en    <= 2'b00;
      ext_host_q  <= 1'b0;
      sck_div     <= 16'd4;
      sw_pending  <= 1'b0;
      rec_pending <= 1'b0;
      xfer_w      <= '0;
      xfer_r      <= '0;
      tx_flush    <= 1'b0;
      rx_flush    <= 1'b0;
      dr_flush    <= 1'b0;
      tx_push     <= 1'b0;
      tx_din      <= '0;
      done_clr    <= 1'b0;
      err_clr     <= 1'b0;
      err_set     <= 1'b0;
    end else begin
      tx_flush <= 1'b0;
      rx_flush <= 1'b0;
      dr_flush <= 1'b0;
      tx_push  <= 1'b0;
      done_clr <= 1'b0;
      err_clr  <= 1'b0;
      err_set  <= 1'b0;
      // the sequencer takes a waiting transaction / recovery when it is idle
      if (st == S_IDLE && sw_pending) sw_pending <= 1'b0;
      else if (st == S_IDLE && rec_pending) rec_pending <= 1'b0;
      if (wr_fire) begin
        case (wa[7:2])
          6'h02: begin  // CTRL
            quad        <= w_data_q[0];
            chip_reset  <= w_data_q[1];
            irq_en      <= w_data_q[2];
            done_irq_en <= w_data_q[3];
            flow        <= w_data_q[9:8];
            drain_en    <= w_data_q[11:10];
            ext_host_q  <= w_data_q[12];
            if (w_data_q[4] && !sw_busy) rec_pending <= 1'b1;
            tx_flush    <= w_data_q[5];
            rx_flush    <= w_data_q[6];
            dr_flush    <= w_data_q[7];
          end
          6'h03: sck_div <= w_data_q[15:0];
          6'h05: begin  // TXDATA
            tx_push <= 1'b1;
            tx_din  <= w_data_q[7:0];
          end
          6'h07: begin  // XFER
            if (sw_busy) err_set <= 1'b1;
            else if (w_data_q[15:0] != 0) begin
              sw_pending <= 1'b1;
              xfer_w     <= w_data_q[15:0];
              xfer_r     <= w_data_q[31:16];
            end
          end
          6'h09: begin  // IRQSTAT, write 1 to clear
            done_clr <= w_data_q[0];
            err_clr  <= w_data_q[1];
          end
          default: ;
        endcase
      end
    end
  end
  wire _unused_wr = &{1'b0, s_axi_wstrb, wa[1:0], tx_full, dr_full};

  always_ff @(posedge clk) begin
    if (!resetn) begin
      done <= 1'b0;
      err  <= 1'b0;
    end else begin
      if (done_set) done <= 1'b1;
      else if (done_clr) done <= 1'b0;
      if (err_set) err <= 1'b1;
      else if (err_clr) err <= 1'b0;
    end
  end

  // reads: one at a time, the data registered (a RXDATA / DRAINDATA read pops in that clock)
  always_ff @(posedge clk) begin
    if (!resetn) begin
      s_axi_rvalid <= 1'b0;
      s_axi_rdata  <= '0;
    end else begin
      if (s_axi_arvalid && s_axi_arready) begin
        s_axi_rvalid <= 1'b1;
        case (s_axi_araddr[7:2])
          6'h00: s_axi_rdata <= ID;
          6'h01: s_axi_rdata <= VERSION;
          6'h02: s_axi_rdata <= {19'b0, ext_host_q, drain_en, flow, 4'b0, done_irq_en, irq_en,
                                 chip_reset, quad};
          6'h03: s_axi_rdata <= {16'b0, sck_div};
          6'h04: s_axi_rdata <= {uio_oe, uio_in, uo_out, err, rx_full, rx_empty, tx_full,
                                 tx_empty, done, chip_irq, sw_busy};
          6'h06: s_axi_rdata <= {rx_empty, 23'b0, rx_q};
          6'h08: s_axi_rdata <= {rx_level, tx_level};
          6'h09: s_axi_rdata <= {29'b0, chip_irq, err, done};
          6'h0A: s_axi_rdata <= timer;
          6'h0B: s_axi_rdata <= 32'(CLK_HZ);
          6'h0C: s_axi_rdata <= 32'(DEPTH);
          6'h0D: s_axi_rdata <= {dr_empty, 23'b0, dr_q};
          6'h0E: s_axi_rdata <= {drain_bursts, dr_level};
          default: s_axi_rdata <= '0;
        endcase
      end else if (s_axi_rvalid && s_axi_rready) s_axi_rvalid <= 1'b0;
    end
  end
  assign s_axi_arready = !s_axi_rvalid;
  assign rx_pop = s_axi_arvalid && s_axi_arready && (s_axi_araddr[7:2] == 6'h06);
  assign dr_pop = s_axi_arvalid && s_axi_arready && (s_axi_araddr[7:2] == 6'h0D);
  wire _unused_rd = &{1'b0, s_axi_araddr[1:0]};

`ifdef PBE_AXI_TRACE
  // simulation trace of the sequencer's transactions (define PBE_AXI_TRACE)
  always @(posedge clk) begin
    if (st == S_CS_SETUP && cnt == half)
      $display("%t pbe_axi_host: %s w %0d r %0d%s", $time, drain ? (drain_ph ? "drain data" : "drain count") :
               "software", w_left, r_left, resend_cmd ? " (resumed)" : "");
    if (st == S_FETCH && split) $display("%t pbe_axi_host: split", $time);
    if (dr_push) $display("%t pbe_axi_host: drained %02x", $time, rx_din);
    if (st == S_HI && last_phase && beat == 0 && drain && !drain_ph && reading)
      $display("%t pbe_axi_host: drain count %0d", $time, rx_sh[4:0]);
  end
`endif

  always_ff @(posedge clk) begin
    if (!resetn) timer <= '0;
    else timer <= timer + 1'b1;
  end

  assign irq = (irq_en && chip_irq) || (done_irq_en && done);
endmodule
`default_nettype wire
