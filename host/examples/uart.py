#!/usr/bin/env python3
"""UART: uart_tx.pbe on engine 0 (TX = pin 0), uart_rx.pbe on engine 1 (RX = pin 1), 8N1.

    --loopback   wire pin 0 to pin 1 (bring-up step 1): bytes go round and are checked
    (default)    a terminal: a 3.3 V USB-serial adapter's RX on pin 0, TX on pin 1, GND;
                 what you type is sent, what arrives is printed (also from a PC terminal:
                 picocom -b 115200 /dev/ttyUSB0)
"""
import os
import sys
import time

from pbe import Image, protocols


class Uart:
    def __init__(self, chip, baud=115200, tx=(0, 0), rx=(1, 1)):
        """tx, rx: (engine, pin)."""
        self.chip = chip
        self.tx_e, self.tx_pin = tx
        self.rx_e, self.rx_pin = rx
        if self.tx_e == self.rx_e:
            raise ValueError("the two programs need an engine each")
        chip.load(Image.assemble("uart_tx@%d:0" % self.tx_e, "uart_rx@%d:0" % self.rx_e))
        protocols.uart_tx(chip, self.tx_e, self.tx_pin, baud, start_pc=0)
        protocols.uart_rx(chip, self.rx_e, self.rx_pin, baud, start_pc=0)
        chip.engine(self.tx_e).start()
        chip.engine(self.rx_e).start()

    def write(self, data, timeout=1.0):
        self.chip.engine(self.tx_e).send(data, timeout)

    def read(self, n=None, timeout=1.0):
        e = self.chip.engine(self.rx_e)
        return e.recv(n, timeout) if n else e.recv_available()


def loopback(chip, baud=115200, n=256):
    u = Uart(chip, baud)
    data = bytes((i * 31 + 7) & 0xFF for i in range(n))
    got = bytearray()
    for i in range(0, n, 8):
        u.write(data[i:i + 8])
        got += u.read(len(data[i:i + 8]), timeout=0.1 + 100.0 / baud)
    return bytes(got) == data, bytes(got)


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--loopback", action="store_true")
    a = ap.parse_args()
    chip = connect(a)
    if a.loopback:
        ok, got = loopback(chip, a.baud)
        print("loopback at %d baud: %s (%d bytes)" % (a.baud, "PASS" if ok else "FAIL", len(got)))
        return 0 if ok else 1
    u = Uart(chip, a.baud)
    print("UART at %d baud: type, Ctrl-D to end" % a.baud)
    import select
    while True:
        r, _, _ = select.select([sys.stdin], [], [], 0.01)
        if r:
            line = sys.stdin.readline()
            if not line:
                break
            u.write(line.encode())
        got = u.read()
        if got:
            sys.stdout.write(got.decode(errors="replace"))
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
