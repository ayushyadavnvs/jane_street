"""pbe_axi_host from Linux on the Zynq's ARM cores (KV260, ZedBoard), without PYNQ (D122).

Two ways to reach the peripheral's registers:
  - UIO (preferred): the device tree overlay (fpga/vivado/pbe_overlay.dtsi) binds the
    peripheral to `generic-uio` with its interrupt; open("/dev/uioN") maps it and the chip's
    IRQ (pbe_axi_host CTRL.IRQ_EN) wakes `wait_irq` without polling.
  - /dev/mem (root): map the physical base address the block design gave the peripheral
    (fpga/README.md: 0x8000_0000 on the KV260's M_AXI_HPM0_LPD, 0x43C0_0000 on the ZedBoard's
    M_AXI_GP0). Interrupts are polled.

    from pbe.backends import zynq
    chip = zynq.open()                   # finds the UIO device named "pbe_axi_host", else /dev/mem
    chip = zynq.open(base=0x80000000)    # /dev/mem at a given address
"""
import io
import mmap
import os
import select
import struct
import time

from ..axi import AxiHostPort
from ..chip import Pbe

WINDOW = 0x1000
DEFAULT_BASES = (0x80000000, 0xA0000000, 0x43C00000)  # KV260 (LPD, FPD), ZedBoard


class Mmio:
    """A 32-bit register window in a mmap."""

    def __init__(self, fd, offset=0, size=WINDOW):
        self.fd = fd
        self.mm = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE,
                            offset=offset)
        self.size = size

    def read32(self, off):
        return struct.unpack_from("<I", self.mm, off)[0]

    def write32(self, off, value):
        struct.pack_into("<I", self.mm, off, value & 0xFFFFFFFF)

    def now(self):
        return time.monotonic()

    def sleep(self, s):
        if s > 0:
            time.sleep(s)

    def close(self):
        self.mm.close()
        os.close(self.fd)


class UioMmio(Mmio):
    """A UIO device: map 0 is the register window; reading the device waits for the IRQ."""

    def __init__(self, path):
        fd = os.open(path, os.O_RDWR | os.O_SYNC)
        Mmio.__init__(self, fd, 0, WINDOW)
        self.path = path

    def wait_irq_line(self, timeout_s):
        # generic-uio masks the interrupt after each one: unmask, then wait
        os.write(self.fd, struct.pack("<I", 1))
        r, _, _ = select.select([self.fd], [], [], max(0.0, timeout_s))
        if r:
            os.read(self.fd, 4)
            return True
        return False


def find_uio(name="pbe_axi_host", base="/sys/class/uio"):
    if not os.path.isdir(base):
        return None
    for d in sorted(os.listdir(base)):
        try:
            with io.open(os.path.join(base, d, "name")) as f:   # (this module defines open())
                if f.read().strip().startswith(name):
                    return "/dev/" + d
        except OSError:
            pass
    return None


def open_port(base=None, uio=None, sck_div=4):
    """An AxiHostPort on this board: UIO if found (or given), else /dev/mem."""
    if base is None:
        uio = uio or find_uio()
        if uio:
            return AxiHostPort(UioMmio(uio), sck_div=sck_div)
    fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    bases = (base,) if base is not None else DEFAULT_BASES
    last = None
    for b in bases:
        try:
            return AxiHostPort(Mmio(fd, b), sck_div=sck_div)
        except Exception as e:  # not this address
            last = e
    os.close(fd)
    raise RuntimeError("pbe_axi_host not found at %s: %s" % ([hex(b) for b in bases], last))


def open(base=None, uio=None, sck_div=4):
    """A Pbe on this board's pbe_axi_host."""
    port = open_port(base, uio, sck_div)
    return Pbe(port, clk_hz=port.clk_hz)
