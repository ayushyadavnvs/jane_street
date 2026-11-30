#!/usr/bin/env python3
"""I2C controller: i2c_ctrl.pbe on engine 1 (SDA = pin 4, SCL = pin 5, 4.7 kohm pull-ups to
3.3 V), against a 24C02 EEPROM (address 0x50) or a BME280 (0x76/0x77, chip ID 0x60).

    sudo python3 i2c.py --scan
    sudo python3 i2c.py --eeprom          # write 8 bytes at 0x10, read them back
    sudo python3 i2c.py --bme280          # chip ID and calibration bytes

Host protocol (pbe_v1/README.md): each bus byte is two TX bytes [data][ack] and returns two
RX bytes [byte seen on SDA][ACK bit]; FLAG0 = START (or repeated START) before the next
byte, FLAG1 = STOP (the engine clears it when done); set either only with the TX FIFO empty.
"""
import sys

from pbe import Image, protocols


class Nack(Exception):
    pass


class I2c:
    def __init__(self, chip, engine=1, pin_base=4, fast=False, load=True):
        self.chip = chip
        self.e = engine
        self.eng = chip.engine(engine)
        if load:
            chip.load(Image.assemble("i2c_ctrl@%d:0" % engine), engines=(engine,))
        protocols.i2c_ctrl(chip, engine, pin_base, fast=fast)
        self.eng.start()

    def start(self):
        self.eng.wait_tx_empty()
        self.eng.flag_set(0)

    def stop(self, timeout=0.01):
        self.eng.wait_tx_empty()
        self.eng.flag_set(1)
        t_end = self.chip.port.now() + timeout
        while self.eng.flag(1):
            if self.chip.port.now() > t_end:
                raise TimeoutError("I2C STOP did not finish (SCL held low?)")

    def _bytes(self, pairs):
        """Send [data][ack] pairs (at most 8 per batch: the FIFOs hold 16), get [seen][ack]."""
        out = []
        for i in range(0, len(pairs), 8):
            chunk = pairs[i:i + 8]
            tx = bytearray()
            for d, a in chunk:
                tx += bytes([d, a])
            self.eng.send(tx)
            rx = self.eng.recv(len(tx), timeout=0.05)
            out += [(rx[2 * k], rx[2 * k + 1] & 1) for k in range(len(chunk))]
        return out

    def write(self, addr, data, stop=True):
        """START, address+W, data; raises Nack if the address or a byte is not ACKed."""
        self.start()
        res = self._bytes([(addr << 1, 0x80)] + [(b, 0x80) for b in data])
        nack = [i for i, (_, a) in enumerate(res) if a]
        if nack:
            self.stop()
            raise Nack("byte %d not ACKed (0 is the address)" % nack[0])
        if stop:
            self.stop()

    def read(self, addr, n):
        """START (repeated, after write(stop=False)), address+R, n bytes (the last NACKed), STOP."""
        self.start()
        res = self._bytes([((addr << 1) | 1, 0x80)])
        if res[0][1]:
            self.stop()
            raise Nack("address 0x%02x+R not ACKed" % addr)
        res = self._bytes([(0xFF, 0x00 if i < n - 1 else 0x80) for i in range(n)])
        self.stop()
        return bytes(d for d, _ in res)

    def write_read(self, addr, out, n):
        self.write(addr, out, stop=False)
        return self.read(addr, n)

    def probe(self, addr):
        try:
            self.write(addr, b"")
            return True
        except Nack:
            return False

    def scan(self):
        return [a for a in range(0x08, 0x78) if self.probe(a)]


class Eeprom24c02:
    def __init__(self, i2c, addr=0x50):
        self.i2c, self.addr = i2c, addr

    def write(self, mem, data):
        """Page writes (8 bytes, not crossing a page), each followed by ACK polling (5 ms max)."""
        i = 0
        while i < len(data):
            k = min(8 - ((mem + i) % 8), len(data) - i)
            self.i2c.write(self.addr, bytes([(mem + i) & 0xFF]) + data[i:i + k])
            t_end = self.i2c.chip.port.now() + 0.02
            while not self.i2c.probe(self.addr):
                if self.i2c.chip.port.now() > t_end:
                    raise TimeoutError("EEPROM write cycle did not end")
            i += k

    def read(self, mem, n):
        return self.i2c.write_read(self.addr, bytes([mem & 0xFF]), n)


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--eeprom", action="store_true")
    ap.add_argument("--bme280", action="store_true")
    ap.add_argument("--fast", action="store_true", help="400 kHz (default 100 kHz)")
    a = ap.parse_args()
    chip = connect(a)
    bus = I2c(chip, fast=a.fast)
    if a.scan or not (a.eeprom or a.bme280):
        print("devices:", " ".join("%02x" % x for x in bus.scan()))
    if a.eeprom:
        ee = Eeprom24c02(bus)
        data = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x23, 0x45, 0x67])
        ee.write(0x10, data)
        back = ee.read(0x10, 8)
        print("24C02 write/read back:", "PASS" if back == data else "FAIL " + back.hex())
    if a.bme280:
        for addr in (0x76, 0x77):
            if bus.probe(addr):
                cid = bus.write_read(addr, b"\xd0", 1)[0]
                cal = bus.write_read(addr, b"\x88", 6)
                print("BME280 at 0x%02x: chip ID %02x (expect 60), dig_T1..T2 %s" % (addr, cid, cal.hex()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
