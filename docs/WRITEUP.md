# The Programmable Bit Engine

**A protocol-emulator chip where every protocol is a program.**
Entry for Jane Street's protocol-emulator ASIC competition · Tiny Tapeout, IHP SG13CMOS5L
(130 nm), 8×4 tiles, 60 MHz · Ayush Yadav · repository
[github.com/ayushyadavnvs/jane_street](https://github.com/ayushyadavnvs/jane_street)

This document is for a hardware engineer who has not seen the repository. It explains what the
chip is, how it works, what it has been shown to do and how that was checked, and where it falls
short. Decisions are cited as **D*n*** (`docs/DESIGN_DECISIONS.md`) and bugs as **BUG-*n***
(`docs/BUG_LOG.md`); each has the reasoning or the evidence behind a sentence here.

---

## 1. Summary

The Programmable Bit Engine (PBE) has two small bit-level processors ("engines") that drive,
release and read eight I/O pins. A host (the demo board's microcontroller, or an FPGA) loads a
program into each engine over SPI and then exchanges bytes with it through FIFOs. UART, SPI,
I2C, CAN, USB and 10BASE-T Ethernet are all programs of 8 to 125 words. The hardware contains no
protocol blocks except one (CAN's bit-synchronous coder, said plainly in §5.3); instead it has
general helpers that software on a 60 MHz chip cannot replace: a CRC unit up to 32 bits, parity,
timeouts, and a line coder for NRZ, NRZI and Manchester with bit stuffing and clock recovery.

| | |
|---|---|
| Protocols implemented and tested end to end | **27** (table in §6) |
| Written as programs after their hardware existed, no RTL change | **20 of 27** (§5.3) |
| Blind benchmark: 8 protocols listed and committed before any attempt | **8 of 8 run** with `src/` unchanged; 4 with a stated limit (§5.1) |
| Protocol-specific hardware | **one block**: CAN's bit-synchronous coder (D66, D68, D74) |
| Stretch goals | **USB 1.1 low-speed device** (enumeration by a host model) and **10BASE-T Ethernet** transmit and receive, with the line coding, CRC-32 and clock recovery done on chip (§7) |
| Concurrency | Two protocols at once, one per engine; controller and target roles (SPI, I2C); an engine-to-engine link lets one protocol feed another with no host in the loop (UART ↔ I2C bridge, D102, D103) |
| Clock and layout | 60 MHz; routed with setup slack +1.19 / +2.53 / +3.36 ns (slow / typical / fast) and hold slack positive at every corner; 36.9 % utilization (§9) |
| Program memory | One IHP SRAM macro per engine, 256 × 16 bits each (D82) |
| Verification | 32 testbench files, a golden model compared every clock (1,000 seeds, ~21 million clocks in the latest round), formal proofs, 38 of 38 injected RTL faults caught, coverage bins all hit, two simulators, the full benches on the routed netlist (§8) |
| Process record | 129 design decisions with their alternatives; 198 bugs, each with the code before and after and the test that catches it |

**Where to look:** [`GETTING_STARTED.md`](GETTING_STARTED.md) runs a UART in simulation in
about five minutes. [`BOARD_PARTS.md`](BOARD_PARTS.md) lists what each protocol needs on the
board. [`pbe_v1/README.md`](../pbe_v1/README.md) is the reference (registers, instructions, each
program's host protocol). [`GENERALITY.md`](GENERALITY.md) is the blind benchmark.
[`../verify/README.md`](../verify/README.md) and `verify/golden-model/REPORT.md` are the
verification record.

---

## 2. The problem and the idea

The competition asks for a chip that emulates protocols, and judges first on flexibility: *can
it be reprogrammed to support protocols it wasn't designed for?* Two obvious designs answer this
badly:

- **A set of fixed protocol blocks** (a UART, an SPI master, an I2C master...) is fast and small
  per protocol but cannot learn a new one.
- **A small CPU** bit-banging pins can learn anything in principle, but at a 60 MHz clock it
  cannot keep USB's or Ethernet's bit timing, insert stuffed bits, or compute CRCs at line rate.

The PBE sits between them, close to the RP2040's PIO and TI's PRU (compared in
[`PIO_PRU_COMPARISON.md`](PIO_PRU_COMPARISON.md); that document predates the SRAM, 60 MHz and
Ethernet, so its numbers are from the 48 MHz, 6×4-tile design). The rule that shaped every
decision (D2, D28):

> **General hardware, protocol-specific software.** Hardware is added only for work a program
> cannot do fast enough, and only in a form that more than one protocol uses.

The rule was tested early. A first version (v2) added low-speed USB with a USB-only line unit and
eight USB-only instructions. It worked, and it was retired (D28) because it pulled the engine
away from being general; its lessons are in [`USB_NOTES.md`](USB_NOTES.md) and its code on the
branch `archive/v2-usb`. USB came back later on a general line coder that HDLC, CAN and Ethernet
also use (D39, D90).

Each time a new protocol could not be written as a program, the reason was recorded with the
change it forced (the table "Changes forced by new protocols" at the top of
`DESIGN_DECISIONS.md`). That table is the history of the architecture: SPI split the shift
register into OSR and ISR (D9), I2C forced a larger program memory (D4), Modbus brought the CRC
unit, parity and timeout (D29-D31), USB the line coder and compare instructions (D39, D40), CAN the
bit-synchronous coder (D66), Ethernet Manchester coding, CRC-32, the quad host port and 60 MHz
(D89-D92). Then the protocols stopped forcing changes: the last 20 were programs only.

**Two engines** (D3): enough for two independent protocols, or for one protocol that needs two
things watched at once (an I2C target: one engine watches for START/STOP while the other shifts
bits, D37), or for one protocol feeding another through the link (D102).

---

## 3. Architecture

### 3.1 The chip

![Top-level block diagram](figures/chip.svg)

*Figure 1. The chip. Purple marks hardware added after the first design for USB, CAN and
Ethernet. Not drawn: the engine-to-engine link (D102), which chains engine e's RX FIFO into the
other engine's TX FIFO. Source: `diagrams/pbe-diagrams.html`; the SVGs in `docs/figures/` are
extracted from it by `docs/figures/extract.py`.*

- **Pins.** `ui_in[0..5]`: the host port (SCK, CS_n, D0-D3). `uo_out[0..3]`: MISO (Q0-Q3 in quad
  mode), IRQ and the two engines' running bits; `uo_out[4..7]`: RX-has-data and TX-full per
  engine, which a streaming host watches. `uio[7:0]`: the eight protocol pins.
- **Pin model** (D8, D15). Every pin can be driven high or low, released (high impedance) or
  driven open-drain, by either engine; a `PIN_OWN` mask chooses which engine drives each pin.
  Programs name pins relative to a per-engine `PIN_BASE`, so the same program runs on any pins
  and either engine. Inputs pass two synchronizer flip-flops (D16).
- **Flags** (D11). Eight shared flags; each engine sees four of them through `FLAG_BASE`, so two
  flag-using programs run side by side without editing either, or share flags on purpose
  (BUG-017 is the bug that forced this).
- **Program memory** (D62, D82, D83). Each engine has its own IHP SRAM macro of 256 × 16 bits.
  A jump has a 6-bit target inside its own 64-word page; a one-shot `PAGE p` prefix reaches the
  other pages, and the assembler inserts it.
- **Reset and reload.** `rst_n` resets the configuration, the run bits (both engines stop),
  the flags, the IRQ and the program-memory pointer; the SRAM and FIFO storage is not reset and
  is not trusted after it (header of `src/tt_um_pbe.sv`). The host library treats a reset or a
  deselected design as lost state and reloads programs and settings (`chip.reload()`, D123;
  `pbe_tt.reselect()` on the demo board, D128).

### 3.2 Inside one engine

![Engine internals](figures/engine.svg)

*Figure 2. One engine. The decoder drives every unit; the timing unit stalls the PC or vectors
it to the timeout routine; shifted bits feed the CRC unit; the line coder and the bit-synchronous
coder sit between the shift registers and the pins with their own bit timing.*

- **Timing** (D5, D7, D50). Every instruction issues on a *tick* (one clock in every
  `CLKDIV + 1`, a 16-bit divider per engine) and then idles its 4-bit `DELAY` field more ticks.
  An instruction takes exactly `(DELAY + 1) × (CLKDIV + 1)` clocks, so bit timing is designed by
  counting instructions. `WAIT` checks its condition every clock, not every tick, and restarts
  the tick timer when it completes, so following samples are timed from the edge (UART RX samples
  mid-bit with no extra hardware). Instructions run from a prefetched instruction register: at
  `CLKDIV` 0 a taken jump costs one clock more (D50, the fix that made 48 MHz, later 60 MHz,
  routable).
- **Registers.** An 8-bit OSR (out) and ISR (in), an 8-bit loop counter X. No general ALU: a
  program compares ISR with OSR (`JEQ`/`JNE`) and counts with X. This is the source of two of the
  benchmark's four limits (§5.2).

### 3.3 The shared helpers

These are what let a 16-instruction-set engine run USB and Ethernet. Each one is general, and
the last column shows who uses it.

| Helper | What it does | Decisions | Used by |
|---|---|---|---|
| **CRC unit** (one per engine) | Any polynomial up to 32 bits; initial value 0 or all ones; reflected output; fed by `OUT` bits, `IN` bits or both, `NOCRC` per instruction; "CRC ok" = the register equals a settable `CRC_GOOD` (for CRCs sent inverted); the value readable by the host and loadable into the OSR a byte at a time | D29, D41, D91 | Modbus CRC-16, 1-Wire CRC-8/16, SMBus PEC (CRC-8), USB CRC-16, CAN CRC-15, HDLC CRC-16/X.25, Ethernet CRC-32, DShot's 4-bit checksum |
| **Parity** | Send and receive parity in two flip-flops; odd, even or none (`OUTPAR` then sends a second stop bit) | D30 | Modbus 8E1/8O1/8N2, SWD, PS/2, Wiegand |
| **Timeout vector** | A `WAIT`, `PULL` or `PUSH` blocked for `TIMEOUT` ticks is abandoned with no side effect and the engine jumps to `TIMEOUT_PC` | D31 | SPI peripheral (end of a transaction), Modbus (the 1.5- and 3.5-character gaps), LIN, PS/2, IR NEC, Ethernet link pulses |
| **Line coder** (`pbe_line`) | A serializer with its own bit timer between the shift registers and the pins: NRZ, NRZI, Manchester; bit stuffing after 6 ones, 5 ones or 5 equal bits, switchable mid-frame; flag-delimited frames; differential pair with SE0; SYNC hunt; byte or bit transfers; sample point and resync; Manchester receive clock recovery sampling on both clock edges | D39, D65, D90, D94, D101 | USB (NRZI, stuffing, pair, SYNC), HDLC (stuffing, flags, NRZI), CAN (stuffing), Ethernet (Manchester, SFD hunt, carrier end) |
| **Bit-synchronous coder** (`pbe_bsync`) | One bit timer for transmit and receive, readback, arbitration, error flags, TEC/REC and bus-off, the CAN frame tail, a 2.0B frame follower | D66, D68, D74 | **CAN only** (§5.3) |
| **FIFOs** | 16 × 8 bits, TX and RX per engine; `PULL NOWAIT`; `MARK`/`REWIND` to resend a frame from a held read position; RX overflow reported with an IRQ; byte counts and a TX-only flush for the host | D10, D33, D43, D70 | All; `MARK`/`REWIND` for CAN retransmission |
| **Engine-to-engine link** | Engine e's RX FIFO drains into the other engine's TX FIFO, one byte a clock, a 32-byte path with no new storage; off at reset | D102 | UART ↔ I2C bridge (D103); any program that `PUSH`es can feed any that `PULL`s |
| **Quad host port** | The SPI host port with 4 data lines each way: 16 clocks per byte instead of 64, 3.75 MB/s at 60 MHz; entered by a register bit, left by a register write or 8 SCK pulses with CS_n high | D89 | Ethernet (1.25 MB/s per direction, streamed); any fast host |

### 3.4 The host interface

The host talks to a register map over SPI mode 0 (D12): a command byte, then data bytes with
auto-increment; streaming registers for the FIFOs and the program memory. SCK may be at most
clk / 8 (7.5 MHz at 60 MHz) because of the input synchronizers: 0.94 MB/s on one lane and
3.75 MB/s in quad mode (D89). A program is loaded with three register writes and one burst
(`PM_ADDR_H`, `PM_ADDR`, then the words into `PM_DATA`); a burst can never spill into the other
engine's memory (D82). The full register map is in the header of `src/tt_um_pbe.sv` and in
`pbe_v1/README.md`.

---

## 4. The instruction set

16 bits: `[15:13] OP | [12:4] ARG | [3:0] DELAY` (D5, D6). Eight opcodes:

| OP | Mnemonic | Does |
|---|---|---|
| 000 | `PIN p, DRV0/DRV1/REL/TOG/OUT/OUTOD/OUTPAR/END` | Drive, release or toggle a pin; `OUT` sends the next OSR bit (or hands a byte to the line coder); `OUTOD` open-drain; `OUTPAR` the parity of the bits sent; `END` ends a line-coder frame |
| 001 | `IN p [, NOCRC]` | Shift a pin (or a line-coder byte) into the ISR, the receive parity and the CRC |
| 010 | `WAIT p, LOW/HIGH/RISE/FALL` or `WAIT FLAG n, …` | Block until true, checked every clock |
| 011 | `JMP [cond,] label` | Always, `X--`, pin high/low, TX FIFO empty/ready, FLAG0, FLAG1 |
| 100 | `SET X/OSR, n` | Load the counter or the OSR |
| 101 | `PULL [NOWAIT]` / `PUSH` / `MARK` / `REWIND` | TX FIFO → OSR, ISR → RX FIFO; hold and rewind the TX read position |
| 110 | `FLAG n, SET/CLR/IRQ`, `MOV dst, src` | Shared flags, interrupt the host; register moves (`NOP` is a `MOV` with no destination) |
| 111 | `CRCRST`, `OSRCRC`, `STAT`, `JCRCBAD`, `JEQ`, `JNE`, `JLINE`, `LINECTL`, `PAGE` | CRC restart and bytes into the OSR; status into the ISR; jump on a bad packet, on ISR = / ≠ OSR, on a line-coder frame end; line-coder control; page prefix |

Any instruction can end in `[d]`, d = 0-15 extra ticks. The complete semantics, including the
line-coder interactions, are in `pbe_v1/README.md` ("Instruction set") and the header of
`src/pbe_engine.sv`.

### 4.1 Example 1: UART transmitter, 8 words (`programs/uart_tx.pbe`)

The tick is half a bit (`CLKDIV` 259 at 115200 baud and 60 MHz), so every pair of instructions
is one bit. Timing comes from counting, not from wait loops.

```
        PIN  tx, DRV1        ; idle high
start:  PULL                 ; wait for a byte from the host
        PIN  tx, DRV0        ; start bit: this + SET = 2 ticks = 1 bit
        SET  X, 7
bit:    PIN  tx, OUT         ; data bit, LSB first: OUT + JMP = 1 bit
        JMP  X--, bit
        PIN  tx, DRV1        ; stop bit (with JMP and PULL, >= 1.5 bits)
        JMP  start
```

The same program runs at 9600 baud with `CLKDIV` 3124, unchanged (D115). MIDI out is this
program at 31.25 kbaud (D107).

### 4.2 Example 2: SPI controller, mode 0, 16 words (`programs/spi_ctrl.pbe`)

Full duplex; one SCLK period is four instructions, so the tick is a quarter period. Modes 1-3
are the same instructions reordered (D114).

```
idle:   PULL                 ; wait for the first byte
        PIN  cs, DRV0        ; select the peripheral
next:   SET  X, 7
bit:    PIN  mosi, OUT       ; set data while SCLK is low
        PIN  sclk, DRV1      ; rising edge: both sides sample
        IN   miso
        PIN  sclk, DRV0      ; falling edge: both sides shift
        JMP  X--, bit
        PUSH                 ; the byte read back goes to the host
        JMP  TX_EMPTY, done  ; keep CS low while the host keeps the FIFO fed
        PULL
        JMP  next
done:   PIN  cs, DRV1 [1]    ; deselect
        JMP  idle
```

### 4.3 Example 3: 10BASE-T receiver, 17 words (`programs/eth_rx.pbe`)

Here the line coder does the bit-level work: it recovers the clock from Manchester mid-bit
transitions, hunts for the start-frame delimiter (`SYNC` = 0xD5), ignores link pulses and ends
the frame when the carrier stops. The CRC unit is fed with every byte including the FCS and
compares the result with the CRC-32 residue. The program only moves bytes and frames them for
the host, escaping 0x7E so that the end-of-frame record is unambiguous.

```
        SET  OSR, 0x7E       ; the escape byte (OSR holds it from here on)
        CRCRST
rx:     IN   rd              ; a byte, or the end of the frame (ISR unchanged)
        JLINE fend           ; the coder saw the carrier end
        JNE  plain           ; ISR != 0x7E
        PUSH                 ; a data 0x7E goes to the host twice
        MOV  ISR, OSR
plain:  PUSH
        JMP  rx
fend:   STAT                 ; status: bit 1 = FCS ok, bit 4 = line error, bit 3 = overflow
        MOV  X, ISR
        MOV  ISR, OSR        ; record [0x7E][status]
        PUSH
        MOV  ISR, X
        PUSH
        CRCRST               ; next frame
        JMP  rx
```

Per byte the program spends about 14 of the 48 clocks a byte lasts at 10 Mbit/s (D93).

---

## 5. Flexibility and generality: the evidence

### 5.1 The blind benchmark

A chip is easy to make look general with protocols chosen after the fact. To avoid that, eight
protocols were **listed and committed before any program, testbench or model for them existed**
(commit `856050e`, 15 November 2026), with fixed rules (`docs/GENERALITY.md`):

- **No RTL change at all.** `git diff 856050e -- src` is empty at the end of the benchmark.
- A protocol *works* only if its testbench passes against an independent model written from the
  specification, inside `make test`. *Works with limits* states the limit. *Can't* names the
  missing hardware. Results are recorded as they come.

The programs were written by an AI implementer (Claude) from the public specifications and the
repository's documentation; "time" is its wall-clock from the first line to a passing bench.

| # | Protocol | Result | Words | Time |
|---|---|---|---|---|
| 1 | DMX512 transmitter | Works (passed at the first run) | 18 | 3 min |
| 2 | MIDI in and out | Works (first run); running status expanded in the engine | 85 + 8 | 3 min |
| 3 | LIN 2.x commander | Works with limits: the host computes the ID parity and the checksum | 49 | 8 min |
| 4 | IR NEC transmit and receive | Works; transmit uses a spare pin as a 1-bit scratch register | 103 + 48 | 26 min |
| 5 | Wiegand 26/34 reader | Works with a limit: needs both engines | 92 + 12 | 19 min |
| 6 | I2S transmitter | Works with a limit: sample rate 60 MHz / (32 N), 48.08 kHz as written | 119 | ~15 min |
| 7 | DShot600 | Works; the checksum from the CRC unit (x⁴ + 1) | 64 | 3 min |
| 8 | MDIO (clause 22) | Works (first run) | 73 | 2 min |

**8 of 8 run with no hardware change; 4 with no limit, 4 with a stated limit; none "can't".**
Three passed at their first simulation. The others needed fixes to the program (BUG-177-179, 181,
183, 184) or to the test. Then, the same kind of work: SPI modes 1-3 for controller and
peripheral (D114), UART at 9600 and 115200 baud and I2C at 100 and 400 kHz with UM10204 timing
checked (D115), all without a program change beyond reordering or a divider.

### 5.2 What the limits say about the instruction set

Each limit traces to one missing *general* feature, not to the protocol:

| Limit | Missing feature | General upgrade it points to |
|---|---|---|
| IR NEC transmit needs a scratch pin | No jump on a data bit (`JMP` tests pins, flags, X, the FIFO) | A jump on the next OSR bit (or the newest ISR bit) |
| LIN's checksum and parity go to the host | No adder | Add-with-carry into a register, or an up-counter |
| Wiegand takes both engines | One counter, one wait, one timeout per engine | A wait on either of two pins (a pin mask), or a second counter |
| I2S and DShot timing balanced by hand | Timing is a sum of delays; a clock edge costs an instruction | Side-set: a clock pin toggled by the instruction that moves the data |

These four are the owner's open decision for one last batch of RTL before the freeze
(`docs/STATUS.md`, plan item 3); none has been made.

**The benchmark's own limits.** It shows breadth, not proof. The eight protocols are all serial,
low-rate and digital; the same people (and AI) who designed the instruction set wrote the
programs and the models; and everything is in simulation. What it rules out is the specific
failure it was built to catch: a protocol list chosen after seeing what works.

### 5.3 Generality of all 27 protocols

`docs/GENERALITY.md` classifies every protocol by what it needed, from each protocol's decision
entry:

| Group | Meaning | Count |
|---|---|---|
| (a) Program only | Written after the hardware it runs on existed, no RTL change | **20** (12 before the benchmark, 8 in it) |
| (b) General hardware | One of the first programs, which shaped the general engine (UART, SPI, I2C controller) | 3 |
| (c) New, general hardware | Needed new hardware that other protocols then used: Modbus (CRC, parity, timeout), USB (line coder, compare), Ethernet (Manchester, CRC-32, quad port, 60 MHz) | 3 |
| (d) Protocol-specific hardware | CAN | **1** |

**CAN is the exception, and it is a real one.** `pbe_bsync` (about 22,000 µm² per engine in the
Yosys estimate after D74) does CAN's bit-synchronous arbitration, error flags and error
confinement (TEC/REC, error-passive, bus-off), and follows 2.0B extended frames. The reason
(D66): in CAN every node, the transmitter included, reads every bit at the sample point and
compares it with what it drove, stuffing follows the bus, and a node that loses arbitration must
become a receiver within the same bit. The general line coder has separate transmit and receive
timers and a gap and sync byte before each frame, so it cannot do this. Parts of `pbe_bsync`
are general (one bit timer for transmit and receive, readback, sample point, units of 1-8 bits),
but no second protocol uses it yet, so we count it as the one piece of protocol hardware.

---

## 6. Protocols

Every protocol has an end-to-end testbench in `pbe_v1/test` that drives only the chip's pins
against a model of the device on the other side of the wire, run by `make test`.

| # | Protocol | Program (words) | What the test checks |
|---|---|---|---|
| 1 | UART TX and RX | 8 + 8 | Loopback between engines; 9600 and 115200 baud against an exact-rate receiver, senders ±2 %; also on the routed netlist |
| 2 | SPI controller, modes 0-3 | 16 each | A peripheral model per mode, including the clock's idle level |
| 3 | SPI peripheral, modes 0-3 | 20-21 | A controller model per mode at 2 MHz |
| 4 | I2C controller | 34 | Write, read with repeated START, NACK, clock stretching; 100 and 400 kHz with UM10204 timing |
| 5 | SMBus PEC | (I2C) + CRC-8 | Write Word and Read Word with PEC both ways |
| 6 | I2C target | 58 + 8 | A fast-mode controller reading and writing the target (both engines) |
| 7 | 1-Wire controller | 36 | Two DS18B20 models: Search ROM, CRC-8, CONVERT T with strong pull-up |
| 8 | Modbus RTU master (RS-485) | 62 | Hardware CRC-16, parity, timeout; the 1.5-character rule; 19200 and 115200 baud |
| 9 | WS2812 LEDs | 8 | Every pulse within the datasheet's ±150 ns at 800 kbit/s |
| 10 | USB 1.1 low-speed device | 64 | Full enumeration by a host model; stall, NAK, resend, bus reset, stuffing and CRC errors |
| 11 | CAN 2.0A (2.0B tolerant) | 61 | Two reference nodes; 125k-1 Mbit/s; arbitration, ACK, error frames, error-passive, bus-off; two engines as two nodes |
| 12 | JTAG controller | 42 | An IEEE 1149.1 TAP model: IDCODE, BYPASS, DR scans, two TAPs in a chain |
| 13 | ARM SWD host | 64 | An ADIv5 SW-DP model: DPIDR, DP/AP access, WAIT, FAULT, parity errors |
| 14 | PS/2 host | 74 | A keyboard model: scan codes, LED command with ACKs, parity/framing errors, timeout |
| 15 | 24-bit GPIO expander (74HC595/165) | 33 | Three-deep chains at 6.9 and 2 MHz, setup and hold |
| 16 | Logic analyser and waveform generator | 30, 16 | Triggers, bursts to 4 MS/s, sustained 1 MS/s, overflow reported; edges on a 6 MS/s grid |
| 17 | Quad SPI flash controller | 125 | A NOR flash model: JEDEC ID, 0x03, 0x0B, 0x6B (1-1-4), 0xEB (1-4-4), quad page program |
| 18 | HDLC/SDLC (NRZ and NRZI) | 41 + 43 | An ISO 13239 model: flags, zero insertion, CRC-16/X.25, aborts; 1-2 Mbit/s both ways |
| 19 | 10BASE-T Ethernet | 52 + 17 | An IEEE 802.3 link partner: 64-1518-byte frames both ways, FCS in hardware, clock offset and jitter, link pulses, underrun/overrun |
| 20-27 | DMX512, MIDI, LIN, IR NEC, Wiegand, I2S, DShot600, MDIO | §5.1 | The blind benchmark, each against a model written from its specification |

**Concurrent protocols** run one per engine and are tested together: JTAG and SWD at once
(`tb_debug`), I2C with 1-Wire (the case that forced engine-relative flags, BUG-017), UART with
SPI under restarts (stress), IR transmit and receive at once (`tb_ir`), two CAN nodes on one bus
(`tb_can`), Ethernet transmit and receive in full duplex through one host port (`tb_eth`).
**Controller and target roles** exist for SPI (controller and peripheral, all modes) and I2C
(controller and target). **Protocol to protocol:** the UART ↔ I2C bridge runs I2C transactions
from commands typed on a UART with no host transaction after setup (`tb_bridge`, D103).

---

## 7. USB and Ethernet in depth

The stretch goals are where the split between hardware, program and host matters most.

### 7.1 USB 1.1 low-speed device (D39-D42, D48, D49, D79)

| Who | Does what |
|---|---|
| **Hardware** (line coder, CRC unit) | NRZI encode and decode; bit stuffing after six 1s and its check; D+/D- as a differential pair with SE0 for end of packet; SYNC hunt; 40 clocks per bit at 60 MHz from its own bit timer; CRC-16 over the data with the residue check (0x800D) |
| **Program** (`usb_dev.pbe`, 64 words) | Receives tokens and checks PID, address and endpoint (comparing with constants, CRC5 included); receives SETUP/OUT data and ACKs only good packets; answers IN tokens with the queued packet plus CRC, or NAK, or STALL. **It answers every token itself in about 3 bit times** (3.01-3.15 measured, D92), far inside the 7.5 allowed: an SPI host could never meet that |
| **Host firmware** | Control endpoint 0: parses SETUP records, queues descriptors, rewrites the two address words of the program after SET_ADDRESS, resends an IN packet whose ACK was lost, detects bus reset (SE0 ≥ 2.5 µs). Because the engine NAKs until data is queued, the host has no real-time deadline |

Tested by `tb_usb`: a host model at ±1.5 % bit rate enumerates the device (GET_DESCRIPTOR,
SET_ADDRESS, SET_CONFIGURATION, a stall, vendor requests) and the device refuses a flipped bit, a
missing stuff bit, a wrong stuff bit with intact data and CRC, wrong addresses and bad CRC5s;
also USB reference packets from LUNA and usb-protocol through the pins (D59), and sigrok's USB
decoders. The same firmware model, in Python, enumerates against `tb_usb`'s host through the FPGA
simulation (D121). **Scope:** endpoint 0 only; a HID endpoint does not fit (D42). Full speed is
not supported (§11).

### 7.2 10BASE-T Ethernet (D89-D93, D101)

| Who | Does what |
|---|---|
| **Hardware** | Manchester encoding at 6 clocks per bit (60 MHz was chosen for this, D92); TP_IDL after a frame (300/350 ns measured); differential pair drive; receive clock recovery from mid-bit transitions, sampling the pin on both clock edges, with a threshold that follows inter-symbol interference (D101); SFD hunt; carrier-end detection that ignores link pulses; CRC-32 FCS generated and checked at the residue (D91); 4-lane host port at 3.75 MB/s (D89) |
| **Program** | `eth_tx.pbe` (52 words): preamble and SFD, streams chunks `[n][n bytes]` from the host, appends the inverted FCS, times the inter-frame gap (10.68 µs measured, ≥ 9.6 µs required), sends normal link pulses every 16.0 ms while idle, reports underrun. `eth_rx.pbe` (17 words, §4.3): bytes, escaping, a status record per frame |
| **Host** | Builds frames (MAC header and payload) and parses received ones; streams 1.25 MB/s each way through the quad port with no pause longer than the 16-byte FIFO covers (12.8 µs); the example (`host/examples/ethernet.py`) answers ARP and ping |

Tested by `tb_eth` against a link partner written from IEEE 802.3 (19 checks: 64/512/1518-byte
frames both ways back to back, a bad FCS, ±100 ppm, +1000 and -5000 ppm with jitter, loopback
in full duplex through one host port, link pulses, a host underrun and an RX overrun), and in the
third verification round by independent wire vectors (Scapy frames, binascii FCS) and wire
stress at the 802.3 jitter limit of ±13.5 ns per crossing at ±100 ppm. That stress failed six of
twelve required cases with the first clock recovery (BUG-151), which led to the redesign in
D101; the redesign was then checked by the same stress.

**Limits** (D93): no CSMA/CD (the link partner must be full duplex), no auto-negotiation, no
receive polarity correction, no jabber control, and no analog or compliance testing: the
transmit pair and the receive comparator are external parts (`BOARD_PARTS.md`). The host must
keep the TX FIFO fed: a 30 µs stall corrupts the frame and is reported.

---

## 8. Verification

Most of the chip's behaviour is timing at pins, so most checks drive and watch only the pins.
Each layer below exists because an earlier one missed something; the bug numbers are the
evidence. Details: `verify/README.md`, `verify/golden-model/REPORT.md` (three rounds).

| Layer | What it is | Why it exists; what it caught |
|---|---|---|
| **Directed end-to-end testbenches** (32 files in `pbe_v1/test`, `make test`) | Every protocol against a device model written from its standard, through the pins; `make test` exits non-zero on any failure | The base. Tests written before the code caught the I2C controller feeding ACK bits into the SMBus PEC (BUG-022). The rule that `make test` must fail loudly came from a simulation that printed FAIL and exited 0 (BUG-007) |
| **Mutation testing** (`make mutate`, `make mutate-ethernet`) | Single-site RTL faults on scratch copies; each must make a test fail | A passing test can be blind: the clock-stretching test passed with stretching removed (BUG-004); an empty-FIFO pop fault survived until a new test (BUG-061). Result: **24/24** core faults and **14/14** Ethernet faults caught |
| **Golden model and random differential** (`verify/golden-model`) | A Python model written from the documented contract, never reading RTL state, compared with the RTL **every clock** on random programs, host traffic and pin stimulus | An oracle independent of the designer's reading. Round 1: 32 seeds, 883,486 clocks, all 8 opcodes and 34 sub-operations, no disagreement. Round 3: **1,000 seeds, 20,951,842 clocks** (Verilator 5.051). It also found its own errors (BUG-047, BUG-155), recorded as such |
| **Independent decoders and bus models** | sigrok's stock decoders (UART, SPI, I2C, 1-Wire, Modbus, WS2812, USB, CAN, JTAG, SWD, PS/2) on captured pins; third-party cocotb bus models | Our models and our programs could share a misreading of a standard. Disagreements are kept as exact expected failures when the third-party tool is wrong (BUG-050, BUG-051, BUG-099) |
| **Reference vectors** | CRC configurations from the RevEng catalogue up to 32 bits; USB packets (LUNA, usb-protocol), Modbus (PyModbus), HDLC and Ethernet frames from independent encoders, through the pins | Values computed by someone else's code |
| **Formal** (SymbiYosys, `make formal`) | Unbounded proofs: the FIFO, the host SPI port (single and quad framing), the CRC unit against a reference for widths 17-32, equivalence of the new line coder and host port with their previous versions in the old modes. Bounded checks: engine fetch and safety, Manchester round trips, stuffing and flag framing, CAN mode | Random tests cannot cover every interleaving of a FIFO or a host transaction. The latest round: 129 results (8 induction proofs, 88 bounded passes, 20 covers, 13 counterexamples that are expected because the property was false and is kept as such). **Open:** BUG-165, the Manchester timer-range induction no longer closes after D101 (simulation and bounded checks pass) |
| **Coverage** (Verilator) | Named functional bins plus line, branch, expression and toggle coverage | To find what no test exercises. **130/130** functional bins (line 98.5 %, branch 94.5 %), and **219/219** for the Ethernet round. The remaining unhit RTL lines were covered in D104 |
| **Stress** (`make stress`, `make stress-ethernet`) | Clock error, edge jitter, glitches, a slow host, both engines at once; adverse results kept | Margins, not just pass/fail: UART RX fails first at ±6 % clock error; Ethernet receive at the full ±13.5 ns jitter envelope failed and forced D101 (BUG-151) |
| **Two simulators** (`make test-verilator`, in CI) | The unit benches under Icarus and Verilator must give identical logs | A one-clock difference in a CAN unit test was a testbench race (BUG-102); fixing it exposed a real RTL reset bug in both coders, which sampled at the first clock after reset (BUG-104) |
| **Gate level** (`gl_test`, `gl_regression`) | The cocotb test and the full testbenches on the routed netlist from the Tiny Tapeout flow | The netlist is what is fabricated. Running with Tiny Tapeout's own simulator found a declaration-order error Icarus 12 accepted (BUG-037) |
| **Lint and CI** | Verilator `-Wall` on both memory builds; `make test`, `make test-verilator`, the FPGA and host tests on every push | A lint warning once broke CI after a push (BUG-114) |

**How bugs are handled.** Every bug, including test and tool bugs, gets an entry with the code
before, the code after and the test that fails before the fix and passes after (`CLAUDE.md`).
Of 198 entries, most are in testbenches, models and tools rather than the RTL; the log is the
clearest record of how the work was actually done.

**What is not verified:** anything analog. Pad drive strength, edge rates, USB's electrical
specification, Ethernet's transmit template and the receive comparator are untested until the
FPGA and silicon (§10, §11).

---

## 9. Physical design

- **Flow.** Tiny Tapeout's GitHub Actions flow: LibreLane synthesis, place and route, STA, DRC,
  LVS and antenna checks for IHP `sg13cmos5l`, then the Tiny Tapeout precheck and the gate-level
  tests. The `gds` and `gl_regression` workflows are started by hand, by the owner, after RTL
  changes (D46).
- **SRAM macros** (D62, D82). Two `RM_IHPSG13_1P_256x16_c2_bm_bist` macros, 28,127 µm² each,
  stacked at the left of the die. The power hookup (stripes extended onto the macros' supply
  columns) and the flow configuration come from Tiny Tapeout's `ttihp-cmos5l-sram-example`
  (Apache-2.0, credited in `README.md`); the steps are in `docs/SRAM_8x4_FLOW_STEPS.md`. Moving
  the program memory from flip-flops to SRAM cut the standard-cell estimate from 392,179 µm² to
  198,770 µm² while quadrupling the words per engine (D82). A flip-flop fallback (64 words per
  engine, `PBE_PMEM_FF`) is kept and tested in case the macro had failed in the flow.
- **Clock.** 60 MHz (D92), so that a 10 Mbit/s Manchester half bit is exactly 3 clocks; USB low
  speed is then 40 clocks a bit. The Tiny Tapeout clock input is specified to about 66 MHz.
- **Latest routed result** (GDS run 43698688003, commit `d5e4461`, the hardware on `main`):

  | | Slow (1.08 V, 125 °C) | Typical | Fast |
  |---|---|---|---|
  | Setup slack | +1.19 ns | +2.53 ns | +3.36 ns |
  | Hold slack | +0.60 ns | +0.29 ns | +0.11 ns |

  Area: 389,114 µm² of standard cells plus 2 × 28,127 µm² of SRAM on an 8×4 die of
  1,225,257 µm²: 36.9 % utilization. Precheck, LVS, antenna and routing DRC clean; `gl_test` and
  `gl_regression` passed on the routed netlist. The run reported 49 max-slew and 11 max-cap
  warnings (not failures), still to be reviewed (`docs/STATUS.md`).
- **History, briefly.** The first routed run (48 MHz, flip-flop memory) had only 0.586 ns of
  slow-corner setup slack: the PC fanned out to the whole memory multiplexer in one clock, and
  the logic-only estimate had ignored wires (D45). An instruction register with prefetch cut that
  path (D50). At 60 MHz the slow-corner margin has varied with placement: the run before the
  engine-to-engine link had +0.24 ns, the run with it +1.19 ns, so every RTL change gets a new
  GDS run. The logic-only worst path is now in the Ethernet receive clock recovery (4.16 ns).

---

## 10. FPGA prototype and host software

The silicon arrives after the competition, so the plan to show the chip on real devices is an
FPGA prototype with **the RTL in `src/` unchanged** (D117).

- **Boards:** AMD Kria KV260 and Digilent ZedBoard (Zynq). Everything runs in one 60 MHz clock
  domain. The SRAM macro is replaced by a block-RAM model with the same name, ports and read
  timing, checked against IHP's model over 3 × 200,000 random clocks (D118).
- **`pbe_axi_host`** (D119, D124): an AXI4-Lite peripheral that drives the chip's SPI host port
  from the ARM cores, with FIFOs, hardware flow control on the TX-full pins (for WS2812 or
  Ethernet, faster than software) and an RX drain. An external-host mode lets a Raspberry Pi Pico
  play the demo board's RP2350 against the FPGA (D127).
- **`pbe`, the host library** (D122, `host/`): one Python API over three backends: `zynq` (Linux
  on the board, UIO or `/dev/mem`), `sim` (the RTL through cocotb, D120) and the RP2350 demo
  board (`host/micropython/pbe_tt.py`, MicroPython, D128). Examples: UART, SPI flash, I2C
  (EEPROM, BME280), DS18B20, CAN with a CANable, USB enumerated by Linux on the KV260's own hub,
  10BASE-T with ARP and ping, two protocols at once.
- **What is checked without a board:** Verilator lint of the FPGA design; the chip's benches on
  the FPGA memory model; 16 cocotb tests of the library and the examples against the RTL
  (`make -C host test`); the RP2350 module under MicroPython; a Yosys `synth_xilinx` estimate of
  about 6,500 LUTs and 2,130 flip-flops on Zynq-7000 (about 12 % of a 7020).
- **Vivado:** the first two builds on the owner's PC stopped at block-design validation because
  of clock-frequency mismatches; the scripts were fixed (BUG-197, BUG-198) and the rerun is
  pending. Timing at 60 MHz in the FPGA fabric is not yet known.

### 10.1 Board results

> **[To be completed by the owner.]** Results of the bring-up in `fpga/README.md` (steps 0-11:
> UART loopback and to a PC, SPI flash, I2C, 1-Wire, USB enumeration by Linux, CAN against a
> CANable, Ethernet to Wireshark and ping, two protocols at once), with logs and captures in
> `docs/fpga_evidence/<date>/`. Nothing in this section has been run yet; no result is claimed.

---

## 11. Honest limits and negative results

- **USB full speed does not work (D116).** Tested on the existing RTL and `usb_dev.pbe` at
  12 Mbit/s (5 clocks per bit at 60 MHz) in a temporary copy of `tb_usb`. The line coder sends
  and receives correctly down to 6 clocks per bit. Two things fail at 5: the program cannot
  finish a SETUP token and re-arm the receiver inside the 2-bit-time gap before DATA0 (it can in
  12 clocks, not in 10), and the device's answer starts about 35 clocks, **7.0 bit times**, after
  the host's end of packet, over the **6.5 bit times** a device is allowed. About 2.5 bit times of
  that are the coder's own fixed delays. A general fix (a reply queued in advance and sent a set
  time after a received frame, and a receiver that re-arms itself) is designed in D116 but not
  built: no hardware changes before the FPGA work (owner, 27 November).
- **CAN needs protocol-specific hardware** (§5.3).
- **USB is endpoint 0 only**, and its electrical behaviour (edge rates, pad voltage) is not
  compliant by construction: plain I/O pins drive it, as in V-USB (D42).
- **Ethernet** has no CSMA/CD, no auto-negotiation and no polarity correction, and no analog
  testing (§7.2). At the worst case, a full-duplex 1514-byte frame full of escaped bytes exceeds
  the quad host port's bandwidth (`docs/STATUS.md`).
- **The instruction set's gaps** (§5.2): no jump on a data bit, no adder, one counter per engine,
  no side-set. Four benchmark protocols work around them.
- **The benchmark is evidence of breadth, not a proof** (§5.1).
- **Open verification item:** BUG-165 (an induction proof that no longer closes).
- **Estimates were optimistic early.** Area estimates came in 40 % low twice (D4, D45), and the
  first logic-only timing estimate claimed a margin that wires removed (D45). Since then the
  routed report is the only timing figure quoted.

---

## 12. What we would do next

1. **The four ISA upgrades** from §5.2, as one batch with one GDS run, if the owner decides to
   before the freeze (about 3 January 2027). Each has a protocol that would use it.
2. **The automatic reply** of D116, which would bring USB full speed in reach and helps any
   request/response protocol.
3. **The FPGA bring-up** with real devices (`fpga/README.md`), then silicon on the demo board.
4. **More engines or a shared pool of helpers**: the I2C target and Wiegand each take both
   engines today.
5. **Close BUG-165** and review the coverage misses that remain (toggle, expression).

---

## Appendix: map of the repository

| Path | What |
|---|---|
| `src/` | The RTL (2,815 lines of SystemVerilog): `tt_um_pbe.sv` (top, registers), `pbe_engine.sv`, `pbe_line.sv`, `pbe_bsync.sv`, `pbe_crc.sv`, `pbe_fifo.sv`, `pbe_host_spi.sv`, `pbe_pmem_sram.sv` |
| `pbe_v1/programs/` | The protocol programs (42 `.pbe` files) |
| `pbe_v1/tools/pbe_asm.py` | The assembler |
| `pbe_v1/test/` | The testbenches and device models; `make test` |
| `verify/` | Golden model, formal, vectors, coverage, stress, mutation |
| `fpga/`, `host/` | FPGA prototype; host library, examples and their tests |
| `docs/` | Decisions, bug log, generality benchmark, status, this write-up |
| `diagrams/pbe-diagrams.html` | Block diagrams, instruction word, registers |
