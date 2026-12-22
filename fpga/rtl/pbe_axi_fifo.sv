// Byte FIFO for pbe_axi_host: first-word-fall-through, block RAM storage (test infrastructure,
// not part of the chip).
//
// The memory has a synchronous read into an output register (q): whenever q is empty, or is
// being popped, and the memory holds a byte, the next byte is read into q. So `q` is valid
// (`!empty`) one clock after the first push, and a pop takes effect at once. A push when full
// and a pop when empty are ignored. `level` counts the bytes held (memory and q, 0..DEPTH+1).
`default_nettype none
module pbe_axi_fifo #(
    parameter int AW = 11  // DEPTH = 2**AW bytes in the memory
) (
    input  wire logic        clk,
    input  wire logic        rst,      // synchronous, also the flush
    input  wire logic        push,
    input  wire logic [7:0]  din,
    input  wire logic        pop,
    output logic [7:0]  q,
    output logic        empty,
    output logic        full,
    output logic [15:0] level
);
  (* ram_style = "block" *) logic [7:0] mem [0:(1 << AW) - 1];
  logic [AW:0] wptr, rptr;
  logic        q_valid;

  wire [AW:0] in_mem = wptr - rptr;
  assign full  = in_mem[AW];  // 2**AW bytes in the memory
  assign empty = !q_valid;
  assign level = 16'(in_mem) + 16'(q_valid);

  wire do_push = push && !full;
  wire do_pop  = pop && q_valid;
  wire rd_mem  = (in_mem != 0) && (!q_valid || do_pop);

  always_ff @(posedge clk) begin
    if (do_push) mem[wptr[AW-1:0]] <= din;
    if (rd_mem) q <= mem[rptr[AW-1:0]];
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      wptr    <= '0;
      rptr    <= '0;
      q_valid <= 1'b0;
    end else begin
      if (do_push) wptr <= wptr + 1'b1;
      if (rd_mem) rptr <= rptr + 1'b1;
      if (rd_mem) q_valid <= 1'b1;
      else if (do_pop) q_valid <= 1'b0;
    end
  end
endmodule
`default_nettype wire
