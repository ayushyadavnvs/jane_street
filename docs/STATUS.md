# Project status and hand-off

The starting point for anyone (person or AI session) picking up the work. Read `CLAUDE.md` first,
then this file. Details live in `docs/DESIGN_DECISIONS.md` (the why), `docs/BUG_LOG.md` (every bug)
and `verify/golden-model/REPORT.md` (the verification record). The submission write-up is
`docs/WRITEUP.md`. Last updated 2026-12-06.

## The project

- **What:** the Programmable Bit Engine (PBE), an entry in Jane Street's protocol-emulator ASIC
  competition. Two programmable engines run protocols as programs loaded at run time; a host talks
  to the chip over an SPI register port.
- **Process and size:** Tiny Tapeout, IHP SG13CMOS5L (130 nm), **8x4 tiles** (confirmed by Jane
  Street and Tiny Tapeout for the March 2027 shuttle).
- **Deadline:** 18 January 2027. Planned RTL freeze: about 3 January.
- **Clock:** **60 MHz** on `main` (D92), met in layout at every corner (latest GDS run
  43698688003: +1.19 ns setup slack at the slow corner).

## What `main` contains

- Two engines, each with its own **256-word IHP SRAM** program memory (D82) and the `PAGE` prefix
  for programs over 64 words (D83); CRC unit (up to 32 bits, D91), parity, timeouts, 16-byte
  FIFOs, shared flags; line coder (NRZ/NRZI/Manchester, bit stuffing, differential pair, D90);
  CAN bit-synchronous block on both engines; quad host port (D89).
- **10BASE-T Ethernet TX and RX** programs with `tb_eth` (D93), HDLC NRZI (D94), the receive
  clock-recovery redesign (D101, BUG-151), and the round-3 verification (D95–D100, BUG-138–160:
  1,000-seed differential, formal, vectors, coverage 219/219, mutation 14/14, stress).
- **Engine-to-engine FIFO link** (D102, off by default): engine e's RX FIFO feeds the other
  engine's TX FIFO, so one engine can hand bytes to the other; the **UART ↔ I2C bridge** on it
  (D103, `tb_bridge`); coverage follow-ups (D104); BUG-166–174.
- **27 protocols as programs** (see the table in `README.md`): UART, SPI controller and
  peripheral (modes 0-3), I2C controller and target, SMBus PEC, 1-Wire, Modbus RTU, WS2812, USB
  low-speed device, CAN 2.0A (2.0B tolerant), JTAG, SWD, PS/2 host, 24-bit GPIO expander, logic
  analyser / waveform generator, quad SPI, HDLC (NRZ and NRZI), 10BASE-T Ethernet, and the blind
  benchmark's DMX512, MIDI, LIN, IR NEC, Wiegand, I2S, DShot600 and MDIO.
- **Blind generality benchmark** (`docs/GENERALITY.md`, D106-D115, BUG-175-187): 8 protocols
  listed and committed before any attempt (856050e); all 8 run as programs with no RTL change,
  4 with a stated limit. The limits point to four general ISA upgrades (below). Of all 27
  protocols, 20 are programs written after their hardware existed; only CAN needs
  protocol-specific hardware.
- **Last GDS run on main's hardware** (run 43698688003, commit d5e4461, 8x4, 60 MHz): gds,
  precheck, gl_test and gl_regression passed; LVS, antenna and routing DRC clean; setup slack
  slow / typ / fast +1.19 / +2.53 / +3.36 ns, hold +0.60 / +0.29 / +0.11 ns; utilization 36.9 %
  (standard cells 389,114 µm², macros 56,254 µm²); 49 max-slew and 11 max-cap warnings (not
  failures). The run before (57d1c4c, without the link) had only +0.24 ns at the slow corner: the
  margin moves with placement, so every RTL addition needs a GDS run.

## Open branches

| Branch | Tip | State |
|---|---|---|
| `feature/ethernet` | 4a42e56 | **Merged into `main`** after its 60 MHz GDS run passed. |
| `verify/ethernet` | 6453473 | Merged (through `feature/ethernet`). |
| `feature/bridge` | d5e4461 | **Merged into `main`** after its GDS run and gl_regression passed. |
| `verify/ethernet-download` | d37d0de | Only a transport copy of the verification bundle. **Can be deleted** (owner to confirm). |
| `learn/notes` | 709b06a | The owner's learning notes from the tutor session. Not for merging. |
| `feature/fpga` | 9c36d3c | **Merged into `main`** (7cc50e6): FPGA prototype (`fpga/`) and host software (`host/`), D117-D129, BUG-188-196; the Vivado build-script fixes BUG-197 and BUG-198 followed on `main`. No change to `src/`. |
| `docs/writeup` | (this change) | The submission documents: `docs/WRITEUP.md`, `docs/GETTING_STARTED.md`, `docs/BOARD_PARTS.md`, the draft `docs/AI_USAGE.md` (not linked, for the owner's review), figures, README, STATUS and the website (D130, D131). No change to `src/`. Waiting for the owner's review; not to be merged without it. |

Waiting to be merged: `docs/writeup` (owner's review).

## Open issues

- **60 MHz timing:** met: +1.19 ns of setup slack at the slow corner in the latest run (the run
  before the link had only +0.24 ns, so the margin moves with placement). Watch it on every GDS
  run.
- **BUG-165:** the formal induction proof of the Manchester receive timer's range is incomplete
  (simulation and bounded checks pass). For the next verification round.
- **Ethernet limits** (documented in the round-3 report): a worst-case full-duplex 1514-byte frame
  full of escaped bytes exceeds the quad host port's bandwidth; the host must keep the TX FIFO fed
  (a 30 µs stall corrupts the frame, and it is reported). No analog/compliance testing yet.
- **Coverage:** the 4 unhit RTL lines (the host clearing CAN status bits 5–7 and an unused register
  address) are now covered (D104). Branch/expression/toggle misses still need a review pass before
  the freeze.
- **FPGA prototype and host software** (on `main`, D117-D129): written and checked in
  simulation (lint, the SRAM model against IHP's, the chip's benches on it, 16 cocotb tests of
  the library and examples against the RTL, the RP2350 module under MicroPython, a Yosys
  resource estimate). The owner's first two Vivado 2022.2 builds (KV260) stopped at block-design
  validation; the scripts were fixed (BUG-197, BUG-198) and the rerun is pending. Timing at
  60 MHz in the fabric is unknown; nothing has run on a board yet: `fpga/README.md` is the
  bring-up plan.
- **Submission documents** (branch `docs/writeup`): drafted. Open for the owner: the board
  results section of `docs/WRITEUP.md` (§10.1), the review of the draft `docs/AI_USAGE.md`, and
  the open questions listed in that branch's hand-off.
- **Not yet done:** the FPGA bring-up with real devices; demo videos; the final submission
  package.

## Plan, in order (one background session at a time)

1. Verification of the FIFO link and the bridge (`docs/BRIDGE_VERIFICATION_TODO.md`).
2. CAN-to-CAN gateway: not planned (owner, 15 November); its design stays in
   `docs/BRIDGE_VERIFICATION_TODO.md` §7.
3. **Owner to decide: ISA upgrades from the benchmark's limits** (`docs/GENERALITY.md`), as
   one batch with one GDS run, by about mid-December, or none: a jump on a data bit (IR NEC
   transmit's scratch pin), an add-with-carry or up-counter (LIN's checksum and parity on the
   host), a wait on either of two pins (Wiegand on both engines), side-set (hand-balanced timing
   in I2S and DShot). Room: 36.9 % utilization, +1.19 ns slow-corner setup slack.
4. Check the 49 max-slew and 11 max-cap warnings of the last GDS run (which nets, and whether
   they cost timing margin).
5. Demos: live protocol monitor and fault injection (programs).
6. FPGA prototype on the KV260 and ZedBoard: written and merged (`fpga/README.md`); next the
   owner's Vivado rerun after BUG-197/198 (`fpga/build.sh kv260`), then the bring-up order in
   `fpga/README.md` (UART, SPI flash, I2C, 1-Wire, USB on the KV260's hub, CAN, Ethernet), and
   its results into `docs/WRITEUP.md` §10.1.
7. RTL freeze (about 3 January), final verification pass, final GDS + gate-level runs, the
   submission package (datasheet, verification evidence, demo videos, GitHub Pages site).

## Waiting on the owner

- Whether to make the ISA upgrades (item 3 of the plan).
- The UltraScale+ board model (a new `bd_<board>` proc, top and XDC: `fpga/vivado/build.tcl`).
  PYNQ is not needed (the library maps `/dev/mem` or UIO itself).
- The KV260 Pmod's connector numbering (`host/examples/pin_finder.py`, bring-up step 0).
- Ethernet demo parts: RJ45 jack with integrated magnetics (e.g. HR911105A), a fast comparator
  (e.g. TLV3501).
- Reply from Jane Street on how supporting material (docs, verification reports, videos) is
  submitted.
- Paper: which paper and venue (methodology, architecture or open-silicon), if any.

## How work is done here

- **`CLAUDE.md` rules:** every decision in `DESIGN_DECISIONS.md` and every bug in `BUG_LOG.md` in
  the same change; `make test` in `pbe_v1/` before every push; commits authored as Ayush Yadav with
  no AI attribution lines.
- **Before every push of RTL work** also run `make test-verilator` and both lint commands from
  `.github/workflows/regression.yaml` (a missed lint once broke CI: BUG-114).
- **Layout flow:** the `gds` and `gl_regression` workflows run only when started by hand. Only the
  owner starts them. `gl_regression` follows a `gds` run automatically.
- **Sessions:** one background work session at a time, each on its own branch; the orchestrating
  session reviews (structure, numbering, authorship, `make test`, lint, CI, area/timing) and asks
  the owner before merging into `main`. Deeper verification is handed to a separate verifier
  through a `*_VERIFICATION_TODO.md` file.
- **Tools:** Icarus 12 and Verilator 5.020 for `make test`; the OSS CAD Suite 2026-07-27
  (Verilator 5.051, SymbiYosys) for coverage and formal, with the system Icarus kept first on PATH.
