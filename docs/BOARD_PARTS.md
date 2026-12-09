# What goes on the board, per protocol

The chip's protocol pins are `uio[7:0]`: plain 3.3 V digital I/O that can drive high, drive low,
release (high impedance) or pull low only (open drain). **There are no internal pull-ups.** This
page lists, for each protocol, what must sit between those pins and the device or cable: pull-up
and pull-down resistors, series resistors, transceivers, a comparator, magnetics, level
shifters. Pin names are relative to the engine's `PIN_BASE` ("base + 1"), set by the host.

Sources: `docs/info.md` ("External hardware", the Tiny Tapeout datasheet page), the header of
each program in `pbe_v1/programs/`, and the FPGA bring-up plan `fpga/README.md` (pin plan,
parts list, wiring). Rows marked **suggested** are ordinary practice for that protocol that no
setup in this repository has used yet; check them against the device's datasheet.

**Before silicon:** the electrical behaviour of the Tiny Tapeout pads (drive strength, edge
rate, input thresholds) is not characterized here. Everything below assumes 3.3 V logic levels.

## Quick table

| Protocol | Pins (from base) | On the board | Source |
|---|---|---|---|
| UART (TX, RX) | TX 0 (engine 0), RX 0 (engine 1) | Nothing for a 3.3 V device or a 3.3 V USB-serial adapter (FTDI/CP2102 with **3.3 V logic**). RS-232 levels need a transceiver (e.g. MAX3232, **suggested**) | `fpga/README.md` |
| SPI controller / peripheral, modes 0-3 | SCLK 0, MOSI 1, MISO 2, CS 3 | Nothing for a 3.3 V device. A W25Q flash: WP# and HOLD# to 3.3 V (or 10 kΩ pull-ups), 100 nF decoupling | `fpga/README.md` |
| Quad SPI flash | SCK, CS#, IO0-IO3 on 0-5 | Pull-ups 10-100 kΩ on CS# and IO0-IO3 (released lines must read high; IO2/IO3 are WP#/HOLD# in single-line commands); a 3.3 V flash | `docs/info.md`, `qspi_flash.pbe` |
| I2C controller / target, SMBus | SDA 0, SCL 1 | One pull-up per line to 3.3 V (4.7 kΩ in the bring-up plan; size for the bus capacitance and 100/400 kHz). 5 V devices: an open-drain level shifter (e.g. BSS138 pair, **suggested**) | `i2c_ctrl.pbe`, `i2c_target.pbe`, `fpga/README.md` |
| 1-Wire | DQ 0 | 4.7 kΩ pull-up to 3.3 V. Parasite-powered devices (DS18B20 with VDD to GND) get their strong pull-up from the chip driving DQ high during CONVERT T | `onewire_ctrl.pbe`, `fpga/README.md` |
| Modbus RTU (RS-485) | TX 0, RX 1, driver enable 2 | An RS-485 transceiver at 3.3 V (e.g. MAX3485 or SN65HVD72, **suggested** parts): DI ← TX, RO → RX, DE (and /RE) ← driver enable; 120 Ω termination at each end of the bus; bias resistors if the bus has none | `docs/info.md`, `pbe_v1/README.md` |
| WS2812 LEDs | DIN 0 | WS2812s run at 5 V and want a high level of about 0.7 × VDD: a 3.3 V → 5 V buffer (74AHCT125, as in the bring-up plan); a 300-500 Ω series resistor and a bulk capacitor on the strip are usual (**suggested**) | `fpga/README.md` |
| USB 1.1 low-speed device | D- 0, D+ 1 | **1.5 kΩ pull-up from D- to 3.3 V** (this is what tells the host "low speed"); 27-33 Ω series resistor in each of D- and D+; optionally 47 pF from each to GND; a USB connector; VBUS not connected to the chip (use it only to detect the host). Not compliant with USB's edge-rate specification (D42) | `usb_dev.pbe`, `docs/info.md`, `fpga/README.md` |
| CAN 2.0A/B | TXD 0, RXD 1 | A 3.3 V CAN transceiver (SN65HVD230 or TCAN334): D ← TXD, R → RXD, Rs to GND (fast slope); 120 Ω at each end of the bus; twisted pair | `docs/info.md`, `can_node.pbe`, `fpga/README.md` |
| JTAG controller | TCK 0, TMS 1, TDI 2, TDO 3 | Pull-up on TDO and pull-down on TCK, 10-100 kΩ (the target leaves TDO high-impedance; the pull-down keeps TCK low while an engine restarts). Target I/O at 3.3 V, or a level shifter | `docs/info.md`, `jtag.pbe` |
| ARM SWD host | SWCLK 0, SWDIO 1 | Pull-up on SWDIO, pull-down on SWCLK, 10-100 kΩ. Target I/O at 3.3 V, or a level shifter | `docs/info.md`, `swd.pbe` |
| PS/2 host | CLK 0, DATA 1 | A pull-up on each line (1-10 kΩ). PS/2 devices run at 5 V: a bidirectional open-drain level shifter (e.g. a BSS138 pair) between them and the 3.3 V pins | `docs/info.md`, `ps2_host.pbe` |
| 24-bit GPIO expander | SCK, SDO, SDI, RCLK, SH/LD# on 0-4 | Three 74HC595 and three 74HC165 at 3.3 V; 595 SRCLR# high, OE# low; 165 CLK INH low; chain QH' → SER (595s), QH → SER toward the chip (165s) | `docs/info.md`, `gpio_expander.pbe` |
| Logic analyser and waveform generator | any | Nothing: 3.3 V inputs and outputs. Signals above 3.3 V need a divider or a buffer | `docs/info.md` |
| HDLC / SDLC (NRZ, NRZI) | TXD on one engine's base, RXD on the other's | A line driver for the physical layer, e.g. RS-422/RS-485 transceivers | `docs/info.md` |
| 10BASE-T Ethernet | TD+ 0, TD- 1 (engine 0), RD 0 (engine 1, e.g. uio2) | See below: RJ45 with magnetics, a transmit driver, a fast receive comparator. Link partner at 10 Mbit/s full duplex | `docs/info.md`, `fpga/README.md` |
| DMX512 transmitter | TX 0 | An RS-485 driver with its driver enable tied on (part **suggested**: MAX3485 or similar); 120 Ω termination at the far end; XLR connector | `dmx512_tx.pbe` (RS-485, DE on); parts **suggested** |
| MIDI out | TX 0 | The MIDI current loop: 3.3 V MIDI out uses 33 Ω and 10 Ω series resistors to the DIN socket's pins 4 and 5 (MIDI 1.0 electrical specification update, **suggested**) | **suggested** |
| MIDI in | RX 0 | An opto-isolator, its output idling high (e.g. 6N138 or H11L1 with a 220 Ω input resistor and a protection diode, output pulled up to 3.3 V: parts **suggested**) | `midi_in.pbe` (opto-isolator); parts **suggested** |
| LIN commander | TXD 0, RXD 1 | A LIN transceiver (e.g. TJA1021 or TLIN1021, **suggested**) with 12 V supply; 1 kΩ + diode commander pull-up on the LIN line. RXD echoes what the chip sends | `lin_commander.pbe` (transceiver); parts **suggested** |
| IR NEC transmit | IR 0 (high = LED on); SCRATCH 1, a 1-bit scratch register (D109) | An NPN or MOSFET driver for the IR LED with a series resistor for its current (**suggested**). **Leave the scratch pin unconnected** | `ir_nec_tx.pbe`, D109; driver **suggested** |
| IR NEC receive | RX 0 | A demodulating IR receiver module (TSOP38238, as in the bring-up plan), 3.3 V version, its open-collector output with a pull-up | `fpga/README.md` |
| Wiegand 26/34 reader | D0 0, D1 1 (both engines, same base) | Pull-ups on D0 and D1 (the reader's lines idle high). Most readers run at 5-12 V with 5 V open-collector outputs: a level shifter or a divider down to 3.3 V | `wiegand.pbe`; levels **suggested** |
| I2S transmitter | BCLK 0, LRCLK 1, SD 2 | A 3.3 V I2S DAC, e.g. a PCM5102 module (as in the bring-up plan) | `fpga/README.md` |
| DShot600 | D 0 | Most ESCs accept a 3.3 V signal directly; a 100-220 Ω series resistor near the chip (**suggested**). Common ground with the ESC | **suggested** |
| MDIO controller | MDC 0, MDIO 1 | 1.5 kΩ pull-up on MDIO; a PHY with 3.3 V management I/O (or a level shifter for 2.5/1.8 V PHYs) | `mdio.pbe` |

## 10BASE-T in detail

Two set-ups are documented; neither has been built yet.

**On the Tiny Tapeout chip** (`docs/info.md`): the pads cannot source the ~20 mA a 100 Ω pair
needs, so:

- **Magnetics:** an RJ45 jack with 10/100 magnetics (1:1 transformers with centre taps), e.g. an
  integrated MagJack such as the HR911105A, or a Pulse H1102 module and a plain jack. TD± on RJ45
  pins 1/2, RD± on 3/6 (MDI).
- **Transmit driver:** two fast CMOS buffers (e.g. 74LVC2G34 at 3.3 V) on TD+ (`uio[0]`) and TD-
  (`uio[1]`), each through a series resistor into the transformer's primary, sized with the
  buffer's output resistance so the differential peak into 100 Ω is 2.2-2.8 V (about
  2 × 20-30 Ω total from 3.3 V); a small RC low-pass (or the magnetics' common-mode choke) for
  the harmonic limits. Both pins low is the 0 V idle; TP_IDL and link pulses are TD+ high.
- **Receive comparator:** RD± terminated with 100 Ω into a fast comparator (a few ns: TLV3501,
  LMV7219, ADCMP600), output to the receive pin at 3.3 V. Give it an offset of a few hundred mV
  (10BASE-T's squelch is about 300 mV) and some hysteresis so it reads a steady **low** on an
  idle line: the receiver starts a frame at the first edge.

**On the FPGA prototype** (`fpga/README.md`, where the FPGA's I/O can drive the pair): TD+ and
TD- each through about 47 Ω into the MagJack's TX pair, 100 Ω across the pair at the jack;
the RX pair through 10 nF into a TLV3501 biased to mid-supply by 1 kΩ / 1 kΩ dividers, 100 Ω
across, its output on the RD pin. Adjust the resistors after a scope check against the 802.3
transmit template.

## Two protocols at once

Each engine's protocol needs its own parts from the table, on its own pins. The pin plan used
by the examples (`fpga/README.md`): UART TX uio0 / RX uio1, SPI flash uio0-3, I2C SDA uio4 /
SCL uio5, 1-Wire uio2, USB D- uio0 / D+ uio1, CAN TXD uio0 / RXD uio1, Ethernet TD+ uio0 /
TD- uio1 / RD uio2. `two_protocols.py` runs UART on uio0 and I2C on uio4/uio5 at once.

## Grounding and measurement

Connect all grounds (board, devices, adapters, logic analyser). A logic analyser of 8+ channels
at 24 MS/s or more with sigrok/PulseView decodes every protocol above except 10BASE-T; the
FPGA bring-up plan records a capture for each step.
