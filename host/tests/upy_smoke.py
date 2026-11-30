"""The library modules the RP2350 board uses (pbe/chip.py, regs.py, image.py, port.py,
protocols.py and micropython/pbe_tt.py) under MicroPython itself (D128): `make test-upy`
runs this file with the `micropython` binary (Unix port) and with CPython.

A pin-level fake of the chip's host port (FakeChipPins: the SPI framing of pbe_host_spi, a
register file with auto-increment and streaming registers, the program memories, quad mode,
reset) stands in for the board, so BitBangPort and Pbe run as on the RP2350: registers,
program load, quad mode, lost_state and reload. Its behaviour is the documented one
(pbe_v1/README.md); the RTL itself is exercised by host/tests/test_rp2350.py.
"""
import sys

try:
    sys.path.extend(["host", "host/micropython"])
except AttributeError:
    pass

import pbe_tt
import pbe
from pbe import protocols, regs as R
from pbe.chip import Pbe
from pbe.image import Image

STREAM = (0x07, 0x16, 0x26)


class FakeChipPins:
    def __init__(self):
        self.t = 0.0
        self.reset(True)
        self.reset(False)

    def reset(self, hold):
        if hold:
            self.regs = {}
            self.regs[R.eng(1, R.E_FLAG_BASE)] = 4
            self.pmem = [[0] * 256, [0] * 256]
            self.quad = False
            self.quad_req = False
            self.ptr = 0
            self.ui = 0x02
            self.sampled = 0
            self._frame()
            self.idle_sck = 0

    def _frame(self):
        self.bits = 0
        self.sh = 0
        self.cmd = None
        self.addr = 0
        self.tx = 0
        self.txbits = 0

    # the register file
    def _read(self, a):
        if a == R.HOSTCFG:
            return 1 if self.quad_req else 0
        if a == R.PM_ADDR:
            return self.ptr & 0xFF
        if a == R.PM_ADDR_H:
            return (self.ptr >> 8) & 3
        if a in STREAM:
            return 0
        v = self.regs.get(a, 0)
        return v & R.READ_MASK.get(a, 0xFF)

    def _write(self, a, v):
        if a == R.PM_DATA:
            e, w, lo = (self.ptr >> 9) & 1, (self.ptr >> 1) & 0xFF, self.ptr & 1
            old = self.pmem[e][w]
            self.pmem[e][w] = (old & 0xFF00) | v if lo else (old & 0x00FF) | (v << 8)
            self.ptr = (self.ptr & 0x200) | ((self.ptr + 1) & 0x1FF)
        elif a == R.PM_ADDR:
            self.ptr = (self.ptr & 0x300) | v
        elif a == R.PM_ADDR_H:
            self.ptr = (self.ptr & 0xFF) | ((v & 3) << 8)
        elif a == R.HOSTCFG:
            self.quad_req = bool(v & 1)
        elif a in (R.FLAG_SET, R.FLAG_CLR):
            f = self.regs.get(R.FLAGS, 0)
            self.regs[R.FLAGS] = (f | v) if a == R.FLAG_SET else (f & ~v)
        elif a == R.CTRL:
            self.regs[a] = v & 3
        else:
            self.regs[a] = v

    def _byte_done(self, b):
        if self.cmd is None:
            self.cmd = b
            self.addr = b & 0x7F
            if not b & 0x80:
                self.tx = self._read(self.addr)
                self.txbits = 0
            return
        if self.cmd & 0x80:
            self._write(self.addr, b)
        if self.addr not in STREAM:
            self.addr = (self.addr + 1) & 0x7F
        if not self.cmd & 0x80:
            self.tx = self._read(self.addr)
            self.txbits = 0

    # the pins interface of pbe_tt.BitBangPort
    def write_ui(self, value, mask):
        old = self.ui
        self.ui = (self.ui & ~mask) | (value & mask)
        cs = self.ui & 2
        rise = (self.ui & 1) and not (old & 1)
        fall = (old & 1) and not (self.ui & 1)
        if cs:
            if not (old & 2):                    # CS_n rose: the mode can change now
                self.quad = self.quad_req
                self._frame()
            if rise:
                self.idle_sck += 1
                if self.idle_sck == 8:
                    self.quad_req = False
                    self.quad = False
            return
        self.idle_sck = 0
        if rise:
            self.sampled = self._out()   # the host samples Q at the edge, before the chip moves
            if self.quad:
                self.sh = ((self.sh << 4) | ((self.ui >> 2) & 15)) & 0xFF
                self.bits += 4
            else:
                self.sh = ((self.sh << 1) | ((self.ui >> 2) & 1)) & 0xFF
                self.bits += 1
            if self.bits == 8:
                b, self.bits = self.sh, 0
                self._byte_done(b)
        if fall and self.cmd is not None and not self.cmd & 0x80 and self.bits == 0 and self.txbits == 0:
            self.txbits = 1                      # the fresh byte is already on MISO
        elif fall and self.cmd is not None and not self.cmd & 0x80:
            self.tx = (self.tx << (4 if self.quad else 1)) & 0xFF

    def _out(self):
        if self.quad:
            return (self.tx >> 4) & 15
        return (self.tx >> 7) & 1

    def read_uo(self):
        return self.sampled if self.ui & 1 else self._out()

    def wait(self):
        self.t += 1e-7

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def main():
    pins = FakeChipPins()
    port = pbe_tt.BitBangPort(pins)
    chip = Pbe(port)
    chip.write(R.eng(0, R.E_CLKDIV_L), 0x34, 0x12)
    assert chip.read(R.eng(0, R.E_CLKDIV_L), 2) == b"\x34\x12", chip.read(R.eng(0, 0), 2)
    words = [(i * 0x0101 + 7) & 0xFFFF for i in range(512)]
    img = Image(words)
    chip.load(img)
    assert pins.pmem[0] == words[:256] and pins.pmem[1] == words[256:]
    chip.engine(1).configure(start_pc=9, timeout=300, line=0x23)
    protocols.uart_tx(chip, 0, 3, 115200)
    assert chip.read(R.eng(0, R.E_PIN_BASE), 1) == b"\x03" and pbe.Pbe is Pbe
    chip.set_quad(True)
    assert chip.read(R.eng(1, R.E_START_PC), 1) == b"\x09"
    chip.run(e0=True, e1=False)
    assert not chip.lost_state()
    pins.reset(True)
    pins.reset(False)
    assert chip.lost_state()
    chip.reload()
    assert not chip.lost_state()
    assert pins.pmem[1] == words[256:]
    assert chip.quad and pins.quad
    assert chip.read(R.eng(1, R.E_TIMEOUT_L), 2) == bytes([300 & 0xFF, 300 >> 8])
    chip.recover()
    assert not pins.quad and chip.read(R.eng(1, R.E_START_PC), 1) == b"\x09"
    impl = sys.implementation.name
    print("upy_smoke (%s): registers, load, quad, lost_state, reload, recover: PASS" % impl)


main()
