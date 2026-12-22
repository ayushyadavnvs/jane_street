# FPGA prototype: bring-up and test plan

The chip (`src/`, unchanged) runs in the fabric of a Zynq board with its host port driven by
`pbe_axi_host`, a small AXI4-Lite peripheral that Linux on the ARM cores controls through the
Python library in `host/`. The protocol pins go to Pmod connectors, where real devices connect.
Design decisions D117-D129 (`docs/DESIGN_DECISIONS.md`) explain the choices.

```
   ARM (Linux, Python: host/pbe)                         fabric, one 60 MHz clock
  +---------------------------+   AXI4-Lite    +-------------------------------------------+
  | pbe.connect("zynq")       |--------------->| pbe_axi_host: TX/RX/drain FIFOs, sequencer|
  | examples: uart, spi_flash,|  0x8000_0000   |   SCK CS_n D0-D3 -> ui_in[5:0]            |
  | i2c, onewire, can, usb,   |  (KV260)       |   uo_out[7:0] <- Q0-Q3, IRQ, RX/TX pins   |
  | ethernet, two_protocols   |  0x43C0_0000   |                    |                      |
  +---------------------------+  (ZedBoard)    |   tt_um_ayushyadavnvs_pbe (src/, as is)   |
                                               |   + RM_IHPSG13_1P_256x16 FPGA model       |
                                               +------------------- uio[7:0] --------------+
                                                                       |  Pmod
                                                              devices, transceivers, cables
```

**Testing on the KV260?** [`TESTING.md`](TESTING.md) is the step-by-step guide for the bench; this
file is the reference behind it.

## Contents

| Path | What |
|---|---|
| `rtl/fpga_sram_256x16.v` | The SRAM macro as a block RAM, same name, ports and read timing (D118) |
| `rtl/pbe_axi_host.sv`, `rtl/pbe_axi_fifo.sv` | The host-port peripheral and its FIFOs (D119, D124, D127) |
| `rtl/pbe_fpga_core.sv` | Chip + peripheral + reset: everything not board-specific (D117) |
| `boards/kv260/`, `boards/zedboard/` | Top level and XDC per board (D125) |
| `vivado/bd.tcl`, `vivado/build.tcl`, `build.sh` | Block design and batch build (D125) |
| `vivado/pbe_overlay_kv260.dtso`, `vivado/pbe_overlay_zedboard.dtso` | Device-tree overlays: the peripheral as a UIO device with its interrupt |
| `sim/` | Simulation top for the host tests, AXI BFM, USB host bench, SRAM equivalence bench, lint stubs |
| `synth/synth_xilinx.tcl` | Yosys sanity synthesis (D126) |
| `package_kv260.sh` | The build as the firmware folder `xmutil` loads (D142) |
| `Makefile` | `make test` (lint, SRAM model, chip benches on it), `make synth`, `make bitstream` |

## Status: what is checked and what is not

Checked here (no FPGA, no Vivado):
- **Lint:** Verilator `-Wall` clean for `pbe_fpga_core` and both board tops.
- **SRAM model:** equal to IHP's behavioural model over 3 × 200,000 random clocks; the chip's
  `tb_fetch`, `tb_page`, `tb_usb`, `tb_pbe`, `tb_quad` pass with it (`make test`).
- **Peripheral and library:** 17 cocotb tests drive the RTL (`pbe_axi_host` + the chip) through
  the same Python driver the boards use (`make -C ../host test`): registers, program load,
  UART loopback, quad mode, reload after reset, long transactions and slow SCK, flow control,
  drain, USB enumeration by tb_usb's host, SPI flash, I2C EEPROM, the UART <-> I2C bridge with
  the host idle, two protocols at once, CAN
  (two nodes, missing ACK to error-passive), 10BASE-T TX→RX with ARP and ping, the RP2350
  module's bit-banging.
- **Synthesis estimate** (Yosys 0.33 `synth_xilinx`, `make synth`, the whole fabric design
  without the PS): see the table below. Block RAMs inferred (2 program memories, 3 FIFOs), no
  latches.

| Family | LUTs | Flip-flops | RAMB18 | LUTRAM (chip FIFOs) | Device size |
|---|---|---|---|---|---|
| Zynq-7000 (xc7) | ~6,500 | ~2,130 | 5 | 8 RAM32M | 7020: 53,200 LUTs, 106,400 FFs (~12 %) |
| UltraScale+ (xcup) | ~7,000 | ~2,130 | 5 | 4 RAM32M16 | K26: 117,120 LUTs (~6 %) |

(Exact numbers: `build/synth_xilinx_<family>.txt` after `make synth`; Vivado's will differ.)

**KV260 build** (Vivado 2022.2, 22 December 2026, commit 40daa93): completes and meets timing at
60 MHz: worst setup slack +5.114 ns, worst hold slack +0.015 ns (the Pmod pins are false paths);
clock 59.9994 MHz (-10 ppm); 5,276 LUTs (4.5 %), 2,747 flip-flops (1.2 %), 5 RAMB18; no design
rule violations. Not loaded on a board yet.

Not checked (needs Vivado and the boards):
- The ZedBoard's Vivado build.
- **The ZedBoard's timing at 60 MHz.** The chip met 60 MHz in IHP 130 nm with the SRAM macro's 5 ns read; in a
  7-series fabric the program memory → decode → pin path through block RAM (no output register,
  as the chip expects) and LUTs is the risk. `build.tcl` prints the worst slack and exits 2 if
  it is negative. If the ZedBoard (-1 speed grade) misses it, lower the clock in `bd_common`
  (CLKOUT1_REQUESTED_OUT_FREQ) and pass the real clock to the library (`Pbe(port, clk_hz=...)`;
  the protocol helpers compute dividers from it, but some programs' timings assume 60 MHz:
  D92, USB needs 40 clocks a bit, Ethernet 6). The KV260 (UltraScale+ -2LV) has more margin.
- The KV260 Pmod's connector numbering (step 0 below), the device-tree overlays, UIO.

## Pin maps

Pmod pin numbers: 1-4 top row, 7-10 bottom row; 5 and 11 GND; 6 and 12 3.3 V. All I/O 3.3 V
(LVCMOS33). **No internal pull-ups:** fit the resistors each protocol lists.

### KV260 (one Pmod, J2: 8 I/O)

| Signal | FPGA pin | Net |
|---|---|---|
| uio[0] .. uio[7] | H12, E10, D10, C11, B10, E12, D11, B11 | HDA11 .. HDA18 |

From Xilinx's `kv260_bist` design (`kria-vitis-platforms`, `pin.xdc`, PMOD_GPIO_tri_io[7:0]).
**Not confirmed:** which connector pin each is (UG1089 was not reachable). Step 0 finds out.

### ZedBoard (four PL Pmods, JA-JD; JE is on the PS's MIO)

| Pmod pin | JA | JB | JC (monitor) | JD (external host, D127) |
|---|---|---|---|---|
| 1 | uio[0] (Y11) | uo_out[0] MISO/Q0 (W12) | SCK (AB7) | SCK in (V7) |
| 2 | uio[1] (AA11) | uo_out[1] IRQ/Q1 (W11) | CS_n (AB6) | CS_n in, pull-up (W7) |
| 3 | uio[2] (Y10) | uo_out[2] E0 run/Q2 (V10) | MOSI/D0 (Y4) | MOSI/D0 in (V5) |
| 4 | uio[3] (AA9) | uo_out[3] E1 run/Q3 (W8) | D1 (AA4) | D1 in (V4) |
| 7 | uio[4] (AB11) | uo_out[4] E0 RX data (V12) | D2 (R6) | D2 in (W6) |
| 8 | uio[5] (AB10) | uo_out[5] E1 RX data (W10) | D3 (T6) | D3 in (W5) |
| 9 | uio[6] (AB9) | uo_out[6] E0 TX full (V9) | chip rst_n (T4) | ui_in[6] (U6) |
| 10 | uio[7] (AA8) | uo_out[7] E1 TX full (V8) | 0 (U4) | ui_in[7] (U5) |

LD0-LD7 = uo_out. Source: Digilent's `Zedboard-Master.xdc`.

### Protocol pin plan (both boards: uio numbers)

| Protocol | Engine | Pins | Example |
|---|---|---|---|
| UART | E0 TX, E1 RX | TX uio0, RX uio1 | `uart.py` |
| SPI flash | E0 | SCK 0, MOSI 1, MISO 2, CS# 3 | `spi_flash.py` |
| I2C | E1 | SDA 4, SCL 5 | `i2c.py` |
| 1-Wire | E0 | DQ 2 | `onewire_ds18b20.py` |
| UART <-> I2C bridge | E0, E1 | TXD 0, RXD 1; SDA 2, SCL 3 | `bridge.py` |
| UART + I2C | E0, E1 | TX 0; SDA 4, SCL 5 | `two_protocols.py` |
| USB low speed | E0 | D- 0, D+ 1 | `usb_device.py` |
| CAN | E0 | TXD 0, RXD 1 | `can.py` |
| 10BASE-T | E0 TX, E1 RX | TD+ 0, TD- 1, RD 2 | `ethernet.py` |

## Parts list

| For | Parts |
|---|---|
| Everything | Logic analyser (8+ channels, ≥ 24 MS/s, e.g. a Saleae or an FX2 clone with sigrok/PulseView), jumper wires, a breadboard, a 2x6 Pmod breakout or Pmod cable, a multimeter |
| UART | 3.3 V USB-serial adapter (FTDI/CP2102, 3.3 V logic!) |
| SPI flash | W25Q-series SPI NOR (W25Q32/64/128, DIP-8 or SOIC-8 on an adapter), 10 kΩ pull-ups on WP# and HOLD# (or tie to 3.3 V), 100 nF |
| I2C | 24C02 EEPROM (A0-A2 to GND: address 0x50) and/or a BME280 module (3.3 V), 2 × 4.7 kΩ pull-ups to 3.3 V |
| 1-Wire | DS18B20 (TO-92), 4.7 kΩ pull-up to 3.3 V |
| USB | A USB cable to cut (or a USB-A breakout), 2 × 27-33 Ω series resistors (D-, D+), 1.5 kΩ pull-up from D- to 3.3 V (low speed), optional 2 × 47 pF to GND |
| CAN | 2 × SN65HVD230 (3.3 V transceiver) boards, a CANable (candleLight firmware) on the PC, 2 × 120 Ω terminators, twisted pair |
| 10BASE-T | RJ45 MagJack HR911105A (integrated transformer), TLV3501 comparator (+ 2 × 1 kΩ bias divider, 100 Ω across RX±, 10 nF), TX network: 2 × ~47 Ω series + 100 Ω (see below); a switch with a port forced to 10 Mbit/s full duplex, or a PC NIC (`ethtool -s eth0 speed 10 duplex full autoneg off`) |
| Optional | WS2812 strip (with a 74AHCT125 to 5 V), PCM5102 I2S DAC module, TSOP38238 IR receiver; a Raspberry Pi Pico (D127) |

## Wiring

Grounds always connected (board GND, devices, adapters, the logic analyser).

- **UART loopback (step 1):** a wire from uio0 to uio1.
- **UART to PC:** adapter RX ← uio0 (our TX), adapter TX → uio1 (our RX), GND.
- **SPI flash:** uio0 → CLK, uio1 → DI, uio2 ← DO, uio3 → /CS; /WP and /HOLD to 3.3 V; VCC 3.3 V.
- **I2C:** uio4 = SDA, uio5 = SCL, 4.7 kΩ from each to 3.3 V; device VCC 3.3 V; 24C02 A0-A2 and
  WP to GND.
- **UART <-> I2C bridge:** the adapter as in "UART to PC" (RX ← uio0, TX → uio1); uio2 = SDA,
  uio3 = SCL (not the pins `i2c.py` uses), 4.7 kΩ from each to 3.3 V, the 24C02 as above.
- **1-Wire:** uio2 = DQ, 4.7 kΩ from DQ to 3.3 V, DS18B20 VDD to 3.3 V (or GND for parasite
  power: `--parasite`).
- **USB (KV260 hub):** cable D- (white) ← 27 Ω ← uio0; D+ (green) ← 27 Ω ← uio1; 1.5 kΩ from uio0
  (the D- side) to 3.3 V; cable GND to GND; leave VBUS (red) unconnected (or use it only to
  detect the host). Plug into one of the KV260's own USB-A ports: Linux on the KV260 is the
  host. Keep the wires short.
- **CAN:** uio0 → SN65HVD230 D (TXD), uio1 ← R (RXD), Rs to GND (fast slope), 3.3 V; CANH/CANL to
  the CANable's; 120 Ω at each end.
- **10BASE-T TX:** uio0 (TD+) and uio1 (TD-) each through ~47 Ω into the MagJack's TX pair
  (pins 1, 2 on the RJ45 side through its transformer: TD+ and TD- of the HR911105A), 100 Ω
  across the pair at the jack; the centre tap per the MagJack's datasheet. The chip's pair
  output swings 3.3 V differential; 10BASE-T asks for 2.2-2.8 V peak at the receiver: the
  resistors attenuate (adjust after a scope check). **RX:** the MagJack's RX± through 10 nF
  into the TLV3501's inputs, biased to mid-supply by 1 kΩ/1 kΩ dividers, 100 Ω across; its
  output (3.3 V) to uio2 (RD).
- **Logic analyser:** on the protocol pins (JA / the KV260 Pmod), and on the ZedBoard also JB
  (status, MISO) and JC (the host port as the chip sees it).

## Build and run

```sh
# on a PC with Vivado 2022.2+ (Kria and ZedBoard board files installed)
fpga/build.sh kv260            # -> fpga/build/kv260/pbe_kv260.bit, .bin, .xsa, timing_summary.rpt
fpga/build.sh zedboard
fpga/package_kv260.sh          # -> fpga/build/kv260/pbe_kv260_firmware.tar.gz (needs dtc)

# on the board (Ubuntu 22.04 for Kria / PetaLinux; copy the repository's host/ and pbe_v1/)
# KV260: the clock and the UIO device come with the overlay (D142)
sudo tar -C /lib/firmware/xilinx --no-same-owner -xzf pbe_kv260_firmware.tar.gz
sudo xmutil unloadapp; sudo xmutil loadapp pbe
# ZedBoard: sudo fpgautil -b pbe_zedboard.bin
cd host/examples
sudo PYTHONPATH=.. python3 uart.py --loopback     # /dev/mem at 0x8000_0000 (KV260)
sudo PYTHONPATH=.. python3 uart.py --loopback --base 0x43c00000   # ZedBoard
```

`pbe.connect("zynq")` finds a UIO device named `pbe_axi_host` (load
`vivado/pbe_overlay_<board>.dtso`, compiled with `dtc -@ -I dts -O dtb`), else tries
`/dev/mem` at 0x8000_0000 (KV260) and 0x43C0_0000 (ZedBoard). Every example takes `--base`,
`--uio`, `--sck-div` (4 = 7.5 MHz SCK; 30 = 1 MHz, the RP2350's likely rate) and `--quad`.

**KV260 clock:** the PS must give the fabric `pl_clk0` = 100 MHz. Kria's Ubuntu loads PL designs
with `xmutil`/`dfx-mgr` and sets the clock from the overlay's `clocking0` node
(`pbe_overlay_kv260.dtso` has it); with `fpgautil -b` alone, check
`cat /sys/kernel/debug/clk/pl0_ref/clk_rate` (100000000), or set it:
`echo 100000000 > /sys/kernel/debug/clk/pl0_ref/clk_rate` (debugfs; as root).

## Bring-up and test order

Capture for each step: the command and its full output (a log file), a logic-analyser capture
(`.sr` from PulseView, with the protocol decoder on) and a photo of the wiring; a short video
for the USB, CAN and Ethernet steps. Put them in `fpga/evidence/<date>-<board>-<protocol>/`
with a short README (commands, commit and bitstream from `BUILD_INFO.txt`, result).

0. **Bring-up.** Load the bitstream. `python3 -c "import pbe; c = pbe.connect('zynq');
   print(c.port.version, c.read(0x1f, 1))"` (ID check, a register read). Then the register
   test: `uart.py --loopback` exercises register writes and reads, program load, both engines.
   **KV260 only:** `pin_finder.py` with the USB-serial adapter's RX on each Pmod pin in turn:
   write down which connector pin is uio0..7; fix the table above (and the XDC comments) if the
   assumed HDA11..18 → pins 1-4, 7-10 order is wrong.
   Evidence: the log; a capture of SCK/CS/MOSI/MISO on JC/JB (ZedBoard).
1. **UART loopback between the engines:** wire uio0 → uio1; `uart.py --loopback` (115200 baud),
   then `--baud 1000000`. Evidence: the PASS lines, a capture with the UART decoder.
2. **UART to a PC:** the USB-serial adapter; `uart.py` and `picocom -b 115200 /dev/ttyUSB0`;
   type both ways. Evidence: both terminals in one screenshot.
3. **SPI flash:** `spi_flash.py` (JEDEC ID `ef 40 18` for a W25Q128, `ef 40 17` W25Q64), then
   `--write 0x10000`. Evidence: log, capture with the SPI decoder (mode 0).
4. **I2C:** `i2c.py --scan`, `--eeprom`, `--bme280`; also `--fast`. Evidence: log, capture with
   the I2C decoder showing ACK/NACK and clock stretching if any.
   Then the bridge: `bridge.py --serial /dev/ttyUSB0` with the adapter in the KV260's USB port, or
   `bridge.py` there and `bridge.py --client --serial ...` on the PC: 1000 commands through the
   engine-to-engine link, the host idle. Evidence: the PASS line, a capture of both buses.
5. **1-Wire:** `onewire_ds18b20.py` (ROM family 28, temperatures; warm the sensor with a
   finger). Evidence: log, capture of a reset/presence and a read slot.
6. **USB, enumerated by Linux on the KV260's own hub:** `sudo python3 usb_device.py`, plug the
   cable in; on the KV260 (another terminal) `dmesg -w` and `lsusb` (expect `1234:5678`),
   `lsusb -v -d 1234:5678`. Then unplug/replug (bus reset), and a vendor request with pyusb
   (`dev.ctrl_transfer(0x40, 1, 0, 0, b'abc')`, then `(0xC0, 2, 0, 0, 4)` returns `cba` + `U`).
   Evidence: dmesg, lsusb -v, the firmware's log, a capture with sigrok's USB decoders
   (low speed, D- and D+), a video. If Linux reports `device descriptor read/64, error -71`,
   check the 1.5 kΩ pull-up (on D-) and the wiring first, then capture.
7. **CAN against a CANable:** `can.py --bitrate 500000 --monitor` with `candump -e can0` and
   `cansend can0 123#DEADBEEF` on the PC; `can.py --send 0x321 0102` the other way. Errors:
   disconnect the CANable while sending (`--send`): TEC climbs to error-passive (128) and
   stays (missing ACK alone never makes bus-off); short CANH to CANL briefly during traffic:
   error frames in `candump -e`, TEC/REC rise, bus-off at TEC 256 and the node's recovery
   (128 × 11 recessive bits). Also 125k, 250k, 1M (75 % sample point at 1M). Evidence: both
   logs, a capture with sigrok's CAN decoder, a video of the error steps.
8. **Ethernet TX to Wireshark:** the PC's NIC at 10 Mbit/s full duplex, Wireshark on it;
   `ethernet.py --tx --count 20`: frames from `02:50:42:45:00:01`, EtherType 0x88b5, "PBE
   10BASE-T test frame". Check link pulses on a scope first (NLPs every 16 ms; the NIC's link
   LED). Evidence: the Wireshark capture (.pcapng), a scope shot of a frame's start.
9. **Ethernet RX:** `ethernet.py --rx` while the PC sends (`ping -I eth0 -b 192.168.10.255`, or
   any broadcast): frames printed with status 02 (FCS good). Evidence: log + Wireshark.
10. **Ping:** `sudo ip addr add 192.168.10.1/24 dev eth0` on the PC; `ethernet.py --ip
    192.168.10.2`; `ping 192.168.10.2` from the PC (ARP, then ICMP echo). Evidence: the ping
    output and Wireshark capture.
11. **Two protocols at once:** `two_protocols.py` (I2C EEPROM on engine 1, UART to the PC on
    engine 0). Evidence: terminal + capture of both buses.

Optional: WS2812 (`ws2812.pbe`, `Engine.stream` with flow control), I2S to a PCM5102
(`i2s_tx.pbe`), IR NEC receive from a TSOP38238 (`ir_nec_rx.pbe`), the RP2350 module on a Pico
wired to the ZedBoard's JD/JB with `pbe_axi_host` in EXT_HOST mode (D127).

## RP2350 demo board

`host/micropython/` (D128, its README). Pin mapping from TT's MicroPython firmware
(`src/ttboard/pins/gpio_map_dbv3.py`, class GPIOMapTTDBv3) and the tt-demo-pcb README:

| Chip pin | RP2350 GPIO | Use here |
|---|---|---|
| ui_in[0..7] | 17..24 | SCK 17, CS_n 18, MOSI/D0 19, D1-D3 20-22 |
| uo_out[0..7] | 33..40 | MISO/Q0 33, IRQ/Q1 34, Q2-Q3 35-36, TX full 39-40 |
| uio[0..7] | 25..32 | the protocol pins (inputs on the RP2350) |
| clock, rst_n | 16, 14 | `tt.clock_project_PWM`, `tt.reset_project` |
| mux | ctrl_ena 0, ctrl_sel_inc 2, ctrl_sel_rst_n 1 | the SDK selects the design |

**Not confirmed** (tinytapeout.com was not reachable from where this was written; check before
relying on them): whether the SDK clocks a design at 60 MHz reliably (it uses PWM and raises
the RP2350's clock to a multiple); whether a deselected design is powered down (the task says
so; `pbe_tt.reselect()` reloads in any case); the IO voltage and any series resistors between
the RP2350 and the ASIC; whether MicroPython's `rp2` lets a PIO state machine use GPIO33 (the
optional `PioSpi`; bit-banging is the default).

## Device-tree overlays and UIO

`vivado/pbe_overlay_kv260.dtso` and `pbe_overlay_zedboard.dtso` declare the peripheral as
`generic-uio` with its interrupt (KV260: `pl_ps_irq0[0]` = GIC SPI 89; ZedBoard: `IRQ_F2P[0]` =
SPI 29). The kernel must bind `generic-uio`: boot with `uio_pdrv_genirq.of_id=generic-uio` (or
`modprobe uio_pdrv_genirq of_id=generic-uio`). They are hand-written equivalents of what
PetaLinux's `createdts` makes from the .xsa; regenerate them from the .xsa if they disagree.
Without UIO, `/dev/mem` works (as root) and the IRQ is polled.

## pbe_axi_host registers

| Offset | Name | Bits |
|---|---|---|
| 0x00 | ID | 0x50424548 "PBEH" |
| 0x04 | VERSION | 0x00010000 |
| 0x08 | CTRL | [0] quad, [1] chip reset, [2] IRQ_EN, [3] DONE_IRQ_EN, [4] recover (W1), [5] flush TX, [6] flush RX, [7] flush drain (W1), [9:8] FLOW, [11:10] DRAIN, [12] EXT_HOST |
| 0x0C | SCK_DIV | SCK half period in clocks (≥ 4) |
| 0x10 | STATUS | [0] busy, [1] chip IRQ, [2] done, [3] TX empty, [4] TX full, [5] RX empty, [6] RX full, [7] err, [15:8] uo_out, [23:16] uio_in, [31:24] uio_oe |
| 0x14 | TXDATA | push a byte |
| 0x18 | RXDATA | pop a byte; [31] empty |
| 0x1C | XFER | [15:0] bytes written (command first), [31:16] bytes read: start |
| 0x20 | LEVELS | [15:0] TX FIFO, [31:16] RX FIFO bytes |
| 0x24 | IRQSTAT | W1C [0] done, [1] err; R [2] chip IRQ |
| 0x28 | TIMER | 60 MHz counter |
| 0x2C | CLK_HZ | 60000000 |
| 0x30 | FIFO_DEPTH | 2048 |
| 0x34 | DRAINDATA | pop a drained byte; [31] empty |
| 0x38 | DRAINLEVEL | [15:0] bytes, [31:16] drain bursts |

Full description in the header of `rtl/pbe_axi_host.sv`.
