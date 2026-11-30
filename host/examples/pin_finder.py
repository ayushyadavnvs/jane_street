#!/usr/bin/env python3
"""Find which connector pin is which uio pin (bring-up step 0, fpga/README.md).

uart_tx.pbe sends "uio[n]" on pin n, one pin at a time, every pin in turn (115200 8N1). Touch
a 3.3 V USB-serial adapter's RX (and GND) to each Pmod pin and read which uio it is in a PC
terminal (picocom -b 115200 /dev/ttyUSB0). Needed on the KV260, whose Pmod pin numbering was
not confirmed from its documentation.
"""
import sys

from pbe import Image, protocols


def run(chip, rounds=None, baud=115200, dwell_s=1.0):
    chip.load(Image.assemble("uart_tx@0:0"), engines=(0,))
    e0 = chip.engine(0)
    r = 0
    while rounds is None or r < rounds:
        for pin in range(8):
            e0.stop()
            protocols.uart_tx(chip, 0, pin, baud)
            e0.start()
            t_end = chip.port.now() + dwell_s
            while chip.port.now() < t_end:
                e0.send(("uio[%d] " % pin).encode())
        r += 1


def main():
    from common import parser, connect
    ap = parser(__doc__)
    a = ap.parse_args()
    chip = connect(a)
    print("sending uio[n] on each pin in turn, 1 s each; Ctrl-C to stop")
    try:
        run(chip)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
