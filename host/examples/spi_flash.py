#!/usr/bin/env python3
"""SPI NOR flash (W25Q series): spi_ctrl.pbe on engine 0, mode 0.

Pins: SCK = pin 0, MOSI (DI) = pin 1, MISO (DO) = pin 2, CS# = pin 3; the flash's WP# and
HOLD# to 3.3 V. The engine holds CS# low while the TX FIFO has bytes, so one command (and the
bytes it reads) must fit in the 16-byte FIFO: reads go 12 bytes at a time.

    sudo python3 spi_flash.py              # JEDEC ID (W25Q128: ef 40 18), status, 64 bytes at 0
    sudo python3 spi_flash.py --write 0x1000   # erase a sector, program it, read it back
"""
import sys

from pbe import Image, protocols


class SpiFlash:
    def __init__(self, chip, engine=0, pin_base=0, sck_hz=2_000_000, load=True):
        self.chip = chip
        self.e = engine
        self.eng = chip.engine(engine)
        if load:
            chip.load(Image.assemble("spi_ctrl@%d:0" % engine), engines=(engine,))
        protocols.spi_ctrl(chip, engine, pin_base, sck_hz)
        self.eng.start()

    def xfer(self, out, timeout=0.1):
        """One command: CS# low, `out` sent, as many bytes read back; at most 16."""
        if len(out) > 16:
            raise ValueError("one command must fit the 16-byte TX FIFO")
        self.eng.send(out)
        return self.eng.recv(len(out), timeout)

    def jedec_id(self):
        r = self.xfer(b"\x9f\x00\x00\x00")
        return r[1], r[2], r[3]

    def status(self):
        return self.xfer(b"\x05\x00")[1]

    def read(self, addr, n):
        out = bytearray()
        while n > 0:
            k = min(n, 12)
            r = self.xfer(bytes([0x03, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]) + bytes(k))
            out += r[4:]
            addr += k
            n -= k
        return bytes(out)

    def _wait_ready(self, timeout=3.0):
        t_end = self.chip.port.now() + timeout
        while self.status() & 1:
            if self.chip.port.now() > t_end:
                raise TimeoutError("flash stayed busy")
            self.chip.port.sleep(1e-3)

    def erase_sector(self, addr):
        self.xfer(b"\x06")
        self.xfer(bytes([0x20, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF]))
        self._wait_ready()

    def program(self, addr, data):
        """Page program, 12 bytes per command (a page is 256 bytes: do not cross one)."""
        for i in range(0, len(data), 12):
            a = addr + i
            self.xfer(b"\x06")
            self.xfer(bytes([0x02, (a >> 16) & 0xFF, (a >> 8) & 0xFF, a & 0xFF]) + data[i:i + 12])
            self._wait_ready()


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--write", type=lambda x: int(x, 0), default=None, help="sector to erase and program")
    a = ap.parse_args()
    chip = connect(a)
    f = SpiFlash(chip)
    mid, typ, cap = f.jedec_id()
    print("JEDEC ID: %02x %02x %02x (Winbond is ef)" % (mid, typ, cap))
    print("status: %02x" % f.status())
    print("0x000000:", f.read(0, 64).hex())
    if a.write is not None:
        data = bytes(range(48))
        f.erase_sector(a.write)
        assert f.read(a.write, 16) == b"\xff" * 16, "erase failed"
        f.program(a.write, data)
        back = f.read(a.write, len(data))
        print("program/read back: %s" % ("PASS" if back == data else "FAIL " + back.hex()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
