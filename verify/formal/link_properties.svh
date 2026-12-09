  // ---- D102 engine-to-engine link: formal properties (appended to tt_um_pbe by link_prepare.py)
  // The host port, the engines and the program memory are free stubs (link_stubs.sv): any
  // register write or read in any clock, any PUSH/PULL/MARK/REWIND. The four pbe_fifo and the
  // link glue are the real RTL.
  reg f_past_valid = 1'b0;
  always @(posedge clk) f_past_valid <= 1'b1;
  initial assume (!rst_n);
  always @(posedge clk) if (f_past_valid) assume (rst_n);
  always @* if (!f_past_valid) assume (!rst_n);

  // the pre-D102 FIFO port expressions (commit 3cca934), for "off is off"
  wire [1:0] f_old_txpush = {wr_en && wr_addr == 7'h26, wr_en && wr_addr == 7'h16};
  wire [1:0] f_old_rxpop  = {rd_done && rd_addr == 7'h26, rd_done && rd_addr == 7'h16};
  wire [1:0] f_old_txflush = flush | ((wr_en && wr_addr == 7'h0E) ? wr_data[1:0] : 2'b00);
  wire [1:0] f_hostpop = {f_old_rxpop[1] && !link_en[1], f_old_rxpop[0] && !link_en[0]};
  wire [1:0] f_rxpop   = f_hostpop | link_mv;
  wire [1:0] f_txpush  = host_txw | {link_mv[0], link_mv[1]};

  genvar f_e;
  for (f_e = 0; f_e < 2; f_e++) begin : f_link
    localparam int O = 1 - f_e;
    always @* if (rst_n) begin
      // a move needs a byte, room (the mark-aware full) and no flush of either end
      if (link_mv[f_e]) begin
        assert (link_en[f_e] && !rx_empty[f_e] && !tx_full[O]);
        assert (!rx_flush[f_e] && !tx_flush[O]);
        assert (!host_txw[O]);                 // never two pushes into one TX FIFO
        assert (!f_hostpop[f_e]);              // never a move and a host pop of one RX FIFO
      end
      // off is off: with the link off the FIFO ports are the pre-D102 expressions
      if (!link_en[f_e]) begin
        assert (!link_mv[f_e]);
        assert (f_rxpop[f_e] == f_old_rxpop[f_e]);
      end
      if (!link_en[O]) assert (f_txpush[f_e] == f_old_txpush[f_e]);
      if (!link_wr[0] && !link_wr[1]) begin
        assert (tx_flush[f_e] == f_old_txflush[f_e]);
        assert (rx_flush[f_e] == flush[f_e]);
      end
      // with the link on, a host read of the RX data register never pops
      if (link_en[f_e]) assert (!f_hostpop[f_e]);
`ifndef LINK_INDUCT
      // LINK_FILL (D102): the two counts, 0..32
      assert (link_fill[f_e*6+:6] == rx_count[f_e*5+:5] + tx_count[O*5+:5]);
      assert (link_fill[f_e*6+:6] <= 6'd32);
`endif
    end
`ifndef LINK_INDUCT
    always @(posedge clk) if (f_past_valid && rst_n && $past(rst_n)) begin
      // conservation: a move takes one byte out of e's RX FIFO and puts it into O's TX FIFO
      if ($past(link_mv[f_e] && !rx_flush[f_e] && !tx_flush[O] && !tx_rewind[O] && !tx_mark[O])) begin
        assert (rx_count[f_e*5+:5] == $past(rx_count[f_e*5+:5]) - 5'd1
                + {4'b0, $past(rx_push[f_e] && !rx_full[f_e])});
        assert (tx_count[O*5+:5] == $past(tx_count[O*5+:5]) + 5'd1
                - {4'b0, $past(tx_pop[O] && !tx_empty[O])});
      end
      // the path length counts every byte: it changes only by engine pushes and pops, host
      // pushes and pops, and flushes (a move leaves it unchanged)
      if ($past(!rx_flush[f_e] && !tx_flush[O] && !tx_rewind[O] && !tx_mark[O]))
        assert (link_fill[f_e*6+:6] == $past(link_fill[f_e*6+:6])
                + {5'b0, $past(rx_push[f_e] && !rx_full[f_e])}
                + {5'b0, $past(host_txw[O] && !tx_full[O])}
                - {5'b0, $past(f_hostpop[f_e] && !rx_empty[f_e])}
                - {5'b0, $past(tx_pop[O] && !tx_empty[O])});
      // backpressure: after a move the RX FIFO is never full (the link drains at its own rate)
      if ($past(link_mv[f_e]) || $past(rx_flush[f_e])) assert (!rx_full[f_e]);
      // a full RX FIFO with the link on in two clocks: the move was blocked last clock
      if (link_en[f_e] && $past(link_en[f_e]) && rx_full[f_e])
        assert ($past(tx_full[O] || host_txw[O] || tx_flush[O] || rx_empty[f_e]));
    end
    // coverage bins (BRIDGE_VERIFICATION_TODO.md 4)
    always @(posedge clk) if (f_past_valid && rst_n) begin
      cover (link_mv[f_e]);
      cover (link_mv[f_e] && $past(tx_full[O]));                  // the consumer just made room
      cover (f_old_txpush[O] && link_en[f_e] && !rx_empty[f_e] && !tx_full[O]);  // host wins
      cover (f_old_rxpop[f_e] && link_en[f_e]);                    // the suppressed host pop
      cover (link_en[f_e] && !rx_empty[f_e] && (rx_flush[f_e] || tx_flush[O]));  // flush gates
      cover (link_flush[f_e] && link_fill[f_e*6+:6] != 0);
      cover (link_wr[f_e] && !wr_data[0] && link_en[f_e] && link_fill[f_e*6+:6] != 0);
      cover (link_en[f_e] && rx_full[f_e]);
      cover (link_fill[f_e*6+:6] == 6'd16);
    end
`endif
  end
`ifndef LINK_INDUCT
  always @(posedge clk) if (f_past_valid && rst_n) cover (link_en == 2'b11 && link_mv == 2'b11);  // a ring
`endif

`ifdef LINK_ORDER
  // Order and integrity end to end (bounded): engine LINK_ORDER pushes 0, 1, 2, ...; with
  // no flush, no host access to that path and no MARK/REWIND on the consumer, the consumer
  // pops exactly 0, 1, 2, ... in order, with the link turned on and off at any time.
  localparam int FE = `LINK_ORDER, FO = 1 - `LINK_ORDER;
  reg [7:0] f_in = 8'd0, f_out = 8'd0;
  always @* if (rst_n) begin
    assume (rx_din[FE*8+:8] == f_in);
    assume (!rx_flush[FE] && !tx_flush[FO] && !host_txw[FO] && !f_old_rxpop[FE]);
    assume (!tx_mark[FO] && !tx_rewind[FO]);
    if (tx_pop[FO] && !tx_empty[FO]) assert (tx_data[FO*8+:8] == f_out);
  end
  always @(posedge clk) if (rst_n) begin
    if (rx_push[FE] && !rx_full[FE]) f_in <= f_in + 8'd1;
    if (tx_pop[FO] && !tx_empty[FO]) f_out <= f_out + 8'd1;
    cover (f_out == 8'd20);
  end
`endif

  // ---- reset (closeout task 5): every register at its reset value after rst_n, and no engine
  // runs until a CTRL write sets its run bit (the host stub may write anything at any time)
  reg [1:0] f_started = 2'b00;
  always @(posedge clk) begin
    if (!rst_n) f_started <= 2'b00;
    else if (wr_en && wr_addr == 7'h00) f_started <= f_started | wr_data[1:0];
    if (rst_n) assert ((run & ~f_started) == 2'b00);
    if (f_past_valid && rst_n) begin
      if ($past(!rst_n)) begin
        assert (run == 2'b00 && irq_pend == 2'b00 && pin_own == 8'h00 && flags == 8'h00);
        assert (flag_base == 6'b100_000 && link_en == 2'b00 && host_quad == 1'b0 && pm_ptr == 10'd0);
        assert (clkdiv == '0 && pin_base == '0 && jmp_pin == '0 && shiftcfg == '0 && start_pc == '0);
        assert (crc_poly == '0 && crc_cfg == '0 && timeout == '0 && line_cfg == '0 && crc_wide == '0);
        assert (coder_cfg == '0 && coder_cfg2 == '0 && sync == '0 && crc_good == '0);
        assert (rx_count == '0 && tx_count == '0);
      end
    end
  end
