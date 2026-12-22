#!/usr/bin/env python3
"""UART <-> I2C bridge: bridge_uart.pbe on engine 0 (TXD = pin 0, RXD = pin 1), bridge_i2c.pbe on
engine 1 (SDA = pin 2, SCL = pin 3, a pull-up on each), joined by the engine-to-engine link.
After the setup the host is out of the data path: commands come from a serial port (115200 8N1).

    sudo python3 bridge.py                            # set the chip up and leave it running
    sudo python3 bridge.py --serial /dev/ttyUSB0      # set up, then test a 24C02 through the
                                                      # USB-serial adapter plugged into this board
    python3 bridge.py --client --serial /dev/ttyUSB0  # the test alone, on a PC with the adapter

The test overwrites the EEPROM. Commands (pbe_v1/programs/bridge_i2c.pbe): 'W' A n data, 'R' A n;
each waits for its whole reply, since the bridge's UART is half-duplex.
"""
import os
import sys
import time

from pbe import Image, protocols

OK, ADDR_NACK, DATA_NACK, UNKNOWN = 0x00, 0x01, 0x02, 0xFF


class BridgeError(Exception):
    pass


def setup(chip, baud=115200, fast=False):
    chip.load(Image.assemble("bridge_uart@0:0", "bridge_i2c@1:0"))
    protocols.uart_i2c_bridge(chip, baud, fast)
    chip.run(e0=True, e1=True)


class BridgeClient:
    """The terminal's side. port: write(data) and read(n, timeout) -> up to n bytes."""

    def __init__(self, port, timeout=0.5):
        self.port = port
        self.timeout = timeout
        self.commands = 0

    def _read(self, n):
        got = self.port.read(n, self.timeout)
        if len(got) != n:
            raise BridgeError("command %d: %d of %d reply bytes (%s)"
                              % (self.commands, len(got), n, got.hex()))
        return got

    def command(self, data):
        """Send one whole command; its status byte."""
        self.commands += 1
        self.port.write(bytes(data))
        return self._read(1)[0]

    def write(self, addr, data=b""):
        """The status: OK, ADDR_NACK or DATA_NACK."""
        return self.command(bytes([0x57, addr << 1, len(data)]) + bytes(data))

    def read(self, addr, n):
        """(status, data); no data if the address was NACKed."""
        st = self.command(bytes([0x52, addr << 1 | 1, n]))
        return st, self._read(n) if st == OK else b""

    def probe(self, addr):
        return self.write(addr) == OK


def pattern(r):
    """Round r's 8 bytes: they differ from the 24C02 page's last contents (32 rounds earlier)."""
    return bytes((r * 37 + (r >> 5) * 91 + i * 29 + 1) & 0xFF for i in range(8))


def eeprom_test(client, addr=0x50, commands=1000, progress=None):
    """Write a page, wait for the write cycle, set the pointer, read back, until `commands`
    commands were sent. Stops at the first error (BridgeError). -> (rounds, commands)."""
    first = client.commands
    r = 0

    def expect_ok(st, what):
        if st != OK:
            raise BridgeError("round %d, command %d, %s: status %02x" % (r, client.commands, what, st))

    while client.commands - first < commands:
        reg, data = (8 * r) & 0xFF, pattern(r)
        expect_ok(client.write(addr, bytes([reg]) + data), "page write")
        for _ in range(100):                   # the 24C02 NACKs its address while it writes (5 ms)
            if client.probe(addr):
                break
        else:
            raise BridgeError("round %d: still busy after 100 probes" % r)
        expect_ok(client.write(addr, bytes([reg])), "set pointer")
        st, back = client.read(addr, 8)
        expect_ok(st, "read")
        if back != data:
            raise BridgeError("round %d, address %02x: wrote %s, read %s" % (r, reg, data.hex(), back.hex()))
        r += 1
        if progress:
            progress(r, client.commands - first)
    return r, client.commands - first


class SerialPort:
    """A Linux tty, 8N1, raw (no pyserial needed)."""

    def __init__(self, path, baud=115200):
        import termios
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        speed = getattr(termios, "B%d" % baud)
        # iflag, oflag, cflag, lflag, ispeed, ospeed, cc: everything off but 8 bits
        cc = termios.tcgetattr(self.fd)[6]
        cc[termios.VMIN], cc[termios.VTIME] = 0, 0
        termios.tcsetattr(self.fd, termios.TCSANOW,
                          [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0, speed, speed, cc])
        time.sleep(0.05)
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def write(self, data):
        while data:
            data = data[os.write(self.fd, data):]

    def read(self, n, timeout):
        import select
        out = b""
        t_end = time.monotonic() + timeout
        while len(out) < n:
            left = t_end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                break
            got = os.read(self.fd, n - len(out))
            if not got:                        # readable but empty: the adapter was unplugged
                break
            out += got
        return out


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--fast", action="store_true", help="I2C at 400 kHz (default 100 kHz)")
    ap.add_argument("--serial", metavar="TTY", help="test through this serial port")
    ap.add_argument("--client", action="store_true", help="do not set the chip up, only test")
    ap.add_argument("--addr", type=lambda x: int(x, 0), default=0x50, help="the 24C02's address")
    ap.add_argument("--commands", type=int, default=1000)
    a = ap.parse_args()
    if a.client and not a.serial:
        ap.error("--client needs --serial")
    if not a.client:
        setup(connect(a), fast=a.fast)
        print("bridge running: UART 115200 8N1 on pins 0 (TXD) and 1 (RXD), I2C on 2 (SDA) and 3 (SCL)")
    if not a.serial:
        return 0
    client = BridgeClient(SerialPort(a.serial))
    t0 = time.monotonic()
    try:
        rounds, n = eeprom_test(client, a.addr, a.commands,
                                lambda r, c: r % 50 or print("%d rounds, %d commands" % (r, c)))
    except BridgeError as e:
        print("FAIL: %s" % e)
        return 1
    print("PASS: %d rounds written and read back, %d commands, %.1f s" % (rounds, n, time.monotonic() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
