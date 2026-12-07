# The PBE against RP2040 PIO and TI PRU-ICSS

The competition asks entrants to "look at the PIO state machines on the RP2040 or the PRU cores
on TI's Sitara parts, and consider what you'd do differently". This document gives our answer.
D2 already notes that the PBE follows PIO's idea of instructions made from protocol primitives,
"we deliberately differ from it ... instead of copying it". The sections below say where it
differs, where PIO or PRU is better, and why we chose otherwise.

**Updated 2026-12-07 to the current design:** 8×4 tiles at 60 MHz, a 256-word SRAM per engine
with `PAGE` (D82, D83), CRC up to 32 bits (D91), Manchester coding and clock recovery (D90,
D101), the quad host port (D89), the engine-to-engine link (D102), CAN's bit-synchronous coder
(D66-D74), and what the blind generality benchmark showed about the instruction set
(`docs/GENERALITY.md`). The first version (commit `b9d3317`) described the 48 MHz, 6×4-tile
design with 128 shared flip-flop words; it is in git history.

## Sources

- **RP2040:** *RP2040 Datasheet*, Raspberry Pi Ltd, chapter 3 "PIO": §3.1 Overview, §3.2
  Programmer's Model, §3.4 Instruction Set, §3.5 Functional Details (side-set, FIFO joining,
  autopush/autopull, clock dividers, GPIO mapping, forced and EXEC'd instructions).
  <https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf>
- **PRU-ICSS:** *AM335x PRU-ICSS Reference Guide*, Texas Instruments, SPRUHF8A, and the PRU-ICSS
  chapter of the *AM335x Technical Reference Manual* (SPRUH73).
- **PBE:** `src/pbe_engine.sv` (instruction set, header comment), `src/tt_um_pbe.sv` (register
  map), `pbe_v1/README.md`, `docs/WRITEUP.md`, and `docs/DESIGN_DECISIONS.md` (D#).

The external facts below are the documented, headline features of each part. See the last
section for how far each one could be checked.

## Side by side

| | RP2040 PIO | AM335x PRU-ICSS | PBE (this design) |
|---|---|---|---|
| **What it is** | Two PIO blocks inside a microcontroller | Two 32-bit RISC cores inside an application processor | Two protocol engines that are the whole chip: an ASIC on 8×4 Tiny Tapeout tiles, IHP 130 nm, 60 MHz (D82, D92) |
| **Machines** | 4 state machines per block, 8 in all | 2 PRU cores | 2 engines (D3) |
| **Instruction set** | 9 instructions (JMP, WAIT, IN, OUT, PUSH, PULL, MOV, IRQ, SET), 16 bits each | General 32-bit load/store RISC with 32-bit instructions: arithmetic, logic, branches, memory access, multiply | 8 opcodes, 16 bits: `[15:13] OP | [12:4] ARG | [3:0] DLY`. `EXT` (opcode 111) has 8 sub-ops for CRC, status, compare jumps, line-coder control and the `PAGE` prefix; `FLAG` action 3 holds `MOV` (D5, D6, D40, D67, D83) |
| **Instruction memory** | 32 instructions per block, shared by its 4 state machines | 8 KB instruction RAM per core (2K instructions), plus 8 KB data RAM per core and 12 KB shared RAM | 256 × 16-bit words per engine, each an IHP SRAM macro, 512 in all (D82). Jumps have 6-bit targets in their own 64-word page; a one-shot `PAGE p` prefix reaches the other three, inserted by the assembler (D83). Programs load anywhere (`START_PC`). The host can only write it (D14). A flip-flop fallback of 64 words per engine is kept (`PBE_PMEM_FF`) |
| **Data registers** | 32-bit OSR and ISR, 32-bit scratch X and Y | 32 general registers (R0–R31) of 32 bits | 8-bit OSR and ISR, one 8-bit X counter (D9, D32). No adder |
| **Timing model** | One instruction per (divided) clock. A 5-bit field is shared between a delay and side-set. Clock divider 16.8 fractional | One instruction per 200 MHz clock for most instructions; timing comes from counting instructions | Each instruction issues on a tick (one clock every `CLKDIV + 1`, 16-bit integer divider) and then idles `DLY` (0–15) ticks (D5, D7). Blocked instructions are checked every clock, and the divider restarts when they complete (D7). Instructions run from a prefetched instruction register: at `CLKDIV` ≥ 1 timing is exactly `(DLY+1)(CLKDIV+1)`; at `CLKDIV` 0 a taken jump costs one clock (D50). With the line coder on, the coder keeps its own bit time and instructions run every clock |
| **FIFOs** | 4 × 32-bit TX and RX per state machine, can be joined into one 8-deep FIFO; autopush/autopull at a set bit count; DMA | No FIFOs to the host; data moves through memory (data RAM, shared RAM, SoC memory over the system bus) | 16 × 8-bit TX and RX per engine (D10). Explicit `PULL`/`PUSH`, no autopull (D32); `PULL NOWAIT`; `MARK`/`REWIND` resend from a held read position (D70). Sticky RX-overflow status with an IRQ (D33). Byte counts and a TX-only flush (D43). An engine-to-engine link chains engine e's RX FIFO into the other engine's TX FIFO, 32 bytes, no host (D102) |
| **Pin mapping** | Base and count per group (OUT, SET, IN, side-set) and a JMP pin, over the GPIO bank | Direct I/O through R30 (out) and R31 (in); enhanced GPIO modes (parallel capture, shift in, shift out) | Pins relative to a per-engine `PIN_BASE` (mod 8), a separate `JMP_PIN`, and a per-pin `PIN_OWN` mask choosing the engine that drives each pin (D8, D15). Every pin action covers push-pull, release and open drain (`OUTOD`). Inputs are sampled on both clock edges for the Manchester receiver (D90) |
| **IRQ and flags** | 8 IRQ flags per block that state machines set, clear and wait on; some reach the processor's interrupts | Interrupt controller (INTC) mapping system events to the PRUs and the host | 8 flags; each engine sees 4 through `FLAG_BASE`, so two programs never collide but can share flags on purpose (D11, BUG-017). `WAIT FLAG`, `JMP FLAG0/FLAG1`, `FLAG n, IRQ` to the host; the host sets and clears single flags (`FLAG_SET`/`FLAG_CLR`) |
| **CRC** | None | Done in software on the core | A CRC unit per engine: any polynomial up to 32 bits, init 0 or all ones, reflected output, fed by `OUT` and/or `IN` bits, `NOCRC` per instruction, a settable "good" value for inverted CRCs, inverted output, bytes loadable into the OSR (D29, D41, D91). Used by Modbus, 1-Wire, SMBus PEC, USB, CAN (CRC-15), HDLC, Ethernet (CRC-32) and DShot |
| **Parity** | None | Software | Send and receive parity in two flip-flops; `OUTPAR`, odd/even/none (D30) |
| **Line coding** | None: NRZI, Manchester or bit stuffing is written in instructions | None in the core | A line coder per engine (`pbe_line`): NRZ, NRZI and Manchester; three stuffing rules (6 ones for USB, 5 ones for HDLC, 5 equal bits for CAN), switchable mid-frame; flag-delimited frames; differential pair with SE0; SYNC hunt; byte or bit transfers; its own bit timer; Manchester receive clock recovery that meets 10BASE-T's ±13.5 ns jitter limit (D39, D90, D94, D101). Plus a bit-synchronous coder for CAN (`pbe_bsync`): one bit timer, readback, arbitration, error flags, TEC/REC, bus-off (D66, D68, D74) |
| **Timeouts** | None in hardware: a WAIT waits for ever unless another state machine or the CPU intervenes | Software counters or the IEP timer | `TIMEOUT` per engine: a `WAIT`, `PULL` or `PUSH` blocked that many ticks is abandoned with no side effects, and the engine jumps to `TIMEOUT_PC` (D31). It ends SPI-peripheral transactions (D35), tells Modbus frame gaps apart (D47) and times Ethernet's link pulses (D93) |
| **Compare and branch on data** | `JMP X!=Y`, `JMP X--` / `Y--`, `JMP !X`; `OUT X, n` then `JMP !X` branches on data bits | Full ALU | `JEQ`/`JNE` (ISR against OSR), `JLINE` (line coder saw a frame end), `JCRCBAD` (D40, D48). No jump on a data bit (the benchmark's first limit, below) |
| **Host interface** | Memory-mapped on the system bus; DMA; the CPU can `EXEC` an instruction | System bus (OCP) both ways; the host loads and controls the cores | An SPI peripheral with 1 or 4 data lines each way (SCK ≤ clk / 8 = 7.5 MHz: 0.94 MB/s single, 3.75 MB/s quad) and a 7-bit register map; programs load through `PM_ADDR_H`/`PM_ADDR`/`PM_DATA` in one burst per engine (D12, D13, D82, D89). Status and IRQ pins on `uo_out` |
| **Cost and target** | A peripheral sharing a microcontroller die with CPUs, RAM and other I/O | A subsystem of a large application processor | The whole chip: 389,114 µm² of standard cells plus 2 × 28,127 µm² of SRAM, 36.9 % of an 8×4 die, routed at 60 MHz with +1.19 ns of slow-corner setup slack (GDS run 43698688003). 60 MHz gives 10BASE-T exactly 6 clocks per bit and low-speed USB 40 (D92) |

## What PIO and PRU do better

- **Side-set.** PIO can drive up to 5 pins as a side effect of any instruction, at no extra
  cycle. The PBE drives one pin per `PIN` instruction, so a clock edge and a data change cost two
  instructions, or the line coder's pair mode for complementary pins. The blind benchmark shows
  the cost: I2S and DShot600 are exact only because every path through the program was balanced
  by hand to the same number of clocks, including around a `PAGE` prefix (BUG-183), and each
  rate is its own program (D111, D112). Side-set is one of the four upgrades the benchmark
  points to.
- **Branching on data.** PIO can shift bits into X (`OUT X, n`) and test them (`JMP !X`), and
  has two scratch registers. The PBE's `JMP` tests pins, flags, X and the FIFO, never a bit of
  OSR or ISR, and it has one counter. IR NEC transmit needed a spare pin as a 1-bit scratch
  register (D109); MIDI in classifies a byte by testing the wire while its bits arrive (D107);
  Wiegand needs both engines to watch two pins, count bits and time out a frame (D110).
- **Arithmetic.** PRU has a full ALU; the PBE has none, so LIN's checksum and ID parity are
  computed by the host (D108). PIO has no adder either, but its two 32-bit scratch registers and
  `MOV` with bit reversal and inversion cover more cases than the PBE's 8-bit X.
- **More machines.** PIO has 8 state machines; the PBE has 2. D3 chose two because the
  protocols then needed no more and area was 15–21 %. The cost shows where one protocol needs
  two things watched at once: the I2C target (D37) and the Wiegand reader (D110) take both
  engines, and nothing else can run beside them.
- **Autopull and autopush, wider registers.** PIO refills the OSR without an instruction, and
  its 32-bit shift registers handle words. The PBE spends a `PULL`/`PUSH` per byte and hides it
  in a delay. D32 records why: every protocol then had a gap at byte boundaries, and if one
  ever does not, autopull is the cheaper fix than wider registers.
- **No jump penalty.** A PIO `JMP` takes one cycle. A taken jump at `CLKDIV` 0 costs the PBE one
  clock more, the price of cutting the program-memory path in two (D50). Programs at
  `CLKDIV` ≥ 1, and the line coder's bit timing, see no change.
- **DMA and the CPU bus.** PIO's FIFOs feed DMA on a 32-bit bus, and the CPU can `EXEC` any
  instruction. The PBE's host is off chip on an SPI link, so a host write takes microseconds.
  USB's turnaround is met only because the engine answers tokens itself (D42), and Ethernet
  needs the quad port and a host that streams 1.25 MB/s each way without pausing more than the
  16-byte FIFO covers, 12.8 µs (D89, D93).
- **PRU: a full processor.** A 32-bit RISC core with 8 KB of program memory, multiply and data
  memory runs protocol stacks, not just bit timing. The PBE's 256 words per engine hold one
  protocol's bit and frame layer; the stack above it (USB descriptors, Ethernet's ARP and ping,
  LIN's checksum) runs on the host.

## Why we chose differently

| Choice | Decision | Reason |
|---|---|---|
| A delay on every instruction, not side-set | D5 | Protocol timing is mostly "do X, then hold". UART TX is 8 words. A 16-bit word has no room for both. The benchmark later showed where side-set would pay off (I2S, DShot), and it is a candidate upgrade, not yet made |
| `WAIT` checked every clock, divider restarts on completion | D7 | A short edge is never missed, and the following bits are timed from the edge. UART RX samples mid-bit with no extra hardware |
| Open drain as a pin action | D8 | I2C, SMBus, 1-Wire, PS/2, SWD and MDIO need no special pins and no pindir tricks |
| Two engines, relative pins and flags | D3, D8, D11 | The same program runs on either engine and on any pins. Two flag-using protocols run side by side without editing either one (BUG-017) |
| CRC, parity, timeout and line coder in hardware | D29–D31, D39, D90, D91 | These are what keep a CPU-free protocol engine from stopping at UART and SPI. Each is general: the CRC unit serves 8 protocols, and the line coder USB, HDLC, CAN and Ethernet. v2's USB-only line unit was retired for this reason (D28) |
| Bit-synchronous coder for CAN | D66 | The one exception: in CAN every node reads each bit back at the sample point, and a node that loses arbitration becomes a receiver within the same bit. The general coder's separate transmit and receive timers and its gap and sync byte before each frame cannot do it. It is counted as protocol-specific hardware (`docs/GENERALITY.md`) |
| A small instruction set on an 8-bit datapath | D2, D9, D32 | PRU's generality costs a RISC core; PIO's 32-bit datapath suits a CPU bus that the PBE does not have. Bytes match the FIFOs and the SPI host link |
| An SPI register port, not a bus | D12, D89 | The chip has no CPU. Any microcontroller, including the Tiny Tapeout demo board's RP2350, drives the port, and the 8 bidirectional pins stay free for protocols. The quad mode gives the 3.75 MB/s Ethernet needs over the same pins |
| A program memory per engine in SRAM | D62, D82, D83 | 128 shared flip-flop words were full (USB 64, SWD 64, CAN 61, Modbus 62) and half the chip. Two 256-word SRAMs give 4× the words for less area, and `PAGE` keeps 6-bit jump targets |

## What our architecture makes possible

**Implemented and tested:**

- **USB low speed in one engine, with no processor in the bit-level loop.** `usb_dev.pbe`
  (64 words) checks PID, address and endpoint, receives data through the line coder (NRZI,
  unstuffing, CRC16 at its residue) and answers every token with ACK, NAK, STALL or data in about
  3 bit times (3.01–3.15 bit times at 60 MHz, D92; allowed 2–7.5). The host firmware works at
  its own pace behind USB's NAK flow control (D42, D49). `tb_usb` enumerates the device from a
  host model at ±1.5 %. On PIO the same job needs code for NRZI, stuffing and CRC, which its
  instruction set does not provide in hardware.
- **10BASE-T Ethernet, transmit and receive, with the line coding, CRC and clock recovery on
  chip.** `eth_tx.pbe` (52 words) and `eth_rx.pbe` (17 words): Manchester at 6 clocks per bit,
  the FCS (CRC-32) generated and checked, link pulses, clock recovery that meets the 802.3
  jitter limit in the independent stress test (D93, D101). The host only builds and parses
  frames. PIO would have to recover the clock and compute CRC-32 in instructions or on the CPU.
- **CAN with no processor in the bit loop.** `can_node.pbe` is a CAN 2.0A node (2.0B tolerant) in
  61 words: arbitration, readback, ACK and the error rules (error flags, TEC/REC, error-passive,
  bus-off) are done by the bit-synchronous coder (D66-D74). Tested against two reference nodes
  from 125 kbit/s to 1 Mbit/s, with two engines as two nodes.
- **27 protocols as programs**, 20 of them written after the hardware they run on existed with
  no RTL change, including the 8 protocols of a blind benchmark listed before any attempt
  (`docs/GENERALITY.md`).
- **Two protocols at once.** `tb_pbe` Test 3 runs UART on engine 0 and I2C on engine 1. Test 6
  runs a 1-Wire Search ROM on engine 0 (at word 130, `START_PC` ≥ 128) and I2C on engine 1, from
  two host processes sharing the host port. `tb_debug` runs JTAG and SWD at once; `tb_eth` runs
  Ethernet transmit and receive in full duplex through one host port.
- **One protocol feeding another.** The engine-to-engine link (D102) lets a UART on engine 0
  drive an I2C controller on engine 1: the UART ↔ I2C bridge runs I2C transactions from
  commands typed on a UART with no host transaction after setup (D103, `tb_bridge`).
- **Cooperation through shared flags.** In the I2C target, the two engines share one flag
  window: a watcher engine flags START and STOP while the bit engine shifts data, and the host
  ACKs or NACKs an address by clearing a flag or restarting the bit engine (D37).
- **Passive watching.** `i2c_watch.pbe` (8 words) watches SDA and SCL and drives nothing; the
  logic analyser (`la_capture.pbe`) samples 4 channels with level and edge triggers (D86).

**Proposed, not built:**

- **Protocol sniffing.** A sniffer that logs another bus's decoded traffic to the host, as
  `i2c_watch.pbe` does for START and STOP. The input path, FIFOs and the line coder's receive
  side exist; a sniffer program per protocol has not been written (`docs/STATUS.md`, plan
  item 5).
- **Fault injection.** With the line coder off, a program can produce any bit pattern: wrong
  stuffing, a bad CRC (a fixed `OSR` instead of `OSRCRC`), short pulses or missing stop bits,
  to test other devices against malformed traffic. Today such faults come from our testbench
  models (for example `h_bad_stuff` in `tb_usb.sv`, BUG-040), not from a PBE program.
- **The four instruction-set upgrades** the benchmark points to: a jump on a data bit, an
  add-with-carry or up-counter, a wait on either of two pins, side-set (`docs/GENERALITY.md`;
  the owner's decision before the RTL freeze). Three of them are things PIO already has.
- **An automatic reply** (a frame queued in advance, sent a set time after a received frame
  ends), designed in D116 for USB full speed and useful to any request/response protocol.

## How far the external facts were checked

The datasheet and reference-guide hosts were blocked when this document was first written
(network policy), so the documents could not be fetched again. Web search results confirmed
these points:

- **RP2040:** two PIO blocks with four state machines each; a 32-instruction memory shared by
  the four; ISR, OSR, X and Y; the nine instructions; TX and RX FIFOs per state machine;
  autopull and side-set (the SDK's register definitions).
- **AM335x PRU-ICSS:** 32-bit load/store RISC at 200 MHz; 8 KB instruction RAM and 8 KB data
  RAM per PRU; 12 KB shared RAM; R30/R31 as output and input; a single-cycle multiplier with
  accumulator; an INTC; the MII_RT Ethernet module.

Not re-checked: PIO's 5-bit delay/side-set field, FIFO joining to 8, the 16.8 divider, the count
of 8 IRQ flags, and the `OUT X` / `JMP !X` pattern and `MOV` bit reversal added in this update.
Also not re-checked: the PRU's enhanced GPIO modes, and whether PRU-ICSS has any CRC hardware
outside the cores, for example in MII_RT's Ethernet frame handling. The "CRC: done in software"
entry describes the PRU cores only. Check these against the datasheets above before quoting
them outside this repository.
