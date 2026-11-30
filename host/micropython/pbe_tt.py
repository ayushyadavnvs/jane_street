"""The chip on the Tiny Tapeout demo board (RP2350, "DB v3"), in MicroPython (D128).

The same API as the `pbe` package: copy pbe/__init__.py, chip.py, image.py, port.py,
protocols.py and regs.py into /lib/pbe on the board, and this file into /lib (host/micropython/
README.md has the commands). Then:

    import pbe_tt
    chip = pbe_tt.open()                 # selects the design, clocks it at 60 MHz, resets it
    chip.load(pbe.Image.from_hex("uart.hex"))
    ...
    chip.ensure()                        # after the design was deselected: reload everything

Host port on the demo board (TT's tt-micropython-firmware, src/ttboard/pins/gpio_map_dbv3.py,
class GPIOMapTTDBv3; the README of tt-demo-pcb gives the same table):

    ui_in[0] SCK = GPIO17    ui_in[1] CS_n = GPIO18    ui_in[2] MOSI/D0 = GPIO19
    ui_in[3..5] D1..D3 = GPIO20..22
    uo_out[0] MISO/Q0 = GPIO33   uo_out[1] IRQ/Q1 = GPIO34   uo_out[2..3] Q2, Q3 = GPIO35, 36
    uo_out[6], [7] (TX FIFO full, engines 0 and 1) = GPIO39, 40
    uio[0..7] (the protocol pins) = GPIO25..32: left as inputs (the chip drives them)
    project clock = GPIO16, project reset (rst_n) = GPIO14

Three layers, so that the bit-level code can be tested on a PC against the RTL:
  - BitBangPort(pins): pbe.port.HostPort over any `pins` object (write_ui(value, mask),
    read_uo(), wait()); plain Python, also runs in CPython (host/tests/test_rp2350.py drives
    the simulated chip with it, through pbe_axi_host's EXT_HOST pins).
  - Rp2350Pins: the demo board's pins through the RP2350's SIO registers (machine.mem32, as the
    TT SDK's ttboard/util/platform/rp2350.py does).
  - open(): the TT SDK (ttboard.demoboard.DemoBoard) selects the design, sets the RP2350 to
    drive ui_in (RPMode.ASIC_RP_CONTROL), clocks and resets it.

Speed: a MicroPython loop toggles SCK at some hundreds of kHz; the chip accepts up to its
clock / 8. Quad mode moves 4 bits per SCK (Pbe.set_quad). An optional PIO state machine
(PioSpi below) runs SCK at several MHz in single-lane mode where MicroPython's rp2 module can
use GPIOs above 31 (RP2350B); if it cannot, open() falls back to bit-banging. Not confirmed
without a board: the PIO path, the SDK's clock at 60 MHz, the power-down of a deselected design
(fpga/README.md, "RP2350 demo board").
"""
try:
    import time
    _ticks_us = time.ticks_us
    _ticks_diff = time.ticks_diff

    def _now():
        return _ticks_us() * 1e-6

    def _sleep(s):
        if s > 0:
            time.sleep_us(int(s * 1e6))
except AttributeError:      # CPython (tests)
    import time

    def _now():
        return time.monotonic()

    def _sleep(s):
        if s > 0:
            time.sleep(s)

from pbe.port import HostPort

SCK, CS, D0 = 0x01, 0x02, 0x04
DATA4 = 0x3C           # D0..D3 = ui_in[2..5]
UO_MISO, UO_IRQ = 0x01, 0x02
UO_TXFULL = (0x40, 0x80)

PROJECT = "tt_um_ayushyadavnvs_pbe"


class BitBangPort(HostPort):
    """The chip's SPI host port (mode 0, MSB first; quad: 4 bits per SCK, high nibble first)
    driven pin by pin, as pbe_v1/test/tb_host.svh does: data out, SCK high and sample, SCK low.
    `pins.wait()` is the half period (the chip needs SCK <= clk / 8)."""

    def __init__(self, pins):
        self.pins = pins
        self.quad = False
        self.flow = 0
        self.ui = CS
        pins.write_ui(CS, 0x3F)

    def _set(self, value, mask):
        self.ui = (self.ui & ~mask) | (value & mask)
        self.pins.write_ui(self.ui, 0x3F)

    def _byte(self, b):
        p = self.pins
        r = 0
        if self.quad:
            for nib in ((b >> 4) & 15, b & 15):
                self._set(nib << 2, DATA4)
                p.wait()
                self._set(SCK, SCK)
                r = (r << 4) | (p.read_uo() & 15)
                p.wait()
                self._set(0, SCK)
        else:
            for i in range(7, -1, -1):
                self._set(D0 if (b >> i) & 1 else 0, D0)
                p.wait()
                self._set(SCK, SCK)
                r = (r << 1) | (p.read_uo() & 1)
                p.wait()
                self._set(0, SCK)
        return r

    def set_flow(self, engines_mask):
        """Flow control for FIFO bursts (Engine.stream): wait while TX full (uo_out[6 + e])."""
        self.flow = engines_mask & 3

    def transact(self, wr, nread=0):
        p = self.pins
        self._set(0, CS)
        p.wait()
        for k, b in enumerate(wr):
            if k and self.flow:
                p.wait()      # the chip's TX-full pin follows the last byte's SCK edge
                while any(self.flow & (1 << e) and p.read_uo() & UO_TXFULL[e] for e in (0, 1)):
                    p.wait()
            self._byte(b)
        out = bytearray(nread)
        for i in range(nread):
            out[i] = self._byte(0)
        p.wait()
        self._set(CS, CS | DATA4)
        p.wait()
        return bytes(out)

    def set_quad(self, on):
        self.quad = bool(on)

    def recover(self):
        """8 SCK pulses with CS_n high: the chip back to single-lane mode."""
        p = self.pins
        self._set(CS, CS | SCK | DATA4)
        for _ in range(8):
            p.wait()
            self._set(SCK, SCK)
            p.wait()
            self._set(0, SCK)
        p.wait()

    def irq(self):
        return bool(self.pins.read_uo() & UO_IRQ)   # CS_n is high between transactions

    def uo_out(self):
        return self.pins.read_uo()

    def chip_reset(self, hold):
        self.pins.reset(hold)

    def now(self):
        return self.pins.now()

    def sleep(self, s):
        self.pins.sleep(s)


class Rp2350Pins:
    """The demo board's host-port pins through the RP2350's SIO (single-cycle I/O) registers."""
    SIO = 0xD0000000
    GPIO_IN, GPIO_HI_IN = 0x004, 0x008
    GPIO_OUT_SET, GPIO_OUT_CLR = 0x018, 0x020
    UI_SHIFT = 17           # ui_in[0] = GPIO17 ... ui_in[7] = GPIO24
    UO_SHIFT = 1            # uo_out[0] = GPIO33 = bit 1 of the GPIO_HI registers

    def __init__(self, tt=None, half_period_us=0):
        import machine
        self.mem32 = machine.mem32
        self.tt = tt
        self.half_us = half_period_us

    def write_ui(self, value, mask):
        m = self.mem32
        m[self.SIO + self.GPIO_OUT_SET] = (value & mask) << self.UI_SHIFT
        m[self.SIO + self.GPIO_OUT_CLR] = (~value & mask & 0xFF) << self.UI_SHIFT

    def read_uo(self):
        return (self.mem32[self.SIO + self.GPIO_HI_IN] >> self.UO_SHIFT) & 0xFF

    def wait(self):
        if self.half_us:
            time.sleep_us(self.half_us)

    def reset(self, hold):
        self.tt.reset_project(bool(hold))

    def now(self):
        return _now()

    def sleep(self, s):
        _sleep(s)


class PioSpi:
    """Single-lane SPI mode 0 in a PIO state machine (SCK by side-set on GPIO17, MOSI out on
    GPIO19, MISO in from GPIO33; CS_n stays a plain GPIO). Bytes in, bytes out, 8 bits each.
    Needs MicroPython's rp2 to accept GPIOs above 31 (the RP2350B's PIO GPIO base of 16)."""

    def __init__(self, freq=4_000_000, sm_id=4):
        import rp2
        from machine import Pin

        @rp2.asm_pio(sideset_init=rp2.PIO.OUT_LOW, out_init=rp2.PIO.OUT_LOW,
                     out_shiftdir=rp2.PIO.SHIFT_LEFT, in_shiftdir=rp2.PIO.SHIFT_LEFT,
                     autopull=True, pull_thresh=8, autopush=True, push_thresh=8)
        def spi0():
            out(pins, 1).side(0)    # noqa: F821  data out, SCK low
            in_(pins, 1).side(1)    # noqa: F821  SCK high, sample MISO

        # two instructions per bit: the state machine runs at 2 * SCK
        self.sm = rp2.StateMachine(sm_id, spi0, freq=2 * freq, sideset_base=Pin(17),
                                   out_base=Pin(19), in_base=Pin(33))
        self.sm.active(1)

    def xfer(self, data):
        out = bytearray(len(data))
        sm = self.sm
        for i, b in enumerate(data):
            sm.put(b << 24)          # left-justified: the top byte shifts out first
            out[i] = sm.get() & 0xFF
        return bytes(out)


class PioPort(BitBangPort):
    """BitBangPort with single-lane transactions through PioSpi (quad mode and the recovery
    still bit-bang: PIO and SIO share the pins, so the pins' function is switched around them)."""

    def __init__(self, pins, pio):
        BitBangPort.__init__(self, pins)
        self.pio = pio

    def _to_sio(self):
        """Give SCK and MOSI back to the SIO for good (quad mode, the recovery)."""
        if self.pio is not None:
            from machine import Pin
            self.pio.sm.active(0)
            Pin(17, Pin.OUT, value=0)
            Pin(19, Pin.OUT, value=0)
            self.pio = None

    def set_quad(self, on):
        if on:
            self._to_sio()
        BitBangPort.set_quad(self, on)

    def recover(self):
        self._to_sio()
        BitBangPort.recover(self)

    def transact(self, wr, nread=0):
        if self.pio is None or self.quad or self.flow:
            return BitBangPort.transact(self, wr, nread)
        self._set(0, CS)
        r = self.pio.xfer(bytes(wr) + bytes(nread))
        self._set(CS, CS)
        return r[len(wr):]


def open(project=PROJECT, clock_hz=60_000_000, pio=False, half_period_us=0, tt=None):
    """Select the design on the demo board, clock and reset it; a pbe.Pbe on its host port.

    pio=True tries the PIO SPI (falls back to bit-banging if MicroPython's rp2 cannot use the
    pins). clock_hz: the design's clock (the chip's settings in pbe.protocols assume 60 MHz;
    give Pbe the real clock if it differs)."""
    from ttboard.demoboard import DemoBoard
    from ttboard.mode import RPMode
    from pbe.chip import Pbe
    tt = tt or DemoBoard.get()
    tt.mode = RPMode.ASIC_RP_CONTROL          # the RP2350 drives ui_in
    getattr(tt.shuttle, project).enable()
    tt.uio_oe_pico.value = 0                   # never drive the protocol pins
    tt.clock_project_PWM(clock_hz)
    pins = Rp2350Pins(tt, half_period_us)
    port = BitBangPort(pins)
    if pio:
        try:
            port = PioPort(pins, PioSpi())
        except Exception as e:                 # noqa: BLE001 (MicroPython: any failure)
            print("pbe_tt: PIO SPI not available (%s), bit-banging" % e)
    tt.reset_project(True)
    _sleep(0.001)
    tt.reset_project(False)
    chip = Pbe(port, clk_hz=clock_hz)
    chip.tt = tt
    chip.project = project
    return chip


def reselect(chip):
    """Select the design again (after another design was used), then reload() it: the demo
    board does not keep a deselected design's state."""
    tt = chip.tt
    getattr(tt.shuttle, chip.project).enable()
    tt.uio_oe_pico.value = 0
    tt.clock_project_PWM(chip.clk_hz)
    tt.reset_project(True)
    _sleep(0.001)
    tt.reset_project(False)
    chip.reload()
