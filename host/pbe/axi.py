"""Driver for pbe_axi_host (fpga/rtl/pbe_axi_host.sv), the FPGA's host-port peripheral.

`AxiHostPort(mmio)` is a pbe.port.HostPort over any 32-bit register window `mmio` with:

    read32(offset) -> int, write32(offset, value)
    now() -> float, sleep(s)
    poll(offset, mask, value, timeout_s) -> int   (optional: read until (r & mask) == value;
                                                   returns the last read)
    wait_irq_line(timeout_s) -> bool              (optional: the peripheral's irq output)

The Zynq backend's window is /dev/mem or UIO (pbe.backends.zynq); the simulation backend's is
an AXI4-Lite master in the simulator (pbe.backends.sim). The same driver code runs on both,
so the simulation tests this file as well as the library above it.
"""
from .port import HostPort

ID = 0x00
VERSION = 0x04
CTRL = 0x08
SCK_DIV = 0x0C
STATUS = 0x10
TXDATA = 0x14
RXDATA = 0x18
XFER = 0x1C
LEVELS = 0x20
IRQSTAT = 0x24
TIMER = 0x28
CLK_HZ = 0x2C
FIFO_DEPTH = 0x30
DRAINDATA = 0x34
DRAINLEVEL = 0x38

ID_VALUE = 0x50424548  # "PBEH"

CTRL_QUAD = 0x01
CTRL_CHIP_RESET = 0x02
CTRL_IRQ_EN = 0x04
CTRL_DONE_IRQ_EN = 0x08
CTRL_RECOVER = 0x10
CTRL_TX_FLUSH = 0x20
CTRL_RX_FLUSH = 0x40
CTRL_FLOW0 = 0x100   # wait while uo_out[6] (engine 0's TX FIFO full) before each data byte
CTRL_FLOW1 = 0x200   # the same for uo_out[7] (engine 1)
CTRL_DRAIN_FLUSH = 0x80
CTRL_DRAIN0 = 0x400  # drain engine 0's RX FIFO into the drain FIFO whenever uo_out[4] is high
CTRL_DRAIN1 = 0x800
CTRL_EXT_HOST = 0x1000  # the chip's host port from the board's external-host pins (D127)

ST_BUSY = 0x01
ST_CHIP_IRQ = 0x02
ST_DONE = 0x04
ST_TX_EMPTY = 0x08
ST_TX_FULL = 0x10
ST_RX_EMPTY = 0x20
ST_RX_FULL = 0x40
ST_ERR = 0x80


class AxiError(Exception):
    pass


class AxiHostPort(HostPort):
    def __init__(self, mmio, sck_div=4, irq_enable=True, timeout_s=1.0):
        self.mmio = mmio
        ident = mmio.read32(ID)
        if ident != ID_VALUE:
            raise AxiError("no pbe_axi_host at this address (ID %08x)" % ident)
        self.version = mmio.read32(VERSION)
        self.clk_hz = mmio.read32(CLK_HZ)
        self.depth = mmio.read32(FIFO_DEPTH)
        self.timeout_s = timeout_s
        self._ctrl = CTRL_IRQ_EN if irq_enable else 0
        self.quad = False
        self.mmio.write32(CTRL, self._ctrl | CTRL_TX_FLUSH | CTRL_RX_FLUSH)
        self.set_sck_div(sck_div)
        self.mmio.write32(IRQSTAT, 3)

    # ---- settings ----
    def set_sck_div(self, div):
        """SCK half period in clocks (>= 4: SCK = clk / (2 div), 7.5 MHz at most)."""
        self.sck_div = max(4, int(div))
        self.mmio.write32(SCK_DIV, self.sck_div)

    def set_sck_hz(self, hz):
        """The fastest SCK not above hz (for example the RP2350's rate, to imitate it)."""
        div = -(-self.clk_hz // (2 * int(hz)))
        self.set_sck_div(div)
        return self.clk_hz / (2 * self.sck_div)

    def _write_ctrl(self, extra=0):
        self.mmio.write32(CTRL, self._ctrl | extra)

    def set_quad(self, on):
        self.quad = bool(on)
        self._ctrl = (self._ctrl & ~CTRL_QUAD) | (CTRL_QUAD if on else 0)
        self._write_ctrl()

    def set_flow(self, engines_mask):
        """Hardware flow control for FIFO bursts: bit e = 1 makes the peripheral wait before
        each data byte while engine e's TX-full pin (uo_out[6 + e]) is high."""
        self._ctrl = (self._ctrl & ~(CTRL_FLOW0 | CTRL_FLOW1)) | ((engines_mask & 3) << 8)
        self._write_ctrl()

    def set_drain(self, engines_mask, flush=True):
        """Hardware RX drain: bit e = 1 makes the peripheral read engine e's RX FIFO into its
        drain FIFO by itself (RX_COUNT, then that many bytes) whenever uo_out[4 + e] is high,
        between software transactions. Read the bytes with drain_read()."""
        self._ctrl = (self._ctrl & ~(CTRL_DRAIN0 | CTRL_DRAIN1)) | ((engines_mask & 3) << 10)
        self._write_ctrl(CTRL_DRAIN_FLUSH if flush else 0)

    def drain_level(self):
        return self.mmio.read32(DRAINLEVEL) & 0xFFFF

    def drain_read(self, max_bytes=None):
        """The bytes waiting in the drain FIFO (at most max_bytes)."""
        n = self.drain_level()
        if max_bytes is not None:
            n = min(n, max_bytes)
        r32 = self.mmio.read32
        out = bytearray(n)
        for i in range(n):
            out[i] = r32(DRAINDATA) & 0xFF
        return bytes(out)

    def set_ext_host(self, on):
        """Hand the chip's host port to the external-host pins (ZedBoard JD: an RP2040/RP2350
        running host/micropython/pbe_tt.py), or take it back."""
        self._ctrl = (self._ctrl & ~CTRL_EXT_HOST) | (CTRL_EXT_HOST if on else 0)
        self._write_ctrl()

    def chip_reset(self, hold):
        self._ctrl = (self._ctrl & ~CTRL_CHIP_RESET) | (CTRL_CHIP_RESET if hold else 0)
        self._write_ctrl()

    # ---- status ----
    def status(self):
        return self.mmio.read32(STATUS)

    def irq(self):
        return bool(self.status() & ST_CHIP_IRQ)

    def uo_out(self):
        return (self.status() >> 8) & 0xFF

    def pins(self):
        """(uio_in, uio_oe) as the fabric sees them."""
        st = self.status()
        return (st >> 16) & 0xFF, (st >> 24) & 0xFF

    def wait_irq(self, timeout_s):
        if self._ctrl & CTRL_IRQ_EN and hasattr(self.mmio, "wait_irq_line"):
            return self.mmio.wait_irq_line(timeout_s)
        return HostPort.wait_irq(self, timeout_s)

    def now(self):
        return self.mmio.now()

    def sleep(self, s):
        self.mmio.sleep(s)

    def timer(self):
        """The peripheral's clock counter (wraps at 2**32)."""
        return self.mmio.read32(TIMER)

    # ---- transactions ----
    def _wait_idle(self):
        if hasattr(self.mmio, "poll"):
            st = self.mmio.poll(STATUS, ST_BUSY, 0, self.timeout_s)
        else:
            t_end = self.now() + self.timeout_s
            st = self.mmio.read32(STATUS)
            while st & ST_BUSY and self.now() < t_end:
                st = self.mmio.read32(STATUS)
        if st & ST_BUSY:
            raise AxiError("pbe_axi_host stayed busy")
        return st

    def recover(self):
        self._wait_idle()
        self._write_ctrl(CTRL_RECOVER)
        self._wait_idle()
        self.mmio.write32(IRQSTAT, 1)

    def transact(self, wr, nread=0):
        n = len(wr)
        if n == 0 or n > 0xFFFF or nread > 0xFFFF:
            raise ValueError("a transaction writes 1..65535 bytes and reads 0..65535")
        st = self._wait_idle()
        if not st & ST_TX_EMPTY:
            self._write_ctrl(CTRL_TX_FLUSH)
        if not st & ST_RX_EMPTY:
            self._write_ctrl(CTRL_RX_FLUSH)
        w32 = self.mmio.write32
        r32 = self.mmio.read32
        first = min(n, self.depth)
        for b in wr[:first]:
            w32(TXDATA, b)
        w32(XFER, (nread << 16) | n)
        out = bytearray()
        if n <= self.depth and nread <= self.depth:
            # the common case: everything fits in the FIFOs; wait for the end, then pop
            self._wait_idle()
            for _ in range(nread):
                v = r32(RXDATA)
                if v & 0x80000000:
                    raise AxiError("RX FIFO empty after %d of %d bytes" % (len(out), nread))
                out.append(v & 0xFF)
            return bytes(out)
        i = first
        t_end = self.now() + self.timeout_s + (n + nread) * 16 * self.sck_div / self.clk_hz
        while i < n or len(out) < nread:
            progressed = False
            if i < n:  # keep the TX FIFO fed (the sequencer waits with SCK low)
                room = self.depth - (r32(LEVELS) & 0xFFFF)
                k = min(room, n - i)
                for b in wr[i:i + k]:
                    w32(TXDATA, b)
                i += k
                progressed = k > 0
            if len(out) < nread:
                avail = min((r32(LEVELS) >> 16) & 0xFFFF, nread - len(out))
                for _ in range(avail):
                    out.append(r32(RXDATA) & 0xFF)
                progressed = progressed or avail > 0
            if not progressed:
                if self.now() > t_end:
                    raise AxiError("transaction timed out (%d of %d bytes read)" % (len(out), nread))
                if i >= n and hasattr(self.mmio, "poll"):
                    self.mmio.poll(STATUS, ST_RX_EMPTY, 0, self.timeout_s)
        self._wait_idle()
        return bytes(out)
