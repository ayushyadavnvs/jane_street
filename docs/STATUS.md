# Project status

The Programmable Bit Engine (PBE) as frozen for submission. Read `CLAUDE.md` first if you are
working on the repository. The submission write-up is [`docs/WRITEUP.md`](WRITEUP.md); details live
in `docs/DESIGN_DECISIONS.md` (the why), `docs/BUG_LOG.md` (every bug) and `verify/README.md` (the
verification record).

## The project

- **What:** an entry in Jane Street's protocol-emulator ASIC competition. Two programmable engines
  run protocols as programs loaded at run time; a host talks to the chip over an SPI register port
  (1 or 4 data lanes).
- **Process and size:** Tiny Tapeout, IHP SG13CMOS5L (130 nm), **8x4 tiles**.
- **Clock:** **60 MHz** (D92), met in layout at every corner.

## What the design contains

- Two engines, each with its own **256-word IHP SRAM** program memory (D82) and the `PAGE` prefix
  for programs over 64 words (D83); a CRC unit up to 32 bits (D91), parity, timeouts, 16-byte FIFOs
  with mark and rewind (D70), shared flags; a line coder for NRZ, NRZI and Manchester with bit
  stuffing, differential pair and clock recovery (D90, D101); CAN's bit-synchronous coder (D66);
  the quad host port (D89); the engine-to-engine FIFO link, off at reset (D102).
- **27 protocols as programs** (table in `README.md`), including USB 1.1 low-speed device and
  10BASE-T Ethernet transmit and receive, and the eight protocols of the **blind generality
  benchmark** (`docs/GENERALITY.md`, D106-D115): listed and committed before any attempt, all run
  with `src/` unchanged. 20 of the 27 are programs written after their hardware existed; only CAN
  uses protocol-specific hardware.
- **Toolchain:** the assembler (`pbe_v1/tools/pbe_asm.py`), the host library `host/pbe` (Python on
  a PC or an FPGA's ARM cores, the RTL in simulation, and MicroPython on the demo board's RP2350),
  an FPGA prototype for the Kria KV260 and the ZedBoard (`fpga/`, D117-D129).

## Physical design (latest GDS run, 43698688003, on the frozen RTL)

| | |
|---|---|
| Setup slack (slow / typical / fast) | +1.19 / +2.53 / +3.36 ns |
| Hold slack (slow / typical / fast) | +0.60 / +0.29 / +0.11 ns |
| Utilization | 36.9 % (standard cells 389,114 µm², 2 SRAM macros 56,254 µm²) |
| Checks | Precheck, LVS, antenna and routing DRC clean; `gl_test` and `gl_regression` passed |
| Max-slew / max-cap warnings | 49 / 10 / 5 slew and 11 load pins: SRAM macro pins beyond the macro's characterized slew and load, two standard-cell nets at the slow corner; none on a critical path (D147) |

`src/` has not changed since that run (commit d5e4461).

## Verification (`verify/README.md`)

- 34 directed testbenches (`make test`), every protocol against a model of the device on the other
  side of the wire; the unit benches under Icarus and Verilator with identical logs (D80).
- A golden model compared with the RTL every clock on random programs and traffic, including the
  engine-to-engine link (D136).
- Formal (SymbiYosys): full proofs for the FIFO, the host port and the link's structure and reset
  rules; bounded checks for the line coder, the engine, CAN mode and the Ethernet receiver; the
  Manchester timer's range by enumeration of every reachable state (D135); the Manchester TX -> RX
  round trip at 4, 5, 6, 8 and 20 clocks a bit, both polarities, every payload byte (D146).
- Coverage over every bench of `make test` and two closure benches (D145): 219/219 functional
  bins; line 321/322, branch 617/620, expression 1102/1112, toggle 7593/7846 points; the points
  that cannot be hit and why: `verify/coverage/GAPS.md`. Mutation: 38 of 38 injected faults
  caught; reference vectors; sigrok's decoders on every protocol that has one (UART, SPI, I2C,
  1-Wire, Modbus, WS2812, USB, CAN, JTAG, SWD, PS/2 and the blind benchmark's protocols, D141).
- Gate level: 14 testbenches pass on that run's routed netlist (`make test-gl`, D139), including
  reset/reload (D140).

## How work is done here

- **`CLAUDE.md` rules:** every decision in `DESIGN_DECISIONS.md` and every bug in `BUG_LOG.md` in
  the same change; `make test` in `pbe_v1/` before every push; commits authored as Ayush Yadav with
  no AI attribution lines.
- **Before every push of RTL work** also run `make test-verilator` and both lint commands from
  `.github/workflows/regression.yaml`.
- **Layout flow:** the `gds` and `gl_regression` workflows run only when started by hand, by the
  owner. `gl_regression` follows a `gds` run automatically.
- **Tools:** Icarus 12 and Verilator 5.020 for `make test`; the OSS CAD Suite (Verilator 5.051,
  SymbiYosys) for coverage and formal.
