"""Engine settings for the protocols in pbe_v1/programs, from each program's host protocol in
pbe_v1/README.md and the testbench that checks it. Each function configures one engine for a
program already loaded at `start_pc` and starts nothing; the caller starts the engines.

MicroPython-compatible (no imports beyond the package).
"""
from . import regs as R


def _div(clk_hz, hz):
    return max(0, int(round(clk_hz / hz)) - 1)


# ---- UART (uart_tx.pbe, uart_rx.pbe), 8N1, LSB first ----
def uart_tx(chip, e, pin, baud, start_pc=0):
    """uart_tx.pbe: tick = 1/2 bit; TX on `pin`."""
    chip.engine(e).configure(clkdiv=_div(chip.clk_hz, 2 * baud), pin_base=pin, shift=0,
                             start_pc=start_pc)
    _own(chip, e, 1 << pin)


def uart_rx(chip, e, pin, baud, start_pc=0):
    """uart_rx.pbe: tick = 1/4 bit, JMP_PIN = rx (pin base + 0); RX on `pin`."""
    chip.engine(e).configure(clkdiv=_div(chip.clk_hz, 4 * baud), pin_base=pin, jmp_pin=0,
                             shift=0, start_pc=start_pc)


def _own(chip, e, mask):
    """Give the pins in mask to engine e (PIN_OWN bit = 1: engine 1), keeping the others."""
    cur = chip._shadow.get(R.PIN_OWN, 0)
    new = (cur | mask) if e == 1 else (cur & ~mask)
    chip.pin_owner(new & 0xFF)


own_pins = _own


# ---- SPI controller (spi_ctrl.pbe), mode 0 ----
def spi_ctrl(chip, e, pin_base, sck_hz, start_pc=0):
    """spi_ctrl.pbe: sclk = base, mosi = base + 1, miso = base + 2, cs = base + 3 (driven by
    the engine: low from the first queued byte until the TX FIFO runs empty). MSB first both
    ways; each TX byte gives one RX byte. A bit is 5 ticks: SCK = clk / (5 (CLKDIV + 1))
    (tb_pbe: CLKDIV 3 = 3 MHz at 60 MHz)."""
    chip.engine(e).configure(clkdiv=max(0, int(-(-chip.clk_hz // (5 * sck_hz))) - 1),
                             pin_base=pin_base, shift=3, start_pc=start_pc)
    _own(chip, e, 0xB << pin_base)  # sclk, mosi, cs (miso is an input)


def spi_periph(chip, e, pin_base, start_pc=0, timeout=64):
    """spi_periph.pbe (mode 0): sclk = base, mosi = + 1, miso = + 2, cs = + 3 (inputs but
    miso). CLKDIV 0, JMP_PIN 3 (cs), LINE_CFG 0x01 (timeout routine at word 1), TIMEOUT a little
    longer than the longest SCLK high phase. SCLK up to 2.5 MHz at 60 MHz."""
    chip.engine(e).configure(clkdiv=0, pin_base=pin_base, jmp_pin=3, shift=3,
                             start_pc=start_pc, line_cfg=0x01, timeout=timeout)
    _own(chip, e, 0x4 << pin_base)


# ---- I2C controller (i2c_ctrl.pbe) ----
def i2c_ctrl(chip, e, pin_base, fast=False, start_pc=0):
    """i2c_ctrl.pbe: sda = base, scl = base + 1 (open drain, external pull-ups), MSB first.
    SCL = tick / 7: CLKDIV 21 (fast mode, 390 kHz) or 85 (standard, 100 kHz) at 60 MHz."""
    if chip.clk_hz == 60000000:
        div = 21 if fast else 85          # the README's values (D92)
    else:
        div = int(-(-chip.clk_hz // ((400000 if fast else 100000) * 7))) - 1   # SCL at most 400/100 kHz
    chip.engine(e).configure(clkdiv=div, pin_base=pin_base, shift=3, start_pc=start_pc)
    _own(chip, e, 0x3 << pin_base)


# ---- UART <-> I2C bridge (bridge_uart.pbe on engine 0, bridge_i2c.pbe on engine 1) ----
def uart_i2c_bridge(chip, baud=115200, fast=False, start_pc=(0, 0)):
    """TXD = pin 0, RXD = pin 1 (engine 0), SDA = pin 2, SCL = pin 3 (engine 1, open drain,
    external pull-ups), joined by the engine-to-engine link both ways (D102, D103). UART tick =
    1/16 bit; I2C as i2c_ctrl: SCL = tick / 7. Once both engines are started the host has
    nothing left to do."""
    if chip.clk_hz == 60000000:
        div = 21 if fast else 85          # bridge_i2c.pbe's values
    else:
        div = int(-(-chip.clk_hz // ((400000 if fast else 100000) * 7))) - 1
    chip.engine(0).configure(clkdiv=_div(chip.clk_hz, 16 * baud), pin_base=0, jmp_pin=1, shift=0,
                             start_pc=start_pc[0])
    chip.engine(1).configure(clkdiv=div, pin_base=2, jmp_pin=0, shift=3, start_pc=start_pc[1])
    _own(chip, 0, 0x03)
    _own(chip, 1, 0x0C)
    chip.engine(0).link(True)             # E0's RX FIFO -> E1's TX FIFO
    chip.engine(1).link(True)             # E1's RX FIFO -> E0's TX FIFO


# ---- 1-Wire controller (onewire_ctrl.pbe) ----
def onewire(chip, e, pin, start_pc=0):
    """onewire_ctrl.pbe: tick = 1 us, LSB first, DQ = pin base (external 4.7 kohm pull-up)."""
    chip.engine(e).configure(clkdiv=_div(chip.clk_hz, 1e6), pin_base=pin, jmp_pin=0, shift=0,
                             start_pc=start_pc)
    _own(chip, e, 1 << pin)


def onewire_crc8(chip, e):
    """The Dallas/Maxim CRC-8 (poly 0x31, CRC_CFG 0xA7) for 'CRC ok' in STATUS."""
    chip.engine(e).configure(crc_poly=0x31, crc_cfg=0xA7)


# ---- USB low-speed device (usb_dev.pbe) ----
def usb_device(chip, e, pin_base=0, start_pc=0):
    """usb_dev.pbe: D- = pin base (1.5 kohm pull-up), D+ = base + 1. The README's settings at
    60 MHz (40 clocks a bit)."""
    bit_clocks = int(round(chip.clk_hz / 1.5e6))
    chip.engine(e).configure(clkdiv=bit_clocks - 1, pin_base=pin_base, jmp_pin=0, shift=0,
                             start_pc=start_pc, crc_poly=0x8005, crc_cfg=0xFF, line_cfg=0x40,
                             line=0x36, sync=0x80, crc_good=0x800D)
    _own(chip, e, 0x3 << pin_base)


# ---- CAN 2.0A node (can_node.pbe) ----
CAN_DONE_WORD = 45  # can_node.pbe's `done`: its TIMEOUT_PC (the line-event vector)


def can_node(chip, e, pin_base, bitrate=500000, sample_875=False, start_pc=0):
    """can_node.pbe: TXD = pin base, RXD = base + 1 (to a transceiver such as SN65HVD230).
    Bit time = CLKDIV + 1 clocks (479 / 239 / 119 / 59 for 125k / 250k / 500k / 1M at 60 MHz);
    LINE 0x2D; LINE2 0xF2 (75 % sample point) or 0xF3 (87.5 %, not at 1 Mbit/s); CRC-15."""
    chip.engine(e).configure(clkdiv=int(round(chip.clk_hz / bitrate)) - 1, pin_base=pin_base,
                             jmp_pin=1, shift=3, start_pc=start_pc, crc_poly=0x4599,
                             crc_cfg=0x8E, timeout=0, line_cfg=0x40 | CAN_DONE_WORD, line=0x2D,
                             sync=0x00, crc_good=0, line2=0xF3 if sample_875 else 0xF2)
    _own(chip, e, 0x1 << pin_base)


# ---- 10BASE-T Ethernet (eth_tx.pbe on engine 0, eth_rx.pbe on engine 1) ----
def eth_tx(chip, e, pin_base, start_pc=0):
    """eth_tx.pbe: TD+ = pin base, TD- = base + 1 (to the line driver / transformer)."""
    chip.engine(e).configure(clkdiv=5, pin_base=pin_base, shift=0, start_pc=start_pc,
                             line=0x33, sync=0x00, crc_poly=0x04C11DB7, crc_cfg2=1,
                             crc_cfg=0x7F, timeout=60000, line_cfg=0x41)
    _own(chip, e, 0x3 << pin_base)


def eth_rx(chip, e, pin, start_pc=0):
    """eth_rx.pbe: RD = pin base (the receive comparator's output)."""
    chip.engine(e).configure(clkdiv=5, pin_base=pin, shift=0, start_pc=start_pc, line=0x23,
                             sync=0xD5, crc_poly=0x04C11DB7, crc_cfg2=1, crc_cfg=0xBF,
                             crc_good=0xC704DD7B, line_cfg=0x40, timeout=0)
