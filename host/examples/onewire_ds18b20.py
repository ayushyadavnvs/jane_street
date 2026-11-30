#!/usr/bin/env python3
"""1-Wire DS18B20: onewire_ctrl.pbe on engine 0, DQ = pin 2 with a 4.7 kohm pull-up to 3.3 V
(the DS18B20's VDD to 3.3 V; parasite power: VDD to GND and --parasite).

    sudo python3 onewire_ds18b20.py          # ROM, temperature (CRC-8 checked twice)
"""
import sys

from pbe import Image, protocols, regs as R


def crc8(data):
    """Dallas/Maxim CRC-8 (x^8 + x^5 + x^4 + 1, reflected)."""
    c = 0
    for b in data:
        for _ in range(8):
            mix = (c ^ b) & 1
            c >>= 1
            if mix:
                c ^= 0x8C
            b >>= 1
    return c


class OneWire:
    def __init__(self, chip, engine=0, pin=2, load=True):
        self.chip = chip
        self.e = engine
        self.eng = chip.engine(engine)
        if load:
            chip.load(Image.assemble("onewire_ctrl@%d:0" % engine), engines=(engine,))
        protocols.onewire(chip, engine, pin)
        protocols.onewire_crc8(chip, engine)
        self.eng.start()

    def reset(self):
        """Reset pulse; True if a device answered with a presence pulse."""
        self.eng.wait_tx_empty()
        self.eng.flag_set(0)
        return self.eng.recv(1, timeout=0.01)[0] == 0x00

    def xfer(self, data):
        """Each byte becomes 8 slots; the bytes seen on DQ come back (send 0xFF to read)."""
        out = bytearray()
        for i in range(0, len(data), 16):
            chunk = data[i:i + 16]
            self.eng.send(chunk)
            out += self.eng.recv(len(chunk), timeout=0.01 + 0.0006 * len(chunk))
        return bytes(out)

    def strong_pullup_byte(self, b, hold_s):
        """Send one byte, then drive DQ hard high for hold_s (parasite-powered CONVERT T)."""
        self.eng.wait_tx_empty()
        self.eng.send(bytes([b]))
        self.eng.flag_set(0)
        self.chip.port.sleep(hold_s)
        self.eng.flag_clear(0)
        return self.eng.recv(1, timeout=0.01)[0]

    def crc_ok(self):
        return bool(self.eng.status() & R.ST_CRC_OK)

    def restart_crc(self):
        self.eng.clear_status(R.STW_CRC_RESTART)


class Ds18b20:
    def __init__(self, ow, parasite=False):
        self.ow, self.parasite = ow, parasite

    def read_rom(self):
        if not self.ow.reset():
            raise RuntimeError("no presence pulse: check DQ, the pull-up and power")
        rom = self.ow.xfer(b"\x33" + b"\xff" * 8)[1:]
        if crc8(rom[:7]) != rom[7]:
            raise RuntimeError("ROM CRC error: %s" % rom.hex())
        return rom

    def temperature(self):
        ow = self.ow
        ow.reset()
        if self.parasite:
            ow.xfer(b"\xcc")
            ow.strong_pullup_byte(0x44, 0.75)
        else:
            ow.xfer(b"\xcc\x44")
            t_end = ow.chip.port.now() + 1.0
            while ow.xfer(b"\xff")[0] == 0x00:    # conversion in progress reads 0
                if ow.chip.port.now() > t_end:
                    raise TimeoutError("conversion did not end")
        ow.reset()
        ow.xfer(b"\xcc\xbe")
        ow.restart_crc()                          # the engine's CRC-8 over the 9 bytes read
        sp = ow.xfer(b"\xff" * 9)
        if crc8(sp[:8]) != sp[8] or not ow.crc_ok():
            raise RuntimeError("scratchpad CRC error: %s" % sp.hex())
        raw = sp[0] | (sp[1] << 8)
        if raw & 0x8000:
            raw -= 0x10000
        return raw / 16.0, sp


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--pin", type=int, default=2)
    ap.add_argument("--parasite", action="store_true")
    ap.add_argument("-n", type=int, default=5, help="readings")
    a = ap.parse_args()
    chip = connect(a)
    ow = OneWire(chip, pin=a.pin)
    dev = Ds18b20(ow, a.parasite)
    print("ROM:", dev.read_rom().hex(), "(family 28 = DS18B20)")
    for _ in range(a.n):
        t, sp = dev.temperature()
        print("%.4f C   scratchpad %s, CRC ok (host and engine)" % (t, sp.hex()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
