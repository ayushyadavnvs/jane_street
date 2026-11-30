#!/usr/bin/env python3
"""Two protocols at once: the I2C controller on engine 1 (SDA = pin 4, SCL = pin 5) reads a
24C02 EEPROM (or a BME280's ID) while the UART transmitter on engine 0 (TX = pin 0) prints
what it read to a PC terminal (115200 8N1), both from one host port.

    sudo python3 two_protocols.py           # then watch picocom -b 115200 /dev/ttyUSB0
"""
import sys

from pbe import Image, protocols
from i2c import I2c, Eeprom24c02, Nack


def setup(chip, baud=115200, fast=False):
    chip.load(Image.assemble("uart_tx@0:0", "i2c_ctrl@1:0"))
    protocols.uart_tx(chip, 0, 0, baud)
    chip.engine(0).start()
    return I2c(chip, engine=1, pin_base=4, fast=fast, load=False)


def run(chip, rounds=3, addr=0x50, baud=115200):
    bus = setup(chip, baud)
    ee = Eeprom24c02(bus, addr)
    uart = chip.engine(0)
    lines = []
    for r in range(rounds):
        data = bytes([(r * 16 + i) & 0xFF for i in range(4)])
        ee.write(0x20, data)
        back = ee.read(0x20, 4)
        line = "round %d: wrote %s read %s %s\r\n" % (r, data.hex(), back.hex(), "ok" if back == data else "BAD")
        uart.send(line.encode())      # the UART sends while the next I2C round runs
        lines.append((data, back))
    uart.wait_tx_empty(1.0)
    return lines


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--rounds", type=int, default=5)
    a = ap.parse_args()
    chip = connect(a)
    for data, back in run(chip, a.rounds):
        print(data.hex(), back.hex(), "ok" if data == back else "BAD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
