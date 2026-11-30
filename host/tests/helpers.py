"""cocotb helpers for the host tests: pin-level monitors in Python."""
import cocotb
from cocotb.triggers import FallingEdge, Timer


class UartMonitor:
    """Decodes 8N1 on bus[pin] (start bit: a falling edge; samples at the bit centres)."""

    def __init__(self, dut, pin, baud):
        self.dut = dut
        self.pin = pin
        self.bit_ns = 1e9 / baud
        self.bytes = bytearray()
        self.framing_errors = 0
        self._task = cocotb.start_soon(self._run())

    def _level(self):
        return (int(self.dut.bus.value) >> self.pin) & 1

    async def _run(self):
        while True:
            while self._level() == 1:
                await Timer(self.bit_ns / 8, "ns", round_mode="round")
            await Timer(self.bit_ns * 1.5 - self.bit_ns / 16, "ns", round_mode="round")
            b = 0
            for i in range(8):
                b |= self._level() << i
                await Timer(self.bit_ns, "ns", round_mode="round")
            if self._level() != 1:
                self.framing_errors += 1
            self.bytes.append(b)
            await Timer(self.bit_ns / 2, "ns", round_mode="round")

    def stop(self):
        self._task.cancel()


class I2cEeprom:
    """A 24C02-style I2C target on bus[sda]/bus[scl]: pulls SDA low through ext_drive (the
    pins are wired-AND in pbe_sim_top). Writes set the pointer and store bytes (no write-cycle
    busy time); reads return bytes from the pointer. Addresses other than `addr` are NACKed."""

    IDLE, ADDR, WRITE, ACK_OUT, READ, ACK_IN = range(6)

    def __init__(self, dut, sda=4, scl=5, addr=0x50):
        from cocotb.triggers import Edge
        self._edge = Edge
        self.dut, self.sda, self.scl, self.addr = dut, sda, scl, addr
        self.mem = bytearray(256)
        self.ptr = 0
        self.starts = self.stops = 0
        self._task = cocotb.start_soon(self._run())

    def _lv(self):
        v = int(self.dut.bus.value)
        return (v >> self.sda) & 1, (v >> self.scl) & 1

    def _drive_low(self, on):
        d = int(self.dut.ext_drive.value)
        m = 1 << self.sda
        self.dut.ext_drive.value = (d | m) if on else (d & ~m)
        self.dut.ext_val.value = int(self.dut.ext_val.value) & ~m

    async def _run(self):
        st = self.IDLE
        bits = sh = 0
        rw = nack = 0
        first = False
        cur = 0
        psda, pscl = self._lv()
        while True:
            await self._edge(self.dut.bus)
            sda, scl = self._lv()
            if scl and pscl and sda != psda:
                if not sda:                      # START (or repeated START)
                    self.starts += 1
                    st, bits, sh = self.ADDR, 0, 0
                    self._drive_low(False)
                else:                            # STOP
                    self.stops += 1
                    st = self.IDLE
                    self._drive_low(False)
            elif scl and not pscl:               # SCL rises: sample
                if st in (self.ADDR, self.WRITE):
                    sh = ((sh << 1) | sda) & 0xFF
                    bits += 1
                elif st == self.ACK_IN:
                    nack = sda
            elif not scl and pscl:               # SCL falls: drive
                if st == self.ADDR and bits == 8:
                    if (sh >> 1) == self.addr:
                        rw = sh & 1
                        first = True
                        self._drive_low(True)
                        st = self.ACK_OUT
                    else:
                        st = self.IDLE
                elif st == self.WRITE and bits == 8:
                    if first:
                        self.ptr = sh
                        first = False
                    else:
                        self.mem[self.ptr] = sh
                        self.ptr = (self.ptr + 1) & 0xFF
                    self._drive_low(True)
                    st = self.ACK_OUT
                elif st == self.ACK_OUT:
                    self._drive_low(False)
                    bits, sh = 0, 0
                    if rw:
                        cur = self.mem[self.ptr]
                        self.ptr = (self.ptr + 1) & 0xFF
                        self._drive_low(not (cur >> 7) & 1)
                        st = self.READ
                    else:
                        st = self.WRITE
                elif st == self.READ:
                    bits += 1
                    if bits == 8:
                        self._drive_low(False)
                        st = self.ACK_IN
                    else:
                        self._drive_low(not (cur >> (7 - bits)) & 1)
                elif st == self.ACK_IN:
                    if nack:
                        st = self.IDLE
                    else:
                        cur = self.mem[self.ptr]
                        self.ptr = (self.ptr + 1) & 0xFF
                        bits = 0
                        self._drive_low(not (cur >> 7) & 1)
                        st = self.READ
            psda, pscl = sda, scl

    def stop(self):
        self._task.cancel()
